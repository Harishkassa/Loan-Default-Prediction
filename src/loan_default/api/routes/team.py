"""The team's work: decide manual reviews and enter what really happened to a loan. Thin routes."""
from fastapi import APIRouter, Response

from loan_default.api.deps import ApplicationId, DatabaseSession, Now, PageNumber, Team
from loan_default.api.responses import OpenLoanResponse, ReviewResponse, TeamApplicationResponse
from loan_default.database import applications
from loan_default.schemas import DefaultRepaidForm, OutcomeForm, ReviewForm
from loan_default.services import reviews

router = APIRouter(tags=["team"])


@router.get("/reviews")
def waiting_reviews(
    user: Team, session: DatabaseSession, response: Response, page: PageNumber = 1
) -> list[ReviewResponse]:
    """Applications waiting for a decision, the longest waiting first."""
    rows, total = applications.waiting_reviews(session, page)
    response.headers["X-Total-Count"] = str(total)
    return [
        ReviewResponse.from_review(application, prediction, customer)
        for application, prediction, customer in rows
    ]


@router.post("/reviews/{application_id}")
def decide_review(
    application_id: ApplicationId,
    form: ReviewForm,
    user: Team,
    session: DatabaseSession,
    now: Now,
) -> TeamApplicationResponse:
    """Approve makes an offer that the customer can accept for 7 days."""
    application = reviews.review_application(
        session, application_id, user.id, form.approve, now, form.rating, form.amount
    )
    return TeamApplicationResponse.from_application(application)


@router.get("/loans")
def open_loans(
    user: Team,
    session: DatabaseSession,
    response: Response,
    customer_id: str | None = None,
    page: PageNumber = 1,
) -> list[OpenLoanResponse]:
    """Running loans and defaults not paid back yet, oldest first."""
    customer_id = customer_id.strip().upper() if customer_id else None
    rows, total = applications.open_loans(session, customer_id, page)
    response.headers["X-Total-Count"] = str(total)
    return [
        OpenLoanResponse.from_loan(application, customer)
        for application, customer in rows
    ]


@router.post("/loans/{application_id}/outcome", status_code=201)
def enter_outcome(
    application_id: ApplicationId,
    form: OutcomeForm,
    user: Team,
    session: DatabaseSession,
    now: Now,
) -> TeamApplicationResponse:
    """Repaid, or defaulted (an instalment more than 90 days late). This cannot be undone."""
    application = reviews.record_outcome(
        session, application_id, form.outcome, form.outcome_date, user.id, now
    )
    return TeamApplicationResponse.from_application(application)


@router.post("/loans/{application_id}/default-repaid", status_code=201)
def enter_default_repaid(
    application_id: ApplicationId,
    form: DefaultRepaidForm,
    user: Team,
    session: DatabaseSession,
    now: Now,
) -> TeamApplicationResponse:
    """The customer paid a default back, so they may apply again. It still counts as a default."""
    application = reviews.record_default_repaid(
        session, application_id, form.repaid_on, user.id, now
    )
    return TeamApplicationResponse.from_application(application)
