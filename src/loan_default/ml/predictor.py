"""Predictor: the single raw-record-to-decision chain used by the API, the tests and evaluation."""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import pandas as pd

from loan_default.constants import INPUT_FIELDS
from loan_default.ml.bundle import ModelBundle
from loan_default.ml.features import build_features


@dataclass(frozen=True)
class Prediction:
    score: float  # a risk ranking, not a true probability
    recommendation: Literal["approve", "reject"]
    model_version: str
    threshold: float


class Predictor:
    """Scores applicants with one loaded bundle. Keeps nothing between calls."""

    def __init__(self, bundle: ModelBundle) -> None:
        self.bundle = bundle

    def predict(self, applicants: Sequence[Mapping[str, Any]]) -> list[Prediction]:
        """Return one Prediction per applicant, in the same order.

        Each applicant has the 11 input fields, already checked by schemas.Applicant; other
        keys are ignored. The applicants are not changed. One unusable row fails the whole call.
        """
        if not applicants:
            return []
        bundle = self.bundle
        raw = pd.DataFrame(list(applicants), columns=list(INPUT_FIELDS))
        clean = bundle.cleaner.transform(_fill_loan_percent_income(raw))
        X = bundle.encoder.transform(build_features(clean))
        scores = bundle.model.predict_proba(X)[:, 1].tolist()
        return [
            Prediction(
                score=score,
                recommendation="reject" if score >= bundle.threshold else "approve",
                model_version=bundle.version,
                threshold=bundle.threshold,
            )
            for score in scores
        ]


def _fill_loan_percent_income(df: pd.DataFrame) -> pd.DataFrame:
    """Keep a supplied value; calculate a blank one as Loan_amount / Income (2 decimals)."""
    calculated = (df["Loan_amount"].astype(float) / df["Income"].astype(float)).round(2)
    supplied = df["Loan_percent_income"].astype(float)
    return df.assign(Loan_percent_income=supplied.fillna(calculated))
