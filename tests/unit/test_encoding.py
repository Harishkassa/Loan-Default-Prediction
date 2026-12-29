from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from loan_default.constants import MODEL_COLUMNS
from loan_default.errors import ArtifactLoadError, SchemaMismatchError
from loan_default.ml.encoding import FeatureEncoder

SAVED = Path(__file__).resolve().parents[2] / "artifacts" / "models" / "preprocessor_for_encoding.pkl"


@pytest.fixture(scope="module")
def encoder(made_up_features):
    return FeatureEncoder().fit(made_up_features)


@pytest.fixture(scope="module")
def saved_encoder():
    if not SAVED.exists():
        pytest.skip("the saved encoder is not in this checkout")
    return FeatureEncoder.load(SAVED)


def test_gives_the_28_columns_in_order(encoder, made_up_features):
    result = encoder.transform(made_up_features)
    assert tuple(result.columns) == MODEL_COLUMNS
    assert result.index.equals(made_up_features.index)


def test_values(encoder, made_up_features):
    row = made_up_features.iloc[[0]]
    result = encoder.transform(row).iloc[0]
    one_hot = {
        f"Home_ownership_{row['Home_ownership'].item()}", f"Loan_intent_{row['Loan_intent'].item()}",
        f"Default_{row['Default'].item()}", f"is_eligible_{row['is_eligible'].item()}",
        f"age_group_{row['age_group'].item()}",
    }
    assert set(result[:19][result[:19] == 1].index) == one_hot
    assert result["Income"] == row["Income"].item()


def test_input_column_order_does_not_matter(encoder, made_up_features):
    shuffled = made_up_features[made_up_features.columns[::-1]]
    pd.testing.assert_frame_equal(encoder.transform(shuffled), encoder.transform(made_up_features))


def test_missing_input_column_is_named(encoder, made_up_features):
    with pytest.raises(SchemaMismatchError, match="Income"):
        encoder.transform(made_up_features.drop(columns="Income"))


def test_category_missing_from_fit_rows_is_refused(made_up_features):
    without_rent = made_up_features[made_up_features["Home_ownership"] != "Rent"]
    with pytest.raises(SchemaMismatchError, match="Home_ownership_Rent"):
        FeatureEncoder().fit(without_rent).transform(without_rent)


def test_save_and_load(encoder, made_up_features, tmp_path):
    encoder.save(tmp_path / "encoder.pkl")
    loaded = FeatureEncoder.load(tmp_path / "encoder.pkl")
    pd.testing.assert_frame_equal(
        loaded.transform(made_up_features), encoder.transform(made_up_features)
    )


def test_unfitted_missing_and_wrong_files_are_refused(made_up_features, tmp_path):
    with pytest.raises(RuntimeError):
        FeatureEncoder().transform(made_up_features)
    with pytest.raises(ArtifactLoadError):
        FeatureEncoder.load(tmp_path / "missing.pkl")
    joblib.dump("not an encoder", tmp_path / "other.pkl")
    with pytest.raises(ArtifactLoadError):
        FeatureEncoder.load(tmp_path / "other.pkl")


def test_saved_encoder_matches_notebook(saved_encoder, notebook_output):
    result = saved_encoder.transform(notebook_output("raw_X_holdout.csv"))
    expected = notebook_output("scaled_raw_data_test_df.csv")
    np.testing.assert_allclose(result, expected[list(MODEL_COLUMNS)].astype(float), rtol=1e-12)


def test_fit_gives_the_same_encoder_as_the_notebook(saved_encoder, notebook_output):
    refitted = FeatureEncoder().fit(notebook_output("raw_X_train.csv"))
    holdout = notebook_output("raw_X_holdout.csv")
    pd.testing.assert_frame_equal(refitted.transform(holdout), saved_encoder.transform(holdout))
