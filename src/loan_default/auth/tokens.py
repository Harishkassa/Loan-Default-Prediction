"""Login tokens: a signed note that says which user logged in, valid for one hour.

The token holds only the user's number. The role is read from the database on every request, so
a changed role works at once.
"""
from datetime import datetime, timedelta, timezone

import jwt

from loan_default.errors import ConfigError

ALGORITHM = "HS256"
VALID_FOR = timedelta(hours=1)
MIN_SECRET_LENGTH = 32


def check_secret(secret: str) -> str:
    if len(secret) < MIN_SECRET_LENGTH:
        raise ConfigError(f"AUTH_SECRET must have at least {MIN_SECRET_LENGTH} characters")
    return secret


def create_token(user_id: int, secret: str, now: datetime) -> str:
    return jwt.encode({"sub": str(user_id), "exp": now + VALID_FOR}, secret, algorithm=ALGORITHM)


def read_token(token: str, secret: str) -> tuple[int, datetime] | None:
    """The user's number and when they logged in (in whole seconds), or None if the token is
    changed, expired or not ours."""
    try:
        claims = jwt.decode(
            token, secret, algorithms=[ALGORITHM], options={"require": ["sub", "exp"]}
        )
        logged_in_at = datetime.fromtimestamp(claims["exp"], timezone.utc) - VALID_FOR
        return int(claims["sub"]), logged_in_at
    except (jwt.InvalidTokenError, ValueError):
        return None
