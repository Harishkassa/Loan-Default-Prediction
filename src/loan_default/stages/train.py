"""Step 4: train the model, choose its threshold and save both as a candidate bundle.

The live model is not touched. No time is saved in the bundle, so the same data and settings give
the same files; MLflow has the time.
"""
import shutil

import pandas as pd
from omegaconf import DictConfig, OmegaConf

from loan_default.cleaning import Cleaner
from loan_default.constants import TARGET
from loan_default.ml.bundle import ModelBundle, file_sha256
from loan_default.ml.encoding import FeatureEncoder
from loan_default.stages import ROOT, stage
from loan_default.training.evaluate import evaluate
from loan_default.training.threshold import find_cost_optimal_threshold
from loan_default.training.train import train_model


@stage
def main(cfg: DictConfig) -> None:
    work = ROOT / cfg.work
    fit = pd.read_parquet(work / "prepared" / "fit.parquet")
    validation = pd.read_parquet(work / "prepared" / "validation.parquet")
    parameters, costs = OmegaConf.to_container(cfg.model), OmegaConf.to_container(cfg.cost)

    model = train_model(fit.drop(columns=TARGET), fit[TARGET], parameters)
    scores = model.predict_proba(validation.drop(columns=TARGET))[:, 1]
    threshold = find_cost_optimal_threshold(validation[TARGET], scores, **costs)
    data = {"raw": ROOT / cfg.data.raw, "new_loans": work / "new_loans.parquet"}
    bundle = ModelBundle(
        model=model,
        encoder=FeatureEncoder.load(work / "prepared" / "encoder.pkl"),
        cleaner=Cleaner.load(work / "prepared" / "cleaner.pkl"),
        threshold=threshold,
        version="candidate",
        metadata={
            "parameters": parameters,
            "costs": costs,
            "validation_metrics": evaluate(validation[TARGET], scores, threshold, **costs),
            "data_sha256": {name: file_sha256(path) for name, path in data.items()},
        },
    )
    folder = work / "candidate"
    if folder.exists():
        shutil.rmtree(folder)  # the earlier candidate; DVC and MLflow keep a copy
    bundle.save(folder)
    print(f"Candidate saved, threshold {threshold}")


if __name__ == "__main__":
    main()
