"""Shared real data. Tests are skipped where it is missing: what the notebooks saved is not in Git."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from made_up import made_up_people
from omegaconf import OmegaConf

from loan_default.cleaning import Cleaner
from loan_default.constants import (
    CREDIT_RATING_VALUES,
    HOME_OWNERSHIP_VALUES,
    INPUT_FIELDS,
    LOAN_INTENT_VALUES,
    TARGET,
)
from loan_default.data.ingest import load_raw
from loan_default.data.split import drop_duplicates, split_train_test
from loan_default.ml.bundle import ModelBundle
from loan_default.ml.encoding import FeatureEncoder
from loan_default.ml.features import build_features
from loan_default.training.train import train_model

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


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


@pytest.fixture(scope="session")
def made_up_bundles(tmp_path_factory):
    """A folder with a small model `v1`, trained by our own code and settings on invented people."""
    people = made_up_people(600, seed=3)
    cleaner = Cleaner().fit(people[[*INPUT_FIELDS]])
    features = build_features(cleaner.transform(people[[*INPUT_FIELDS]]))
    encoder = FeatureEncoder().fit(features)
    settings = OmegaConf.to_container(OmegaConf.load(ROOT / "configs" / "model" / "xgboost.yaml"))
    model = train_model(encoder.transform(features), people[TARGET], {**settings, "n_estimators": 20})
    folder = tmp_path_factory.mktemp("bundles")
    ModelBundle(model, encoder, cleaner, 0.62, "v1").save(folder / "v1")
    return folder
