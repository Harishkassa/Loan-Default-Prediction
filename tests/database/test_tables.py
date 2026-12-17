from datetime import date

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError

from loan_default.database.tables import (
    OPEN_STATUSES,
    STATUSES,
    CustomerProfile,
    LoanApplication,
    LoanOutcome,
    PredictionRecord,
    User,
    format_customer_id,
    new_customer_id,
)


def refused(session, row, rule):
    """The database itself must refuse the row, because of this rule and no other."""
    with pytest.raises(IntegrityError, match=rule):
        with session.begin_nested():
            session.add(row)
            session.flush()


def make_user(**changes):
    return User(**{"email": "ravi@example.com", "phone": "9000000001", "password_hash": "x",
                   "role": "customer", "customer_id": "CUST_032417", **changes})


def test_all_tables(engine):
    assert set(inspect(engine).get_table_names()) - {"alembic_version"} == {
        "customer_profiles", "users", "loan_applications", "predictions", "loan_outcomes",
        "password_resets", "registration_codes", "login_sessions", "history",
    }


def test_new_customer_ids_continue_after_the_old_dataset(session):
    first, second = new_customer_id(session), new_customer_id(session)
    assert first == "CUST_032417" and second == "CUST_032418"
    assert format_customer_id(1) == "CUST_000001"


def test_full_story_is_saved(session, make_profile, make_application):
    application = make_application(status="running")
    session.add_all([make_profile(), make_user()])
    session.flush()
    session.add(application)
    session.flush()
    session.add(PredictionRecord(application_id=application.id, score=0.35, threshold=0.62,
                                 recommendation="approve", model_version="v1"))
    application.status = "repaid"
    session.add(LoanOutcome(application_id=application.id, source="app", outcome="repaid",
                            outcome_date=date(2028, 1, 1)))
    session.flush()
    session.expire_all()

    saved = session.scalars(select(LoanApplication)).one()
    assert (saved.status, saved.requested_amount, saved.offered_amount) == ("repaid", 15000, 12500)
    assert isinstance(saved.income, float)
    assert session.scalars(select(PredictionRecord)).one().indicative is False


def test_profile_edit_keeps_old_version_and_old_application(session, make_profile, make_application):
    session.add(make_profile())
    session.flush()
    session.add(make_application())
    session.add(make_profile(version=2, income=80000))
    session.flush()
    assert session.scalar(select(func.count()).select_from(CustomerProfile)) == 2
    assert session.scalars(select(LoanApplication)).one().income == 50000


@pytest.mark.parametrize("status", STATUSES)
def test_one_open_application_per_customer(session, make_profile, make_application, status):
    session.add(make_profile())
    session.flush()
    session.add(make_application(status=status))
    session.flush()
    second = make_application(status="manual_review")
    if status in OPEN_STATUSES:
        refused(session, second, "one_open_per_customer")
    else:
        session.add(second)
        session.flush()


def test_application_needs_an_existing_customer(session, make_application):
    refused(session, make_application(), "fk_loan_applications_customer_id")


@pytest.mark.parametrize("changes, rule", [
    ({"age": 20}, "new_application_complete"),
    ({"employment_length": None}, "new_application_complete"),
    ({"tenure_months": None}, "new_application_complete"),
    ({"tenure_months": 18}, "tenure_months"),
    ({"cibil_score": 901}, "cibil_score"),
    ({"offered_amount": 15001}, "offered_amount"),
    ({"offered_amount": None}, "offer_complete"),
    ({"interest_rate": None}, "offer_complete"),
    ({"status": "running", "loan_start_date": None}, "loan_started"),
    ({"status": "accepted", "accepted_at": None}, "ck_loan_applications_accepted"),
    ({"status": "accepted", "offered_amount": None}, "offer_complete"),
    ({"status": "rejected", "decided_at": None}, "ck_loan_applications_decided"),
    ({"status": "offered", "decided_at": None}, "ck_loan_applications_decided"),
    ({"status": "approved"}, "status"),
    ({"internal_credit_rating": "H"}, "internal_credit_rating"),
    ({"requested_amount": 0, "offered_amount": None}, "requested_amount|offer_complete"),
])
def test_impossible_application_is_refused(session, make_profile, make_application, changes, rule):
    session.add(make_profile())
    session.flush()
    refused(session, make_application(**changes), rule)


def test_no_cibil_score_can_wait_for_the_team(session, make_profile, make_application):
    session.add(make_profile())
    session.flush()
    session.add(make_application(status="manual_review", cibil_score=None, offered_amount=None,
                                 internal_credit_rating=None, interest_rate=None, decided_at=None))
    session.flush()


def test_old_dataset_loan_keeps_its_blanks_and_wrong_age(session, make_profile, make_application):
    old = {"customer_id": "CUST_000001", "source": "csv"}
    session.add(make_profile(**old, employment_length=None, first_credit_year=None))
    session.flush()
    session.add(make_application(**old, status="repaid", age=144, employment_length=None,
                                 interest_rate=None, cibil_score=None, tenure_months=None,
                                 offered_amount=None, applied_at=None, decided_at=None,
                                 loan_start_date=None))
    session.flush()


@pytest.mark.parametrize("changes, rule", [
    ({"email": "other@example.com", "customer_id": "CUST_032418"}, "uq_users_phone"),
    ({"phone": "9000000002", "customer_id": "CUST_032418"}, "uq_users_email"),
    ({"phone": "9000000002", "email": "other@example.com"}, "uq_users_customer_id"),
    ({"email": "Ravi@example.com"}, "email_lowercase"),
    ({"phone": None, "email": "a@example.com", "customer_id": "CUST_032418"}, "customer_phone"),
    ({"role": "team", "email": "a@example.com", "phone": None}, "customer_id"),
    ({"role": "boss", "email": "a@example.com", "customer_id": None}, "role"),
])
def test_wrong_login_is_refused(session, changes, rule):
    session.add(make_user())
    session.flush()
    refused(session, make_user(**changes), rule)


@pytest.mark.parametrize("changes, rule", [
    ({"customer_id": "32417"}, "customer_id"),
    ({"income": 0}, "income"),
    ({"never_had_credit": True}, "first_credit"),
])
def test_wrong_profile_is_refused(session, make_profile, changes, rule):
    refused(session, make_profile(**changes), rule)


def test_only_a_default_can_be_paid_back_later(session, make_profile, make_application):
    session.add(make_profile())
    session.flush()
    application = make_application(status="repaid")
    session.add(application)
    session.flush()
    known = {"application_id": application.id, "source": "app", "outcome_date": date(2027, 9, 1)}
    refused(session, LoanOutcome(**known, outcome="repaid", default_repaid_on=date(2028, 1, 1)),
            "default_repaid_on")
    session.add(LoanOutcome(**known, outcome="defaulted", default_repaid_on=date(2028, 1, 1)))
    session.flush()


def test_new_loan_outcome_needs_its_date(session, make_profile, make_application):
    session.add(make_profile())
    session.flush()
    application = make_application(status="repaid")
    session.add(application)
    session.flush()
    refused(session, LoanOutcome(application_id=application.id, source="app", outcome="repaid"),
            "ck_loan_outcomes_outcome_date")
