from pathlib import Path

import pandas as pd
import pytest

from loan_default.constants import FEATURE_COLUMNS
from loan_default.errors import InvalidInputError
from loan_default.ml.features import build_features

PROCESSED = Path(__file__).resolve().parents[2] / "data" / "processed"

CLEAN = {
    "Age": 30, "Income": 50000, "Home_ownership": "Rent", "Employment_length": 6.0,
    "Loan_intent": "Education", "internal_credit_rating": "B", "Loan_amount": 10000,
    "Interest_rate": 10.5, "Loan_percent_income": 0.2, "Default": "N",
    "Credit_history_length": 4,
}


def frame(*changes):
    return pd.DataFrame([{**CLEAN, **change} for change in changes or ({},)])


def test_one_applicant():
    result = build_features(frame())
    assert tuple(result.columns) == FEATURE_COLUMNS
    assert result.iloc[0].to_dict() == {
        "Income": 50000, "Home_ownership": "Rent", "Employment_length": 6.0,
        "Loan_intent": "Education", "internal_credit_rating": 6, "Loan_amount": 10000,
        "Interest_rate": 10.5, "Loan_percent_income": 0.2, "Default": False,
        "Credit_history_length": 4, "is_eligible": True, "age_employment_ratio": 0.2,
        "income_per_credit_year": 12500.0, "age_group": "26-35",
    }


@pytest.mark.parametrize("age, group", [
    (18, "<18"), (19, "18-25"), (25, "18-25"), (26, "26-35"), (35, "26-35"), (36, "36-45"),
    (45, "36-45"), (46, "46-60"), (60, "46-60"), (61, "60+"), (100, "60+"),
])
def test_age_group_edges(age, group):
    assert build_features(frame({"Age": age}))["age_group"].item() == group


@pytest.mark.parametrize("age, eligible", [(17, False), (18, True), (60, True), (61, False)])
def test_is_eligible_edges(age, eligible):
    assert build_features(frame({"Age": age}))["is_eligible"].item() is eligible


def test_every_rating():
    result = build_features(frame(*({"internal_credit_rating": r} for r in "ABCDEFG")))
    assert result["internal_credit_rating"].tolist() == [7, 6, 5, 4, 3, 2, 1]


def test_default_flag_becomes_bool():
    result = build_features(frame({"Default": "Y"}, {"Default": "N"}))["Default"]
    assert result.dtype == bool
    assert result.tolist() == [True, False]


@pytest.mark.parametrize("field, value", [
    ("Credit_history_length", 0), ("Credit_history_length", -1), ("Credit_history_length", None),
    ("internal_credit_rating", "H"), ("Default", None),
])
def test_bad_value_names_field_and_row(field, value):
    df = frame({}, {field: value})
    df.index = [70, 80]  # the error gives the row position, not the index label
    with pytest.raises(InvalidInputError, match=field) as caught:
        build_features(df)
    assert (caught.value.field, caught.value.row) == (field, 1)


def test_input_is_not_changed():
    df = frame()
    before = df.copy()
    build_features(df)
    pd.testing.assert_frame_equal(df, before)


def test_one_row_gives_the_same_as_many():
    df = frame({}, {"Age": 50}, {"Income": 90000})
    many = build_features(df)
    one_by_one = pd.concat([build_features(df.iloc[[i]]) for i in range(len(df))])
    pd.testing.assert_frame_equal(many, one_by_one)


def test_matches_notebook_on_held_out_rows():
    clean, expected = PROCESSED / "no_capped_test_df.csv", PROCESSED / "raw_X_holdout.csv"
    if not (clean.exists() and expected.exists()):
        pytest.skip("notebook outputs are not in this checkout (data is git-ignored)")
    result = build_features(pd.read_csv(clean))
    assert len(result) == 6484
    pd.testing.assert_frame_equal(result, pd.read_csv(expected), check_exact=False, rtol=1e-12)
