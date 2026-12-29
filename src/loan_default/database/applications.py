"""Find loan applications. Only queries: the rules are in services/."""
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from loan_default.database.paging import page_of
from loan_default.database.tables import (
    OPEN_STATUSES,
    LoanApplication,
    LoanOutcome,
    PredictionRecord,
    User,
)
from loan_default.errors import NotFoundError


def get_application(session: Session, application_id: int) -> LoanApplication:
    application = session.get(LoanApplication, application_id)
    if application is None:
        raise NotFoundError("This application does not exist")
    return application


def lock_application(session: Session, application_id: int) -> LoanApplication:
    """The newest state of it. A second request waits here until the first is saved."""
    application = session.get(
        LoanApplication, application_id, with_for_update=True, populate_existing=True
    )
    if application is None:
        raise NotFoundError("This application does not exist")
    return application


def applications_of(session: Session, customer_id: str) -> list[LoanApplication]:
    """All of one customer, newest first."""
    return list(
        session.scalars(
            select(LoanApplication)
            .where(LoanApplication.customer_id == customer_id)
            .order_by(LoanApplication.id.desc())
        )
    )


def lock_unanswered(session: Session, customer_id: str | None = None) -> list[LoanApplication]:
    """The offers without an answer and the accepted loans whose money was not received."""
    query = select(LoanApplication).where(
        LoanApplication.status.in_(("offered", "accepted")), LoanApplication.source == "app"
    )
    if customer_id is not None:
        query = query.where(LoanApplication.customer_id == customer_id)
    return list(session.scalars(query.with_for_update()))


def open_status(session: Session, customer_id: str) -> str | None:
    """The status of the customer's open application, if there is one."""
    return session.scalar(
        select(LoanApplication.status).where(
            *_own(customer_id), LoanApplication.status.in_(OPEN_STATUSES)
        )
    )


def has_unpaid_default(session: Session, customer_id: str) -> bool:
    unpaid = session.scalar(
        select(LoanOutcome.application_id)
        .join(LoanApplication, LoanApplication.id == LoanOutcome.application_id)
        .where(
            *_own(customer_id),
            LoanOutcome.outcome == "defaulted",
            LoanOutcome.default_repaid_on.is_(None),
        )
        .limit(1)
    )
    return unpaid is not None


def last_rejection(session: Session, customer_id: str) -> datetime | None:
    return session.scalar(
        select(func.max(LoanApplication.decided_at)).where(
            *_own(customer_id), LoanApplication.status == "rejected"
        )
    )


def count_defaults(session: Session, customer_id: str) -> int:
    """Every loan that defaulted, also from the old dataset and also if it was paid back later."""
    return session.scalar(
        select(func.count())
        .select_from(LoanOutcome)
        .join(LoanApplication, LoanApplication.id == LoanOutcome.application_id)
        .where(LoanApplication.customer_id == customer_id, LoanOutcome.outcome == "defaulted")
    )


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


def _own(customer_id: str) -> tuple:
    """Only applications made in our app, not the loan from the old dataset."""
    return LoanApplication.customer_id == customer_id, LoanApplication.source == "app"
