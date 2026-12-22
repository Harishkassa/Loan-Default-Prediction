"""The customer's steps of a loan: apply, answer the offer, receive the money or cancel.

Every function works inside the caller's session and never commits: the caller commits, so a
step is saved completely or not at all. Who may call what (customer, team) is checked by the
API, not here. `now` must carry a time zone. The team's steps are in reviews.py.
"""
from datetime import datetime

from sqlalchemy.orm import Session

from loan_default.constants import INDICATIVE_CREDIT_HISTORY, INDICATIVE_RATING, INTEREST_RATES
from loan_default.database.applications import (
    applications_of,
    count_defaults,
    get_application,
    has_unpaid_default,
    last_rejection,
    lock_application,
    lock_unanswered,
    open_status,
)
from loan_default.database.customers import latest_profile, lock_customer, save_next_version
from loan_default.database.tables import CustomerProfile, LoanApplication, PredictionRecord
from loan_default.errors import NotAllowedError, NotFoundError
from loan_default.ml.predictor import Prediction, Predictor
from loan_default.schemas import LoanForm
from loan_default.services.loan_rules import (
    INDIA,
    amounts_to_try,
    applicant_age,
    check_employment,
    credit_history_years,
    day_in_india,
    may_apply_again_at,
    money_ready_at,
    offer_expired,
    rating_from_cibil,
    receive_before,
    review_reasons,
)

# Why a step is refused, by the status the application has now. Mostly a second click, a second
# tab or a second reviewer. The customer and the team both see these.
REFUSALS = {
    "manual_review": "The team is still checking this application",
    "offered": "There is already an offer for this application",
    "rejected": "This application was already rejected",
    "declined": "This offer was already declined",
    "expired": "This offer has expired",
    "accepted": "This offer was already accepted",
    "cancelled": "This loan was already cancelled",
    "running": "The money was already received and the loan is running",
    "repaid": "This loan was already repaid",
    "defaulted": "This loan is already marked as defaulted",
}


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
    application = _new_application(profile, form, age, credit_history, past_defaults, now)
    amounts = amounts_to_try(form.loan_amount, form.income, past_defaults)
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
    application.loan_percent_income = income_share(amount, form.income)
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
    application = application_in(session, application_id, "offered")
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
    application = application_in(session, application_id, "accepted")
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
    application = application_in(session, application_id, "accepted")
    application.status = "cancelled"
    session.flush()
    return application


def customer_applications(
    session: Session, customer_id: str, now: datetime
) -> list[LoanApplication]:
    """All applications of one customer, newest first, with old offers already expired."""
    expire_offers(session, now, customer_id)
    return applications_of(session, customer_id)


def expire_offers(session: Session, now: datetime, customer_id: str | None = None) -> int:
    """Close what the customer left unanswered. Returns how many.

    An offer becomes expired after 7 days; a loan whose money was not received in time becomes
    cancelled.
    """
    closed = 0
    for application in lock_unanswered(session, customer_id):
        if application.status == "offered" and offer_expired(now, application.decided_at):
            application.status = "expired"
        elif application.status == "accepted" and now >= receive_before(application.accepted_at):
            application.status = "cancelled"
        else:
            continue
        closed += 1
    session.flush()
    return closed


def check_owner(session: Session, application_id: int, customer_id: str) -> None:
    if get_application(session, application_id).customer_id != customer_id:
        # The same answer as for a missing one, so nobody can find out which numbers exist.
        raise NotFoundError("This application does not exist")


def application_in(session: Session, application_id: int, status: str) -> LoanApplication:
    """Lock an application, and refuse it unless it has the status this step needs.

    Of two requests at the same moment the second waits until the first is saved, and is then
    refused because the status has moved on.
    """
    application = lock_application(session, application_id)
    if application.status != status:
        raise NotAllowedError(REFUSALS[application.status])
    return application


def count_past_defaults(session: Session, profile: CustomerProfile) -> int:
    """The customer's own "Yes" (or Default = Y in the old dataset), plus every real default."""
    return int(profile.defaulted_before) + count_defaults(session, profile.customer_id)


def model_input(application: LoanApplication, amount: float) -> dict:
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
        "Loan_percent_income": income_share(amount, application.income),
        "Default": "Y" if application.past_defaults else "N",
        "Credit_history_length": application.credit_history_length or INDICATIVE_CREDIT_HISTORY,
    }


def income_share(amount: float, income: float) -> float:
    return round(amount / income, 2)


def _new_application(
    profile: CustomerProfile,
    form: LoanForm,
    age: int,
    credit_history: int,
    past_defaults: int,
    now: datetime,
) -> LoanApplication:
    """A copy of the details used. It has no status yet and is not saved yet."""
    rating = rating_from_cibil(form.cibil_score) if form.cibil_score is not None else None
    return LoanApplication(
        customer_id=profile.customer_id,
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


def _check_may_apply(session: Session, customer_id: str, now: datetime) -> None:
    expire_offers(session, now, customer_id)
    status = open_status(session, customer_id)
    if status == "running":
        raise NotAllowedError("Please repay your current loan first")
    if status is not None:
        raise NotAllowedError("You already have an open application")
    if has_unpaid_default(session, customer_id):
        raise NotAllowedError("Please pay back your old loan first")

    rejected_at = last_rejection(session, customer_id)
    if rejected_at is not None and now < may_apply_again_at(rejected_at):
        day = day_in_india(may_apply_again_at(rejected_at))
        raise NotAllowedError(f"You can apply again on {day:%d-%m-%Y}")


def _first_accepted(
    predictor: Predictor, application: LoanApplication, amounts: list[float]
) -> tuple[float, Prediction]:
    """The largest amount the model accepts, or the largest amount tried if it accepts none."""
    first = None
    for amount in amounts:
        prediction = predictor.predict([model_input(application, amount)])[0]
        if prediction.recommendation == "approve":
            return amount, prediction
        first = first or (amount, prediction)
    return first
