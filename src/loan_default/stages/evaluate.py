"""Step 5: compare the candidate with the live model on the same rows, and keep the result.

Both get the raw rows through Predictor, exactly as in the API. Nothing goes live here: that is
scripts/promote.py, and only a person runs it.
"""
import json

import pandas as pd
from omegaconf import DictConfig

from loan_default.constants import TARGET
from loan_default.ml.bundle import ModelBundle
from loan_default.ml.predictor import Predictor
from loan_default.settings import live_version
from loan_default.stages import ROOT, stage
from loan_default.training.evaluate import evaluate, fairness_gap
from loan_default.training.promote import BUNDLES, reasons_against
from loan_default.training.tracking import log_run


@stage
def main(cfg: DictConfig) -> None:
    work = ROOT / cfg.work
    candidate = ModelBundle.load(work / "candidate")
    version = live_version()
    live = ModelBundle.load(BUNDLES / version)
    checks = {"test": pd.read_parquet(work / "test.parquet")}
    new = pd.read_parquet(work / "new_check.parquet")
    if len(new):
        checks["new_loans"] = new

    report = {
        "candidate": _results(candidate, checks, cfg.cost),
        "live": _results(live, checks, cfg.cost),
    }
    reasons = reasons_against(report, cfg.promotion.max_fairness_gap)
    report |= {"better": not reasons, "reasons_against": reasons}
    path = work / "report.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    facts = candidate.metadata
    log_run(
        "training",
        params={**facts["parameters"], **facts["costs"], "threshold": candidate.threshold},
        metrics={
            "validation": facts["validation_metrics"],
            "candidate": report["candidate"]["checks"],
            "live": report["live"]["checks"],
        },
        tags={
            "bundle_id": facts["bundle_id"], "compared_with": version, "better": str(not reasons),
            **{f"data_{name}": value for name, value in facts["data_sha256"].items()},
        },
        files=[path, work / "candidate"],
    )
    print_comparison(report)


def _results(bundle: ModelBundle, checks: dict[str, pd.DataFrame], costs: DictConfig) -> dict:
    results = {}
    for name, rows in checks.items():
        scores = pd.Series([p.score for p in Predictor(bundle).predict(rows.to_dict("records"))])
        results[name] = {
            **evaluate(rows[TARGET], scores, bundle.threshold, **costs),
            "fairness_gap": fairness_gap(rows[TARGET], scores >= bundle.threshold, rows["Age"]),
        }
    return {
        "version": bundle.version,
        "bundle_id": bundle.metadata["bundle_id"],
        "threshold": bundle.threshold,
        "checks": results,
    }


def print_comparison(report: dict) -> None:
    for check, candidate in report["candidate"]["checks"].items():
        live = report["live"]["checks"][check]
        print(f"\n{f'{check}, {candidate["n_rows"]:,} rows':<24}{'candidate':>12}{'live':>12}")
        for name in ("business_cost", "roc_auc", "recall", "precision", "fairness_gap"):
            print(f"  {name:<22}{candidate[name]!s:>12}{live[name]!s:>12}")
    print("\nThe candidate is better." if report["better"] else "\nThe candidate is NOT better:")
    for reason in report["reasons_against"]:
        print(f"  - {reason}")


if __name__ == "__main__":
    main()
