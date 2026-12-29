"""Two requests at the same moment: the first one counts, the second gets a clear refusal."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from time import monotonic, sleep

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from loan_default.database.tables import STATUSES, HistoryEntry, LoanApplication, LoanOutcome
from loan_default.services.loans import REFUSALS

LOAN = {"loan_amount": 40000, "loan_intent": "Education", "tenure_months": 12,
        "income": 50000, "employment_length": 5, "cibil_score": 780}
YES, NO = {"accept": True}, {"accept": False}


@pytest.fixture
def apply(client, customer):
    def run(**changes):
        answer = client.post("/applications", json={**LOAN, **changes}, headers=customer)
        assert answer.status_code == 201, answer.text
        return answer.json()["id"]
    return run


@pytest.fixture
def at_once(client, api_engine):
    """Send two requests for one application so that they really meet, and return both answers.

    The test holds the row until both are waiting for it. Without that, the first is usually
    finished before the second starts, and the test would pass even without a lock.
    """
    def run(number, header, *requests):
        def send(request):
            path, body = request
            return client.post(path, json=body, headers=header)

        with ThreadPoolExecutor(2) as pool, api_engine.connect() as holder:
            holder.execute(select(LoanApplication.id).where(LoanApplication.id == number).with_for_update())
            mine = holder.scalar(text("SELECT pg_backend_pid()"))
            answers = [pool.submit(send, request) for request in requests]
            _wait_until_two_wait_for(api_engine, mine)
            holder.rollback()
            return [answer.result() for answer in answers]
    return run


def _wait_until_two_wait_for(engine, pid):
    end = monotonic() + 10
    while monotonic() < end:
        with engine.connect() as connection:
            blocked = connection.execute(text(
                "SELECT pid, pg_blocking_pids(pid) FROM pg_stat_activity"
                " WHERE cardinality(pg_blocking_pids(pid)) > 0"
            )).all()
        waiting = {pid}
        for _ in blocked:  # the second can wait for the first, which waits for us
            waiting |= {one for one, by in blocked if waiting & set(by)}
        if len(waiting) == 3:
            return
        sleep(0.05)
    raise AssertionError("the two requests did not wait for the row")


def one_wins(answers, *messages):
    """Exactly one 200 or 201 and one 409 with one of these messages. Returns the good answer."""
    good = [answer for answer in answers if answer.status_code in (200, 201)]
    refused = [answer for answer in answers if answer.status_code == 409]
    assert (len(good), len(refused)) == (1, 1), [answer.text for answer in answers]
    assert refused[0].json()["detail"][0]["message"] in messages
    return good[0].json()


def status_of(client, header):
    return client.get("/applications", headers=header).json()[0]["status"]


def test_every_status_has_a_message():
    assert set(REFUSALS) == set(STATUSES)


def test_accept_twice(client, customer, apply, at_once):
    number = apply()
    url = f"/applications/{number}/answer"
    won = one_wins(at_once(number, customer, (url, YES), (url, YES)), "This offer was already accepted")
    assert won["status"] == status_of(client, customer) == "accepted"


def test_accept_and_decline_in_two_tabs(client, customer, apply, at_once):
    number = apply()
    url = f"/applications/{number}/answer"
    won = one_wins(at_once(number, customer, (url, YES), (url, NO)),
                   "This offer was already accepted", "This offer was already declined")
    assert won["status"] == status_of(client, customer)


@pytest.mark.parametrize("other", ["receive", "cancel"])
def test_receive_the_money_twice_or_while_cancelling(client, customer, apply, at_once, clock, other):
    number = apply()
    url = f"/applications/{number}"
    client.post(f"{url}/answer", json=YES, headers=customer)
    clock.now += timedelta(days=2)
    won = one_wins(at_once(number, customer, (f"{url}/receive", None), (f"{url}/{other}", None)),
                   "The money was already received and the loan is running",
                   *(["This loan was already cancelled"] if other == "cancel" else []))
    assert won["status"] == status_of(client, customer)


def test_two_reviewers_decide_at_once(client, customer, apply, at_once, staff, api_engine):
    number, team = apply(cibil_score=None, no_cibil_score=True), staff("team")
    url = f"/reviews/{number}"
    won = one_wins(at_once(number, team, (url, {"approve": True}), (url, {"approve": False})),
                   "There is already an offer for this application",
                   "This application was already rejected")
    assert won["status"] == status_of(client, customer)
    with Session(api_engine) as session:  # the refused one leaves no trace
        decisions = select(func.count()).where(HistoryEntry.action.startswith("review"))
        assert session.scalar(decisions) == 1


def test_result_of_a_loan_entered_twice(client, customer, apply, at_once, staff, take_loan, api_engine):
    number, team = apply(), staff("team")
    day = take_loan(number, customer)["loan_start_date"]
    request = f"/loans/{number}/outcome", {"outcome": "repaid", "outcome_date": day}
    won = one_wins(at_once(number, team, request, request), "This loan was already repaid")
    assert won["status"] == "repaid"
    with Session(api_engine) as session:
        assert session.scalar(select(func.count()).select_from(LoanOutcome)) == 1
