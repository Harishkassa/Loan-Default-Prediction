import pandas as pd
import pytest

from loan_default.constants import RAW_COLUMN_NAMES, TARGET
from loan_default.data.ingest import normalise_text, rename_columns
from loan_default.data.split import drop_duplicates, split_fit_validation
from loan_default.ml.features import build_features


def same(result, expected):
    pd.testing.assert_frame_equal(result.reset_index(drop=True), expected, check_dtype=False)


def test_normalise_text():
    df = pd.DataFrame({"text": ["RENT", "HOME LOAN", None], "number": [1, 2, 3]})
    result = normalise_text(df)
    assert result["text"].tolist() == ["Rent", "Home_loan", None]
    assert df["text"].tolist() == ["RENT", "HOME LOAN", None]


def test_missing_raw_column_is_named():
    df = pd.DataFrame(columns=[c for c in RAW_COLUMN_NAMES if c != "person_age"])
    with pytest.raises(ValueError, match="person_age"):
        rename_columns(df)


def test_load_matches_notebook(raw, notebook_output):
    same(raw, notebook_output("df.csv"))


def test_duplicates_removed(raw):
    assert (len(raw), len(drop_duplicates(raw))) == (32581, 32416)


def test_train_test_split_matches_notebook(train_test, notebook_output):
    for part, name in zip(train_test, ("train_df.csv", "test_df.csv")):
        expected = notebook_output(name)
        same(part[expected.columns], expected)  # the notebook moved the target to the end


def test_fit_validation_split_matches_notebook(notebook_output):
    clean = notebook_output("no_capped_train_df.csv")
    X_fit, X_validation, y_fit, y_validation = split_fit_validation(
        build_features(clean), clean[TARGET]
    )
    same(X_fit, notebook_output("raw_X_train.csv"))
    same(X_validation, notebook_output("raw_X_test.csv"))
    assert y_fit.index.equals(X_fit.index) and y_validation.index.equals(X_validation.index)
