"""The FastAPI app. Start it on this computer only:

    uvicorn --factory loan_default.api.main:create_app --host 127.0.0.1 --port 8000

The model is loaded once, here. If its bundle is damaged or the library versions differ, the
server does not start.
"""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from starlette.exceptions import HTTPException

from loan_default.api.account_routes import router as account_routes
from loan_default.api.application_routes import router as application_routes
from loan_default.api.pages import add_pages
from loan_default.api.rate_limit import RateLimiter
from loan_default.api.routes import router as model_routes
from loan_default.api.team_routes import router as team_routes
from loan_default.auth.tokens import check_secret
from loan_default.bundle import ModelBundle
from loan_default.constants import LIVE_BUNDLE
from loan_default.database.connection import make_engine
from loan_default.errors import (
    CleaningError,
    InvalidInputError,
    NotAllowedError,
    NotFoundError,
)
from loan_default.mail import SendMail, mail_sender
from loan_default.predictor import Predictor
from loan_default.settings import ENV_FILE, read_settings

BUNDLES = ENV_FILE.parent / "artifacts" / "bundles"


def create_app(
    engine: Engine | None = None,
    secret: str | None = None,
    predictor: Predictor | None = None,
    send_mail: SendMail | None = None,
) -> FastAPI:
    app = FastAPI(title="Loan Default Prediction")
    app.state.secret = check_secret(secret or read_settings("AUTH_SECRET")["AUTH_SECRET"])
    app.state.engine = engine or make_engine()
    app.state.predictor = predictor or Predictor(ModelBundle.load(BUNDLES / LIVE_BUNDLE))
    app.state.send_mail = send_mail or mail_sender()
    app.state.rate_limiter = RateLimiter()

    app.include_router(account_routes)
    app.include_router(application_routes)
    app.include_router(team_routes)
    app.include_router(model_routes)
    add_pages(app)
    app.add_exception_handler(RequestValidationError, _wrong_form)
    app.add_exception_handler(InvalidInputError, _wrong_value)
    app.add_exception_handler(CleaningError, _wrong_value)
    app.add_exception_handler(NotAllowedError, _not_allowed)
    app.add_exception_handler(HTTPException, _refused)
    app.add_exception_handler(Exception, _our_fault)
    return app


# Every error has the same shape: {"detail": [{"field": ..., "message": ...}]}


def _wrong_form(request: Request, error: RequestValidationError) -> JSONResponse:
    # FastAPI's own answer repeats what was typed, which could be a password.
    return _answer(
        422,
        [(".".join(str(part) for part in e["loc"][1:]) or None, e["msg"]) for e in error.errors()],
    )


def _wrong_value(request: Request, error: InvalidInputError | CleaningError) -> JSONResponse:
    return _answer(422, [(getattr(error, "field", None), str(error))])


def _not_allowed(request: Request, error: NotAllowedError) -> JSONResponse:
    return _answer(404 if isinstance(error, NotFoundError) else 409, [(None, str(error))])


def _refused(request: Request, error: HTTPException) -> JSONResponse:
    """401, 403, 404, 405 and 429."""
    return _answer(error.status_code, [(None, error.detail)], error.headers)


def _our_fault(request: Request, error: Exception) -> JSONResponse:
    # The real error goes to the server log only.
    return _answer(500, [(None, "Something went wrong. Please try again later")])


def _answer(
    status: int, problems: list[tuple[str | None, str]], headers: dict | None = None
) -> JSONResponse:
    detail = [{"field": field, "message": message} for field, message in problems]
    return JSONResponse({"detail": detail}, status, headers)
