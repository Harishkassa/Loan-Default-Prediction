"""Email someone when a part of the app breaks, and again when it works.

Runs in its own container (compose.yaml: watch). Every minute it asks:
- does the API answer, and does it reach the database?
- does Redis answer, and is the email worker running?
- did an unexpected error (500) happen?
- is the newest database backup less than two days old?

The email goes to ALERT_EMAIL, or to SMTP_USER if that is blank. It is sent directly, not through
the worker, because the worker may be what is broken. If this computer or Docker is off, nobody is
told: that needs a check from outside.
"""
import logging
import os
import smtplib
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import sleep

from redis import Redis, RedisError

from loan_default.messaging.mail import SendMail, mail_sender
from loan_default.messaging.mail_queue import WORKER_SIGN
from loan_default.messaging.redis_connection import ERROR_COUNT, make_redis

EVERY = 60  # seconds
BAD_IN_A_ROW = 3  # so a restart of a few seconds alerts nobody
OLDEST_BACKUP = timedelta(days=2)

_log = logging.getLogger(__name__)

# A check returns what is wrong, or None.
Check = Callable[[], str | None]


def api_check(address: str) -> str | None:
    try:
        with urllib.request.urlopen(f"{address}/health", timeout=10):  # noqa: S310 (our own address)
            return None
    except urllib.error.HTTPError as error:
        if error.code == 503:
            return "The database does not answer the API"
        return f"The API answers with an error ({error.code})"
    except OSError:
        return "The API does not answer"


def redis_check(redis: Redis) -> str | None:
    try:
        redis.ping()
        return None
    except RedisError:
        return "Redis does not answer: nobody can register or reset a password"


def worker_check(redis: Redis) -> str | None:
    try:
        return None if redis.exists(WORKER_SIGN) else "The email worker is not running"
    except RedisError:
        return None  # redis_check says so already


def backup_check(folder: Path, now: datetime) -> str | None:
    times = [file.stat().st_mtime for file in folder.glob("database_*.dump")]
    if not times:
        return "There is no database backup"
    newest = datetime.fromtimestamp(max(times), timezone.utc)
    if now - newest > OLDEST_BACKUP:
        return f"The newest database backup is from {newest:%d %B %Y}"
    return None


class Watch:
    """Remembers what is broken, so each problem is reported once and not every minute."""

    def __init__(self, checks: dict[str, Check], tell: Callable[[str, str], None]) -> None:
        self._checks, self._tell = checks, tell
        self._bad = dict.fromkeys(checks, 0)

    def look(self) -> None:
        for name, check in self._checks.items():
            problem = check()
            if problem:
                self._bad[name] += 1
                if self._bad[name] == BAD_IN_A_ROW:
                    where = "Look at: docker compose ps, docker compose logs"
                    self._tell(f"Problem: {name}", f"{problem}.\n\n{where}")
            else:
                if self._bad[name] >= BAD_IN_A_ROW:
                    self._tell(f"Works again: {name}", "The problem is over.")
                self._bad[name] = 0


def report_errors(redis: Redis, tell: Callable[[str, str], None]) -> None:
    """One email for all unexpected errors since the last one, at most every 15 minutes."""
    try:
        if redis.exists(f"{ERROR_COUNT}-told"):
            return
        count = int(redis.getdel(ERROR_COUNT) or 0)
        if not count:
            return
        redis.set(f"{ERROR_COUNT}-told", "1", ex=timedelta(minutes=15))
    except RedisError:
        return  # redis_check says so
    tell(
        f"{count} unexpected error{'s' if count > 1 else ''} in the API",
        "Someone saw \"Something went wrong\".\n\nThe details are in: docker compose logs api",
    )


def teller(send_mail: SendMail | None, to: str) -> Callable[[str, str], None]:
    """Logs every message and emails it, if a mail account is set up."""

    def tell(subject: str, text: str) -> None:
        _log.warning("%s. %s", subject, text.split("\n")[0])
        if send_mail is None or not to:
            return
        try:
            send_mail(to, f"[Loan app] {subject}", text)
        except (OSError, smtplib.SMTPException) as error:
            _log.error("The alert could not be emailed: %s", type(error).__name__)

    return tell


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    redis = make_redis()
    if redis is None:
        raise SystemExit("REDIS_PASSWORD is not set. Run: python scripts/create_database.py")
    address = os.environ.get("API_ADDRESS", "http://127.0.0.1:8080")
    folder = Path(os.environ.get("BACKUP_FOLDER", "backups"))
    to = os.environ.get("ALERT_EMAIL") or os.environ.get("SMTP_USER", "")
    tell = teller(mail_sender(), to)
    watch = Watch(
        {
            "API": lambda: api_check(address),
            "Redis": lambda: redis_check(redis),
            "email worker": lambda: worker_check(redis),
            "backup": lambda: backup_check(folder, datetime.now(timezone.utc)),
        },
        tell,
    )
    _log.info("Watching. Alerts are %s", "emailed" if to else "only logged: no mail account is set up")
    while True:
        sleep(EVERY)
        watch.look()
        report_errors(redis, tell)


if __name__ == "__main__":
    main()
