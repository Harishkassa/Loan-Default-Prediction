"""Raw test rows, through the Cleaner and build_features, equal the notebooks' saved features."""
import numpy as np
import pandas as pd

from loan_default.ml.features import build_features


def test_features_from_raw_rows_match_notebook(fitted_cleaner, train_test, notebook_output):
    raw_rows, expected = train_test[1], notebook_output("raw_X_holdout.csv")
    result = build_features(fitted_cleaner.transform(raw_rows)).reset_index(drop=True)

    # A few filled interest rates depend on library versions (tied KNN neighbours, see
    # has_tied_neighbours in test_cleaning.py). Nothing else may differ.
    differs = ~np.isclose(result["Interest_rate"], expected["Interest_rate"], rtol=1e-12)
    assert raw_rows["Interest_rate"].isna().to_numpy()[differs].all()
    assert differs.sum() <= 4
    result.loc[differs, "Interest_rate"] = expected.loc[differs, "Interest_rate"]
    pd.testing.assert_frame_equal(result, expected, check_exact=False, rtol=1e-12, atol=1e-12)
