"""Who changed what, and when: the decisions and corrections that can't be undone.

Rows are only added. Passwords and codes never go in here.
"""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from loan_default.database.paging import page_of
from loan_default.database.tables import HistoryEntry, User


def record(
    session: Session,
    user_id: int | None,
    action: str,
    subject: str,
    now: datetime,
    details: str | None = None,
) -> None:
    """Saved together with the change itself, or not at all. No user = a script did it."""
    session.add(
        HistoryEntry(
            user_id=user_id, action=action, subject=subject, details=details, happened_at=now
        )
    )
    session.flush()


def read_history(session: Session, page: int) -> tuple[list[tuple[HistoryEntry, str | None]], int]:
    """One page, newest first, each with the email of who did it; and how many there are."""
    query = (
        select(HistoryEntry, User.email)
        .outerjoin(User, User.id == HistoryEntry.user_id)
        .order_by(HistoryEntry.id.desc())
    )
    return page_of(session, query, page)
