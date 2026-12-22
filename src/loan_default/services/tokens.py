"""Access tokens: a signed note that says which login this is, valid for 15 minutes.

The token holds only two numbers. The login and the role are read from the database on every
request, so logging out or a changed role works at once.
"""
from datetime import datetime, timedelta

import jwt

from loan_default.errors import ConfigError

ALGORITHM = "HS256"
VALID_FOR = timedelta(minutes=15)
MIN_SECRET_LENGTH = 32


def check_secret(secret: str) -> str:
    if len(secret) < MIN_SECRET_LENGTH:
        raise ConfigError(f"AUTH_SECRET must have at least {MIN_SECRET_LENGTH} characters")
    return secret


def create_token(user_id: int, session_id: int, secret: str, now: datetime) -> str:
    claims = {"sub": str(user_id), "sid": session_id, "exp": now + VALID_FOR}
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def read_token(token: str, secret: str, allow_expired: bool = False) -> tuple[int, int] | None:
    """The user's and the login's number, or None if the token is changed, expired or not ours."""
    try:
        claims = jwt.decode(
            token, secret, algorithms=[ALGORITHM],
            options={"require": ["sub", "sid", "exp"], "verify_exp": not allow_expired},
        )
        return int(claims["sub"]), int(claims["sid"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None
