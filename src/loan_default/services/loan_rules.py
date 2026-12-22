"""The loan rules as plain calculations, without a database or a model.

Agreed rules: docs/Loan_Default_Customer_Flow.md, section 3. The numbers are in constants.py.
"""
import calendar
import math
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from loan_default.constants import (
    CIBIL_BANDS,
    DEFAULT_AFTER_DAYS_LATE,
    HIGHER_LIMIT_FROM_CIBIL,
    HIGHER_LIMIT_PERCENT,
    LOAN_LIMIT_PERCENT,
    MAX_APPLICANT_AGE,
    MIN_APPLICANT_AGE,
    MIN_WORK_START_AGE,
    MONEY_READY_AFTER_DAYS,
    OFFER_VALID_DAYS,
    RECEIVE_WITHIN_DAYS,
    REVIEW_FROM_INCOME,
    SMALLER_LOAN_PERCENTS,
    WAIT_AFTER_REJECTION_DAYS,
)
from loan_default.errors import InvalidInputError

INDIA = ZoneInfo("Asia/Kolkata")


def day_in_india(moment: datetime) -> date:
    """The customer's calendar day. `moment` must carry a time zone."""
    if moment.tzinfo is None:
        raise ValueError("The time has no time zone")
    return moment.astimezone(INDIA).date()


def age_on(day: date, date_of_birth: date) -> int:
    birthday_passed = (day.month, day.day) >= (date_of_birth.month, date_of_birth.day)
    return day.year - date_of_birth.year - (not birthday_passed)


def applicant_age(day: date, date_of_birth: date | None) -> int:
    """The age to use, or InvalidInputError if the customer cannot apply with it."""
    if date_of_birth is None:
        raise InvalidInputError("Please enter your date of birth", field="date_of_birth")
    age = age_on(day, date_of_birth)
    if not MIN_APPLICANT_AGE <= age <= MAX_APPLICANT_AGE:
        raise InvalidInputError(
            f"Age must be {MIN_APPLICANT_AGE} to {MAX_APPLICANT_AGE}", field="date_of_birth"
        )
    return age


def check_employment(employment_length: float, age: int) -> None:
    if employment_length > age - MIN_WORK_START_AGE:
        raise InvalidInputError(
            f"Can't be more than Age minus {MIN_WORK_START_AGE}", field="employment_length"
        )


def credit_history_years(
    day: date, date_of_birth: date, first_credit_year: int | None, never_had_credit: bool
) -> int:
    """Years since the first loan or card; 0 if it was this year or there never was one."""
    if never_had_credit:
        return 0
    if first_credit_year is None:
        raise InvalidInputError(
            "Year of first loan or card is required", field="first_credit_year"
        )
    if not date_of_birth.year <= first_credit_year <= day.year:
        raise InvalidInputError("This year is not possible", field="first_credit_year")
    return day.year - first_credit_year


def rating_from_cibil(cibil_score: int) -> str:
    return next(rating for lowest, rating in CIBIL_BANDS if cibil_score >= lowest)


def loan_limit(income: float, past_defaults: int) -> int:
    """The largest loan in whole rupees, rounded down; 0 means no loan."""
    return _share_of_income(income, LOAN_LIMIT_PERCENT.get(past_defaults, 0))


def team_loan_limit(income: float, past_defaults: int, cibil_score: int | None) -> int:
    """The largest loan the team may approve. Never offered without a person choosing it."""
    if (
        income >= REVIEW_FROM_INCOME
        and past_defaults == 0
        and cibil_score is not None
        and cibil_score >= HIGHER_LIMIT_FROM_CIBIL
    ):
        return _share_of_income(income, HIGHER_LIMIT_PERCENT)
    return loan_limit(income, past_defaults)


def normal_offer(requested: float, income: float, past_defaults: int) -> float:
    """The request, cut to the normal limit."""
    return min(requested, loan_limit(income, past_defaults))


def largest_offer(
    requested: float, income: float, past_defaults: int, cibil_score: int | None
) -> float:
    """The request, cut to what the team may approve."""
    return min(requested, team_loan_limit(income, past_defaults, cibil_score))


def review_reasons(income: float, credit_history: int, cibil_score: int | None) -> list[str]:
    """Why the team must decide instead of the model. Empty = the model decides."""
    reasons = {
        "no CIBIL score": cibil_score is None,
        "no credit history": credit_history == 0,
        "high income": income >= REVIEW_FROM_INCOME,
    }
    return [reason for reason, applies in reasons.items() if applies]


def amounts_to_try(requested: float, income: float, past_defaults: int) -> list[float]:
    """The amounts to score, largest first; the first one the model accepts is offered.

    Starts with the request, cut to the limit, and goes down to 10% of income. Empty = no loan.
    """
    largest = normal_offer(requested, income, past_defaults)
    smaller = [_share_of_income(income, percent) for percent in SMALLER_LOAN_PERCENTS]
    return [amount for amount in (largest, *(s for s in smaller if s < largest)) if amount > 0]


def _share_of_income(income: float, percent: int) -> int:
    return math.floor(round(income * percent / 100, 2))


def offer_ends_at(decided_at: datetime) -> datetime:
    return decided_at + timedelta(days=OFFER_VALID_DAYS)


def offer_expired(now: datetime, decided_at: datetime) -> bool:
    return now >= offer_ends_at(decided_at)


def money_ready_at(accepted_at: datetime) -> datetime:
    """From this moment the customer can receive the money. It is exactly 48 hours."""
    return accepted_at + timedelta(days=MONEY_READY_AFTER_DAYS)


def receive_before(accepted_at: datetime) -> datetime:
    return money_ready_at(accepted_at) + timedelta(days=RECEIVE_WITHIN_DAYS)


def may_apply_again_at(rejected_at: datetime) -> datetime:
    return rejected_at + timedelta(days=WAIT_AFTER_REJECTION_DAYS)


def add_months(day: date, months: int) -> date:
    """The same day some months later; 31 January plus one month is the last day of February."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def first_possible_default(loan_start_date: date) -> date:
    """The first instalment is due after one month; a default is more than 90 days after that."""
    return add_months(loan_start_date, 1) + timedelta(days=DEFAULT_AFTER_DAYS_LATE + 1)
