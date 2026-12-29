"""Raw test rows, through Predictor, give the notebooks' saved decisions and AUC.

Valid for bundle v1 only: a retrained model has its own saved answers.
"""
from pathlib import Path

import numpy as np
import pytest
from sklearn.metrics import roc_auc_score

from loan_default.ml.bundle import ModelBundle
from loan_default.ml.predictor import Predictor

ARTIFACTS = Path(__file__).resolve().parents[2] / "artifacts"


def test_decisions_and_auc_match_notebook(train_test):
    folder, saved = ARTIFACTS / "bundles" / "v1", ARTIFACTS / "predictions" / "fair_prediction.npy"
    if not (folder.exists() and saved.exists()):
        pytest.skip("bundle v1 or the saved decisions are not in this checkout")
    raw_rows = train_test[1]

    results = Predictor(ModelBundle.load(folder)).predict(raw_rows.to_dict("records"))

    rejected = np.array([r.recommendation == "reject" for r in results])
    np.testing.assert_array_equal(rejected, np.load(saved).astype(bool))
    # Not exactly 0.9411: a few filled interest rates depend on tied KNN neighbours.
    auc = roc_auc_score(raw_rows["Loan_status"], [r.score for r in results])
    assert auc == pytest.approx(0.9411, abs=0.0002)
