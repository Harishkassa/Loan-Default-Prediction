from dataclasses import replace

import numpy as np
import pytest
from xgboost import XGBClassifier

from loan_default.cleaning import Cleaner
from loan_default.errors import CleaningError, InvalidInputError
from loan_default.ml.bundle import ModelBundle
from loan_default.ml.encoding import FeatureEncoder
from loan_default.ml.predictor import Predictor
from loan_default.schemas import Applicant


@pytest.fixture(scope="module")
def predictor(made_up_applicants, made_up_features):
    """A tiny throwaway model that learns from Loan_percent_income, so filling it matters."""
    # Shuffled, so that no other column (such as Age) goes up together with it.
    percent = np.random.default_rng(0).permutation(np.linspace(0.01, 0.6, 60))
    features = made_up_features.assign(Loan_percent_income=percent)
    encoder = FeatureEncoder().fit(features)
    model = XGBClassifier(n_estimators=5, max_depth=2, min_child_weight=0).fit(
        encoder.transform(features), features["Loan_percent_income"] > 0.3
    )
    used = model.get_booster().get_score()
    assert set(used) == {"Loan_percent_income"}
    cleaner = Cleaner().fit(made_up_applicants)
    return Predictor(ModelBundle(model, encoder, cleaner, 0.5, "test"))


@pytest.fixture
def applicants(made_up_applicants):
    return made_up_applicants.to_dict("records")


def test_low_and_high_risk(predictor, applicants):
    low = {**applicants[0], "Loan_percent_income": 0.05}
    high = {**applicants[0], "Loan_percent_income": 0.55}
    results = predictor.predict([low, high])
    assert [r.recommendation for r in results] == ["approve", "reject"]
    assert results[0].score < 0.5 <= results[1].score
    assert (results[0].model_version, results[0].threshold) == ("test", 0.5)


def test_score_equal_to_threshold_is_rejected(predictor, applicants):
    score = predictor.predict(applicants[:1])[0].score
    for threshold, expected in [(score, "reject"), (np.nextafter(score, 1), "approve")]:
        same_model = Predictor(replace(predictor.bundle, threshold=threshold))
        assert same_model.predict(applicants[:1])[0].recommendation == expected


@pytest.mark.parametrize("blank", ["none", "nan", "left out"])
def test_blank_loan_percent_income_is_calculated(predictor, applicants, blank):
    person = {**applicants[0], "Income": 30000, "Loan_amount": 16000}
    expected = predictor.predict([{**person, "Loan_percent_income": 0.53}])
    if blank == "left out":
        del person["Loan_percent_income"]
    else:
        person["Loan_percent_income"] = None if blank == "none" else float("nan")
    assert predictor.predict([person]) == expected
    assert expected[0].recommendation == "reject"


def test_supplied_loan_percent_income_is_kept(predictor, applicants):
    # 16000 / 30000 would be 0.53, which this model rejects.
    person = {**applicants[0], "Income": 30000, "Loan_amount": 16000, "Loan_percent_income": 0.05}
    assert predictor.predict([person])[0].recommendation == "approve"


def test_one_by_one_equals_batch(predictor, applicants):
    applicants[3]["Employment_length"] = None
    applicants[4]["Interest_rate"] = None
    applicants[5]["Loan_percent_income"] = None
    assert [predictor.predict([a])[0] for a in applicants] == predictor.predict(applicants)


def test_checked_applicant_is_accepted_and_not_changed(predictor, applicants):
    applicants[1].update(Employment_length=None, loan_reference="L-1")
    person = Applicant(**applicants[1]).model_dump()
    before = dict(person)
    assert len(predictor.predict([person])) == 1
    assert person == before


def test_empty_list(predictor):
    assert predictor.predict([]) == []


def test_bad_row_fails_the_call(predictor, applicants):
    applicants[2]["Credit_history_length"] = 0
    with pytest.raises(InvalidInputError, match="Credit_history_length") as error:
        predictor.predict(applicants)
    assert error.value.row == 2


def test_blank_required_field_is_named(predictor, applicants):
    applicants[1]["Income"] = None
    with pytest.raises(CleaningError, match=r"Income is blank .*row 1"):
        predictor.predict(applicants)
