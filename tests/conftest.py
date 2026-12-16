"""Shared real data. Tests that use it are skipped where data/ is missing (it is git-ignored)."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from loan_default.cleaning import Cleaner
from loan_default.constants import CREDIT_RATING_VALUES, HOME_OWNERSHIP_VALUES, LOAN_INTENT_VALUES
from loan_default.data.ingest import load_raw
from loan_default.data.split import drop_duplicates, split_train_test
from loan_default.features import build_features

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="session")
def notebook_output():
    """Read one of the CSV files the notebooks saved."""
    def read(name):
        path = DATA / "processed" / name
        if not path.exists():
            pytest.skip(f"{name} is not in this checkout")
        return pd.read_csv(path)
    return read


@pytest.fixture(scope="session")
def raw():
    path = DATA / "raw" / "credit_risk_dataset.csv"
    if not path.exists():
        pytest.skip("raw data is not in this checkout")
    return load_raw(path)


@pytest.fixture(scope="session")
def train_test(raw):
    return split_train_test(drop_duplicates(raw))


@pytest.fixture(scope="session")
def fitted_cleaner(train_test):
    return Cleaner().fit(train_test[0])


@pytest.fixture(scope="session")
def made_up_applicants():
    """Sixty invented applicants covering every category and age group. Needs no project data."""
    n = np.arange(60)
    return pd.DataFrame({
        "Age": 20 + n, "Income": 30000 + 1000 * n,
        "Home_ownership": np.resize(HOME_OWNERSHIP_VALUES, 60),
        "Employment_length": (n // 4).astype(float),
        "Loan_intent": np.resize(LOAN_INTENT_VALUES, 60),
        "internal_credit_rating": np.resize(CREDIT_RATING_VALUES, 60),
        "Loan_amount": 5000 + 100 * n, "Interest_rate": 8 + n / 10, "Loan_percent_income": 0.2,
        "Default": np.resize(["Y", "N", "N"], 60), "Credit_history_length": 2 + n // 5,
    })


@pytest.fixture(scope="session")
def made_up_features(made_up_applicants):
    return build_features(made_up_applicants)
