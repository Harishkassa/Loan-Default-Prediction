"""Import the old dataset as finished loans of customers CUST_000001 onwards, plus demo logins.

Rules: docs/Loan_Default_Customer_Flow.md, section 5. Nothing is filled in or invented, except
the IDs, emails and phones, which the dataset does not have.
"""
import pandas as pd
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from loan_default.constants import MIN_WORK_START_AGE, TARGET
from loan_default.database.tables import (
    FIRST_NEW_CUSTOMER_NUMBER,
    CustomerProfile,
    LoanApplication,
    LoanOutcome,
    User,
    format_customer_id,
)
from loan_default.services.passwords import hash_password

BATCH = 5000


def import_old_customers(session: Session, df: pd.DataFrame) -> int:
    """Save every row as one customer with one finished loan. Returns the number of customers.

    `df` is the raw dataset after load_raw and drop_duplicates. The caller commits, so either
    everything is saved or nothing is.
    """
    if session.scalar(select(func.count()).where(CustomerProfile.source == "csv")):
        raise ValueError("The old customers are already in the database")
    if len(df) >= FIRST_NEW_CUSTOMER_NUMBER:
        raise ValueError("More rows than the customer numbers kept for the old dataset")

    rows = _with_none(_blank_wrong_employment(df)).to_dict("records")
    ids = [format_customer_id(number) for number in range(1, len(rows) + 1)]
    _insert(session, CustomerProfile, [_profile(i, row) for i, row in zip(ids, rows, strict=True)])
    _insert(session, LoanApplication, [_application(i, row) for i, row in zip(ids, rows, strict=True)])
    session.execute(
        insert(LoanOutcome).from_select(
            ["application_id", "source", "outcome"],
            select(LoanApplication.id, LoanApplication.source, LoanApplication.status).where(
                LoanApplication.source == "csv"
            ),
        )
    )
    return len(rows)


def add_demo_logins(session: Session, customer_ids: list[str], password: str) -> list[User]:
    """One made-up login per customer. example.com and numbers starting 00000 are never real."""
    users = [
        User(
            email=f"{customer_id.lower()}@example.com",
            phone=f"{int(customer_id.removeprefix('CUST_')):010d}",
            password_hash=hash_password(password),
            role="customer",
            customer_id=customer_id,
        )
        for customer_id in customer_ids
    ]
    session.add_all(users)
    session.flush()
    return users


def _blank_wrong_employment(df: pd.DataFrame) -> pd.DataFrame:
    possible = df["Employment_length"] <= df["Age"] - MIN_WORK_START_AGE
    return df.assign(Employment_length=df["Employment_length"].where(possible))


def _with_none(df: pd.DataFrame) -> pd.DataFrame:
    return df.astype(object).where(df.notna(), None)


def _profile(customer_id: str, row: dict) -> dict:
    return {
        "customer_id": customer_id,
        "version": 1,
        "home_ownership": row["Home_ownership"],
        "employment_length": row["Employment_length"],
        "income": row["Income"],
        "defaulted_before": row["Default"] == "Y",
        "source": "csv",
    }


def _application(customer_id: str, row: dict) -> dict:
    return {
        "customer_id": customer_id,
        "profile_version": 1,
        "source": "csv",
        "status": "defaulted" if row[TARGET] == 1 else "repaid",
        "age": row["Age"],
        "income": row["Income"],
        "home_ownership": row["Home_ownership"],
        "employment_length": row["Employment_length"],
        "loan_intent": row["Loan_intent"],
        "credit_history_length": row["Credit_history_length"],
        "internal_credit_rating": row["internal_credit_rating"],
        "interest_rate": row["Interest_rate"],
        "past_defaults": int(row["Default"] == "Y"),  # before this loan
        "requested_amount": row["Loan_amount"],
        "loan_percent_income": row["Loan_percent_income"],
    }


def _insert(session: Session, table: type, rows: list[dict]) -> None:
    for start in range(0, len(rows), BATCH):
        session.execute(insert(table), rows[start : start + BATCH])
