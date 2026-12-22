"""Threshold, metrics, fairness and the settings give what the notebooks gave."""
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from hydra import compose, initialize_config_dir
from omegaconf import OmegaConf

from loan_default import constants as c
from loan_default.stages import ROOT
from loan_default.training.evaluate import age_groups, evaluate, fairness_gap
from loan_default.training.threshold import business_cost, find_cost_optimal_threshold
from loan_default.training.train import train_model

ARTIFACTS = ROOT / "artifacts"
COSTS = {"missed_defaulter": 378, "wrongly_rejected": 316}


@pytest.fixture(scope="module")
def settings():
    with initialize_config_dir(str(ROOT / "configs"), version_base="1.3"):
        return compose("config")


def test_business_cost():
    assert business_cost([1, 1, 0, 0], [True, False, True, False], **COSTS) == 378 + 316


def test_threshold_is_the_cheapest_and_the_lowest_of_equals():
    assert find_cost_optimal_threshold([0, 0, 1, 1], [0.1, 0.3, 0.7, 0.9], **COSTS) == 0.31


def test_metrics():
    result = evaluate([1, 1, 0, 0], [0.9, 0.4, 0.7, 0.1], 0.62, **COSTS)
    assert (result["precision"], result["recall"], result["roc_auc"]) == (0.5, 0.5, 0.75)
    assert (result["missed_defaulters"], result["wrongly_rejected"], result["n_rows"]) == (1, 1, 4)
    assert evaluate([1, 0], [0.1, 0.2], 0.62, **COSTS)["precision"] == 0  # nobody rejected


def test_age_groups_as_in_the_fairness_notebook():
    ages = pd.Series([18, 25, 26, 46, 61, 144])
    assert age_groups(ages).tolist() == ["<18", "18-25", "26-35", "46-60", "46-60", "36-45"]


def test_fairness_gap_is_the_larger_of_both_kinds():
    age = pd.Series([22, 22, 22, 22, 30, 30, 30, 30])
    y = [1, 1, 0, 0, 1, 1, 0, 0]
    assert fairness_gap(y, [1, 1, 0, 0, 1, 0, 0, 0], age) == 0.5  # defaulters found
    assert fairness_gap(y, [1, 1, 1, 1, 1, 1, 0, 0], age) == 1.0  # good customers rejected


def test_settings_are_those_of_the_live_model(settings):
    costs = OmegaConf.to_container(settings.cost)
    assert costs == COSTS
    assert (settings.data.validation_size, settings.data.validation_seed) == (
        c.VALIDATION_SIZE, c.VALIDATION_SEED)


def test_same_training_rows_give_exactly_the_live_model(settings, notebook_output):
    """On the notebook's own files. The pipeline itself differs a little: a few filled interest
    rates depend on the library versions (see test_features_parity.py)."""
    splits = ARTIFACTS / "splits" / "x_y_splits.npz"
    X_fit, X_validation = (notebook_output(f"scaled_raw_data_X_{n}.csv") for n in ("train", "test"))
    y = np.load(splits)
    model = train_model(X_fit, y["y_train"].astype(int), OmegaConf.to_container(settings.model))
    live = joblib.load(ARTIFACTS / "models" / "final_model.pkl")
    scores = model.predict_proba(X_validation)[:, 1]
    np.testing.assert_allclose(scores, live.predict_proba(X_validation)[:, 1], atol=1e-6)

    y_validation = y["y_test"].astype(int)
    assert find_cost_optimal_threshold(y_validation, scores, **COSTS) == 0.62
    result = evaluate(y_validation, scores, 0.62, **COSTS)
    assert (result["roc_auc"], result["pr_auc"], result["business_cost"]) == (0.9449, 0.9004, 186340)


def test_fairness_gap_of_the_live_model(train_test):
    saved = ARTIFACTS / "predictions" / "fair_prediction.npy"
    if not saved.exists():
        pytest.skip("the saved decisions are not in this checkout")
    test = train_test[1]
    assert fairness_gap(test[c.TARGET], np.load(saved), test["Age"]) == 0.0453


def test_every_file_in_dvc_yaml_exists():
    import yaml
    stages = yaml.safe_load((ROOT / "dvc.yaml").read_text(encoding="utf-8"))["stages"]
    for stage in stages.values():
        files = [d for d in stage["deps"] if d.startswith("src/")]
        files += [name for p in stage["params"] for name in p]
        assert [f for f in files if not Path(ROOT / f).is_file()] == []
