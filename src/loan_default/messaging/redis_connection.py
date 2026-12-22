"""Redis holds only short-lived things: try counts, emailed codes and emails waiting to be sent.

It runs in Docker (compose.yaml). When it is down, the API counts the tries itself and sends the
emails directly, but nobody can register or reset a password: the codes are only here. Logins stay
in PostgreSQL, so a Redis restart logs nobody out.
"""
import os

from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from loan_default.errors import ConfigError
from loan_default.settings import read_settings

ANSWER_WITHIN = 0.5  # seconds, so a dead Redis does not slow down every login
ERROR_COUNT = "unexpected-errors"  # the API adds one for every 500; monitoring/watch.py reads it


def redis_url() -> str:
    """The address is this computer, unless compose.yaml sets another one for the containers."""
    password = read_settings("REDIS_PASSWORD")["REDIS_PASSWORD"]
    host, port = os.environ.get("REDIS_HOST", "127.0.0.1"), os.environ.get("REDIS_PORT", "6380")
    return f"redis://:{password}@{host}:{port}/0"


def make_redis() -> Redis | None:
    """Connects at the first use, not here. None if no password is set up."""
    try:
        url = redis_url()
    except ConfigError:
        return None
    return Redis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=ANSWER_WITHIN,
        socket_timeout=ANSWER_WITHIN,
        retry=Retry(NoBackoff(), 0),
    )
