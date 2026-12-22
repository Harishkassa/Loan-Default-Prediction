"""One-time codes sent by email, for registering and for a forgotten password.

They live in Redis, not in the database: a code disappears by itself after 5 minutes. Only its hash
is kept. While Redis is down nobody can register or reset a password; logins still work.

A registration is saved only after its code is entered. Until then we keep just the email and the
code's hash, not the customer's details.
"""
import logging
import secrets
import smtplib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Literal, cast

from redis import Redis, RedisError
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from loan_default.database.tables import User
from loan_default.errors import InvalidInputError
from loan_default.messaging.mail import SendMail
from loan_default.services.passwords import hash_password, verify_password

CODE_VALID_FOR = timedelta(minutes=5)
WAIT_BETWEEN_CODES = timedelta(minutes=1)  # so nobody can flood a mailbox
CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # without look-alikes such as O and 0
CODE_LENGTH = 8  # 850 billion codes, so guessing within five minutes is hopeless

Purpose = Literal["register", "reset"]  # a code for one can't be used for the other

_log = logging.getLogger(__name__)


class EmailCodes:
    """The unused codes, at most one per purpose and email."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    def check_connection(self) -> None:
        """Raise RedisError if codes can't be saved now."""
        self._redis.ping()

    def new(self, purpose: Purpose, email: str) -> str | None:
        """Make a code in place of the old one. None = this email got one less than a minute ago."""
        # Set only if missing, so two requests at the same moment can't both get a code.
        if not self._redis.set(_wait(purpose, email), "1", nx=True, ex=WAIT_BETWEEN_CODES):
            return None
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
        self._redis.set(_key(purpose, email), hash_password(code), ex=CODE_VALID_FOR)
        return code

    def forget(self, purpose: Purpose, email: str) -> None:
        """The code was never sent, so the customer can ask again at once."""
        self._redis.delete(_key(purpose, email), _wait(purpose, email))

    @contextmanager
    def use(self, purpose: Purpose, email: str, code: str) -> Iterator[None]:
        """Use up the code, then run the block. If the block fails, the code is valid again."""
        key = _key(purpose, email)
        code_hash = cast(str | None, self._redis.get(key))  # text: see redis_connection.py
        milliseconds_left = self._redis.pttl(key)
        code = code.replace("-", "").replace(" ", "").upper()
        # Of two requests with the same code, only one really deletes it.
        if (
            code_hash is None
            or not verify_password(code, code_hash)
            or not self._redis.delete(key)
        ):
            raise InvalidInputError("Wrong or expired code", field="code")
        try:
            yield
        except Exception:
            self._put_back(key, code_hash, milliseconds_left)
            raise

    def _put_back(self, key: str, code_hash: str, milliseconds_left: int) -> None:
        """For the rest of its time, unless there is a newer code by now."""
        try:
            if milliseconds_left > 0:
                self._redis.set(key, code_hash, nx=True, px=milliseconds_left)
        except RedisError as error:  # the first error matters more; a new code can be asked for
            _log.warning("A code could not be put back: %s", type(error).__name__)


def _key(purpose: Purpose, email: str) -> str:
    return f"code:{purpose}:{email}"


def _wait(purpose: Purpose, email: str) -> str:
    return f"code-wait:{purpose}:{email}"


def code_text(code: str) -> str:
    """The sentence for the email."""
    minutes = CODE_VALID_FOR // timedelta(minutes=1)
    return f"Your code is {code[:4]}-{code[4:]}. It works once, for {minutes} minutes.\n\n"


def send_registration_code(
    engine: Engine, codes: EmailCodes, send_mail: SendMail, email: str
) -> None:
    """Email a code, unless this address got one less than a minute ago.

    An address that already has an account is told so in the email, not on the page: otherwise
    anyone could find out who is registered. If sending fails, the error is raised and the customer
    can try again at once.
    """
    with Session(engine) as session:  # closed before sending: a slow mail server holds nothing
        has_account = session.scalar(select(User.id).where(User.email == email)) is not None
    code = codes.new("register", email)
    if code is None:
        return
    if has_account:
        message = (
            "You already have an account",
            "Someone tried to register with this email, but it already has an account.\n\n"
            'If it was you, log in, or use "Forgot password?" on the login page.\n'
            "If it was not you, ignore this email.\n",
        )
    else:
        message = (
            "Your registration code",
            code_text(code) + "If you did not try to register, ignore this email.\n",
        )
    try:
        send_mail(email, *message)
    except (OSError, smtplib.SMTPException):
        codes.forget("register", email)
        raise
