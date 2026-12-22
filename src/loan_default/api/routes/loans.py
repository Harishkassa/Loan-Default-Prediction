"""Apply for a loan, see the own applications, and answer an offer. Thin routes only."""
from fastapi import APIRouter

from loan_default.api.deps import ApplicationId, Customer, DatabaseSession, LoadedPredictor, Now
from loan_default.api.responses import ApplicationResponse
from loan_default.schemas import LoanForm, OfferAnswer
from loan_default.services import loans

router = APIRouter(prefix="/applications", tags=["customer"])


@router.post("", status_code=201)
def apply(
    form: LoanForm,
    user: Customer,
    session: DatabaseSession,
    predictor: LoadedPredictor,
    now: Now,
) -> ApplicationResponse:
    """The answer says at once: offered, rejected or manual_review."""
    application = loans.apply_for_loan(session, predictor, user.customer_id, form, now)
    return ApplicationResponse.from_application(application)


@router.get("")
def my_applications(user: Customer, session: DatabaseSession, now: Now) -> list[ApplicationResponse]:
    """Newest first. A loan from the old dataset has no dates."""
    own = loans.customer_applications(session, user.customer_id, now)
    return [ApplicationResponse.from_application(application) for application in own]


@router.post("/{application_id}/answer")
def answer(
    application_id: ApplicationId,
    form: OfferAnswer,
    user: Customer,
    session: DatabaseSession,
    now: Now,
) -> ApplicationResponse:
    """Yes = accepted; the money is ready 2 days later. After 7 days the offer is expired."""
    loans.check_owner(session, application_id, user.customer_id)
    application = loans.answer_offer(session, application_id, form.accept, now)
    return ApplicationResponse.from_application(application)


@router.post("/{application_id}/receive")
def receive(
    application_id: ApplicationId, user: Customer, session: DatabaseSession, now: Now
) -> ApplicationResponse:
    """Take the money: the loan starts today. Too early is refused; too late = cancelled."""
    loans.check_owner(session, application_id, user.customer_id)
    application = loans.receive_money(session, application_id, now)
    return ApplicationResponse.from_application(application)


@router.post("/{application_id}/cancel")
def cancel(
    application_id: ApplicationId, user: Customer, session: DatabaseSession
) -> ApplicationResponse:
    """Possible after accepting, until the money is received."""
    loans.check_owner(session, application_id, user.customer_id)
    return ApplicationResponse.from_application(loans.cancel_loan(session, application_id))
