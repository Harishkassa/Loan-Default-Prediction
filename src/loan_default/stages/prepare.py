"""Step 3: fit the cleaning tools and the encoder, and make the model's 28 columns.

Both are fitted again at every retraining, and stay together with the model trained on their result.
"""
import pandas as pd
from omegaconf import DictConfig

from loan_default.cleaning import Cleaner
from loan_default.constants import TARGET
from loan_default.data.split import split_fit_validation
from loan_default.ml.encoding import FeatureEncoder
from loan_default.ml.features import build_features
from loan_default.stages import ROOT, stage


@stage
def main(cfg: DictConfig) -> None:
    work = ROOT / cfg.work
    folder = work / "prepared"
    folder.mkdir(exist_ok=True)

    train = pd.read_parquet(work / "train.parquet")
    cleaner = Cleaner().fit(train)
    X_fit, X_validation, y_fit, y_validation = split_fit_validation(
        build_features(cleaner.transform(train)),
        train[TARGET],
        cfg.data.validation_size,
        cfg.data.validation_seed,
    )
    encoder = FeatureEncoder().fit(X_fit)
    cleaner.save(folder / "cleaner.pkl")
    encoder.save(folder / "encoder.pkl")
    for name, X, y in (("fit", X_fit, y_fit), ("validation", X_validation, y_validation)):
        encoder.transform(X).assign(**{TARGET: y}).to_parquet(folder / f"{name}.parquet", index=False)
        print(f"{name}: {len(X):,} rows")


if __name__ == "__main__":
    main()
