"""Read a long list one page at a time."""
from sqlalchemy import Select, func
from sqlalchemy.orm import Session

PAGE_SIZE = 20


def page_of(session: Session, query: Select, page: int) -> tuple[list[tuple], int]:
    """The rows of this page (the first is 1) and the number of rows on all pages."""
    total = session.scalar(
        query.with_only_columns(func.count(), maintain_column_froms=True).order_by(None)
    )
    rows = session.execute(query.limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE))
    return [tuple(row) for row in rows], total
