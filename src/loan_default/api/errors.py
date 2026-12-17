"""Turn every error into one kind of answer: {"detail": [{"field": ..., "message": ...}]}

Unexpected errors are caught in request_log.py, because they need the number of the request.
"""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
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
    for kind, answer in {
        RequestValidationError: _wrong_form,
        InvalidInputError: _wrong_value,
        CleaningError: _wrong_value,
        NotAllowedError: _not_allowed,
        HTTPException: _refused,
        OperationalError: _database_down,
        InterfaceError: _database_down,
        NoFreeConnection: _database_down,
    }.items():
        app.add_exception_handler(kind, answer)


def error_answer(
    status: int, problems: list[tuple[str | None, str]], headers: dict | None = None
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


def _database_down(request: Request, error: Exception) -> JSONResponse:
    """The database does not answer, or all its connections are busy."""
    _log.error("The database can't be used: %s", type(error).__name__)
    message = "The service is not available right now. Please try again in a minute"
    return error_answer(503, [(None, message)], {"Retry-After": "60"})
