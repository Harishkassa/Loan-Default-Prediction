"""Make a candidate the live model, or go back to an earlier one. Only a person starts this.

The whole bundle is switched: model, cleaning tools, encoder and threshold together.
"""
import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from loan_default.errors import NotAllowedError
from loan_default.ml.bundle import ModelBundle
from loan_default.settings import LIVE_MODEL_FILE, live_version

BUNDLES = Path(__file__).resolve().parents[3] / "artifacts" / "bundles"


def reasons_against(report: dict, max_fairness_gap: float) -> list[str]:
    """Why the candidate must not go live. Empty = it is better than the live model.

    Better means: cheaper on every check, AUC not lower on any, and fair on all.
    """
    reasons = []
    for check, new in report["candidate"]["checks"].items():
        old = report["live"]["checks"][check]
        if new["business_cost"] >= old["business_cost"]:
            reasons.append(
                f"{check}: costs Rs. {new['business_cost']:,}, live costs Rs. {old['business_cost']:,}"
            )
        if new["roc_auc"] < old["roc_auc"]:
            reasons.append(f"{check}: AUC {new['roc_auc']}, live has {old['roc_auc']}")
        if new["fairness_gap"] > max_fairness_gap:
            reasons.append(
                f"{check}: age-group gap {new['fairness_gap']} is above {max_fairness_gap}"
            )
    return reasons


def promote(
    candidate_folder: Path, report: dict, bundles: Path = BUNDLES, live_file: Path = LIVE_MODEL_FILE
) -> str:
    """Save the candidate as the next version and make it live. Returns its name, such as v2."""
    candidate = ModelBundle.load(candidate_folder)
    if report["candidate"]["bundle_id"] != candidate.metadata["bundle_id"]:
        raise NotAllowedError("The report belongs to another candidate: run dvc repro again")
    if report["live"]["version"] != live_version(live_file):
        raise NotAllowedError("The report compares with another live model: run dvc repro again")
    if not report["better"]:
        raise NotAllowedError("The candidate is not better than the live model")

    numbers = [int(f.name[1:]) for f in bundles.iterdir() if re.fullmatch(r"v\d+", f.name)]
    version = f"v{max(numbers, default=0) + 1}"
    metadata = {
        **candidate.metadata,
        "promoted_at_utc": datetime.now(timezone.utc).isoformat(),
        "checks": report["candidate"]["checks"],
    }
    replace(candidate, version=version, metadata=metadata).save(bundles / version)
    make_live(version, bundles, live_file)
    return version


def make_live(version: str, bundles: Path = BUNDLES, live_file: Path = LIVE_MODEL_FILE) -> None:
    """Write this version into configs/live_model.txt. The API uses it after a restart."""
    if not re.fullmatch(r"v\d+", version) or not (bundles / version).is_dir():
        raise NotAllowedError(f"There is no bundle {version} in {bundles}")
    ModelBundle.load(bundles / version)  # raises if it is damaged
    live_file.write_text(f"{version}\n", encoding="utf-8")
