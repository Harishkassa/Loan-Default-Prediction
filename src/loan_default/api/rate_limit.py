"""Limit how often one address may try to log in or register.

The counts live in Redis, so several server processes count together and a restart of the API does
not clear them. While Redis is down, each process counts in its own memory.
"""
import logging
import secrets
from datetime import datetime, timedelta
from threading import Lock

from fastapi import HTTPException, Request
from redis import Redis, RedisError

from loan_default.api.deps import Now

MAX_TRIES = 5
WINDOW = timedelta(minutes=1)

# Runs inside Redis in one go, so two requests at the same moment can't both be the fifth.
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
        self._tries: dict[tuple[str, str], list[datetime]] = {}
        self._lock = Lock()

    def seconds_to_wait(self, key: tuple[str, str], now: datetime) -> int:
        """Count this try and return 0, or return the wait if the limit is reached."""
        with self._lock:
            # Forget old tries of everyone, so the memory does not grow.
            recent = {k: [t for t in times if now - t < WINDOW] for k, times in self._tries.items()}
            self._tries = {k: times for k, times in recent.items() if times}
            times = self._tries.setdefault(key, [])
            if len(times) >= MAX_TRIES:
                return int((times[0] + WINDOW - now).total_seconds()) + 1
            times.append(now)
            return 0


class RedisRateLimiter:
    def __init__(self, redis: Redis) -> None:
        self._count = redis.register_script(_COUNT)
        self._without_redis = RateLimiter()

    def seconds_to_wait(self, key: tuple[str, str], now: datetime) -> int:
        seconds = int(WINDOW.total_seconds())
        values = [now.timestamp(), seconds, MAX_TRIES, secrets.token_hex(8)]
        try:
            oldest = float(self._count(["tries:" + " ".join(key)], values))
        except RedisError as error:
            _log.warning("Redis can't be used (%s), so tries are counted here", type(error).__name__)
            return self._without_redis.seconds_to_wait(key, now)
        return int(oldest + seconds - now.timestamp()) + 1 if oldest else 0


def limit_tries(request: Request, now: Now) -> None:
    """Every try counts, also a correct one. Each route has its own count."""
    address = request.client.host if request.client else "unknown"
    wait = request.app.state.rate_limiter.seconds_to_wait((request.url.path, address), now)
    if wait:
        raise HTTPException(
            429, f"Too many tries. Please wait {wait} seconds", {"Retry-After": str(wait)}
        )
