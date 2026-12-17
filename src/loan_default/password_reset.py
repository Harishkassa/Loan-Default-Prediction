"""Forgotten password: a one-time code goes to the registered email and sets a new password.

Nobody is told whether an email is registered: not by the answer, and not by how long it takes,
because the work happens after the answer is sent.
"""
import logging
import secrets
import smtplib
from datetime import datetime, timedelta

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from loan_default.auth.passwords import hash_password, verify_password
from loan_default.database.tables import PasswordReset, User
from loan_default.errors import InvalidInputError
from loan_default.mail import SendMail

CODE_VALID_FOR = timedelta(minutes=10)
WAIT_BETWEEN_CODES = timedelta(minutes=1)
CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # without look-alikes such as O and 0
CODE_LENGTH = 8  # 850 billion codes, so guessing within ten minutes is hopeless

_log = logging.getLogger(__name__)


def send_reset_code(engine: Engine, send_mail: SendMail, email: str, now: datetime) -> None:
    """Make a code and email it. Does nothing if the email is unknown or just got a code."""
    with Session(engine) as session, session.begin():
        code = new_code(session, email, now)
    if code is None:
        return
    try:
        send_mail(
            email,
            "Your password reset code",
            f"Your code is {code[:4]}-{code[4:]}. It works once, for 10 minutes.\n\n"
            "If you did not ask for it, ignore this email. Your password stays the same.\n"
            "Never share this code. Our team will not ask for it.\n",
        )
    except (OSError, smtplib.SMTPException) as error:
        # No address and no code in the log.
        _log.error("The password reset email could not be sent: %s", type(error).__name__)


def new_code(session: Session, email: str, now: datetime) -> str | None:
    """Save a new code (as a hash) in place of the old one, and return it."""
    user = session.scalar(select(User).where(User.email == email).with_for_update())
    if user is None:
        return None
    saved = session.get(PasswordReset, user.id)
    if saved is not None and now < saved.created_at + WAIT_BETWEEN_CODES:
        return None
    code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
    session.merge(PasswordReset(user_id=user.id, code_hash=hash_password(code), created_at=now))
    session.flush()
    return code


def reset_password(
    session: Session, email: str, code: str, new_password: str, now: datetime
) -> None:
    """Set the new password and use up the code. Everyone logged in to this account is logged out."""
    saved = session.scalar(
        select(PasswordReset)
        .join(User, User.id == PasswordReset.user_id)
        .where(User.email == email)
        .with_for_update(of=PasswordReset)
    )
    code = code.replace("-", "").replace(" ", "").upper()
    if (
        saved is None
        or now >= saved.created_at + CODE_VALID_FOR
        or not verify_password(code, saved.code_hash)
    ):
        raise InvalidInputError("Wrong or expired code", field="code")
    user = session.get(User, saved.user_id)
    user.password_hash, user.password_changed_at = hash_password(new_password), now
    session.delete(saved)
    session.flush()
