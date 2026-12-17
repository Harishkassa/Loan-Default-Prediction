"""Limit how often one address may try to log in or register.

The counts live in this process's memory: a restart clears them, and several server processes
would each count on their own.
"""
from datetime import datetime, timedelta
from threading import Lock

from fastapi import HTTPException, Request

from loan_default.api.deps import Now

MAX_TRIES = 5
WINDOW = timedelta(minutes=1)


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


def limit_tries(request: Request, now: Now) -> None:
    """Every try counts, also a correct one. Each route has its own count."""
    address = request.client.host if request.client else "unknown"
    wait = request.app.state.rate_limiter.seconds_to_wait((request.url.path, address), now)
    if wait:
        raise HTTPException(
            429, f"Too many tries. Please wait {wait} seconds", {"Retry-After": str(wait)}
        )
