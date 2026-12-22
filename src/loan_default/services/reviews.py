"""The team's steps of a loan: decide a manual review, and enter what really happened.

Each step also goes into the history. As in loans.py, nothing is committed here.
"""
from datetime import date, datetime

from sqlalchemy.orm import Session

from loan_default.constants import INTEREST_RATES, REVIEW_RATING_WITHOUT_CIBIL
from loan_default.database.history import record
from loan_default.database.tables import LoanApplication, LoanOutcome
from loan_default.errors import InvalidInputError, NotAllowedError
from loan_default.services.loan_rules import (
    day_in_india,
    first_possible_default,
    largest_offer,
    normal_offer,
)
from loan_default.services.loans import application_in, income_share


def review_application(
    session: Session,
    application_id: int,
    reviewer_id: int,
    approve: bool,
    now: datetime,
    rating: str | None = None,
    amount: float | None = None,
) -> LoanApplication:
    """The team's decision. `rating` is only for customers without a CIBIL score (E if not given).

    `amount` is what the team wants to offer, up to team_loan_limit. Not given = the request, cut
    to the normal limit.
    """
    application = application_in(session, application_id, "manual_review")
    if rating is not None and application.cibil_score is not None:
        raise InvalidInputError("The rating comes from the CIBIL score", field="rating")
    if rating is not None and rating not in INTEREST_RATES:
        raise InvalidInputError("Unknown rating", field="rating")

    if approve:
        if application.cibil_score is None:
            application.internal_credit_rating = rating or REVIEW_RATING_WITHOUT_CIBIL
            application.interest_rate = INTEREST_RATES[application.internal_credit_rating]
        application.offered_amount = _team_amount(application, amount)
        application.loan_percent_income = income_share(application.offered_amount, application.income)
    application.status = "offered" if approve else "rejected"
    application.decided_at, application.reviewed_by = now, reviewer_id
    offer = f", {application.offered_amount:,.0f} offered" if approve else ""
    record(
        session, reviewer_id, "review approved" if approve else "review rejected",
        application.customer_id, now, f"application {application_id}{offer}",
    )
    return application


def record_outcome(
    session: Session,
    application_id: int,
    outcome: str,
    outcome_date: date,
    recorded_by: int,
    now: datetime,
) -> LoanApplication:
    """The real end of a running loan: "repaid" or "defaulted" (more than 90 days late)."""
    application = application_in(session, application_id, "running")
    if outcome not in ("repaid", "defaulted"):
        raise InvalidInputError("Must be repaid or defaulted", field="outcome")
    earliest = application.loan_start_date
    if outcome == "defaulted":
        earliest = first_possible_default(earliest)
    _check_day(outcome_date, earliest, now, "outcome_date")

    application.status = outcome
    session.add(
        LoanOutcome(
            application_id=application_id,
            source="app",
            outcome=outcome,
            outcome_date=outcome_date,
            recorded_by=recorded_by,
        )
    )
    record(
        session, recorded_by, f"loan {outcome}", application.customer_id, now,
        f"application {application_id}, on {outcome_date:%d-%m-%Y}",
    )
    return application


def record_default_repaid(
    session: Session, application_id: int, repaid_on: date, recorded_by: int, now: datetime
) -> LoanApplication:
    """A default was paid back. It still counts as a default, but no longer blocks a new loan."""
    application = application_in(session, application_id, "defaulted")
    result = session.get(LoanOutcome, application_id, with_for_update=True)
    if result.default_repaid_on is not None:
        raise NotAllowedError("This default was already paid back")
    if result.source == "csv":
        raise NotAllowedError("Loans from the old dataset can't be changed")
    _check_day(repaid_on, result.outcome_date, now, "repaid_on")
    result.default_repaid_on = repaid_on
    record(
        session, recorded_by, "default paid back", application.customer_id, now,
        f"application {application_id}, on {repaid_on:%d-%m-%Y}",
    )
    return application


def _team_amount(application: LoanApplication, amount: float | None) -> float:
    requested, income = application.requested_amount, application.income
    if amount is None:
        return normal_offer(requested, income, application.past_defaults)
    largest = largest_offer(requested, income, application.past_defaults, application.cibil_score)
    if not 0 < amount <= largest:
        raise InvalidInputError(f"Must be more than 0 and at most {largest:,.0f}", field="amount")
    return amount


def _check_day(day: date, earliest: date, now: datetime, field: str) -> None:
    if not earliest <= day <= day_in_india(now):
        raise InvalidInputError(f"Must be from {earliest:%d-%m-%Y} to today", field=field)
