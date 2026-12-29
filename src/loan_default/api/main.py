"""The FastAPI app. Start it on this computer only:

    uvicorn --factory loan_default.api.main:create_app --host 127.0.0.1 --port 8000

The live model (configs/live_model.txt) is loaded once, here. If its bundle is damaged or the
library versions differ, the server does not start.

SHOW_DOCS=on in .env shows FastAPI's list of all routes at /docs. Only for development.
"""
from fastapi import FastAPI
from sqlalchemy import Engine

from loan_default.api.errors import add_error_answers
from loan_default.api.headers import SafeHeaders
from loan_default.api.pages import add_pages
from loan_default.api.rate_limit import RateLimiter, RedisRateLimiter
from loan_default.api.request_log import RequestLog, set_up_logging
from loan_default.api.routes.accounts import router as account_routes
from loan_default.api.routes.loans import router as application_routes
from loan_default.api.routes.model import router as model_routes
from loan_default.api.routes.team import router as team_routes
from loan_default.database.connection import QUERY_TIMEOUT, make_engine
from loan_default.messaging.mail import SendMail, mail_sender
from loan_default.messaging.mail_queue import queued
from loan_default.messaging.redis_connection import make_redis
from loan_default.ml.bundle import ModelBundle
from loan_default.ml.predictor import Predictor
from loan_default.services.email_codes import EmailCodes
from loan_default.services.tokens import check_secret
from loan_default.settings import ENV_FILE, is_on, live_version, read_settings

BUNDLES = ENV_FILE.parent / "artifacts" / "bundles"


def create_app(
    engine: Engine | None = None,
    secret: str | None = None,
    predictor: Predictor | None = None,
    send_mail: SendMail | None = None,
    rate_limiter: RateLimiter | RedisRateLimiter | None = None,
    codes: EmailCodes | None = None,
) -> FastAPI:
    set_up_logging()
    docs = {} if is_on("SHOW_DOCS") else {"openapi_url": None}  # without it there is no /docs
    app = FastAPI(title="Loan Default Prediction", **docs)
    app.state.secret = check_secret(secret or read_settings("AUTH_SECRET")["AUTH_SECRET"])
    app.state.engine = engine or make_engine(query_timeout=QUERY_TIMEOUT)
    app.state.predictor = predictor or Predictor(ModelBundle.load(BUNDLES / live_version()))
    redis = make_redis()
    app.state.send_mail = send_mail or queued(mail_sender(), redis)
    app.state.rate_limiter = rate_limiter or (RedisRateLimiter(redis) if redis else RateLimiter())
    app.state.codes = codes or (EmailCodes(redis) if redis else None)
    app.state.redis = redis  # counts the unexpected errors for the alerts (request_log.py)

    app.include_router(account_routes)
    app.include_router(application_routes)
    app.include_router(team_routes)
    app.include_router(model_routes)
    add_pages(app)
    add_error_answers(app)
    app.add_middleware(RequestLog)
    app.add_middleware(SafeHeaders)  # the last one added is the outermost
    return app
