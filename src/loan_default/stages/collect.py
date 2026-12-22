"""Step 1: our own loans whose result is known, from the database.

This step always runs. Until there are enough loans it writes an empty file; then nothing has
changed for the later steps and DVC skips them.
"""
from datetime import datetime, timezone

from omegaconf import DictConfig
from sqlalchemy.orm import Session

from loan_default.constants import TARGET
from loan_default.database.connection import make_engine
from loan_default.services.loan_rules import day_in_india
from loan_default.stages import ROOT, stage
from loan_default.training.own_loans import finished_loans


@stage
def main(cfg: DictConfig) -> None:
    rules, work = cfg.retraining, ROOT / cfg.work
    engine = make_engine()
    with Session(engine) as session:
        loans = finished_loans(session, day_in_india(datetime.now(timezone.utc)), rules.after_months)
    engine.dispose()
    defaults = int(loans[TARGET].sum())
    print(f"Own loans that started {rules.after_months} or more months ago: {len(loans):,}, "
          f"{defaults:,} of them defaults (needed: {rules.min_loans:,} and {rules.min_defaults:,})")
    if len(loans) < rules.min_loans or defaults < rules.min_defaults:
        print("Not enough yet, so none is used")
        loans = loans.iloc[:0]
    work.mkdir(parents=True, exist_ok=True)
    loans.to_parquet(work / "new_loans.parquet", index=False)


if __name__ == "__main__":
    main()
