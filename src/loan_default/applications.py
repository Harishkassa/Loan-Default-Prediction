"""What happens to a loan application, from applying to repaid or defaulted.

Every function works inside the caller's session and never commits: the caller commits, so a
step is saved completely or not at all. Who may call what (customer, team) is checked by the
API, not here. `now` must carry a time zone.
"""
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from loan_default.constants import (
    INDICATIVE_CREDIT_HISTORY,
    INDICATIVE_RATING,
    INTEREST_RATES,
    REVIEW_RATING_WITHOUT_CIBIL,
)
from loan_default.database.customers import latest_profile, lock_customer, save_next_version
from loan_default.database.paging import page_of
from loan_default.database.tables import (
    OPEN_STATUSES,
    CustomerProfile,
    LoanApplication,
    LoanOutcome,
    PredictionRecord,
    User,
)
from loan_default.errors import InvalidInputError, NotAllowedError, NotFoundError
from loan_default.loan_rules import (
    INDIA,
    amounts_to_try,
    applicant_age,
    check_employment,
    credit_history_years,
    day_in_india,
    first_possible_default,
    loan_limit,
    may_apply_again_at,
    money_ready_at,
    offer_expired,
    rating_from_cibil,
    receive_before,
    review_reasons,
    team_loan_limit,
)
from loan_default.predictor import Prediction, Predictor
from loan_default.schemas import LoanForm


def apply_for_loan(
    session: Session, predictor: Predictor, customer_id: str, form: LoanForm, now: datetime
) -> LoanApplication:
    """Save the application with its result: offered, rejected or manual_review.

    Raises InvalidInputError if a needed detail is missing or wrong, and NotAllowedError if the
    customer must wait or first pay. Neither counts as a rejection.
    """
    lock_customer(session, customer_id)
    profile = latest_profile(session, customer_id)
    _check_may_apply(session, customer_id, now)

    today = day_in_india(now)
    age = applicant_age(today, profile.date_of_birth)
    check_employment(form.employment_length, age)
    credit_history = credit_history_years(
        today, profile.date_of_birth, profile.first_credit_year, profile.never_had_credit
    )
    # Changed income or job years also become the next version of the profile.
    profile = save_next_version(
        session, profile, income=form.income, employment_length=form.employment_length
    )

    past_defaults = count_past_defaults(session, profile)
    rating = rating_from_cibil(form.cibil_score) if form.cibil_score is not None else None
    amounts = amounts_to_try(form.loan_amount, form.income, past_defaults)
    application = LoanApplication(
        customer_id=customer_id,
        profile_version=profile.version,
        source="app",
        age=age,
        income=form.income,
        home_ownership=profile.home_ownership,
        employment_length=form.employment_length,
        loan_intent=form.loan_intent,
        credit_history_length=credit_history,
        cibil_score=form.cibil_score,
        internal_credit_rating=rating,
        interest_rate=INTEREST_RATES.get(rating),
        past_defaults=past_defaults,
        tenure_months=form.tenure_months,
        requested_amount=form.loan_amount,
        applied_at=now,
    )

    if not amounts:  # three or more past defaults
        application.status, application.decided_at = "rejected", now
        session.add(application)
        session.flush()
        return application

    needs_review = bool(review_reasons(form.income, credit_history, form.cibil_score))
    # In manual review the team decides, so only the largest amount gets an indicative score.
    amount, prediction = _first_accepted(
        predictor, application, amounts[:1] if needs_review else amounts
    )
    application.loan_percent_income = _share(amount, form.income)
    if needs_review:
        application.status = "manual_review"
    elif prediction.recommendation == "approve":
        application.status, application.decided_at = "offered", now
        application.offered_amount = amount
    else:
        application.status, application.decided_at = "rejected", now
    session.add(application)
    session.flush()  # gives the application its id
    session.add(
        PredictionRecord(
            application_id=application.id,
            score=prediction.score,
            recommendation=prediction.recommendation,
            threshold=prediction.threshold,
            model_version=prediction.model_version,
            indicative=needs_review,
        )
    )
    session.flush()
    return application


def answer_offer(
    session: Session, application_id: int, accept: bool, now: datetime
) -> LoanApplication:
    """The customer's yes or no. After 7 days the offer becomes expired instead: check the status.

    A yes does not start the loan yet: see receive_money.
    """
    application = _get(session, application_id, "offered")
    if offer_expired(now, application.decided_at):
        application.status = "expired"
    elif accept:
        application.status, application.accepted_at = "accepted", now
    else:
        application.status = "declined"
    session.flush()
    return application


def receive_money(session: Session, application_id: int, now: datetime) -> LoanApplication:
    """The customer's last yes: the loan starts today and can't be cancelled any more.

    Possible from two days after accepting. If the customer waited too long, the loan becomes
    cancelled instead: check the status.
    """
    application = _get(session, application_id, "accepted")
    ready = money_ready_at(application.accepted_at)
    if now < ready:
        raise NotAllowedError(
            f"The money is not ready yet. Come back on {ready.astimezone(INDIA):%d-%m-%Y at %H:%M}"
        )
    if now >= receive_before(application.accepted_at):
        application.status = "cancelled"
    else:
        application.status, application.loan_start_date = "running", day_in_india(now)
    session.flush()
    return application


def cancel_loan(session: Session, application_id: int) -> LoanApplication:
    """The customer changed their mind before receiving the money. They may apply again at once."""
    application = _get(session, application_id, "accepted")
    application.status = "cancelled"
    session.flush()
    return application


def customer_applications(
    session: Session, customer_id: str, now: datetime
) -> list[LoanApplication]:
    """All applications of one customer, newest first, with old offers already expired."""
    expire_offers(session, now, customer_id)
    return list(
        session.scalars(
            select(LoanApplication)
            .where(LoanApplication.customer_id == customer_id)
            .order_by(LoanApplication.id.desc())
        )
    )


def expire_offers(session: Session, now: datetime, customer_id: str | None = None) -> int:
    """Close what the customer left unanswered. Returns how many.

    An offer becomes expired after 7 days; a loan whose money was not received in time becomes
    cancelled.
    """
    query = select(LoanApplication).where(
        LoanApplication.status.in_(("offered", "accepted")), LoanApplication.source == "app"
    )
    if customer_id is not None:
        query = query.where(LoanApplication.customer_id == customer_id)
    closed = 0
    for application in session.scalars(query.with_for_update()):
        if application.status == "offered" and offer_expired(now, application.decided_at):
            application.status = "expired"
        elif application.status == "accepted" and now >= receive_before(application.accepted_at):
            application.status = "cancelled"
        else:
            continue
        closed += 1
    session.flush()
    return closed


def waiting_reviews(
    session: Session, page: int = 1
) -> tuple[list[tuple[LoanApplication, PredictionRecord, User]], int]:
    """One page of the applications in manual review, the longest waiting first, each with its
    rough score and the customer's login; and how many are waiting."""
    query = (
        select(LoanApplication, PredictionRecord, User)
        .join(PredictionRecord, PredictionRecord.application_id == LoanApplication.id)
        .join(User, User.customer_id == LoanApplication.customer_id)
        .where(LoanApplication.status == "manual_review")
        .order_by(LoanApplication.applied_at, LoanApplication.id)
    )
    return page_of(session, query, page)


def open_loans(
    session: Session, customer_id: str | None = None, page: int = 1
) -> tuple[list[tuple[LoanApplication, User]], int]:
    """One page of the loans that still need something entered (running, or defaulted and not paid
    back), each with the customer's login; and how many there are."""
    query = (
        select(LoanApplication, User)
        .join(User, User.customer_id == LoanApplication.customer_id)
        .outerjoin(LoanOutcome, LoanOutcome.application_id == LoanApplication.id)
        .where(
            LoanApplication.source == "app",
            LoanApplication.status.in_(("running", "defaulted")),
            LoanOutcome.default_repaid_on.is_(None),
        )
        .order_by(LoanApplication.loan_start_date, LoanApplication.id)
    )
    if customer_id is not None:
        query = query.where(LoanApplication.customer_id == customer_id)
    return page_of(session, query, page)


def get_application(session: Session, application_id: int) -> LoanApplication:
    application = session.get(LoanApplication, application_id)
    if application is None:
        raise NotFoundError("This application does not exist")
    return application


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
    application = _get(session, application_id, "manual_review")
    if rating is not None and application.cibil_score is not None:
        raise InvalidInputError("The rating comes from the CIBIL score", field="rating")
    if rating is not None and rating not in INTEREST_RATES:
        raise InvalidInputError("Unknown rating", field="rating")

    if approve:
        if application.cibil_score is None:
            application.internal_credit_rating = rating or REVIEW_RATING_WITHOUT_CIBIL
            application.interest_rate = INTEREST_RATES[application.internal_credit_rating]
        application.offered_amount = _team_amount(application, amount)
        application.loan_percent_income = _share(application.offered_amount, application.income)
    application.status = "offered" if approve else "rejected"
    application.decided_at, application.reviewed_by = now, reviewer_id
    session.flush()
    return application


def record_outcome(
    session: Session,
    application_id: int,
    outcome: str,
    outcome_date: date,
    recorded_by: int,
    now: datetime,
) -> LoanOutcome:
    """The real end of a running loan: "repaid" or "defaulted" (more than 90 days late)."""
    application = _get(session, application_id, "running")
    if outcome not in ("repaid", "defaulted"):
        raise InvalidInputError("Must be repaid or defaulted", field="outcome")
    earliest = application.loan_start_date
    if outcome == "defaulted":
        earliest = first_possible_default(earliest)
    _check_day(outcome_date, earliest, now, "outcome_date")

    application.status = outcome
    result = LoanOutcome(
        application_id=application_id,
        source="app",
        outcome=outcome,
        outcome_date=outcome_date,
        recorded_by=recorded_by,
    )
    session.add(result)
    session.flush()
    return result


def record_default_repaid(
    session: Session, application_id: int, repaid_on: date, now: datetime
) -> LoanOutcome:
    """A default was paid back. It still counts as a default, but no longer blocks a new loan."""
    _get(session, application_id, "defaulted")
    result = session.get(LoanOutcome, application_id, with_for_update=True)
    if result.source == "csv" or result.default_repaid_on is not None:
        raise NotAllowedError("This default is not open")
    _check_day(repaid_on, result.outcome_date, now, "repaid_on")
    result.default_repaid_on = repaid_on
    session.flush()
    return result


def count_past_defaults(session: Session, profile: CustomerProfile) -> int:
    """The customer's own "Yes" (or Default = Y in the old dataset), plus every real default."""
    in_database = session.scalar(
        select(func.count())
        .select_from(LoanOutcome)
        .join(LoanApplication, LoanApplication.id == LoanOutcome.application_id)
        .where(
            LoanApplication.customer_id == profile.customer_id,
            LoanOutcome.outcome == "defaulted",
        )
    )
    return int(profile.defaulted_before) + in_database


def _check_may_apply(session: Session, customer_id: str, now: datetime) -> None:
    expire_offers(session, now, customer_id)
    own = (LoanApplication.customer_id == customer_id, LoanApplication.source == "app")

    open_status = session.scalar(
        select(LoanApplication.status).where(*own, LoanApplication.status.in_(OPEN_STATUSES))
    )
    if open_status == "running":
        raise NotAllowedError("Please repay your current loan first")
    if open_status is not None:
        raise NotAllowedError("You already have an open application")

    unpaid = session.scalar(
        select(LoanOutcome.application_id)
        .join(LoanApplication, LoanApplication.id == LoanOutcome.application_id)
        .where(*own, LoanOutcome.outcome == "defaulted", LoanOutcome.default_repaid_on.is_(None))
        .limit(1)
    )
    if unpaid is not None:
        raise NotAllowedError("Please pay back your old loan first")

    rejected_at = session.scalar(
        select(func.max(LoanApplication.decided_at)).where(
            *own, LoanApplication.status == "rejected"
        )
    )
    if rejected_at is not None and now < may_apply_again_at(rejected_at):
        day = day_in_india(may_apply_again_at(rejected_at))
        raise NotAllowedError(f"You can apply again on {day:%d-%m-%Y}")


def _first_accepted(
    predictor: Predictor, application: LoanApplication, amounts: list[float]
) -> tuple[float, Prediction]:
    """The largest amount the model accepts, or the largest amount tried if it accepts none."""
    first = None
    for amount in amounts:
        prediction = predictor.predict([_model_input(application, amount)])[0]
        if prediction.recommendation == "approve":
            return amount, prediction
        first = first or (amount, prediction)
    return first


def _team_amount(application: LoanApplication, amount: float | None) -> float:
    requested, income = application.requested_amount, application.income
    if amount is None:
        return min(requested, loan_limit(income, application.past_defaults))
    largest = min(
        requested,
        team_loan_limit(income, application.past_defaults, application.cibil_score),
    )
    if not 0 < amount <= largest:
        raise InvalidInputError(f"Must be more than 0 and at most {largest:,.0f}", field="amount")
    return amount


def _share(amount: float, income: float) -> float:
    return round(amount / income, 2)


def _model_input(application: LoanApplication, amount: float) -> dict:
    """The 11 model fields. The stand-in rating and history are used only for manual review."""
    rating = application.internal_credit_rating or INDICATIVE_RATING
    return {
        "Age": application.age,
        "Income": application.income,
        "Home_ownership": application.home_ownership,
        "Employment_length": application.employment_length,
        "Loan_intent": application.loan_intent,
        "internal_credit_rating": rating,
        "Loan_amount": amount,
        "Interest_rate": INTEREST_RATES[rating],
        "Loan_percent_income": _share(amount, application.income),
        "Default": "Y" if application.past_defaults else "N",
        "Credit_history_length": application.credit_history_length or INDICATIVE_CREDIT_HISTORY,
    }


def _get(session: Session, application_id: int, status: str) -> LoanApplication:
    """Load and lock an application, and refuse it unless it has the status this step needs."""
    application = session.get(
        LoanApplication, application_id, with_for_update=True, populate_existing=True
    )
    if application is None:
        raise NotFoundError("This application does not exist")
    if application.status != status:
        raise NotAllowedError(f"The application is {application.status}, not {status}")
    return application


def _check_day(day: date, earliest: date, now: datetime, field: str) -> None:
    if not earliest <= day <= day_in_india(now):
        raise InvalidInputError(f"Must be from {earliest:%d-%m-%Y} to today", field=field)
