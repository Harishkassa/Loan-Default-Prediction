"""Limit how often someone may try, so nobody can guess passwords or flood the server.

Three kinds of limits:
- per address: LOGIN, REFRESH, and TRIES for the other forms without a login;
- per account: after WRONG_PASSWORDS wrong passwords the account is locked for a short time, from
  whatever address they came;
- per user: the two model routes.

The address is the one uvicorn reports. Behind a proxy that is the proxy's, for everyone the same,
unless uvicorn trusts it: set TRUSTED_PROXY in .env (compose.yaml passes it on).

The counts live in Redis, so several server processes count together and a restart of the API does
not clear them. While Redis is down, each process counts in its own memory.
"""
import hashlib
import logging
import secrets
from datetime import datetime, timedelta
from threading import Lock
from typing import NamedTuple

from fastapi import HTTPException, Request
from redis import Redis, RedisError

from loan_default.api.deps import Now, Team


class Limit(NamedTuple):
    tries: int
    window: timedelta


MINUTE = timedelta(minutes=1)
TRIES = Limit(5, MINUTE)  # forms that send emails or check codes
LOGIN = Limit(20, MINUTE)  # more, because a whole office can share one address
REFRESH = Limit(60, MINUTE)
WRONG_PASSWORDS = Limit(5, timedelta(minutes=15))
PREDICT = Limit(60, MINUTE)
PREDICT_BATCH = Limit(10, MINUTE)  # up to 1,000 applicants each

Key = tuple[str, str]  # what is limited, and for whom

# Runs inside Redis in one go, so two requests at the same moment can't both be the last allowed one.
# Each try is kept with its time. Returns 0, or the time of the oldest try if the limit is reached.
_COUNT = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1] - ARGV[2])
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[3]) then
    return redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')[2]
end
redis.call('ZADD', KEYS[1], ARGV[1], ARGV[4])
redis.call('EXPIRE', KEYS[1], ARGV[2])
return '0'
"""

_log = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self) -> None:
        self._tries: dict[Key, tuple[timedelta, list[datetime]]] = {}
        self._lock = Lock()

    def seconds_to_wait(self, key: Key, now: datetime, limit: Limit = TRIES) -> int:
        """Count this try and return 0, or return the wait if the limit is reached."""
        with self._lock:
            # Forget old tries of everyone, so the memory does not grow.
            recent = {
                k: (window, [t for t in times if now - t < window])
                for k, (window, times) in self._tries.items()
            }
            self._tries = {k: kept for k, kept in recent.items() if kept[1]}
            _, times = self._tries.setdefault(key, (limit.window, []))
            if len(times) >= limit.tries:
                return int((times[0] + limit.window - now).total_seconds()) + 1
            times.append(now)
            return 0

    def forget(self, key: Key) -> None:
        with self._lock:
            self._tries.pop(key, None)


class RedisRateLimiter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._count = redis.register_script(_COUNT)
        self._without_redis = RateLimiter()

    def seconds_to_wait(self, key: Key, now: datetime, limit: Limit = TRIES) -> int:
        seconds = int(limit.window.total_seconds())
        values: list[float | str] = [now.timestamp(), seconds, limit.tries, secrets.token_hex(8)]
        try:
            oldest = float(self._count([_name(key)], values))
        except RedisError as error:
            _log.warning("Redis can't be used (%s), so tries are counted here", type(error).__name__)
            return self._without_redis.seconds_to_wait(key, now, limit)
        return int(oldest + seconds - now.timestamp()) + 1 if oldest else 0

    def forget(self, key: Key) -> None:
        self._without_redis.forget(key)
        try:
            self._redis.delete(_name(key))
        except RedisError:
            pass  # these tries then end by themselves


def _name(key: Key) -> str:
    return "tries:" + " ".join(key)


def per_address(limit: Limit):
    """Every try counts, also a correct one. Each route has its own count."""

    def check(request: Request, now: Now) -> None:
        address = request.client.host if request.client else "unknown"
        _refuse_if_waiting(request, (request.url.path, address), now, limit)

    return check


def per_team_member(limit: Limit):
    def check(request: Request, user: Team, now: Now) -> None:
        _refuse_if_waiting(request, (request.url.path, f"user {user.id}"), now, limit)

    return check


def count_wrong_password(request: Request, account: str, now: datetime) -> None:
    """Refuse if this account is locked, otherwise count this try.

    Called before the password is checked, so many guesses at the same moment can't slip through. A
    correct password clears the count (forget_wrong_passwords). `account` can be a made-up name: it
    is locked in the same way, so the answer does not say who is registered.
    """
    wait = request.app.state.rate_limiter.seconds_to_wait(
        _wrong_passwords(account), now, WRONG_PASSWORDS
    )
    if wait:
        minutes = max(1, -(-(wait - 1) // 60))  # rounded up; `wait` has one extra second
        raise HTTPException(
            429,
            f"Too many wrong passwords. Please wait {minutes} minute{'s' if minutes > 1 else ''},"
            " or set a new password",
            {"Retry-After": str(wait)},
        )


def forget_wrong_passwords(request: Request, account: str) -> None:
    request.app.state.rate_limiter.forget(_wrong_passwords(account))


def _wrong_passwords(account: str) -> Key:
    # A hash: a typed name can be very long, and emails should not be readable in Redis.
    return "wrong-passwords", hashlib.sha256(account.encode()).hexdigest()


def _refuse_if_waiting(request: Request, key: Key, now: datetime, limit: Limit) -> None:
    wait = request.app.state.rate_limiter.seconds_to_wait(key, now, limit)
    if wait:
        raise HTTPException(
            429, f"Too many tries. Please wait {wait} seconds", {"Retry-After": str(wait)}
        )


limit_tries = per_address(TRIES)
