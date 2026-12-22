"""One log line per request, and a number that connects an answer to its log lines.

The number is in the X-Request-ID header of every answer, and in the message of an unexpected
error. Names, emails, form contents and the part of the address after "?" are never logged.
"""
import logging
import secrets
from contextvars import ContextVar
from datetime import timedelta
from time import perf_counter
from urllib.parse import quote

from redis import RedisError
from starlette.concurrency import run_in_threadpool

from loan_default.api.errors import error_answer
from loan_default.messaging.redis_connection import ERROR_COUNT

_number: ContextVar[str] = ContextVar("request_number", default="-")
_log = logging.getLogger(__name__)


class RequestLog:
    """Wraps the whole app, so it also catches the errors nobody expected."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        number = secrets.token_hex(4)
        _number.set(number)
        status = None
        started = perf_counter()

        async def send_with_number(message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message["headers"], (b"x-request-id", number.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_number)
        except Exception:
            _log.exception("Unexpected error")
            await run_in_threadpool(_count_for_the_alert, scope["app"].state.redis)
            if status is not None:  # part of the answer is already sent
                raise
            message = f"Something went wrong. Please try again later (error number {number})"
            answer = error_answer(500, [(None, message)])
            await answer(scope, receive, send_with_number)
        finally:
            milliseconds = (perf_counter() - started) * 1000
            # quote: a made-up address must not be able to add its own log lines.
            _log.info(
                "%s %s %s %.0f ms", scope["method"], quote(scope["path"]), status, milliseconds
            )


def _count_for_the_alert(redis) -> None:
    """monitoring/watch.py sends the email, so many errors at once become one email."""
    if redis is None:
        return
    try:
        redis.incr(ERROR_COUNT)
        redis.expire(ERROR_COUNT, timedelta(days=1))
    except RedisError:
        pass  # that Redis is down is an alert of its own


class _AddNumber(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_number = _number.get()
        return True


def set_up_logging() -> None:
    """Show our log lines in the terminal, each with the number of its request."""
    ours = logging.getLogger("loan_default")
    ours.setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").disabled = True  # the same lines, without the number
    if ours.handlers:
        return
    handler = logging.StreamHandler()
    handler.addFilter(_AddNumber())
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(request_number)s] %(message)s")
    )
    ours.addHandler(handler)
