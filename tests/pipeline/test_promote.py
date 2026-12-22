"""Going live and going back, in a temporary folder."""
import json
from dataclasses import replace

import numpy as np
import pytest
from xgboost import XGBClassifier

from loan_default.cleaning import Cleaner
from loan_default.errors import ArtifactLoadError, ConfigError, NotAllowedError
from loan_default.ml.bundle import ModelBundle
from loan_default.ml.encoding import FeatureEncoder
from loan_default.settings import live_version
from loan_default.training.promote import make_live, promote, reasons_against

OLD = {"business_cost": 1000, "roc_auc": 0.94, "fairness_gap": 0.05}


def compare(**changes):
    report = {"candidate": {"checks": {"test": {**OLD, "business_cost": 900, **changes}}},
              "live": {"checks": {"test": OLD}}}
    return reasons_against(report, 0.10)


def test_better_means_cheaper_not_worse_and_fair():
    assert compare() == []
    assert "costs" in compare(business_cost=1000)[0]  # equal is not better
    assert "AUC" in compare(roc_auc=0.9399)[0]
    assert "age-group" in compare(fairness_gap=0.11)[0]
    assert len(compare(business_cost=2000, roc_auc=0.5, fairness_gap=0.5)) == 3


def test_every_check_counts():
    report = {"candidate": {"checks": {"test": {**OLD, "business_cost": 1}, "new_loans": OLD}},
              "live": {"checks": {"test": OLD, "new_loans": OLD}}}
    assert [r.split(":")[0] for r in reasons_against(report, 0.10)] == ["new_loans"]


@pytest.fixture
def place(tmp_path, made_up_applicants, made_up_features):
    """A live v1, a candidate and its report. Returns (candidate, report, bundles, live_file)."""
    encoder = FeatureEncoder().fit(made_up_features)
    y = np.arange(60) % 2
    model = XGBClassifier(n_estimators=2, max_depth=2).fit(encoder.transform(made_up_features), y)
    live = ModelBundle(model, encoder, Cleaner().fit(made_up_applicants), 0.62, "v1")
    live.save(tmp_path / "bundles" / "v1")
    replace(live, threshold=0.5, version="candidate").save(tmp_path / "candidate")
    bundle_id = ModelBundle.load(tmp_path / "candidate").metadata["bundle_id"]
    report = {"better": True, "live": {"version": "v1"},
              "candidate": {"bundle_id": bundle_id, "checks": {"test": OLD}}}
    live_file = tmp_path / "live_model.txt"
    live_file.write_bytes(b"v1\r\n")
    return tmp_path / "candidate", report, tmp_path / "bundles", live_file


def test_go_live_and_back(place):
    candidate, report, bundles, live_file = place
    assert promote(*place) == "v2" == live_version(live_file)
    new = ModelBundle.load(bundles / "v2")
    assert (new.version, new.threshold) == ("v2", 0.5) and new.metadata["checks"] == {"test": OLD}
    assert ModelBundle.load(bundles / "v1").threshold == 0.62  # the old one stays

    make_live("v1", bundles, live_file)
    assert live_version(live_file) == "v1"


@pytest.mark.parametrize("change, reason", [
    ({"better": False}, "not better"),
    ({"live": {"version": "v7"}}, "another live model"),
    ({"candidate": {"bundle_id": "x", "checks": {}}}, "another candidate"),
])
def test_refused_promotion_changes_nothing(place, change, reason):
    candidate, report, bundles, live_file = place
    with pytest.raises(NotAllowedError, match=reason):
        promote(candidate, report | change, bundles, live_file)
    assert live_version(live_file) == "v1" and [f.name for f in bundles.iterdir()] == ["v1"]


def test_a_damaged_or_missing_bundle_never_goes_live(place):
    _, _, bundles, live_file = place
    with pytest.raises(NotAllowedError):
        make_live("v9", bundles, live_file)
    with pytest.raises(NotAllowedError):
        make_live("../candidate", bundles, live_file)
    (bundles / "v1" / "metadata.json").write_text(json.dumps({}))
    with pytest.raises(ArtifactLoadError):
        make_live("v1", bundles, live_file)


@pytest.mark.parametrize("text", ["", "v", "V1", "v1 v2", "../v1"])
def test_a_wrong_live_model_file_stops_the_start(tmp_path, text):
    file = tmp_path / "live_model.txt"
    with pytest.raises(ConfigError):
        live_version(file)  # missing
    file.write_text(text)
    with pytest.raises(ConfigError, match="live_model.txt"):
        live_version(file)


def test_the_repository_names_a_live_model():
    assert live_version()
