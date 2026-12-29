"""The constants agree with each other and with the saved model files."""
from pathlib import Path

import joblib
import pytest

from loan_default import constants as c

MODELS = Path(__file__).resolve().parents[2] / "artifacts" / "models"


def load(name):
    path = MODELS / name
    if not path.exists():
        pytest.skip(f"{name} is not in this checkout (artifacts are git-ignored)")
    return joblib.load(path)


def test_column_counts():
    assert len(c.INPUT_FIELDS) == 11
    assert len(c.FEATURE_COLUMNS) == 14
    assert len(c.MODEL_COLUMNS) == 28


def test_bins_have_one_label_each():
    assert len(c.AGE_GROUP_BINS) == len(c.AGE_GROUP_LABELS) + 1
    assert len(c.CLEANING_AGE_BINS) == len(c.CLEANING_AGE_LABELS) + 1


def test_rating_map_covers_every_rating():
    assert tuple(c.RATING_MAP) == c.CREDIT_RATING_VALUES


def test_model_columns_match_saved_model():
    assert tuple(load("final_model.pkl").feature_names_in_) == c.MODEL_COLUMNS


def test_features_and_categories_match_saved_encoder():
    encoder = load("preprocessor_for_encoding.pkl")
    assert tuple(encoder.feature_names_in_) == c.FEATURE_COLUMNS

    one_hot = encoder.named_transformers_["encoding_feature_pipeline"].named_steps["encoder"]
    home, intent, _, _, age_group = one_hot.categories_
    assert set(home) == set(c.HOME_OWNERSHIP_VALUES)
    assert set(intent) == set(c.LOAN_INTENT_VALUES)
    assert set(age_group) == set(c.AGE_GROUP_LABELS) - {"<18"}
