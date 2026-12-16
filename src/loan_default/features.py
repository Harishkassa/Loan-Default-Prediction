"""Build the model's 14 input columns from cleaned applicant data (notebooks 04 and 05)."""
import pandas as pd

from loan_default.constants import (
    AGE_GROUP_BINS,
    AGE_GROUP_LABELS,
    DEFAULT_MAP,
    ELIGIBLE_MAX_AGE,
    ELIGIBLE_MIN_AGE,
    FEATURE_COLUMNS,
    RATING_MAP,
)
from loan_default.errors import InvalidInputError


def build_features(clean_df: pd.DataFrame) -> pd.DataFrame:
    """Return the 14 columns the encoder takes, in order. The input is not changed.

    Raises InvalidInputError, naming the field and the row position, for a credit history
    that is not above 0 and for an unknown rating or Default value.
    """
    df = clean_df.copy()

    # income_per_credit_year divides by this column.
    _require(df["Credit_history_length"] > 0, "Credit_history_length", "must be greater than 0")

    df["is_eligible"] = df["Age"].between(ELIGIBLE_MIN_AGE, ELIGIBLE_MAX_AGE)
    df["age_employment_ratio"] = df["Employment_length"] / df["Age"]
    df["income_per_credit_year"] = df["Income"] / df["Credit_history_length"]
    df["age_group"] = pd.cut(
        df["Age"], bins=list(AGE_GROUP_BINS), labels=list(AGE_GROUP_LABELS)
    ).astype("object")

    df["internal_credit_rating"] = _map_values(df, "internal_credit_rating", RATING_MAP)
    df["Default"] = _map_values(df, "Default", DEFAULT_MAP)

    return df[list(FEATURE_COLUMNS)]


def _map_values(df: pd.DataFrame, field: str, mapping: dict) -> pd.Series:
    _require(df[field].isin(list(mapping)), field, f"must be one of {', '.join(mapping)}")
    return df[field].map(mapping)


def _require(valid: pd.Series, field: str, rule: str) -> None:
    """Raise for the first row where `valid` is False."""
    if not valid.all():
        row = int((~valid).to_numpy().argmax())
        raise InvalidInputError(f"{field} {rule} (row {row})", field=field, row=row)
