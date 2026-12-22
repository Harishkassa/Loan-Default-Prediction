"""Logins that the server knows about, so it can end them.

A login gives two tokens:
- the access token (services/tokens.py) is sent with every request and works for 15 minutes;
- the refresh token gets the next access token. It is replaced at every use, and only its hash is
  saved. If an old one is used again, somebody copied it: the whole login ends.
"""
import hashlib
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from loan_default.database.tables import LoginSession, User

IDLE_LIMIT = timedelta(hours=1)  # without any refresh
LONGEST_LOGIN = timedelta(hours=12)
# Two browser tabs can send the same refresh token at almost the same time. That is not a theft.
SAME_TOKEN_AGAIN = timedelta(seconds=30)


def start_session(session: Session, user_id: int, now: datetime) -> tuple[LoginSession, str]:
    """A new login and its refresh token. Old, ended logins of this user are deleted."""
    session.execute(
        delete(LoginSession).where(
            LoginSession.user_id == user_id,
            or_(
                LoginSession.ended_at.is_not(None),
                LoginSession.refreshed_at <= now - IDLE_LIMIT,
                LoginSession.created_at <= now - LONGEST_LOGIN,
            ),
        )
    )
    token = secrets.token_urlsafe(32)
    login = LoginSession(
        user_id=user_id, refresh_hash=_hash(token), created_at=now, refreshed_at=now
    )
    session.add(login)
    session.flush()
    return login, token


def refresh_session(
    session: Session, session_id: int, token: str, now: datetime
) -> tuple[User, str | None] | None:
    """The user and the next refresh token, or None if this login is over.

    The next token is None if another tab has just replaced it: the browser already has it.
    """
    login = session.get(LoginSession, session_id, with_for_update=True)
    user = open_user(session, login)
    if (
        user is None
        or now >= login.refreshed_at + IDLE_LIMIT
        or now >= login.created_at + LONGEST_LOGIN
    ):
        return None
    sent = _hash(token)
    if secrets.compare_digest(sent, login.refresh_hash):
        new_token = secrets.token_urlsafe(32)
        login.previous_hash, login.refresh_hash = login.refresh_hash, _hash(new_token)
        login.refreshed_at = now
        session.flush()
        return user, new_token
    if sent == login.previous_hash:
        if now < login.refreshed_at + SAME_TOKEN_AGAIN:
            return user, None
        login.ended_at = now
        session.flush()
    return None


def user_of(session: Session, session_id: int | None) -> User | None:
    """The user logged in with this number, or None. For every request with an access token."""
    return open_user(session, session.get(LoginSession, session_id) if session_id else None)


def open_user(session: Session, login: LoginSession | None) -> User | None:
    """The user of this login, or None if it was ended or the account is switched off."""
    if login is None or login.ended_at is not None:
        return None
    user = session.get(User, login.user_id)
    if not user.active:
        return None
    # Someone who logged in with the old password while it was being changed.
    if user.password_changed_at is not None and login.created_at < user.password_changed_at:
        return None
    return user


def session_of(session: Session, refresh_token: str) -> LoginSession | None:
    """The login that this cookie belongs to."""
    if not refresh_token:
        return None
    return session.scalar(
        select(LoginSession).where(LoginSession.refresh_hash == _hash(refresh_token))
    )


def end_session(session: Session, session_id: int, now: datetime) -> None:
    _end(session, LoginSession.id == session_id, now)


def end_all_sessions(session: Session, user_id: int, now: datetime) -> None:
    _end(session, LoginSession.user_id == user_id, now)


def _end(session: Session, which, now: datetime) -> None:
    session.execute(
        update(LoginSession).where(which, LoginSession.ended_at.is_(None)).values(ended_at=now)
    )


def _hash(token: str) -> str:
    # The token is 256 random bits, so a fast hash is enough. Passwords need Argon2.
    return hashlib.sha256(token.encode()).hexdigest()
