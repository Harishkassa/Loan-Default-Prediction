"""Fixtures for the database tests."""
from datetime import datetime, timezone

import pytest
from alembic import command
from sqlalchemy.orm import Session

from database_helpers import migrate, throwaway_schema
from loan_default.database.tables import CustomerProfile, LoanApplication


@pytest.fixture(scope="session")
def engine():
    with throwaway_schema() as engine:
        migrate(engine, command.upgrade, "head")
        yield engine


@pytest.fixture
def empty_engine():
    with throwaway_schema() as engine:
        yield engine


@pytest.fixture
def session(engine):
    """Everything a test adds is undone afterwards."""
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            yield session
        transaction.rollback()


@pytest.fixture
def make_profile():
    def make(**changes):
        return CustomerProfile(**{
            "customer_id": "CUST_032417", "version": 1, "home_ownership": "Rent",
            "employment_length": 5, "income": 50000, "first_credit_year": 2018,
            "defaulted_before": False, "source": "app", **changes,
        })
    return make


@pytest.fixture
def make_application():
    def make(**changes):
        now = datetime.now(timezone.utc)
        return LoanApplication(**{
            "customer_id": "CUST_032417", "profile_version": 1, "source": "app",
            "status": "offered", "age": 30, "income": 50000, "home_ownership": "Rent",
            "employment_length": 5, "loan_intent": "Education", "credit_history_length": 8,
            "cibil_score": 780, "internal_credit_rating": "B", "interest_rate": 11,
            "past_defaults": 0, "tenure_months": 12, "requested_amount": 15000,
            "offered_amount": 12500, "loan_percent_income": 0.25,
            "applied_at": now, "decided_at": now, "accepted_at": now,
            "loan_start_date": now.date(), **changes,
        })
    return make
