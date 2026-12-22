"""Build artifacts/bundles/v1 from the existing model and encoder plus a newly fitted Cleaner.

Nothing is retrained and no existing file is changed. Stops if the v1 folder already exists.
Run from anywhere: python scripts/build_bundle_v1.py
"""
import json
from pathlib import Path

import joblib

from loan_default.cleaning import Cleaner
from loan_default.data.ingest import load_raw
from loan_default.data.split import drop_duplicates, split_train_test
from loan_default.ml.bundle import ModelBundle, file_sha256
from loan_default.ml.encoding import FeatureEncoder

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "artifacts" / "models"
RAW = ROOT / "data" / "raw" / "credit_risk_dataset.csv"
TARGET_FOLDER = ROOT / "artifacts" / "bundles" / "v1"


def main() -> None:
    source = json.loads((MODELS / "final_model_metadata.json").read_text(encoding="utf-8"))
    train, _ = split_train_test(drop_duplicates(load_raw(RAW)))

    bundle = ModelBundle(
        model=joblib.load(MODELS / "final_model.pkl"),
        encoder=FeatureEncoder.load(MODELS / "preprocessor_for_encoding.pkl"),
        cleaner=Cleaner().fit(train),
        threshold=source["final_threshold"],
        version="v1",
        metadata={
            "trained_at_utc": source["trained_at_utc"],
            "parameters": source["best_params"],
            "cost_assumptions": source["cost_assumptions"],
            "validation_metrics": source["validation_metrics"],
            "holdout_metrics": source["holdout_metrics"],
            "source_sha256": {
                path.name: file_sha256(path)
                for path in (
                    MODELS / "final_model.pkl",
                    MODELS / "preprocessor_for_encoding.pkl",
                    RAW,
                )
            },
        },
    )
    bundle.save(TARGET_FOLDER)
    print(f"Saved {TARGET_FOLDER} (bundle_id {ModelBundle.load(TARGET_FOLDER).metadata['bundle_id']})")


if __name__ == "__main__":
    main()
