"""Turn every error into one kind of answer: {"detail": [{"field": ..., "message": ...}]}

Unexpected errors are caught in request_log.py, because they need the number of the request.
"""
import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis import RedisError
from sqlalchemy.exc import DataError, IntegrityError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as NoFreeConnection
from starlette.exceptions import HTTPException

from loan_default.errors import (
    CleaningError,
    InvalidInputError,
    NotAllowedError,
    NotFoundError,
)

_log = logging.getLogger(__name__)


def add_error_answers(app: FastAPI) -> None:
    answers: dict[type[Exception], Any] = {
        RequestValidationError: _wrong_form,
        InvalidInputError: _wrong_value,
        CleaningError: _wrong_value,
        NotAllowedError: _not_allowed,
        HTTPException: _refused,
        OperationalError: _database_down,
        InterfaceError: _database_down,
        IntegrityError: _does_not_fit,
        DataError: _too_large,
        NoFreeConnection: _database_down,
        RedisError: _codes_down,
    }
    for kind, answer in answers.items():
        app.add_exception_handler(kind, answer)


def error_answer(
    status: int, problems: list[tuple[str | None, str]], headers: Mapping[str, str] | None = None
) -> JSONResponse:
    detail = [{"field": field, "message": message} for field, message in problems]
    return JSONResponse({"detail": detail}, status, headers)


def _wrong_form(request: Request, error: RequestValidationError) -> JSONResponse:
    # FastAPI's own answer repeats what was typed, which could be a password.
    return error_answer(
        422,
        [(".".join(str(part) for part in e["loc"][1:]) or None, e["msg"]) for e in error.errors()],
    )


def _wrong_value(request: Request, error: InvalidInputError | CleaningError) -> JSONResponse:
    return error_answer(422, [(getattr(error, "field", None), str(error))])


def _not_allowed(request: Request, error: NotAllowedError) -> JSONResponse:
    return error_answer(404 if isinstance(error, NotFoundError) else 409, [(None, str(error))])


def _refused(request: Request, error: HTTPException) -> JSONResponse:
    """401, 403, 404, 405, 429 and 503."""
    return error_answer(error.status_code, [(None, error.detail)], error.headers)


def _does_not_fit(request: Request, error: IntegrityError) -> JSONResponse:
    """The database refused to save, after our own checks let it through."""
    state = getattr(error.orig, "sqlstate", None)
    if state not in _CHANGED_MEANWHILE:
        raise error  # a mistake in our code: 500, with an error number and an alert
    _log.warning("The database refused to save (%s)", state)
    return error_answer(
        409, [(None, "This was changed at the same moment by someone else. Please reload and try again")]
    )


# PostgreSQL's codes for: already there, and what it belongs to is gone.
_CHANGED_MEANWHILE = ("23505", "23503")


def _too_large(request: Request, error: DataError) -> JSONResponse:
    _log.warning("A value does not fit in its column (%s)", getattr(error.orig, "sqlstate", None))
    return error_answer(422, [(None, "A value is too large or not in the right form")])


def _database_down(request: Request, error: Exception) -> JSONResponse:
    """The database does not answer, is too slow, or all its connections are busy."""
    cause = getattr(error, "orig", None) or error
    _log.error("The database can't be used: %s", type(cause).__name__)
    return _try_again("The service is not available right now. Please try again in a minute")


def _codes_down(request: Request, error: RedisError) -> JSONResponse:
    """Only the codes sent by email need Redis; everything else works without it."""
    _log.error("Redis can't be used, so codes don't work: %s", type(error).__name__)
    return _try_again("Codes by email don't work right now. Please try again in a few minutes")


def _try_again(message: str) -> JSONResponse:
    return error_answer(503, [(None, message)], {"Retry-After": "60"})
