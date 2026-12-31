"""The forms people send, checked by Pydantic. They need nothing but constants.py."""
import re
from datetime import date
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
    MAX_PASSWORD,
    MIN_APPLICANT_AGE,
    MIN_CIBIL,
    MIN_PASSWORD,
    MIN_WORK_START_AGE,
    CreditRating,
    DefaultFlag,
    HomeOwnership,
    LoanIntent,
    Tenure,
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
Password = Annotated[SecretStr, Field(min_length=MIN_PASSWORD, max_length=MAX_PASSWORD)]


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
        description="Your own reference. Not used or saved. Never a name or phone number.",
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


class AccountChange(BaseModel):
    """Send only what changes."""

    model_config = ConfigDict(extra="forbid")

    account: str = Field(min_length=1, max_length=254, description="Customer ID or email.")
    active: bool | None = Field(None, description="false switches the account off.")
    role: Literal["team", "admin"] | None = None

    @model_validator(mode="after")
    def _something_changes(self) -> "AccountChange":
        if self.active is None and self.role is None:
            raise ValueError("Say what to change: active or role")
        return self


class ForgotPasswordForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email


class ResetPasswordForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    code: str = Field(min_length=1, max_length=20)
    new_password: Password


class RefreshForm(BaseModel):
    """Says which login to refresh: another browser tab may have logged in as someone else."""

    model_config = ConfigDict(extra="forbid")

    session_id: int = Field(ge=1, le=2**31 - 1)


class OfferAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accept: StrictBool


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


class BatchRequest(BaseModel):
    applicants: list[Applicant] = Field(min_length=1, max_length=MAX_BATCH_SIZE)
