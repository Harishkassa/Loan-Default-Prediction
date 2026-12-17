"""Apply for a loan, see the own applications, and answer an offer. Thin routes only."""
from fastapi import APIRouter
from sqlalchemy.orm import Session

from loan_default import applications
from loan_default.api.deps import ApplicationId, Customer, DatabaseSession, LoadedPredictor, Now
from loan_default.errors import NotFoundError
from loan_default.schemas import ApplicationResponse, LoanForm, OfferAnswer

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
    application = applications.apply_for_loan(session, predictor, user.customer_id, form, now)
    return ApplicationResponse.from_application(application)


@router.get("")
def my_applications(user: Customer, session: DatabaseSession, now: Now) -> list[ApplicationResponse]:
    """Newest first. A loan from the old dataset has no dates."""
    own = applications.customer_applications(session, user.customer_id, now)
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
    _check_own(session, application_id, user.customer_id)
    application = applications.answer_offer(session, application_id, form.accept, now)
    return ApplicationResponse.from_application(application)


@router.post("/{application_id}/receive")
def receive(
    application_id: ApplicationId, user: Customer, session: DatabaseSession, now: Now
) -> ApplicationResponse:
    """Take the money: the loan starts today. Too early is refused; too late = cancelled."""
    _check_own(session, application_id, user.customer_id)
    application = applications.receive_money(session, application_id, now)
    return ApplicationResponse.from_application(application)


@router.post("/{application_id}/cancel")
def cancel(
    application_id: ApplicationId, user: Customer, session: DatabaseSession
) -> ApplicationResponse:
    """Possible after accepting, until the money is received."""
    _check_own(session, application_id, user.customer_id)
    return ApplicationResponse.from_application(applications.cancel_loan(session, application_id))


def _check_own(session: Session, application_id: int, customer_id: str) -> None:
    if applications.get_application(session, application_id).customer_id != customer_id:
        # The same answer as for a missing one, so nobody can find out which numbers exist.
        raise NotFoundError("This application does not exist")
