"""Forgotten password: a one-time code goes to the registered email and sets a new password.

Nobody is told whether an email is registered: not by the answer, and not by how long it takes,
because the work happens after the answer is sent.
"""
import logging
import smtplib
from datetime import datetime

from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from loan_default.auth.passwords import check_password, hash_password
from loan_default.auth.sessions import end_all_sessions
from loan_default.database.tables import PasswordReset, User
from loan_default.email_codes import WAIT_BETWEEN_CODES, check_code, code_text, make_code
from loan_default.history import record
from loan_default.mail import SendMail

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
            code_text(code)
            + "If you did not ask for it, ignore this email. Your password stays the same.\n"
            "Never share this code. Our team will not ask for it.\n",
        )
    except (OSError, smtplib.SMTPException) as error:
        # No address and no code in the log.
        _log.error("The password reset email could not be sent: %s", type(error).__name__)
        # The customer can ask again at once, without waiting a minute.
        with Session(engine) as session, session.begin():
            user_id = select(User.id).where(User.email == email).scalar_subquery()
            session.execute(
                delete(PasswordReset).where(
                    PasswordReset.user_id == user_id, PasswordReset.created_at == now
                )
            )


def new_code(session: Session, email: str, now: datetime) -> str | None:
    """Save a new code (as a hash) in place of the old one, and return it."""
    user = session.scalar(select(User).where(User.email == email).with_for_update())
    if user is None:
        return None
    saved = session.get(PasswordReset, user.id)
    if saved is not None and now < saved.created_at + WAIT_BETWEEN_CODES:
        return None
    code = make_code()
    session.merge(PasswordReset(user_id=user.id, code_hash=hash_password(code), created_at=now))
    session.flush()
    return code


def reset_password(
    session: Session, email: str, code: str, new_password: str, now: datetime
) -> None:
    """Set the new password and use up the code. Everyone logged in to this account is logged out."""
    check_password(new_password, email, field="new_password")
    saved = session.scalar(
        select(PasswordReset)
        .join(User, User.id == PasswordReset.user_id)
        .where(User.email == email)
        .with_for_update(of=PasswordReset)
    )
    check_code(code, saved and saved.code_hash, saved and saved.created_at, now)
    user = session.get(User, saved.user_id)
    user.password_hash, user.password_changed_at = hash_password(new_password), now
    session.delete(saved)
    end_all_sessions(session, user.id, now)
    record(session, user.id, "password reset", user.customer_id or user.email, now)
    session.flush()
