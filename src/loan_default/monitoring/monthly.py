"""The monthly report: two separate checks, drift and approval rates by age group (Customer_Flow,
section 9).

It only informs. Nothing is changed, retrained or promoted because of it.
"""
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from loan_default.constants import INPUT_FIELDS
from loan_default.database.tables import LoanApplication
from loan_default.monitoring.drift import PSI_LIMIT, drift_limit, run_drift_report
from loan_default.services.loan_rules import INDIA, add_months, day_in_india
from loan_default.services.loans import model_input
from loan_default.training.evaluate import age_groups

# Our rules change these two, so they are compared with our own first months, not the old dataset:
# at least 3 months, and longer until there are MIN_APPLICATIONS.
OWN_COLUMNS = ("Interest_rate", "Loan_percent_income")
OWN_REFERENCE_MONTHS = 3

# For the month and for our own first months. Our check, on random months from the test rows where
# nothing had changed: some column still had a PSI of 0.2 or more in 28% of the months with 100
# applications, 2.3% with 150, and 0% with 200 and 300. 300 is on purpose (Customer_Flow, section 9).
MIN_APPLICATIONS = 300
MIN_IN_GROUP = 30  # an estimate, not tested
# Warn if a group is approved less than 80% as often as the most approved group (a common rule).
LOWEST_SHARE = 0.8


def monthly_report(session: Session, training: pd.DataFrame, month: date, folder: Path) -> dict:
    """Two separate checks, each with its own warnings: "drift" and "approval".

    Too few applications: only a "note". The page with the drift charts is saved in `folder`.
    `month` is the first day of the month.
    """
    current = applications_between(session, month, add_months(month, 1))
    summary = {"month": f"{month:%Y-%m}", "applications": len(current)}
    if len(current) < MIN_APPLICATIONS:
        note = f"Nothing can be judged with fewer than {MIN_APPLICATIONS} applications"
        return {**summary, "note": note}
    return {
        **summary,
        "drift": drift_check(session, training, current, month, folder / "drift.html"),
        "approval": approval_check(current),
    }


def drift_check(
    session: Session, training: pd.DataFrame, current: pd.DataFrame, month: date, page: Path
) -> dict:
    """Do the applicants still look like the ones the model learned from?"""
    reference, not_judged = _reference(session, training, month)
    columns = [c for c in INPUT_FIELDS if c not in not_judged]
    results = run_drift_report(reference, current[columns], page)
    return {
        "columns": results,
        "limit": drift_limit(len(columns)),
        "psi_limit": PSI_LIMIT,
        "not_judged_yet": list(not_judged),
        "warnings": [
            f"{column} has changed: look for the cause first"
            for column, result in results.items() if result["drifted"]
        ],
    }


def approval_check(applications: pd.DataFrame) -> dict:
    """Does every age group get offers about as often as the most approved group?

    Not the fairness check of a new model (training/evaluate.py): the real results are not known yet.
    """
    groups = approval_rates(applications)
    best = max((g["rate"] for g in groups.values() if g["decided"] >= MIN_IN_GROUP), default=0)
    warnings = []
    for name, group in groups.items():
        if group["decided"] < MIN_IN_GROUP:
            group["status"] = "too few"
        elif group["rate"] < LOWEST_SHARE * best:
            group["status"] = "warning"
            warnings.append(
                f"Age {name}: {group['rate']:.0%} approved, against {best:.0%} in the best group"
            )
        else:
            group["status"] = "ok"
    return {
        "groups": groups,
        "best": best,
        "lowest_share": LOWEST_SHARE,
        "lowest_allowed": round(LOWEST_SHARE * best, 4),
        "warnings": warnings,
    }


def applications_between(session: Session, start: date, end: date) -> pd.DataFrame:
    """All applications from the app in [start, end), also rejected ones, with the amount that was asked for.

    Loan_percent_income is that of the amount offered or tried. A rating without a CIBIL score stays
    blank, unless the team gave one.
    """
    rows = session.scalars(
        select(LoanApplication).where(
            LoanApplication.source == "app",
            LoanApplication.applied_at >= _midnight(start),
            LoanApplication.applied_at < _midnight(end),
        )
    )
    data = [
        {
            **model_input(a, a.requested_amount),
            "internal_credit_rating": a.internal_credit_rating,
            "Interest_rate": a.interest_rate,
            "Loan_percent_income": a.loan_percent_income,
            "Credit_history_length": a.credit_history_length,
            "status": a.status,
        }
        for a in rows
    ]
    return pd.DataFrame(data, columns=[*INPUT_FIELDS, "status"])


def approval_rates(applications: pd.DataFrame) -> dict[str, dict]:
    """For each age group: how many were decided, and the share that got an offer."""
    decided = applications[applications["status"] != "manual_review"]
    approved = (decided["status"] != "rejected").groupby(age_groups(decided["Age"]))
    return {
        group: {"decided": int(count), "rate": round(float(rate), 4)}
        for group, count, rate in approved.agg(["size", "mean"]).itertuples()
    }


def _reference(
    session: Session, training: pd.DataFrame, month: date
) -> tuple[pd.DataFrame, tuple[str, ...]]:
    """What the month is compared with, and the columns that can't be judged yet."""
    first = session.scalar(
        select(func.min(LoanApplication.applied_at)).where(LoanApplication.source == "app")
    )
    start = day_in_india(first)
    others = training.drop(columns=list(OWN_COLUMNS)).reset_index(drop=True)
    end = add_months(start, OWN_REFERENCE_MONTHS)
    while end <= month:
        own = applications_between(session, start, end)[list(OWN_COLUMNS)]
        if len(own) >= MIN_APPLICATIONS:
            return pd.concat([others, own], axis=1), ()  # the shorter part is filled with blanks
        end = add_months(end, 1)
    return others, OWN_COLUMNS


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), INDIA)
