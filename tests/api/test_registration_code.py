import re
import smtplib
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from loan_default.database.tables import CustomerProfile, User


@pytest.fixture
def ask(client, mails, new_customer):
    """Step 1. Returns the code from the email, or None if no code was sent."""
    def run(**changes):
        before = len(mails)
        answer = client.post("/register/code", json={**new_customer, **changes})
        assert answer.status_code == 202, answer.text
        found = re.search(r"code is (\S+)\. ", mails[-1][2]) if len(mails) > before else None
        return found and found.group(1)
    return run


@pytest.fixture
def finish(client, new_customer):
    def run(code, **changes):
        return client.post("/register", json={**new_customer, **changes, "code": code})
    return run


def count(engine, table):
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(table))


def test_account_exists_only_after_the_code(ask, finish, mails, api_engine, code_redis):
    code = ask()
    assert mails[0][0] == "ravi@example.com"
    assert count(api_engine, User) == count(api_engine, CustomerProfile) == 0
    assert finish("AAAA-2222").json()["detail"][0]["field"] == "code"
    assert count(api_engine, User) == 0
    assert finish(code.lower().replace("-", " ")).status_code == 201
    assert count(api_engine, User) == 1 and code_redis.get("code:register:ravi@example.com") is None


def test_used_code_is_dead_at_once(ask, finish):
    code = ask()
    assert finish(code).status_code == 201
    answer = finish(code, phone="9876543211")
    assert (answer.status_code, answer.json()["detail"][0]["field"]) == (422, "code")


def test_code_is_needed_and_belongs_to_one_email(client, new_customer, ask, finish):
    assert client.post("/register", json=new_customer).status_code == 422
    assert finish(ask(), email="other@example.com").status_code == 422


@pytest.mark.parametrize("seconds, status", [(299, 201), (300, 422)])
def test_code_ends_after_five_minutes(ask, finish, clock, seconds, status):
    code = ask()
    clock.now += timedelta(seconds=seconds)
    assert finish(code).status_code == status


def test_new_code_only_after_a_minute(ask, finish, clock):
    first = ask()
    assert ask() is None
    clock.now += timedelta(minutes=1)
    second = ask()
    assert finish(first).status_code == 422
    assert finish(second).status_code == 201


def test_registered_email_is_told_only_by_email(client, customer, new_customer, mails, clock):
    clock.now += timedelta(minutes=2)
    known = client.post("/register/code", json=new_customer)
    unknown = client.post("/register/code", json={**new_customer, "email": "new@example.com"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json()) == (
        202, {"message": "We sent a code to your email"})
    assert mails[-2][1] == "You already have an account" and "code is" not in mails[-2][2]


def test_code_survives_a_phone_that_is_taken(customer, ask, finish):
    code = ask(email="sita@example.com")  # the same phone as Ravi
    assert finish(code, email="sita@example.com").status_code == 409
    assert finish(code, email="sita@example.com", phone="9876543211").status_code == 201


def test_failed_registration_does_not_make_the_code_last_longer(customer, ask, finish, clock):
    code = ask(email="sita@example.com")
    clock.now += timedelta(minutes=4)
    assert finish(code, email="sita@example.com").status_code == 409
    clock.now += timedelta(minutes=1)
    assert finish(code, email="sita@example.com", phone="9876543211").status_code == 422


def test_only_the_email_and_a_hash_are_kept(ask, code_redis):
    code = ask()
    assert set(code_redis.saved) == {
        "code:register:ravi@example.com", "code-wait:register:ravi@example.com"}
    saved = code_redis.get("code:register:ravi@example.com")
    assert saved.startswith("$argon2id$") and code.replace("-", "") not in saved


def test_failed_email_is_reported_and_can_be_tried_again(client, new_customer, ask, caplog):
    working = client.app.state.send_mail

    def broken(*_):
        raise smtplib.SMTPServerDisconnected("to ravi@example.com")

    client.app.state.send_mail = broken
    answer = client.post("/register/code", json=new_customer)
    assert answer.status_code == 503 and "ravi" not in caplog.text
    client.app.state.send_mail = working
    assert ask() is not None  # no minute to wait
    client.app.state.send_mail = None
    assert client.post("/register/code", json=new_customer).status_code == 503


# --- An admin corrects a wrong email --------------------------------------------


def test_admin_corrects_an_email(client, customer, staff, mails, log_in):
    admin, account = staff("admin"), client.get("/me", headers=customer).json()
    client.post("/forgot-password", json={"email": "ravi@example.com"})
    old_code = re.search(r"code is (\S+)\. ", mails[-1][2]).group(1)

    form = {"account": account["customer_id"].lower(), "new_email": "Ravi.New@example.com"}
    answer = client.post("/email-corrections", json=form, headers=admin)
    assert (answer.status_code, answer.json()["email"]) == (200, "ravi.new@example.com")
    log_in("ravi.new@example.com")
    for email in ("ravi@example.com", "ravi.new@example.com"):  # the old code is dead
        reset = {"email": email, "code": old_code, "new_password": "another password"}
        assert client.post("/reset-password", json=reset).status_code == 422
    back = {"account": "ravi.new@example.com", "new_email": "ravi@example.com"}
    assert client.post("/email-corrections", json=back, headers=admin).status_code == 200


def test_email_correction_is_refused(client, customer, staff):
    admin, team = staff("admin"), staff("team")
    form = {"account": "ravi@example.com", "new_email": "new@example.com"}

    def send(header, **changes):
        return client.post("/email-corrections", json={**form, **changes}, headers=header).status_code

    assert send(customer) == send(team) == 403
    assert send({}) == 401
    assert send(admin, account="CUST_999999") == 404
    assert send(admin, account="team@example.com") == 404  # customers only
    assert send(admin, new_email="team@example.com") == 409
    assert send(admin, new_email="wrong") == 422
    assert client.get("/me", headers=customer).json()["email"] == "ravi@example.com"
