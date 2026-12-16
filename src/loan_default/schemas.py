"""Pydantic request and response models for the API."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from loan_default.constants import (
    MAX_BATCH_SIZE,
    MIN_WORK_START_AGE,
    CreditRating,
    DefaultFlag,
    HomeOwnership,
    LoanIntent,
)


class Applicant(BaseModel):
    """One applicant, as received. Blank (null or left out) is allowed only where marked."""

    # Unknown fields are refused: a misspelled optional field would otherwise count as blank.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    Age: int = Field(ge=18, le=100)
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


class PredictResponse(BaseModel):
    score: float = Field(ge=0, le=1, description="Risk ranking, not a true probability.")
    recommendation: Literal["approve", "reject"]
    model_version: str
    threshold: float
    request_id: str


class BatchRequest(BaseModel):
    applicants: list[Applicant] = Field(min_length=1, max_length=MAX_BATCH_SIZE)


class BatchResponse(BaseModel):
    results: list[PredictResponse]


class HealthResponse(BaseModel):
    status: str
    model_version: str | None
    loaded: bool
