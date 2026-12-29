"""Step 2: rows for training and rows that only check the result.

The old test rows are always the same 6,484. Of our own loans the newest ones are for checking,
because the model will be used on customers who come later than the ones it learned from.
"""
import pandas as pd
from omegaconf import DictConfig

from loan_default.constants import INPUT_FIELDS, TARGET
from loan_default.data.ingest import load_raw
from loan_default.data.split import drop_duplicates, split_train_test
from loan_default.stages import ROOT, stage


@stage
def main(cfg: DictConfig) -> None:
    work, columns = ROOT / cfg.work, [*INPUT_FIELDS, TARGET]
    train, test = split_train_test(drop_duplicates(load_raw(ROOT / cfg.data.raw)))
    new = pd.read_parquet(work / "new_loans.parquet")  # the oldest first
    cut = len(new) - round(len(new) * cfg.retraining.check_share)
    if len(new):
        train = pd.concat([train[columns], new[columns].iloc[:cut]], ignore_index=True)
    for name, rows in {"train": train, "test": test, "new_check": new.iloc[cut:]}.items():
        rows[columns].to_parquet(work / f"{name}.parquet", index=False)
        print(f"{name}: {len(rows):,} rows")


if __name__ == "__main__":
    main()
