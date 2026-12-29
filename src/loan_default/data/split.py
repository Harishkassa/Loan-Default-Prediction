"""Remove duplicates and make the train/test and fit/validation splits (notebooks 02 and 05)."""
import pandas as pd
from sklearn.model_selection import train_test_split

from loan_default.constants import (
    TARGET,
    TEST_SEED,
    TEST_SIZE,
    VALIDATION_SEED,
    VALIDATION_SIZE,
)


def drop_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    """Return the rows without exact duplicates, keeping the first of each."""
    return df.drop_duplicates()


def split_train_test(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """80/20 split that keeps the default rate equal. Returns (train, test)."""
    train, test = train_test_split(
        df, test_size=TEST_SIZE, random_state=TEST_SEED, stratify=df[TARGET]
    )
    return train, test


def split_fit_validation(
    X: pd.DataFrame,
    y: pd.Series,
    size: float = VALIDATION_SIZE,
    seed: int = VALIDATION_SEED,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """70/30 split of the training rows. Returns (X_fit, X_validation, y_fit, y_validation)."""
    X_fit, X_validation, y_fit, y_validation = train_test_split(
        X, y, test_size=size, random_state=seed, stratify=y
    )
    return X_fit, X_validation, y_fit, y_validation
