"""The answers of the API: what each kind of user may see."""
from datetime import date, datetime, timedelta
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field

from loan_default.constants import (
    DEFAULT_AFTER_DAYS_LATE,
    INTEREST_RATES,
    LOAN_LIMIT_PERCENT,
    MAX_CIBIL,
    MAX_PASSWORD,
    MIN_APPLICANT_AGE,
    MIN_CIBIL,
    MIN_PASSWORD,
    MONEY_READY_AFTER_DAYS,
    OFFER_VALID_DAYS,
    REVIEW_RATING_WITHOUT_CIBIL,
    TENURES,
    WAIT_AFTER_REJECTION_DAYS,
)
from loan_default.database.paging import PAGE_SIZE
from loan_default.database.tables import HistoryEntry, LoanApplication, PredictionRecord, User
from loan_default.services.email_codes import CODE_VALID_FOR
from loan_default.services.loan_rules import (
    add_months,
    first_possible_default,
    largest_offer,
    may_apply_again_at,
    money_ready_at,
    normal_offer,
    offer_ends_at,
    receive_before,
    review_reasons,
)


class RulesResponse(BaseModel):
    """The numbers the web page shows, so they are typed only once: in constants.py."""

    min_age: int = MIN_APPLICANT_AGE
    min_password: int = MIN_PASSWORD
    max_password: int = MAX_PASSWORD
    min_cibil: int = MIN_CIBIL
    max_cibil: int = MAX_CIBIL
    tenures: list[int] = list(TENURES)
    interest_rates: dict[str, float] = INTEREST_RATES
    loan_limit_percent: int = LOAN_LIMIT_PERCENT[0]
    offer_valid_days: int = OFFER_VALID_DAYS
    money_ready_after_days: int = MONEY_READY_AFTER_DAYS
    wait_after_rejection_days: int = WAIT_AFTER_REJECTION_DAYS
    default_after_days_late: int = DEFAULT_AFTER_DAYS_LATE
    review_rating_without_cibil: str = REVIEW_RATING_WITHOUT_CIBIL
    code_valid_minutes: int = CODE_VALID_FOR // timedelta(minutes=1)
    page_size: int = PAGE_SIZE


class MessageResponse(BaseModel):
    message: str


class TokenResponse(BaseModel):
    access_token: str
    session_id: int = Field(description="Needed for POST /session/refresh.")
    token_type: Literal["bearer"] = "bearer"  # noqa: S105


class HistoryResponse(BaseModel):
    happened_at: datetime
    who: str | None  # blank = a script on the server
    action: str
    subject: str
    details: str | None

    @classmethod
    def from_entry(cls, entry: HistoryEntry, email: str | None) -> "HistoryResponse":
        return cls(
            happened_at=entry.happened_at, who=email, action=entry.action,
            subject=entry.subject, details=entry.details,
        )


class AccountResponse(BaseModel):
    """A login, without its password hash."""

    model_config = ConfigDict(from_attributes=True)

    email: str
    phone: str | None
    role: str
    customer_id: str | None
    active: bool


class ProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    customer_id: str
    version: int
    date_of_birth: date | None
    home_ownership: str
    employment_length: float | None
    income: float
    first_credit_year: int | None
    never_had_credit: bool
    defaulted_before: bool


class ApplicationResponse(BaseModel):
    """What the customer may see. The model's score is for the team only."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    loan_intent: str
    tenure_months: int | None
    cibil_score: int | None
    internal_credit_rating: str | None
    interest_rate: float | None
    requested_amount: float
    offered_amount: float | None
    applied_at: datetime | None
    decided_at: datetime | None
    loan_start_date: date | None
    offer_ends_at: datetime | None = None  # only while the offer waits for an answer
    may_apply_again_at: datetime | None = None  # only after a rejection
    money_ready_at: datetime | None = None  # these two only while the money is not received
    receive_before: datetime | None = None

    @classmethod
    def from_application(cls, application: LoanApplication) -> Self:
        response = cls.model_validate(application)
        if application.status == "offered":
            response.offer_ends_at = offer_ends_at(application.decided_at)
        elif application.status == "rejected":
            response.may_apply_again_at = may_apply_again_at(application.decided_at)
        elif application.status == "accepted":
            response.money_ready_at = money_ready_at(application.accepted_at)
            response.receive_before = receive_before(application.accepted_at)
        return response


class TeamApplicationResponse(ApplicationResponse):
    customer_id: str


class ReviewResponse(TeamApplicationResponse):
    """Everything the team needs to decide, and to ask the customer for papers."""

    email: str = ""
    phone: str = ""
    age: int
    income: float
    home_ownership: str
    employment_length: float
    credit_history_length: int
    past_defaults: int
    reasons: list[str] = []
    normal_amount: float = 0
    largest_amount: float = 0
    rough_score: float = Field(
        default=0, description="The model's score for the normal amount. It must not decide alone."
    )
    threshold: float = 0

    @classmethod
    def from_review(
        cls, application: LoanApplication, prediction: PredictionRecord, customer: User
    ) -> "ReviewResponse":
        response = cls.from_application(application)
        response.email, response.phone = customer.email, customer.phone
        requested, income = application.requested_amount, application.income
        cibil, defaults = application.cibil_score, application.past_defaults
        response.reasons = review_reasons(income, application.credit_history_length, cibil)
        response.normal_amount = normal_offer(requested, income, defaults)
        response.largest_amount = largest_offer(requested, income, defaults, cibil)
        response.rough_score, response.threshold = prediction.score, prediction.threshold
        return response


class OpenLoanResponse(TeamApplicationResponse):
    email: str = ""
    phone: str = ""
    planned_end_date: date | None = None
    earliest_default_date: date | None = None

    @classmethod
    def from_loan(cls, application: LoanApplication, customer: User) -> "OpenLoanResponse":
        response = cls.from_application(application)
        response.email, response.phone = customer.email, customer.phone
        start = application.loan_start_date
        response.planned_end_date = add_months(start, application.tenure_months)
        response.earliest_default_date = first_possible_default(start)
        return response


class PredictResponse(BaseModel):
    score: float = Field(ge=0, le=1, description="Risk ranking, not a true probability.")
    recommendation: Literal["approve", "reject"]
    model_version: str
    threshold: float


class BatchResponse(BaseModel):
    results: list[PredictResponse]


class HealthResponse(BaseModel):
    status: Literal["ok"]
    model_version: str
