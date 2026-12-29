"""What happens when something breaks, the request log, the history and long lists."""
import logging
import re

import pytest
from database_helpers import PASSWORD
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as NoFreeConnection

from loan_default.database import paging
from loan_default.database.connection import database_url, make_engine

LOAN = {"loan_amount": 40000, "loan_intent": "Education", "tenure_months": 12, "income": 50000,
        "employment_length": 5, "cibil_score": None, "no_cibil_score": True}


def message(answer):
    return answer.json()["detail"][0]["message"]


def test_dead_database_is_a_503_everywhere(client, customer):
    # Nothing listens on this port.
    dead = make_engine(database_url().set(port=1), connect_args={"connect_timeout": 2})
    working, client.app.state.engine = client.app.state.engine, dead
    try:
        answers = [client.get("/me", headers=customer), client.get("/health"),
                   client.post("/login", data={"username": "ravi@example.com", "password": PASSWORD})]
    finally:
        client.app.state.engine = working
    assert [a.status_code for a in answers] == [503] * 3
    assert answers[0].headers["Retry-After"] == "60" and "try again" in message(answers[0])
    assert client.get("/me", headers=customer).status_code == 200


@pytest.mark.parametrize("error", [NoFreeConnection("busy"), OperationalError("SELECT 1", {}, Exception("x"))])
def test_busy_or_lost_connection_is_a_503(client, error):
    @client.app.get("/busy")
    def busy():
        raise error

    assert client.get("/busy").status_code == 503


def test_slow_query_is_stopped_and_scripts_have_no_limit(client):
    impatient = make_engine(database_url(), query_timeout=0.2)

    @client.app.get("/slow")
    def slow():
        with impatient.connect() as connection:
            connection.execute(text("SELECT pg_sleep(5)"))

    answer = client.get("/slow")
    assert answer.status_code == 503 and "try again" in message(answer)
    impatient.dispose()
    with make_engine(database_url()).connect() as connection:
        assert connection.scalar(text("SHOW statement_timeout")) == "0"


@pytest.mark.parametrize("sql, status, words", [
    # Already there, not there, too large, and a rule of the table that our own checks should know.
    ("INSERT INTO users SELECT * FROM users", 409, "reload"),
    ("INSERT INTO loan_outcomes (application_id, source, outcome, outcome_date)"
     " VALUES (999999, 'app', 'repaid', '2026-12-01')", 409, "reload"),
    ("SELECT 99999999999::integer", 422, "too large"),
    ("UPDATE users SET role = 'king'", 500, "error number"),
])
def test_what_the_database_refuses_is_explained(client, customer, api_engine, sql, status, words):
    @client.app.get("/save")
    def save():
        with api_engine.begin() as connection:
            connection.execute(text(sql))

    answer = client.get("/save")
    assert answer.status_code == status and words in message(answer), answer.text
    assert "users" not in answer.text and "INSERT" not in answer.text


def test_unexpected_error_has_a_number_that_is_in_the_log(client, caplog):
    @client.app.get("/broken")
    def broken():
        raise RuntimeError("inside detail")

    answer = client.get("/broken")
    number = re.search(r"error number (\w{8})", message(answer)).group(1)
    assert answer.status_code == 500 and "inside detail" not in answer.text
    assert answer.headers["X-Request-ID"] == number
    assert "inside detail" in caplog.text  # for us


def test_every_request_gets_one_line_without_personal_details(client, customer, caplog):
    caplog.set_level(logging.INFO, "loan_default")
    answer = client.get("/me?email=ravi@example.com", headers=customer)
    client.get("/a%0Afake line")
    assert len(answer.headers["X-Request-ID"]) == 8
    lines = [r.getMessage() for r in caplog.records if r.name.endswith("request_log")]
    assert re.fullmatch(r"GET /me 200 \d+ ms", lines[0])
    assert re.fullmatch(r"GET /a%0Afake%20line 404 \d+ ms", lines[1])
    assert "ravi" not in caplog.text


def test_pool_is_set_up():
    engine = make_engine(database_url())
    assert (engine.pool.size(), engine.pool._max_overflow, engine.pool._pre_ping) == (5, 10, True)


# --- Passwords --------------------------------------------------------------------


@pytest.mark.parametrize("password", [
    "password123", "P@ssw0rd!", "Qwertyuiop1", "Welcome@2026", "1234567890", "aaaaaaaa1", "9876543210x", "ravi-loves-tea",
])
def test_easy_password_is_refused_before_the_code_is_sent(client, new_customer, mails, password):
    answer = client.post("/register/code", json={**new_customer, "password": password})
    assert (answer.status_code, answer.json()["detail"][0]["field"]) == (422, "password")
    assert password not in answer.text and mails == []


def test_easy_password_is_refused_for_reset_and_team(client, customer, staff):
    form = {"email": "ravi@example.com", "code": "AAAA-2222", "new_password": "password123"}
    assert client.post("/reset-password", json=form).json()["detail"][0]["field"] == "new_password"
    team = {"email": "x@example.com", "password": "Admin@1234"}
    assert client.post("/team-accounts", json=team, headers=staff("admin")).status_code == 422


# --- History and pages ------------------------------------------------------------


def test_history_says_who_did_what(client, customer, staff):
    team, admin = staff("team"), staff("admin")
    number = client.post("/applications", json=LOAN, headers=customer).json()["id"]
    client.post(f"/reviews/{number}", json={"approve": True}, headers=team)
    client.post(f"/reviews/{number}", json={"approve": True}, headers=team)  # refused
    form = {"account": "ravi@example.com", "new_email": "ravi2@example.com"}
    client.post("/email-corrections", json=form, headers=admin)
    client.post("/team-accounts", json={"email": "x@example.com", "password": PASSWORD}, headers=admin)

    answer = client.get("/history", headers=admin)
    assert answer.headers["X-Total-Count"] == "5"
    assert [(e["who"], e["action"]) for e in answer.json()] == [
        ("admin@example.com", "team account created"), ("admin@example.com", "email corrected"),
        ("team@example.com", "review approved"),
        (None, "admin created"), (None, "team account created")]  # by a script: the test's own accounts
    assert answer.json()[1]["details"] == "ravi@example.com changed to ravi2@example.com"
    assert answer.json()[2]["details"] == f"application {number}, 12,500 offered"
    assert PASSWORD not in answer.text
    assert client.get("/history", headers=team).status_code == 403
    assert client.get("/history", headers=customer).status_code == 403


def test_long_lists_come_in_pages(client, staff, monkeypatch):
    monkeypatch.setattr(paging, "PAGE_SIZE", 2)
    admin = staff("admin")
    for i in range(3):
        client.post("/team-accounts", json={"email": f"x{i}@example.com", "password": PASSWORD}, headers=admin)
    pages = [client.get(f"/history?page={page}", headers=admin) for page in (1, 2, 3)]
    assert [[e["subject"] for e in p.json()] for p in pages] == [
        ["x2@example.com", "x1@example.com"], ["x0@example.com", "admin@example.com"], []]
    assert {p.headers["X-Total-Count"] for p in pages} == {"4"}
    assert client.get("/history?page=0", headers=admin).status_code == 422


def test_review_and_loan_lists_have_a_total(client, customer, staff, take_loan):
    team = staff("team")
    number = client.post("/applications", json=LOAN, headers=customer).json()["id"]
    assert client.get("/reviews", headers=team).headers["X-Total-Count"] == "1"
    client.post(f"/reviews/{number}", json={"approve": True}, headers=team)
    take_loan(number, customer)
    assert client.get("/loans", headers=team).headers["X-Total-Count"] == "1"
    assert client.get("/loans?page=2", headers=team).json() == []
