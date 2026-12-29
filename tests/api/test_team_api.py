from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from loan_default.database.tables import LoanApplication, LoanOutcome, User

LOAN = {"loan_amount": 40000, "loan_intent": "Education", "tenure_months": 12,
        "income": 50000, "employment_length": 5, "cibil_score": 780}
NO_SCORE = {"cibil_score": None, "no_cibil_score": True}


@pytest.fixture
def team(staff):
    return staff("team")


@pytest.fixture
def apply(client, customer):
    def run(**changes):
        answer = client.post("/applications", json={**LOAN, **changes}, headers=customer)
        assert answer.status_code == 201, answer.text
        return answer.json()["id"]
    return run


@pytest.fixture
def running_loan(customer, apply, take_loan):
    """A loan whose money the customer has just received."""
    number = apply()
    take_loan(number, customer)
    return number


def problem(answer):
    return answer.status_code, answer.json()["detail"][0]["field"]


def test_review_list_shows_what_the_team_needs(client, apply, team):
    assert client.get("/reviews", headers=team).json() == []
    number = apply(**NO_SCORE)
    review = client.get("/reviews", headers=team).json()[0]
    assert (review["id"], review["customer_id"][:5], review["status"]) == (number, "CUST_", "manual_review")
    assert (review["email"], review["phone"]) == ("ravi@example.com", "9876543210")
    assert "password" not in str(review)
    assert review["reasons"] == ["no CIBIL score"]
    assert (review["normal_amount"], review["largest_amount"]) == (12500, 12500)
    assert (review["rough_score"], review["threshold"], review["past_defaults"]) == (0.3, 0.62, 0)
    assert (review["age"] > 21, review["income"], review["credit_history_length"] > 0) == (True, 50000, True)


def test_high_income_review_shows_the_higher_limit(client, apply, team):
    apply(income=1000000, loan_amount=900000)
    review = client.get("/reviews", headers=team).json()[0]
    assert review["reasons"] == ["high income"]
    assert (review["normal_amount"], review["largest_amount"]) == (250000, 350000)


def test_approve_and_the_customer_takes_the_loan(
    client, customer, apply, team, api_engine, take_loan
):
    number = apply(**NO_SCORE)
    answer = client.post(f"/reviews/{number}", json={"approve": True}, headers=team)
    assert answer.status_code == 200
    offer = answer.json()
    assert (offer["status"], offer["offered_amount"]) == ("offered", 12500)
    assert (offer["internal_credit_rating"], offer["interest_rate"]) == ("E", 16.8)
    assert client.get("/reviews", headers=team).json() == []
    with Session(api_engine) as session:
        reviewer = session.scalar(select(User.id).where(User.role == "team"))
        assert session.get(LoanApplication, number).reviewed_by == reviewer
    # A second reviewer clicking a little later cannot change the decision.
    assert client.post(f"/reviews/{number}", json={"approve": False}, headers=team).status_code == 409
    assert take_loan(number, customer)["status"] == "running"


def test_approve_with_rating_and_amount(client, apply, team):
    number = apply(**NO_SCORE)
    url, form = f"/reviews/{number}", {"approve": True, "rating": "D", "amount": 8000}
    offer = client.post(url, json=form, headers=team).json()
    assert (offer["offered_amount"], offer["interest_rate"]) == (8000, 15.3)


def test_reject_starts_the_30_day_wait(client, customer, apply, team):
    number = apply(**NO_SCORE)
    answer = client.post(f"/reviews/{number}", json={"approve": False}, headers=team).json()
    assert answer["status"] == "rejected" and answer["may_apply_again_at"]
    assert client.post("/applications", json=LOAN, headers=customer).status_code == 409


@pytest.mark.parametrize("form, field", [
    ({}, "approve"), ({"approve": "yes"}, "approve"), ({"approve": True, "rating": "H"}, "rating"),
    ({"approve": True, "amount": 12501}, "amount"), ({"approve": True, "amount": 0}, "amount"),
    ({"approve": False, "amount": 5000}, None), ({"approve": False, "rating": "D"}, None),
    ({"approve": True, "interest_rate": 1}, "interest_rate"),
])
def test_wrong_decision_changes_nothing(client, apply, team, form, field):
    number = apply(**NO_SCORE)
    assert problem(client.post(f"/reviews/{number}", json=form, headers=team)) == (422, field)
    assert len(client.get("/reviews", headers=team).json()) == 1


def test_rating_cannot_be_chosen_if_there_is_a_cibil_score(client, apply, team):
    number = apply(income=800000)
    form = {"approve": True, "rating": "A"}
    assert problem(client.post(f"/reviews/{number}", json=form, headers=team)) == (422, "rating")


def test_repaid_loan_lets_the_customer_apply_again(client, customer, running_loan, team):
    loan = client.get("/loans", headers=team).json()[0]
    assert (loan["id"], loan["status"]) == (running_loan, "running")
    assert (loan["email"], loan["phone"]) == ("ravi@example.com", "9876543210")
    start = date.fromisoformat(loan["loan_start_date"])
    end = date.fromisoformat(loan["planned_end_date"])
    assert (end.year, end.month) == (start.year + 1, start.month)

    answer = client.post(f"/loans/{running_loan}/outcome", headers=team,
                         json={"outcome": "repaid", "outcome_date": loan["loan_start_date"]})
    assert (answer.status_code, answer.json()["status"]) == (201, "repaid")
    assert client.get("/loans", headers=team).json() == []
    again = client.post("/applications", json=LOAN, headers=customer)
    assert (again.status_code, again.json()["offered_amount"]) == (201, 12500)


def test_default_blocks_until_it_is_paid_and_then_lowers_the_limit(
    client, customer, running_loan, team, clock, api_engine
):
    earliest = client.get("/loans", headers=team).json()[0]["earliest_default_date"]
    url = f"/loans/{running_loan}"
    too_early = {"outcome": "defaulted", "outcome_date": client.get("/loans", headers=team).json()[0]["loan_start_date"]}
    assert problem(client.post(f"{url}/outcome", json=too_early, headers=team)) == (422, "outcome_date")

    clock.now += timedelta(days=200)
    form = {"outcome": "defaulted", "outcome_date": earliest}
    assert client.post(f"{url}/outcome", json=form, headers=team).json()["status"] == "defaulted"
    assert client.post(f"{url}/outcome", json=form, headers=team).status_code == 409
    assert client.get("/loans", headers=team).json()[0]["status"] == "defaulted"  # still unpaid
    assert client.post("/applications", json=LOAN, headers=customer).status_code == 409

    paid = {"repaid_on": earliest}
    assert client.post(f"{url}/default-repaid", json=paid, headers=team).status_code == 201
    assert client.post(f"{url}/default-repaid", json=paid, headers=team).status_code == 409
    assert client.get("/loans", headers=team).json() == []
    again = client.post("/applications", json=LOAN, headers=customer).json()
    assert again["offered_amount"] == 7500  # 15% after one default
    with Session(api_engine) as session:
        outcome = session.get(LoanOutcome, running_loan)
        assert outcome.recorded_by is not None and outcome.outcome == "defaulted"


def test_loans_of_one_customer(client, running_loan, team):
    owner = client.get("/loans", headers=team).json()[0]["customer_id"]
    assert len(client.get("/loans", params={"customer_id": owner.lower()}, headers=team).json()) == 1
    assert client.get("/loans", params={"customer_id": "CUST_000001"}, headers=team).json() == []


def test_future_dates_and_unknown_numbers(client, running_loan, team, clock):
    tomorrow = (clock.now + timedelta(days=2)).date().isoformat()
    form = {"outcome": "repaid", "outcome_date": tomorrow}
    assert problem(client.post(f"/loans/{running_loan}/outcome", json=form, headers=team)) == (422, "outcome_date")
    for url, body in (
        ("/reviews/999999", {"approve": True}), ("/loans/999999/outcome", form),
        ("/loans/999999/default-repaid", {"repaid_on": tomorrow}),
    ):
        assert client.post(url, json=body, headers=team).status_code == 404
    # A running loan has no default to pay back.
    answer = client.post(f"/loans/{running_loan}/default-repaid", json={"repaid_on": tomorrow}, headers=team)
    assert answer.status_code == 409


@pytest.mark.parametrize("method, url", [
    ("GET", "/reviews"), ("POST", "/reviews/1"), ("GET", "/loans"),
    ("POST", "/loans/1/outcome"), ("POST", "/loans/1/default-repaid"),
])
def test_only_the_team_and_admins_may_use_these(client, customer, staff, method, url):
    for header, status in ((customer, 403), ({}, 401)):
        assert client.request(method, url, headers=header).status_code == status
    for role in ("team", "admin"):  # allowed; there is only nothing to work on here
        assert client.request(method, url, headers=staff(role)).status_code in (200, 422)
