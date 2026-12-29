from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier

import pytest
from alembic import command
from database_helpers import migrate
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from loan_default.database.tables import (
    CustomerProfile,
    LoanApplication,
    LoanOutcome,
    PredictionRecord,
    User,
)
from loan_default.errors import InvalidInputError, NotAllowedError
from loan_default.ml.bundle import ModelBundle
from loan_default.ml.predictor import Prediction, Predictor
from loan_default.schemas import LoanForm
from loan_default.services import loans as steps
from loan_default.services import reviews

ID = "CUST_032417"
NOW = datetime(2027, 1, 1, 6, tzinfo=timezone.utc)
BUNDLE = Path(__file__).resolve().parents[2] / "artifacts" / "bundles" / "v1"


class FixedScore:
    """Stands in for the model, and remembers what it was asked."""

    def __init__(self, score=0.3):
        self.score, self.asked = score, []

    def predict(self, applicants):
        self.asked += applicants
        answer = "reject" if self.score >= 0.62 else "approve"
        return [Prediction(self.score, answer, "v1", 0.62) for _ in applicants]


def form(**changes):
    values = {"loan_amount": 10000, "loan_intent": "Education", "tenure_months": 12,
              "income": 50000, "employment_length": 5, "cibil_score": 780, **changes}
    if values["cibil_score"] is None:
        values["no_cibil_score"] = True
    return LoanForm(**values)


@pytest.fixture
def customer(session, make_profile):
    def make(**changes):
        profile = make_profile(**{"date_of_birth": date(1996, 5, 1), **changes})
        session.add(profile)
        session.flush()
        return profile
    return make


@pytest.fixture
def reviewer(session):
    user = User(email="team@example.com", password_hash="x", role="team")
    session.add(user)
    session.flush()
    return user.id


@pytest.fixture
def apply(session):
    def run(model=None, now=NOW, **changes):
        return steps.apply_for_loan(session, model or FixedScore(), ID, form(**changes), now)
    return run


def take_loan(session, loan, day):
    """Accept in time to receive the money on `day`."""
    steps.answer_offer(session, loan.id, True, day - timedelta(days=2))
    steps.receive_money(session, loan.id, day)


def default_on(session, apply, reviewer, start, repaid_on=None):
    """One loan in our own system that was accepted and then defaulted."""
    loan = apply(now=start)
    take_loan(session, loan, start)
    late = start + timedelta(days=130)
    reviews.record_outcome(session, loan.id, "defaulted", late.date(), reviewer, late)
    if repaid_on:
        reviews.record_default_repaid(session, loan.id, repaid_on.date(), reviewer, repaid_on)
    return loan


def test_offer(session, customer, apply):
    customer()
    model = FixedScore(0.3)
    loan = apply(model)
    assert (loan.status, loan.offered_amount, loan.requested_amount) == ("offered", 10000, 10000)
    assert (loan.internal_credit_rating, loan.interest_rate) == ("B", 11)
    assert (loan.age, loan.credit_history_length, loan.decided_at) == (30, 9, NOW)
    assert model.asked == [{
        "Age": 30, "Income": 50000, "Home_ownership": "Rent", "Employment_length": 5,
        "Loan_intent": "Education", "internal_credit_rating": "B", "Loan_amount": 10000,
        "Interest_rate": 11, "Loan_percent_income": 0.2, "Default": "N",
        "Credit_history_length": 9,
    }]
    saved = session.scalars(select(PredictionRecord)).one()
    assert (saved.score, saved.indicative) == (0.3, False)


def test_score_at_threshold_is_rejected(customer, apply):
    customer()
    loan = apply(FixedScore(0.62))
    assert (loan.status, loan.offered_amount, loan.decided_at) == ("rejected", None, NOW)


@pytest.mark.parametrize("old_default, offered, flag", [(False, 12500, "N"), (True, 7500, "Y")])
def test_large_request_is_cut_and_then_scored(customer, apply, old_default, offered, flag):
    customer(defaulted_before=old_default)
    model = FixedScore()
    loan = apply(model, loan_amount=40000)
    assert (loan.requested_amount, loan.offered_amount) == (40000, offered)
    asked = model.asked[0]
    assert (asked["Loan_amount"], asked["Loan_percent_income"], asked["Default"]) == (
        offered, offered / 50000, flag)


def test_old_dataset_defaults_count_but_do_not_block(session, customer, make_application, apply):
    customer(defaulted_before=True, source="csv")
    old = make_application(source="csv", status="defaulted", applied_at=None, decided_at=None,
                           loan_start_date=None)
    session.add(old)
    session.flush()
    session.add(LoanOutcome(application_id=old.id, source="csv", outcome="defaulted"))
    session.flush()
    loan = apply()
    assert (loan.past_defaults, loan.offered_amount) == (2, 5000)


def test_three_defaults_are_rejected_without_asking_the_model(session, customer, apply, reviewer):
    customer(defaulted_before=True)
    first, second = NOW, NOW + timedelta(days=200)
    default_on(session, apply, reviewer, first, repaid_on=first + timedelta(days=140))
    default_on(session, apply, reviewer, second, repaid_on=second + timedelta(days=140))
    model = FixedScore(0.01)
    # Even without a CIBIL score it does not go to the team.
    loan = apply(model, now=second + timedelta(days=141), cibil_score=None)
    assert (loan.past_defaults, loan.status, loan.offered_amount) == (3, "rejected", None)
    assert model.asked == []


def test_unpaid_default_blocks_until_it_is_paid(session, customer, apply, reviewer):
    customer()
    loan = default_on(session, apply, reviewer, NOW)
    later = NOW + timedelta(days=400)
    with pytest.raises(NotAllowedError, match="old loan first"):
        apply(now=later)
    reviews.record_default_repaid(session, loan.id, later.date(), reviewer, later)
    again = apply(now=later)
    assert (again.past_defaults, again.offered_amount) == (1, 7500)


def test_running_loan_blocks_until_repaid(session, customer, apply, reviewer):
    customer()
    loan = apply()
    with pytest.raises(NotAllowedError, match="open application"):
        apply()
    steps.answer_offer(session, loan.id, True, NOW - timedelta(days=2))
    with pytest.raises(NotAllowedError, match="open application"):
        apply()
    steps.receive_money(session, loan.id, NOW)
    assert (loan.status, loan.loan_start_date) == ("running", date(2027, 1, 1))
    with pytest.raises(NotAllowedError, match="current loan first"):
        apply(now=NOW + timedelta(days=100))
    end = NOW + timedelta(days=365)
    reviews.record_outcome(session, loan.id, "repaid", end.date(), reviewer, end)
    assert apply(now=end).past_defaults == 0


def test_thirty_days_after_a_rejection(customer, apply):
    customer()
    apply(FixedScore(0.9))
    with pytest.raises(NotAllowedError, match="31-01-2027"):
        apply(now=NOW + timedelta(days=30, seconds=-1))
    assert apply(now=NOW + timedelta(days=30)).status == "offered"


def test_no_wait_after_declined_or_expired(session, customer, apply):
    customer()
    steps.answer_offer(session, apply().id, False, NOW)
    second = apply()
    third = apply(now=NOW + timedelta(days=7))  # the second offer has run out by now
    assert (second.status, third.status) == ("expired", "offered")


def test_money_not_received_is_cancelled_after_nine_days(session, customer, apply):
    customer()
    loan = apply()
    steps.answer_offer(session, loan.id, True, NOW + timedelta(days=6))
    # The 7 days of the offer no longer count.
    assert steps.expire_offers(session, NOW + timedelta(days=15, seconds=-1)) == 0
    assert steps.expire_offers(session, NOW + timedelta(days=15)) == 1
    assert (loan.status, loan.loan_start_date) == ("cancelled", None)


def test_late_yes_expires_the_offer(session, customer, apply):
    customer()
    loan = apply()
    steps.answer_offer(session, loan.id, True, NOW + timedelta(days=7))
    assert (loan.status, loan.loan_start_date) == ("expired", None)


def test_expire_offers_leaves_fresh_ones(session, customer, apply):
    customer()
    apply()
    assert steps.expire_offers(session, NOW + timedelta(days=6)) == 0
    assert steps.expire_offers(session, NOW + timedelta(days=7)) == 1


@pytest.mark.parametrize("profile, changes, rating, rate, history", [
    ({}, {"cibil_score": None}, "C", 13.5, 9),
    ({"first_credit_year": None, "never_had_credit": True}, {}, "B", 11, 2),
    ({"first_credit_year": 2027}, {"cibil_score": None}, "C", 13.5, 2),
])
def test_manual_review(session, customer, apply, profile, changes, rating, rate, history):
    customer(**profile)
    model = FixedScore(0.01)  # a good score must not decide
    loan = apply(model, **changes)
    assert (loan.status, loan.offered_amount, loan.decided_at) == ("manual_review", None, None)
    asked = model.asked[0]
    assert (asked["internal_credit_rating"], asked["Interest_rate"]) == (rating, rate)
    assert asked["Credit_history_length"] == history
    assert session.scalars(select(PredictionRecord)).one().indicative is True


@pytest.mark.parametrize("chosen, rating, rate", [(None, "E", 16.8), ("D", "D", 15.3)])
def test_team_approves_without_cibil(session, customer, apply, reviewer, chosen, rating, rate):
    customer()
    loan = apply(FixedScore(0.9), cibil_score=None, loan_amount=40000)
    reviews.review_application(session, loan.id, reviewer, True, NOW, rating=chosen)
    assert (loan.status, loan.offered_amount) == ("offered", 12500)  # the limit still applies
    assert (loan.internal_credit_rating, loan.interest_rate) == (rating, rate)
    assert loan.reviewed_by == reviewer


def test_team_cannot_change_a_rating_from_cibil(session, customer, apply, reviewer):
    customer(first_credit_year=None, never_had_credit=True)
    loan = apply()
    with pytest.raises(InvalidInputError, match="CIBIL"):
        reviews.review_application(session, loan.id, reviewer, True, NOW, rating="A")
    reviews.review_application(session, loan.id, reviewer, True, NOW)
    assert (loan.internal_credit_rating, loan.interest_rate) == ("B", 11)


def test_team_rejects(session, customer, apply, reviewer):
    customer()
    loan = apply(cibil_score=None)
    reviews.review_application(session, loan.id, reviewer, False, NOW)
    assert (loan.status, loan.internal_credit_rating, loan.offered_amount) == ("rejected", None, None)
    with pytest.raises(NotAllowedError):
        apply(now=NOW + timedelta(days=29))


@pytest.mark.parametrize("profile, changes, field", [
    ({"date_of_birth": None}, {}, "date_of_birth"),
    ({"date_of_birth": date(2006, 1, 2)}, {}, "date_of_birth"),
    ({"first_credit_year": None}, {}, "first_credit_year"),
    ({}, {"employment_length": 16}, "employment_length"),
])
def test_missing_or_wrong_detail_saves_nothing(session, customer, apply, profile, changes, field):
    customer(**profile)
    with pytest.raises(InvalidInputError) as error:
        apply(**changes)
    assert error.value.field == field
    assert session.scalar(select(func.count()).select_from(LoanApplication)) == 0
    assert session.scalar(select(func.count()).select_from(CustomerProfile)) == 1


def test_confirmed_income_becomes_the_next_profile_version(session, customer, apply):
    customer(source="csv", defaulted_before=True, employment_length=None)
    loan = apply(income=80000)
    old, new = session.scalars(select(CustomerProfile).order_by(CustomerProfile.version)).all()
    assert (old.income, old.employment_length) == (50000, None)
    assert (new.income, new.employment_length) == (80000, 5)
    assert (new.version, loan.profile_version, loan.income) == (2, 2, 80000)
    assert (new.defaulted_before, new.date_of_birth) == (True, old.date_of_birth)


def test_same_details_do_not_make_a_new_version(customer, apply):
    customer()
    assert apply().profile_version == 1


def test_outcome_dates_are_checked(session, customer, apply, reviewer):
    customer()
    loan = apply()
    take_loan(session, loan, NOW)
    late = NOW + timedelta(days=200)
    for outcome, day in [("defaulted", date(2027, 5, 2)), ("repaid", date(2026, 12, 31)),
                         ("repaid", late.date() + timedelta(days=1))]:
        with pytest.raises(InvalidInputError):
            reviews.record_outcome(session, loan.id, outcome, day, reviewer, late)
    reviews.record_outcome(session, loan.id, "defaulted", date(2027, 5, 3), reviewer, late)
    assert loan.status == "defaulted"


def test_steps_need_the_right_status(session, customer, apply, reviewer):
    customer()
    loan = apply()
    with pytest.raises(NotAllowedError):
        reviews.review_application(session, loan.id, reviewer, True, NOW)
    with pytest.raises(NotAllowedError):
        reviews.record_outcome(session, loan.id, "repaid", NOW.date(), reviewer, NOW)
    with pytest.raises(NotAllowedError):
        reviews.record_default_repaid(session, loan.id, NOW.date(), reviewer, NOW)
    with pytest.raises(NotAllowedError, match="does not exist"):
        steps.answer_offer(session, 999999, True, NOW)
    steps.answer_offer(session, loan.id, True, NOW)
    with pytest.raises(NotAllowedError):
        steps.answer_offer(session, loan.id, True, NOW)


def test_unknown_customer(apply):
    with pytest.raises(NotAllowedError, match="does not exist"):
        apply()


def test_with_the_real_model(customer, apply):
    if not BUNDLE.exists():
        pytest.skip("bundle v1 is not in this checkout")
    customer()
    model = Predictor(ModelBundle.load(BUNDLE))
    assert apply(model, loan_amount=5000).status == "offered"


def test_two_requests_at_once_give_one_application(empty_engine, make_profile):
    """A double click: real, separate connections, so this one uses its own schema."""
    migrate(empty_engine, command.upgrade, "head")
    with Session(empty_engine) as session, session.begin():
        session.add(make_profile(date_of_birth=date(1996, 5, 1)))
    start = Barrier(2)

    def click(_):
        with Session(empty_engine) as session, session.begin():
            start.wait()
            try:
                return steps.apply_for_loan(session, FixedScore(), ID, form(), NOW).status
            except NotAllowedError:
                return "refused"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(click, range(2))) == ["offered", "refused"]


class AcceptsUpTo:
    """Stands in for a model that accepts loans up to one share of income."""

    def __init__(self, share):
        self.share, self.asked = share, []

    def predict(self, applicants):
        self.asked += [a["Loan_amount"] for a in applicants]
        return [
            Prediction(0.4, "approve", "v1", 0.62)
            if a["Loan_percent_income"] <= self.share
            else Prediction(0.9, "reject", "v1", 0.62)
            for a in applicants
        ]


def test_smaller_amount_is_offered_if_the_largest_is_rejected(session, customer, apply):
    customer()
    model = AcceptsUpTo(0.15)
    loan = apply(model, loan_amount=40000)
    assert model.asked == [12500, 10000, 7500]  # stops at the first that passes
    assert (loan.status, loan.requested_amount, loan.offered_amount) == ("offered", 40000, 7500)
    assert loan.loan_percent_income == 0.15
    assert session.scalars(select(PredictionRecord)).one().score == 0.4


def test_rejected_only_when_every_amount_is(session, customer, apply):
    customer()
    model = AcceptsUpTo(0.05)
    loan = apply(model, loan_amount=40000)
    assert model.asked == [12500, 10000, 7500, 5000]
    assert (loan.status, loan.offered_amount, loan.loan_percent_income) == ("rejected", None, 0.25)
    assert session.scalars(select(PredictionRecord)).one().score == 0.9


def test_manual_review_scores_only_the_largest_amount(customer, apply):
    customer()
    model = AcceptsUpTo(0.15)
    assert apply(model, cibil_score=None, loan_amount=40000).status == "manual_review"
    assert model.asked == [12500]


@pytest.mark.parametrize("income, status", [(499999.99, "offered"), (500000, "manual_review")])
def test_high_income_goes_to_manual_review(session, customer, apply, income, status):
    customer()
    loan = apply(income=income)
    assert (loan.status, loan.internal_credit_rating) == (status, "B")
    saved = session.scalars(select(PredictionRecord)).one()
    assert saved.indicative == (status == "manual_review")


def test_team_approves_a_high_income_with_the_cibil_rating_and_the_limit(
    session, customer, apply, reviewer
):
    customer()
    loan = apply(income=800000, loan_amount=500000)
    reviews.review_application(session, loan.id, reviewer, True, NOW)
    assert (loan.status, loan.offered_amount, loan.interest_rate) == ("offered", 200000, 11)


def test_three_defaults_are_rejected_even_with_a_high_income(
    session, customer, apply, reviewer
):
    customer(defaulted_before=True)
    start = NOW - timedelta(days=800)
    for number in range(2):
        day = start + timedelta(days=200 * number)
        default_on(session, apply, reviewer, day, repaid_on=day + timedelta(days=140))
    assert apply(income=800000).status == "rejected"


def test_team_can_go_up_to_35_percent_for_a_strong_customer(session, customer, apply, reviewer):
    customer()
    loan = apply(income=1000000, loan_amount=900000)
    for wrong in (350001, 0, -5):
        with pytest.raises(InvalidInputError) as error:
            reviews.review_application(session, loan.id, reviewer, True, NOW, amount=wrong)
        assert error.value.field == "amount" and loan.status == "manual_review"
    reviews.review_application(session, loan.id, reviewer, True, NOW, amount=350000)
    assert (loan.status, loan.offered_amount, loan.loan_percent_income) == ("offered", 350000, 0.35)


@pytest.mark.parametrize("changes, largest", [
    ({"income": 1000000, "cibil_score": 740}, 250000),
    ({"income": 1000000, "cibil_score": None}, 250000),
    ({"income": 1000000, "loan_amount": 280000}, 280000),  # never more than was asked for
])
def test_team_amount_limits(session, customer, apply, reviewer, changes, largest):
    customer()
    loan = apply(**{"loan_amount": 900000, **changes})
    with pytest.raises(InvalidInputError):
        reviews.review_application(session, loan.id, reviewer, True, NOW, amount=largest + 1)
    reviews.review_application(session, loan.id, reviewer, True, NOW, amount=largest)
    assert loan.offered_amount == largest


def test_35_percent_is_never_given_without_the_team_choosing_it(
    session, customer, apply, reviewer
):
    customer()
    loan = apply(income=1000000, loan_amount=900000)
    reviews.review_application(session, loan.id, reviewer, True, NOW)
    assert (loan.offered_amount, loan.loan_percent_income) == (250000, 0.25)
