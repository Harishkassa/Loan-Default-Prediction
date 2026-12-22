"""Forgotten password: a one-time code goes to the registered email and sets a new password.

Nobody is told whether an email is registered: not by the answer, and not by how long it takes,
because the work happens after the answer is sent.
"""
import logging
import smtplib
from datetime import datetime

from redis import RedisError
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from loan_default.database.history import record
from loan_default.database.tables import User
from loan_default.errors import InvalidInputError
from loan_default.messaging.mail import SendMail
from loan_default.services.email_codes import EmailCodes, code_text
from loan_default.services.logins import end_all_sessions
from loan_default.services.passwords import check_password, hash_password

_log = logging.getLogger(__name__)


def send_reset_code(engine: Engine, codes: EmailCodes, send_mail: SendMail, email: str) -> None:
    """Make a code and email it. Does nothing if the email is unknown, switched off or just got one.

    Runs after the answer, so an error can only be logged: without the address and the code.
    """
    with Session(engine) as session:
        if session.scalar(select(User.id).where(User.email == email, User.active)) is None:
            return
    try:
        code = codes.new("reset", email)
        if code is None:
            return
        try:
            send_mail(
                email,
                "Your password reset code",
                code_text(code)
                + "If you did not ask for it, ignore this email. Your password stays the same.\n"
                "Never share this code. Our team will not ask for it.\n",
            )
        except (OSError, smtplib.SMTPException):
            codes.forget("reset", email)  # the customer can ask again at once
            raise
    except (OSError, smtplib.SMTPException, RedisError) as error:
        _log.error("The password reset email could not be sent: %s", type(error).__name__)


def reset_password(
    session: Session, codes: EmailCodes, email: str, code: str, new_password: str, now: datetime
) -> User:
    """Set the new password and use up the code. Everyone logged in to this account is logged out."""
    check_password(new_password, email, field="new_password")
    with codes.use("reset", email, code):
        user = session.scalar(select(User).where(User.email == email).with_for_update())
        if user is None:  # an admin has changed the email since the code was sent
            raise InvalidInputError("Wrong or expired code", field="code")
        user.password_hash, user.password_changed_at = hash_password(new_password), now
        end_all_sessions(session, user.id, now)
        record(session, user.id, "password reset", user.customer_id or user.email, now)
        session.flush()
    return user
