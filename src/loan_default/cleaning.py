"""Cleaner: fills blanks and fixes data-entry errors with values learned from training rows (notebook 02)."""
from pathlib import Path

import joblib
import pandas as pd
from sklearn.impute import KNNImputer
from sklearn.preprocessing import StandardScaler

from loan_default.constants import (
    AGE_FIX,
    CLEANING_AGE_BINS,
    CLEANING_AGE_LABELS,
    EMPLOYMENT_FIX,
    ENTRY_ERROR_LIMIT,
    FILLABLE_COLUMNS,
    INPUT_FIELDS,
    KNN_NEIGHBORS,
    NUMERIC_COLUMNS,
)
from loan_default.errors import ArtifactLoadError, CleaningError

NUMERIC = list(NUMERIC_COLUMNS)


class Cleaner:
    """Fit once on training rows, then apply unchanged to any other rows.

    The order is the notebook's: group median for Employment_length, KNN for Interest_rate,
    and only then the data-entry fixes.

    The fitted KNN imputer holds the numeric values of every training row, so a saved
    cleaner contains applicant data and must be stored like the training data.
    """

    def __init__(self) -> None:
        self.group_medians: dict[str, float] | None = None
        self.overall_median: float | None = None
        self.scaler = StandardScaler()
        self.imputer = KNNImputer(n_neighbors=KNN_NEIGHBORS)
        self.age_fix = AGE_FIX
        self.employment_fix = EMPLOYMENT_FIX

    def fit(self, train_df: pd.DataFrame) -> "Cleaner":
        """Learn the fill values. Pass training rows only."""
        df = self._prepare(train_df)
        employment = df["Employment_length"]
        medians = employment.groupby(_age_bin(df["Age"]), observed=False).median()
        self.group_medians = medians.to_dict()
        # As in the notebook: the fallback is the median after the group medians are filled in.
        filled = employment.fillna(_age_bin(df["Age"]).map(self.group_medians).astype(float))
        self.overall_median = float(filled.median())

        df["Employment_length"] = self._fill_employment(df)
        self.imputer.fit(self.scaler.fit_transform(df[NUMERIC]))
        return self

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        """Return the same columns with no blanks. Never learns; the input is not changed."""
        if self.group_medians is None:
            raise RuntimeError("Cleaner is not fitted: call fit() or load() first")
        df = self._prepare(df)
        df["Employment_length"] = self._fill_employment(df)
        # Every value goes through scaling and back, as in training, to stay identical to it.
        df[NUMERIC] = self.scaler.inverse_transform(
            self.imputer.transform(self.scaler.transform(df[NUMERIC]))
        )
        df.loc[df["Age"] >= ENTRY_ERROR_LIMIT, "Age"] = self.age_fix
        df.loc[df["Employment_length"] >= ENTRY_ERROR_LIMIT, "Employment_length"] = (
            self.employment_fix
        )
        return df

    def save(self, path: str | Path) -> None:
        if self.group_medians is None:
            raise RuntimeError("Cleaner is not fitted: nothing to save")
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: str | Path) -> "Cleaner":
        """Load a saved cleaner. Only use files this project made: a pickle can run code."""
        try:
            cleaner = joblib.load(path)
        except Exception as error:
            raise ArtifactLoadError(f"Cannot load cleaner from {path}: {error}") from error
        if not isinstance(cleaner, cls):
            raise ArtifactLoadError(f"{path} does not contain a Cleaner")
        return cleaner

    @staticmethod
    def _prepare(df: pd.DataFrame) -> pd.DataFrame:
        """Copy, make numbers float, and refuse blanks that must not be guessed."""
        df = df.copy()
        df[NUMERIC] = df[NUMERIC].astype(float)
        for field in INPUT_FIELDS:
            if field not in FILLABLE_COLUMNS and df[field].isna().any():
                row = int(df[field].isna().to_numpy().argmax())
                raise CleaningError(f"{field} is blank and cannot be filled (row {row})")
        return df

    def _fill_employment(self, df: pd.DataFrame) -> pd.Series:
        group_median = _age_bin(df["Age"]).map(self.group_medians).astype(float)
        return df["Employment_length"].fillna(group_median).fillna(self.overall_median)


def _age_bin(age: pd.Series) -> pd.Series:
    return pd.cut(age, bins=list(CLEANING_AGE_BINS), labels=list(CLEANING_AGE_LABELS))
