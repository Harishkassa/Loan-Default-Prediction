"""Our own loans with a known result, as rows for training (Customer_Flow, section 9)."""
from datetime import date

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from loan_default.constants import INPUT_FIELDS, TARGET
from loan_default.database.tables import LoanApplication, LoanOutcome
from loan_default.services.loan_rules import add_months
from loan_default.services.loans import model_input


def finished_loans(session: Session, today: date, after_months: int) -> pd.DataFrame:
    """Loans from the app that started at least `after_months` ago, the oldest first.

    Loan_status is 1 for every loan that defaulted (more than 90 days late), even if it was paid
    back later. Repaid loans, and running ones without a default, are 0. Rejected applications and
    the old dataset's loans are not in it.
    """
    rows = session.execute(
        select(LoanApplication, LoanOutcome.outcome)
        .outerjoin(LoanOutcome, LoanOutcome.application_id == LoanApplication.id)
        .where(
            LoanApplication.source == "app",
            LoanApplication.status.in_(("running", "repaid", "defaulted")),
            LoanApplication.loan_start_date <= add_months(today, -after_months),
        )
        .order_by(LoanApplication.loan_start_date, LoanApplication.id)
    )
    data = [
        {**model_input(loan, loan.offered_amount), TARGET: int(outcome == "defaulted")}
        for loan, outcome in rows
    ]
    return pd.DataFrame(data, columns=[*INPUT_FIELDS, TARGET])
