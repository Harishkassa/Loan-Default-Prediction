import json
import shutil
from dataclasses import replace
from pathlib import Path

import joblib
import numpy as np
import pytest
from xgboost import XGBClassifier

from loan_default.cleaning import Cleaner
from loan_default.errors import ArtifactLoadError
from loan_default.ml import bundle as bundle_module
from loan_default.ml.bundle import PARTS, ModelBundle
from loan_default.ml.encoding import FeatureEncoder

ARTIFACTS = Path(__file__).resolve().parents[2] / "artifacts"


@pytest.fixture(scope="module")
def bundle(made_up_applicants, made_up_features):
    """A tiny throwaway model, so these tests need no project data."""
    encoder = FeatureEncoder().fit(made_up_features)
    target = np.arange(len(made_up_features)) % 2
    model = XGBClassifier(n_estimators=2, max_depth=2).fit(encoder.transform(made_up_features), target)
    cleaner = Cleaner().fit(made_up_applicants)
    return ModelBundle(model, encoder, cleaner, 0.62, "test", {"note": "kept"})


@pytest.fixture
def folder(bundle, tmp_path):
    bundle.save(tmp_path / "bundle")
    return tmp_path / "bundle"


def edit_metadata(folder, **changes):
    path = folder / "metadata.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **changes}))


def test_save_and_load(bundle, folder, made_up_applicants, made_up_features):
    loaded = ModelBundle.load(folder)
    assert (loaded.threshold, loaded.version, loaded.metadata["note"]) == (0.62, "test", "kept")
    X = bundle.encoder.transform(made_up_features)
    np.testing.assert_array_equal(
        loaded.model.predict_proba(loaded.encoder.transform(made_up_features)),
        bundle.model.predict_proba(X),
    )
    assert loaded.cleaner.transform(made_up_applicants).equals(
        bundle.cleaner.transform(made_up_applicants)
    )


def test_existing_folder_is_never_overwritten(bundle, folder):
    with pytest.raises(FileExistsError):
        bundle.save(folder)
    ModelBundle.load(folder)  # still intact


def test_part_from_another_bundle_is_refused(bundle, folder, made_up_applicants, tmp_path):
    other = replace(bundle, cleaner=Cleaner().fit(made_up_applicants.head(20)), version="other")
    other.save(tmp_path / "other")
    shutil.copy(tmp_path / "other" / "cleaner.pkl", folder / "cleaner.pkl")
    with pytest.raises(ArtifactLoadError, match="cleaner.pkl does not belong"):
        ModelBundle.load(folder)


@pytest.mark.parametrize("name", [*PARTS, "metadata.json"])
def test_missing_file_is_refused(folder, name):
    (folder / name).unlink()
    with pytest.raises(ArtifactLoadError, match=name):
        ModelBundle.load(folder)


@pytest.mark.parametrize("change", [{"threshold": 0.5}, {"version": "v9"}])
def test_edited_metadata_is_refused(folder, change):
    edit_metadata(folder, **change)
    with pytest.raises(ArtifactLoadError, match="changed after saving"):
        ModelBundle.load(folder)


def test_incomplete_metadata_is_refused(folder):
    (folder / "metadata.json").write_text("{}")
    with pytest.raises(ArtifactLoadError, match="threshold"):
        ModelBundle.load(folder)


def test_other_library_version_is_refused(folder, monkeypatch):
    installed = {**bundle_module._library_versions(), "xgboost": "9.9.9"}
    monkeypatch.setattr(bundle_module, "_library_versions", lambda: installed)
    with pytest.raises(ArtifactLoadError, match="xgboost .*installed 9.9.9"):
        ModelBundle.load(folder)


def test_v1_scores_like_the_original_model(notebook_output):
    if not (ARTIFACTS / "bundles" / "v1").exists():
        pytest.skip("bundle v1 is not in this checkout: run scripts/build_bundle_v1.py")
    v1 = ModelBundle.load(ARTIFACTS / "bundles" / "v1")
    assert (v1.version, v1.threshold) == ("v1", 0.62)

    X = v1.encoder.transform(notebook_output("raw_X_holdout.csv"))
    scores = v1.model.predict_proba(X)[:, 1]
    original = joblib.load(ARTIFACTS / "models" / "final_model.pkl")
    np.testing.assert_array_equal(scores, original.predict_proba(X)[:, 1])
    np.testing.assert_array_equal(
        scores >= v1.threshold, np.load(ARTIFACTS / "predictions" / "fair_prediction.npy")
    )
