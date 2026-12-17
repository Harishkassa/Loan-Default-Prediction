"""Register, log in, edit a profile, and create team accounts.

Every function works inside the caller's session and never commits. Who may call what is
checked by the API. `now` must carry a time zone.
"""
from datetime import date, datetime

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from loan_default.auth.passwords import check_password, hash_password, verify_password
from loan_default.constants import MAX_APPLICANT_AGE
from loan_default.database.customers import latest_profile, lock_customer, save_next_version
from loan_default.database.tables import CustomerProfile, PasswordReset, User, new_customer_id
from loan_default.errors import InvalidInputError, NotAllowedError, NotFoundError
from loan_default.history import record
from loan_default.loan_rules import (
    applicant_age,
    check_employment,
    credit_history_years,
    day_in_india,
)
from loan_default.schemas import ProfileEdit, RegisterForm

# Checked when the user is unknown, so a wrong name takes as long as a wrong password.
_NOBODY = hash_password("nobody has this password")


def check_registration(form: RegisterForm, now: datetime) -> None:
    """The rules that need today's date or several fields. The form itself checks the rest."""
    check_password(form.password.get_secret_value(), form.email, form.phone)
    today = day_in_india(now)
    check_employment(form.employment_length, applicant_age(today, form.date_of_birth))
    credit_history_years(
        today, form.date_of_birth, form.first_credit_year, form.never_had_credit
    )


def register_customer(session: Session, form: RegisterForm, now: datetime) -> User:
    """Save a new customer's details and login. They get the next free customer ID.

    The caller has already checked that the email is theirs (email_codes.py).
    """
    check_registration(form, now)
    customer_id = new_customer_id(session)
    session.add(
        CustomerProfile(
            customer_id=customer_id,
            version=1,
            date_of_birth=form.date_of_birth,
            home_ownership=form.home_ownership,
            employment_length=form.employment_length,
            income=form.income,
            first_credit_year=form.first_credit_year,
            never_had_credit=form.never_had_credit,
            defaulted_before=form.defaulted_before,
            source="app",
        )
    )
    return _add_user(
        session,
        email=form.email,
        phone=form.phone,
        password=form.password.get_secret_value(),
        role="customer",
        customer_id=customer_id,
    )


def log_in(session: Session, name: str, password: str) -> User | None:
    """The user, or None. `name` is the email or, for customers, the customer ID."""
    user = session.scalar(select(User).where(_login_name(name)))
    correct = verify_password(password, user.password_hash if user else _NOBODY)
    return user if user and correct else None


def edit_profile(
    session: Session, customer_id: str, edit: ProfileEdit, now: datetime
) -> CustomerProfile:
    """Save the changed details as a new version, after checking the whole profile again."""
    lock_customer(session, customer_id)
    profile = latest_profile(session, customer_id)
    changes = edit.model_dump(exclude_unset=True)

    if profile.date_of_birth is not None:
        if changes.get("date_of_birth", profile.date_of_birth) != profile.date_of_birth:
            raise InvalidInputError("Date of birth can't be changed", field="date_of_birth")
    if "first_credit_year" in changes:
        changes["never_had_credit"] = False
    elif changes.get("never_had_credit"):
        changes["first_credit_year"] = None

    _check_whole_profile(profile, changes, day_in_india(now))
    return save_next_version(session, profile, **changes)


def create_staff_account(session: Session, email: str, password: str, role: str) -> User:
    """A login for the team or an admin. Only an admin, or scripts/create_admin.py, may do this."""
    if role not in ("team", "admin"):
        raise ValueError("Customers register themselves")
    check_password(password, email)
    return _add_user(session, email=email, password=password, role=role)


def _add_user(session: Session, password: str, **values) -> User:
    user = User(password_hash=hash_password(password), **values)
    _save_user(session, user)
    return user


def correct_email(
    session: Session, account: str, new_email: str, admin_id: int, now: datetime
) -> User:
    """Give a customer another email. `account` is their customer ID or the present email.

    Only an admin may do this, after making sure who is asking: whoever owns the new address can
    set a new password.
    """
    user = session.scalar(select(User).where(_login_name(account)).with_for_update())
    if user is None or user.role != "customer":
        raise NotFoundError("No customer has this ID or email")
    # A reset code that went to the old address must not work any more.
    session.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
    change = f"{user.email} changed to {new_email}"
    user.email = new_email
    _save_user(session, user)
    record(session, admin_id, "email corrected", user.customer_id, now, change)
    return user


def _login_name(name: str):
    """Match an email or, for customers, a customer ID."""
    name = name.strip()
    return User.email == name.lower() if "@" in name else User.customer_id == name.upper()


def _save_user(session: Session, user: User) -> None:
    try:
        with session.begin_nested():
            session.add(user)
    except IntegrityError as error:
        if (error.orig.diag.constraint_name or "").startswith("uq_users_"):
            # Does not say which one, so nobody can look up other people's details.
            raise NotAllowedError("This email or phone is already registered") from None
        raise


def _check_whole_profile(profile: CustomerProfile, changes: dict, today: date) -> None:
    """Old customers may still have blanks here; those are asked for when they apply."""

    def value(name: str):
        return changes.get(name, getattr(profile, name))

    born = value("date_of_birth")
    if born is not None:
        age = applicant_age(today, born)
        if value("employment_length") is not None:
            check_employment(value("employment_length"), age)
    if value("first_credit_year") is not None:
        earliest = born or date(today.year - MAX_APPLICANT_AGE, 1, 1)
        credit_history_years(today, earliest, value("first_credit_year"), False)
