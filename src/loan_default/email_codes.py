"""One-time codes sent by email: how they are made and checked, and the one for registering.

A registration is saved only after its code is entered. Until then we keep just the email and the
code's hash, not the customer's details.
"""
import secrets
import smtplib
from datetime import datetime, timedelta

from sqlalchemy import Engine, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from loan_default.auth.passwords import hash_password, verify_password
from loan_default.database.tables import RegistrationCode, User
from loan_default.errors import InvalidInputError
from loan_default.mail import SendMail

CODE_VALID_FOR = timedelta(minutes=10)
WAIT_BETWEEN_CODES = timedelta(minutes=1)  # so nobody can flood a mailbox
CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # without look-alikes such as O and 0
CODE_LENGTH = 8  # 850 billion codes, so guessing within ten minutes is hopeless


def make_code() -> str:
    return "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))


def code_text(code: str) -> str:
    """The sentence for the email."""
    return f"Your code is {code[:4]}-{code[4:]}. It works once, for 10 minutes.\n\n"


def check_code(code: str, code_hash: str | None, created_at: datetime | None, now: datetime) -> None:
    """Raise InvalidInputError unless this is the saved code and it is still valid."""
    code = code.replace("-", "").replace(" ", "").upper()
    if (
        code_hash is None
        or now >= created_at + CODE_VALID_FOR
        or not verify_password(code, code_hash)
    ):
        raise InvalidInputError("Wrong or expired code", field="code")


def send_registration_code(
    engine: Engine, send_mail: SendMail, email: str, now: datetime
) -> None:
    """Email a code, unless this address got one less than a minute ago.

    The email is sent after the database work, so a slow mail server holds no connection. If
    sending fails, the code is deleted and the error is raised: the customer can try again at once.
    """
    with Session(engine) as session, session.begin():
        message = _registration_message(session, email, now)
    if message is None:
        return
    try:
        send_mail(email, *message)
    except (OSError, smtplib.SMTPException):
        with Session(engine) as session, session.begin():
            session.execute(
                delete(RegistrationCode).where(
                    RegistrationCode.email == email, RegistrationCode.created_at == now
                )
            )
        raise


def _registration_message(session: Session, email: str, now: datetime) -> tuple[str, str] | None:
    """Save a new code and return the subject and text of its email. None = too soon.

    An address that already has an account is told so in the email, not on the page: otherwise
    anyone could find out who is registered.
    """
    session.execute(
        delete(RegistrationCode).where(RegistrationCode.created_at <= now - CODE_VALID_FOR)
    )
    code = make_code()
    new = insert(RegistrationCode).values(
        email=email, code_hash=hash_password(code), created_at=now
    )
    saved = session.scalar(
        new.on_conflict_do_update(
            index_elements=[RegistrationCode.email],
            set_={"code_hash": new.excluded.code_hash, "created_at": now},
            where=RegistrationCode.created_at <= now - WAIT_BETWEEN_CODES,
        ).returning(RegistrationCode.email)
    )
    if saved is None:
        return None
    if session.scalar(select(User.id).where(User.email == email)) is None:
        return (
            "Your registration code",
            code_text(code) + "If you did not try to register, ignore this email.\n",
        )
    return (
        "You already have an account",
        "Someone tried to register with this email, but it already has an account.\n\n"
        'If it was you, log in, or use "Forgot password?" on the login page.\n'
        "If it was not you, ignore this email.\n",
    )


def use_registration_code(session: Session, email: str, code: str, now: datetime) -> None:
    """Check the code and use it up. It stays valid if the registration then fails."""
    saved = session.get(RegistrationCode, email, with_for_update=True)
    check_code(code, saved and saved.code_hash, saved and saved.created_at, now)
    session.delete(saved)
    session.flush()
