"""The FastAPI app. Start it on this computer only:

    uvicorn --factory loan_default.api.main:create_app --host 127.0.0.1 --port 8000

The model is loaded once, here. If its bundle is damaged or the library versions differ, the
server does not start.
"""
from fastapi import FastAPI
from sqlalchemy import Engine

from loan_default.api.account_routes import router as account_routes
from loan_default.api.application_routes import router as application_routes
from loan_default.api.errors import add_error_answers
from loan_default.api.pages import add_pages
from loan_default.api.rate_limit import RateLimiter, RedisRateLimiter
from loan_default.api.request_log import RequestLog, set_up_logging
from loan_default.api.routes import router as model_routes
from loan_default.api.team_routes import router as team_routes
from loan_default.auth.tokens import check_secret
from loan_default.bundle import ModelBundle
from loan_default.constants import LIVE_BUNDLE
from loan_default.database.connection import make_engine
from loan_default.mail import SendMail, mail_sender
from loan_default.mail_queue import queued
from loan_default.predictor import Predictor
from loan_default.redis_connection import make_redis
from loan_default.settings import ENV_FILE, read_settings

BUNDLES = ENV_FILE.parent / "artifacts" / "bundles"


def create_app(
    engine: Engine | None = None,
    secret: str | None = None,
    predictor: Predictor | None = None,
    send_mail: SendMail | None = None,
    rate_limiter: RateLimiter | RedisRateLimiter | None = None,
) -> FastAPI:
    set_up_logging()
    app = FastAPI(title="Loan Default Prediction")
    app.state.secret = check_secret(secret or read_settings("AUTH_SECRET")["AUTH_SECRET"])
    app.state.engine = engine or make_engine()
    app.state.predictor = predictor or Predictor(ModelBundle.load(BUNDLES / LIVE_BUNDLE))
    redis = make_redis()
    app.state.send_mail = send_mail or queued(mail_sender(), redis)
    app.state.rate_limiter = rate_limiter or (RedisRateLimiter(redis) if redis else RateLimiter())

    app.include_router(account_routes)
    app.include_router(application_routes)
    app.include_router(team_routes)
    app.include_router(model_routes)
    add_pages(app)
    add_error_answers(app)
    app.add_middleware(RequestLog)
    return app
