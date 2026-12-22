"""The report of one month: a drift check and an approval-rate check. Run it every month.

    python scripts/monthly_report.py                    last month
    python scripts/monthly_report.py --month 2026-12

Saved in reports/monthly/<month>/ (open report.html) and in MLflow. The training rows come from the
pipeline, so dvc repro must have run once.
"""
import argparse
import json
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy.orm import Session

from loan_default.database.connection import make_engine
from loan_default.monitoring.monthly import monthly_report
from loan_default.monitoring.report_page import report_page
from loan_default.services.loan_rules import add_months, day_in_india
from loan_default.settings import live_version
from loan_default.stages import ROOT
from loan_default.training.tracking import log_run


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--month", type=lambda text: datetime.strptime(text, "%Y-%m").date())
    this_month = day_in_india(datetime.now(timezone.utc)).replace(day=1)
    month = parser.parse_args().month or add_months(this_month, -1)

    training = ROOT / "pipeline" / "train.parquet"
    if not training.exists():
        raise SystemExit("The training rows are missing. Run: dvc repro")
    folder = ROOT / "reports" / "monthly" / f"{month:%Y-%m}"
    folder.mkdir(parents=True, exist_ok=True)
    engine = make_engine()
    with Session(engine) as session:
        summary = monthly_report(session, pd.read_parquet(training), month, folder)
    engine.dispose()
    numbers, page = folder / "summary.json", folder / "report.html"
    numbers.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    page.write_text(report_page(summary), encoding="utf-8")

    checks = {
        "Drift check": summary.get("drift", {}),
        "Approval rates by age group": summary.get("approval", {}),
    }
    drift, approval = checks.values()
    log_run(
        "monthly-report",
        params={"month": summary["month"]},
        metrics={
            "applications": summary["applications"],
            "drift_warnings": len(drift.get("warnings", [])),
            "approval_warnings": len(approval.get("warnings", [])),
            "p_value": {c: r["p_value"] for c, r in drift.get("columns", {}).items()},
            "approval_rate": {g: a["rate"] for g, a in approval.get("groups", {}).items()},
        },
        tags={"live_bundle": live_version()},
        files=[file for file in (numbers, page, folder / "drift.html") if file.exists()],
    )
    print(f"{summary['month']}: {summary['applications']} applications. Open {page}")
    if "note" in summary:
        print(summary["note"])
        return
    for name, check in checks.items():
        print(f"{name}:")
        for warning in check["warnings"] or ["No warnings"]:
            print(f"  - {warning}")


if __name__ == "__main__":
    main()
