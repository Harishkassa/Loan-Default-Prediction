"""Pydantic request and response models for the API."""
import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StrictBool,
    ValidationInfo,
    field_validator,
    model_validator,
)

from loan_default.constants import (
    MAX_APPLICANT_AGE,
    MAX_BATCH_SIZE,
    MAX_CIBIL,
    MIN_APPLICANT_AGE,
    MIN_CIBIL,
    MIN_WORK_START_AGE,
    CreditRating,
    DefaultFlag,
    HomeOwnership,
    LoanIntent,
    Tenure,
)
from loan_default.database.tables import HistoryEntry, LoanApplication, PredictionRecord, User
from loan_default.loan_rules import (
    add_months,
    first_possible_default,
    loan_limit,
    may_apply_again_at,
    money_ready_at,
    offer_ends_at,
    receive_before,
    review_reasons,
    team_loan_limit,
)


def _rounded(value: float) -> float:
    value = round(value, 2)
    if value <= 0:
        raise ValueError("is too small")
    return value


def _indian_mobile(value: str) -> str:
    digits = re.sub(r"[\s-]", "", value)
    digits = re.sub(r"^(\+91|0)", "", digits)
    if not re.fullmatch(r"[6-9][0-9]{9}", digits):
        raise ValueError("must be a 10-digit Indian mobile number")
    return digits


Money = Annotated[float, Field(gt=0, le=1e9), AfterValidator(_rounded)]
JobYears = Annotated[
    float, Field(ge=0, le=MAX_APPLICANT_AGE), AfterValidator(lambda years: round(years, 1))
]
Email = Annotated[EmailStr, AfterValidator(str.lower)]
Phone = Annotated[str, AfterValidator(_indian_mobile)]
Password = Annotated[SecretStr, Field(min_length=8, max_length=128)]


class Applicant(BaseModel):
    """One applicant, as received. Blank (null or left out) is allowed only where marked."""

    # Unknown fields are refused: a misspelled optional field would otherwise count as blank.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    Age: int = Field(ge=MIN_APPLICANT_AGE, le=MAX_APPLICANT_AGE)
    Income: float = Field(gt=0)
    Home_ownership: HomeOwnership
    Employment_length: float | None = Field(default=None, ge=0)
    Loan_intent: LoanIntent
    internal_credit_rating: CreditRating
    Loan_amount: float = Field(gt=0)
    Interest_rate: float | None = Field(default=None, ge=0)
    Loan_percent_income: float | None = Field(
        default=None,
        ge=0,
        description="Used as supplied. If blank, calculated as Loan_amount / Income (2 decimals).",
    )
    Default: DefaultFlag
    Credit_history_length: int = Field(gt=0)
    loan_reference: str | None = Field(
        default=None,
        description="Used to match the real outcome later. Never a name or phone number.",
    )

    @field_validator("Employment_length")
    @classmethod
    def employment_fits_age(cls, value: float | None, info: ValidationInfo) -> float | None:
        age = info.data.get("Age")  # absent when Age itself was refused
        if value is not None and age is not None and value > age - MIN_WORK_START_AGE:
            raise ValueError(f"can't be more than Age minus {MIN_WORK_START_AGE}")
        return value


class LoanForm(BaseModel):
    """What a customer fills in for each loan. Everything else comes from their profile."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    loan_amount: Money
    loan_intent: LoanIntent
    tenure_months: Tenure
    income: Money = Field(description="Yearly, confirmed for every loan.")
    employment_length: JobYears = Field(description="Years; 0 if none.")
    cibil_score: int | None = Field(default=None, ge=MIN_CIBIL, le=MAX_CIBIL)
    no_cibil_score: bool = Field(default=False, description="The customer has none.")

    @model_validator(mode="after")
    def score_or_no_score(self) -> "LoanForm":
        # A forgotten score must not look like "I have none".
        if (self.cibil_score is None) != self.no_cibil_score:
            raise ValueError("give a CIBIL score, or choose that you have none, not both")
        return self


class RegisterForm(BaseModel):
    """A new customer's login and lasting details."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    email: Email
    password: Password
    phone: Phone
    date_of_birth: date
    home_ownership: HomeOwnership
    employment_length: JobYears = Field(description="Years; 0 if none.")
    income: Money = Field(description="Yearly.")
    first_credit_year: int | None = Field(default=None, description="Of the first loan or card.")
    never_had_credit: bool = Field(default=False, description="Never had a loan or card.")
    defaulted_before: bool

    @model_validator(mode="after")
    def year_or_never(self) -> "RegisterForm":
        if (self.first_credit_year is None) != self.never_had_credit:
            raise ValueError("give the year of your first loan or card, or choose never, not both")
        return self


class RegisterWithCode(RegisterForm):
    code: str = Field(min_length=1, max_length=20, description="From the email.")


class EmailCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account: str = Field(min_length=1, max_length=254, description="Customer ID or present email.")
    new_email: Email


class ProfileEdit(BaseModel):
    """Only the fields that are sent are changed. Nothing can be made blank again."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    date_of_birth: date = None
    home_ownership: HomeOwnership = None
    employment_length: JobYears = None
    income: Money = None
    first_credit_year: int = None
    never_had_credit: bool = None

    @model_validator(mode="after")
    def year_or_never(self) -> "ProfileEdit":
        if self.first_credit_year is not None and self.never_had_credit:
            raise ValueError("give the year of your first loan or card, or choose never, not both")
        return self


class TeamAccountForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    password: Password


class ForgotPasswordForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email


class ResetPasswordForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    code: str = Field(min_length=1, max_length=20)
    new_password: Password


class MessageResponse(BaseModel):
    message: str


class TokenResponse(BaseModel):
    access_token: str
    session_id: int = Field(description="Needed for POST /session/refresh.")
    token_type: Literal["bearer"] = "bearer"


class RefreshForm(BaseModel):
    """Says which login to refresh: another browser tab may have logged in as someone else."""

    model_config = ConfigDict(extra="forbid")

    session_id: int = Field(ge=1, le=2**31 - 1)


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


class OfferAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accept: StrictBool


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
    def from_application(cls, application: LoanApplication) -> "ApplicationResponse":
        response = cls.model_validate(application)
        if application.status == "offered":
            response.offer_ends_at = offer_ends_at(application.decided_at)
        elif application.status == "rejected":
            response.may_apply_again_at = may_apply_again_at(application.decided_at)
        elif application.status == "accepted":
            response.money_ready_at = money_ready_at(application.accepted_at)
            response.receive_before = receive_before(application.accepted_at)
        return response


class ReviewForm(BaseModel):
    """The team's decision on a manual review."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    approve: StrictBool
    rating: CreditRating | None = Field(
        default=None, description="Only if there is no CIBIL score. E if left out."
    )
    amount: Money | None = Field(
        default=None, description="Up to largest_amount. The normal amount if left out."
    )

    @model_validator(mode="after")
    def details_only_for_an_approval(self) -> "ReviewForm":
        if not self.approve and (self.rating is not None or self.amount is not None):
            raise ValueError("rating and amount are only for an approval")
        return self


class OutcomeForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["repaid", "defaulted"]
    outcome_date: date


class DefaultRepaidForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repaid_on: date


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
        response.normal_amount = min(requested, loan_limit(income, defaults))
        response.largest_amount = min(requested, team_loan_limit(income, defaults, cibil))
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


class BatchRequest(BaseModel):
    applicants: list[Applicant] = Field(min_length=1, max_length=MAX_BATCH_SIZE)


class BatchResponse(BaseModel):
    results: list[PredictResponse]


class HealthResponse(BaseModel):
    status: Literal["ok"]
    model_version: str
