import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.metrics.pairwise import nan_euclidean_distances

from loan_default.cleaning import Cleaner
from loan_default.constants import INPUT_FIELDS, KNN_NEIGHBORS, NUMERIC_COLUMNS, TARGET
from loan_default.errors import ArtifactLoadError, CleaningError

FIELDS = list(INPUT_FIELDS)


def applicants(**changes):
    """Forty made-up applicants; `changes` apply to the first one."""
    n = np.arange(40)
    df = pd.DataFrame({
        "Age": 21 + n, "Income": 30000 + 1000 * n, "Home_ownership": "Rent",
        "Employment_length": (n // 4).astype(float), "Loan_intent": "Education",
        "internal_credit_rating": "B", "Loan_amount": 5000 + 100 * n,
        "Interest_rate": 8 + n / 10, "Loan_percent_income": 0.2, "Default": "N",
        "Credit_history_length": 2 + n // 5,
    })
    for field, value in changes.items():
        df[field] = df[field].astype(object)
        df.loc[0, field] = value
    return df


@pytest.fixture(scope="module")
def cleaner():
    return Cleaner().fit(applicants())


def test_blank_employment_gets_the_age_group_median(cleaner):
    # Ages 21 to 28 are the first group: employment lengths 0,0,0,0,1,1,1,1.
    result = cleaner.transform(applicants(Employment_length=None))
    assert result.loc[0, "Employment_length"] == pytest.approx(0.5)


def test_blank_employment_without_an_age_group_gets_the_overall_median(cleaner):
    result = cleaner.transform(applicants(Age=144, Employment_length=None))
    assert result.loc[0, "Employment_length"] == pytest.approx(cleaner.overall_median)


def test_blank_interest_rate_is_filled_from_training_rows(cleaner):
    one = applicants(Interest_rate=None).iloc[[0]]
    assert 8 <= cleaner.transform(one)["Interest_rate"].item() <= 11.9


@pytest.mark.parametrize("field, value, fixed", [
    ("Age", 144, 40), ("Age", 100, 40), ("Age", 99, 99),
    ("Employment_length", 123, 0), ("Employment_length", 100, 0), ("Employment_length", 99, 99),
])
def test_entry_errors(cleaner, field, value, fixed):
    result = cleaner.transform(applicants(**{field: value}))
    assert result.loc[0, field] == pytest.approx(fixed)


@pytest.mark.parametrize("field", ["Income", "Loan_percent_income", "Home_ownership"])
def test_other_blanks_are_refused(cleaner, field):
    with pytest.raises(CleaningError, match=f"{field}.*row 0"):
        cleaner.transform(applicants(**{field: None}))


def test_input_is_not_changed(cleaner):
    df = applicants(Age=144, Interest_rate=None)
    before = df.copy()
    cleaner.transform(df)
    pd.testing.assert_frame_equal(df, before)


def test_unfitted_cleaner_is_refused(tmp_path):
    with pytest.raises(RuntimeError):
        Cleaner().transform(applicants())
    with pytest.raises(RuntimeError):
        Cleaner().save(tmp_path / "cleaner.pkl")


def test_load_refuses_missing_and_wrong_files(tmp_path):
    with pytest.raises(ArtifactLoadError):
        Cleaner.load(tmp_path / "missing.pkl")
    joblib.dump({"not": "a cleaner"}, tmp_path / "other.pkl")
    with pytest.raises(ArtifactLoadError):
        Cleaner.load(tmp_path / "other.pkl")


# --- Real data: the same answers as notebook 02 ----------------------------

def has_tied_neighbours(cleaner, rows):
    """True where the 5th and 6th nearest training rows are equally far away.

    KNN may then pick either one, and which one depends on library versions: running notebook
    02's own code in this environment differs from its saved files on exactly these rows.
    """
    filled = cleaner._prepare(rows)
    filled["Employment_length"] = cleaner._fill_employment(filled)
    donors = cleaner.imputer._fit_X
    donors = donors[~np.isnan(donors[:, NUMERIC_COLUMNS.index("Interest_rate")])]
    scaled = cleaner.scaler.transform(filled[list(NUMERIC_COLUMNS)])
    nearest = np.sort(nan_euclidean_distances(scaled, donors), axis=1)
    return np.isclose(nearest[:, KNN_NEIGHBORS - 1], nearest[:, KNN_NEIGHBORS], atol=1e-9)


@pytest.mark.parametrize("part, name", [(0, "no_capped_train_df.csv"), (1, "no_capped_test_df.csv")])
def test_matches_notebook(fitted_cleaner, train_test, notebook_output, part, name):
    rows, expected = train_test[part], notebook_output(name)[FIELDS]
    result = fitted_cleaner.transform(rows)[FIELDS].reset_index(drop=True)

    differs = ~np.isclose(result["Interest_rate"], expected["Interest_rate"], rtol=1e-12)
    assert rows["Interest_rate"].isna().to_numpy()[differs].all()
    assert has_tied_neighbours(fitted_cleaner, rows[differs]).all()

    result.loc[differs, "Interest_rate"] = expected.loc[differs, "Interest_rate"]
    pd.testing.assert_frame_equal(result, expected, check_exact=False, rtol=1e-12, atol=1e-12)


def test_saved_cleaner_gives_the_same_answers(fitted_cleaner, train_test, tmp_path):
    fitted_cleaner.save(tmp_path / "cleaner.pkl")
    test = train_test[1]
    pd.testing.assert_frame_equal(
        Cleaner.load(tmp_path / "cleaner.pkl").transform(test), fitted_cleaner.transform(test)
    )


def test_one_row_gives_the_same_as_many(fitted_cleaner, train_test):
    test = train_test[1].drop(columns=TARGET)
    blanks = test[test[["Employment_length", "Interest_rate"]].isna().any(axis=1)].head(100)
    many = fitted_cleaner.transform(blanks)
    one_by_one = pd.concat([fitted_cleaner.transform(blanks.iloc[[i]]) for i in range(len(blanks))])
    pd.testing.assert_frame_equal(many, one_by_one, check_exact=False, rtol=1e-12, atol=1e-12)
