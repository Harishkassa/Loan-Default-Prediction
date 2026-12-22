"""What the routes need: database, model, time, and the logged-in user with the right role."""
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Query, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from loan_default.database.paging import PAGE_SIZE
from loan_default.database.tables import User
from loan_default.ml.predictor import Predictor
from loan_default.services.email_codes import EmailCodes
from loan_default.services.logins import user_of
from loan_default.services.tokens import read_token


def get_session(request: Request) -> Iterator[Session]:
    """One transaction per request: saved if the route succeeds, undone if it raises."""
    with Session(request.app.state.engine, expire_on_commit=False) as session, session.begin():
        yield session


# scope="function" saves before the answer is sent, so "done" is never said about a failed save.
DatabaseSession = Annotated[Session, Depends(get_session, scope="function")]


def get_now() -> datetime:
    return datetime.now(timezone.utc)


Now = Annotated[datetime, Depends(get_now)]

# The largest number the database column can hold.
ApplicationId = Annotated[int, Path(ge=1, le=2**31 - 1)]


# Lists are sent in pages of PAGE_SIZE rows; the X-Total-Count header says how many rows exist.
PageNumber = Annotated[int, Query(ge=1, le=100_000, description=f"{PAGE_SIZE} rows a page.")]


def get_engine(request: Request) -> Engine:
    return request.app.state.engine


def get_predictor(request: Request) -> Predictor:
    return request.app.state.predictor


def get_codes(request: Request) -> EmailCodes:
    if request.app.state.codes is None:  # no Redis is set up
        raise HTTPException(503, "Codes by email are not available right now")
    return request.app.state.codes


DatabaseEngine = Annotated[Engine, Depends(get_engine)]
LoadedPredictor = Annotated[Predictor, Depends(get_predictor)]
Codes = Annotated[EmailCodes, Depends(get_codes)]


Token = Annotated[str, Depends(OAuth2PasswordBearer(tokenUrl="login"))]
TokenIfAny = Annotated[str | None, Depends(OAuth2PasswordBearer(tokenUrl="login", auto_error=False))]


def get_user(request: Request, session: DatabaseSession, token: Token) -> User:
    user_id, session_id = read_token(token, request.app.state.secret) or (None, None)
    user = user_of(session, session_id)
    if user is None or user.id != user_id:
        raise log_in_again()
    return user


def get_login_to_end(request: Request, token: TokenIfAny) -> int | None:
    """The number of this login, if there is a token. Logging out must also work after 15 minutes."""
    numbers = read_token(token or "", request.app.state.secret, allow_expired=True)
    return numbers[1] if numbers else None


def log_in_again() -> HTTPException:
    return HTTPException(401, "Please log in again", {"WWW-Authenticate": "Bearer"})


def only(*roles: str):
    """A dependency that lets in these roles and refuses the others."""

    def check(user: Annotated[User, Depends(get_user)]) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Your account is not allowed to do this")
        return user

    return Depends(check)


LoginToEnd = Annotated[int | None, Depends(get_login_to_end)]
AnyUser = Annotated[User, Depends(get_user)]
Customer = Annotated[User, only("customer")]
Team = Annotated[User, only("team", "admin")]  # an admin can do all the team's work
Admin = Annotated[User, only("admin")]
