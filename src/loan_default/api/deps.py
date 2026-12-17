"""What the routes need: database, model, time, and the logged-in user with the right role."""
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from loan_default.auth.tokens import read_token
from loan_default.database.tables import User
from loan_default.predictor import Predictor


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


def get_engine(request: Request) -> Engine:
    return request.app.state.engine


def get_predictor(request: Request) -> Predictor:
    return request.app.state.predictor


DatabaseEngine = Annotated[Engine, Depends(get_engine)]
LoadedPredictor = Annotated[Predictor, Depends(get_predictor)]


def get_user(
    request: Request,
    session: DatabaseSession,
    token: Annotated[str, Depends(OAuth2PasswordBearer(tokenUrl="login"))],
) -> User:
    user_id, logged_in_at = read_token(token, request.app.state.secret) or (None, None)
    user = session.get(User, user_id) if user_id is not None else None
    changed_at = user.password_changed_at if user else None
    # A password reset ends all earlier logins.
    too_old = changed_at is not None and logged_in_at < changed_at.replace(microsecond=0)
    if user is None or too_old:
        raise HTTPException(401, "Please log in again", {"WWW-Authenticate": "Bearer"})
    return user


def only(role: str):
    """A dependency that lets in one role and refuses the others."""

    def check(user: Annotated[User, Depends(get_user)]) -> User:
        if user.role != role:
            raise HTTPException(403, "Your account is not allowed to do this")
        return user

    return Depends(check)


AnyUser = Annotated[User, Depends(get_user)]
Customer = Annotated[User, only("customer")]
Team = Annotated[User, only("team")]
Admin = Annotated[User, only("admin")]
