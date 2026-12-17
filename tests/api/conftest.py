"""The real app on a throwaway schema, with a clock the tests can move."""
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from database_helpers import PASSWORD, migrate, throwaway_schema
from loan_default.accounts import create_staff_account
from loan_default.api.deps import get_now
from loan_default.api.main import create_app
from loan_default.api.rate_limit import RateLimiter
from loan_default.predictor import Prediction



@pytest.fixture(scope="session")
def api_engine():
    with throwaway_schema() as engine:
        migrate(engine, command.upgrade, "head")
        yield engine


@pytest.fixture
def clock():
    # Tokens are checked against the real time, so the tests start from it.
    return SimpleNamespace(now=datetime.now(timezone.utc))


class StandInModel:
    """Gives every applicant the score the test sets, and remembers who was asked about."""

    bundle = SimpleNamespace(version="v1")

    def __init__(self):
        self.score, self.asked = 0.3, []

    def predict(self, applicants):
        self.asked += applicants
        answer = "reject" if self.score >= 0.62 else "approve"
        return [Prediction(self.score, answer, "v1", 0.62) for _ in applicants]


@pytest.fixture
def model():
    return StandInModel()


@pytest.fixture
def mails():
    """Every email the app sends: (to, subject, text)."""
    return []


@pytest.fixture
def client(api_engine, clock, model, mails):
    app = create_app(api_engine, secret="s" * 32, predictor=model, send_mail=lambda *mail: mails.append(mail), rate_limiter=RateLimiter())
    app.dependency_overrides[get_now] = lambda: clock.now
    yield TestClient(app)
    with api_engine.begin() as connection:
        connection.execute(text(
            "TRUNCATE users, login_sessions, history, password_resets, registration_codes, customer_profiles, loan_applications, predictions, loan_outcomes"
        ))


@pytest.fixture
def new_customer():
    return {
        "email": "Ravi@example.com", "password": PASSWORD, "phone": "+91 98765-43210",
        "date_of_birth": "1996-05-01", "home_ownership": "Rent", "employment_length": 5,
        "income": 50000, "first_credit_year": 2018, "defaulted_before": False,
    }


@pytest.fixture
def log_in(client):
    """Log in and return the header that the other requests need."""
    def run(name, password=PASSWORD):
        answer = client.post("/login", data={"username": name, "password": password})
        assert answer.status_code == 200, answer.text
        return {"Authorization": f"Bearer {answer.json()['access_token']}"}
    return run


@pytest.fixture
def register(client, mails):
    """Both steps: ask for the code, then send it with the form. Returns the last answer."""
    def run(form):
        answer = client.post("/register/code", json=form)
        if answer.status_code != 202:
            return answer
        code = re.search(r"code is (\S+)\. ", mails[-1][2]).group(1)
        return client.post("/register", json={**form, "code": code})
    return run


@pytest.fixture
def customer(register, new_customer, log_in):
    assert register(new_customer).status_code == 201
    return log_in("ravi@example.com")


@pytest.fixture
def take_loan(client, clock):
    """Accept an offer and receive the money as soon as it is ready. Returns the last answer."""
    def run(number, header):
        answer = client.post(f"/applications/{number}/answer", json={"accept": True}, headers=header)
        assert answer.json()["status"] == "accepted", answer.text
        clock.now += timedelta(days=2)
        return client.post(f"/applications/{number}/receive", headers=header).json()
    return run


@pytest.fixture
def staff(api_engine, client, log_in):
    def make(role):
        with Session(api_engine) as session, session.begin():
            create_staff_account(session, f"{role}@example.com", PASSWORD, role)
        return log_in(f"{role}@example.com")
    return make
