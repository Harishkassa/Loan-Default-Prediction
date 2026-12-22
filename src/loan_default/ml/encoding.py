"""FeatureEncoder: turns the 14 feature columns into the 28 model columns (notebook 05)."""
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from loan_default.constants import (
    CATEGORICAL_FEATURES,
    FEATURE_COLUMNS,
    MODEL_COLUMNS,
    PASSTHROUGH_FEATURES,
)
from loan_default.errors import ArtifactLoadError, SchemaMismatchError

PREFIXES = ("encoding_feature_pipeline__", "numeric_passthrough__")


class FeatureEncoder:
    """Wraps the notebook's ColumnTransformer. Files hold that transformer itself, so the
    existing preprocessor_for_encoding.pkl loads directly."""

    def __init__(self, transformer: ColumnTransformer | None = None) -> None:
        self.transformer = transformer

    def fit(self, X_fit: pd.DataFrame) -> "FeatureEncoder":
        """Learn the categories. Pass the fit rows only, not validation or test rows."""
        transformer = ColumnTransformer([
            (
                "encoding_feature_pipeline",
                Pipeline([("encoder", OneHotEncoder(handle_unknown="ignore"))]),
                list(CATEGORICAL_FEATURES),
            ),
            ("numeric_passthrough", "passthrough", list(PASSTHROUGH_FEATURES)),
        ])
        self.transformer = transformer.fit(_select_features(X_fit))
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        """Return the 28 named columns in the model's order, or raise SchemaMismatchError."""
        transformer = self._fitted()
        values = transformer.transform(_select_features(X))
        if hasattr(values, "toarray"):
            values = values.toarray()

        columns = [_strip_prefix(name) for name in transformer.get_feature_names_out()]
        if tuple(columns) != MODEL_COLUMNS:
            different = sorted(set(columns) ^ set(MODEL_COLUMNS)) or "same names, other order"
            raise SchemaMismatchError(f"Encoded columns are not the model's columns: {different}")
        return pd.DataFrame(values, columns=columns, index=X.index).astype(float)

    def save(self, path: str | Path) -> None:
        joblib.dump(self._fitted(), path)

    @classmethod
    def load(cls, path: str | Path) -> "FeatureEncoder":
        """Load a saved encoder. Only use files this project made: a pickle can run code."""
        try:
            transformer = joblib.load(path)
        except Exception as error:
            raise ArtifactLoadError(f"Cannot load encoder from {path}: {error}") from error
        if not isinstance(transformer, ColumnTransformer):
            raise ArtifactLoadError(f"{path} does not contain an encoder")
        return cls(transformer)

    def _fitted(self) -> ColumnTransformer:
        if self.transformer is None:
            raise RuntimeError("FeatureEncoder is not fitted: call fit() or load() first")
        return self.transformer


def _select_features(X: pd.DataFrame) -> pd.DataFrame:
    missing = [name for name in FEATURE_COLUMNS if name not in X.columns]
    if missing:
        raise SchemaMismatchError(f"Feature columns are missing: {missing}")
    return X[list(FEATURE_COLUMNS)]


def _strip_prefix(name: str) -> str:
    for prefix in PREFIXES:
        name = name.removeprefix(prefix)
    return name
