"""Create an admin login. The admin then creates the team accounts.

Run it yourself in a terminal; it asks for the email and password:
    python scripts/create_admin.py
"""
from datetime import datetime, timezone
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy.orm import Session

from loan_default.accounts import create_staff_account
from loan_default.database.connection import make_engine
from loan_default.errors import InvalidInputError, NotAllowedError
from loan_default.history import record
from loan_default.schemas import TeamAccountForm


def main() -> None:
    email = input("Admin email: ")
    password = getpass("Password (at least 8 characters, not shown): ")
    if password != getpass("Same password again: "):
        raise SystemExit("The passwords are different. Nothing was created.")
    try:
        form = TeamAccountForm(email=email, password=password)
    except ValidationError as error:
        problems = "; ".join(f"{e['loc'][0]}: {e['msg']}" for e in error.errors())
        raise SystemExit(f"Nothing was created. {problems}") from None

    engine = make_engine()
    try:
        with Session(engine) as session, session.begin():
            create_staff_account(session, form.email, password, "admin")
            record(session, None, "admin created", form.email, datetime.now(timezone.utc))
    except (InvalidInputError, NotAllowedError) as error:
        raise SystemExit(f"Nothing was created. {error}") from None
    finally:
        engine.dispose()
    print(f"Admin {form.email} created.")


if __name__ == "__main__":
    main()
