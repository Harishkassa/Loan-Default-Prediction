"""Evidently drift report: do the applicants still look like the ones the model learned from?"""
import os
from pathlib import Path

import numpy as np
import pandas as pd

os.environ.setdefault("DO_NOT_TRACK", "1")  # Evidently sends nothing about us

from evidently import DataDefinition, Dataset, Report  # noqa: E402
from evidently.presets import DataDriftPreset  # noqa: E402

from loan_default.constants import NUMERIC_COLUMNS  # noqa: E402

ALPHA = 0.05  # for all columns together, as in notebook 08
PSI_LIMIT = 0.2  # a change this big matters (a common rule)
PSI_BOXES = 10
_EMPTY_BOX = 0.0001  # stands for a share of 0, which has no logarithm


def drift_limit(columns: int) -> float:
    """A p-value below this means the change is not chance."""
    return ALPHA / columns


def run_drift_report(reference: pd.DataFrame, current: pd.DataFrame, path: Path) -> dict[str, dict]:
    """Save the report as a web page and return {column: {"p_value", "psi", "drifted"}}.

    Drifted means both: the change is not chance (p-value) and it is big (PSI). With many rows even
    a tiny change has a small p-value. The p-values are those of notebook 08: Kolmogorov-Smirnov for
    numbers, chi-square for categories, and the limit divided by the number of columns. Blanks are
    left out. The web page itself only knows the p-values.
    """
    numbers = [c for c in current if c in NUMERIC_COLUMNS]
    columns = DataDefinition(
        numerical_columns=numbers, categorical_columns=[c for c in current if c not in numbers]
    )
    limit = drift_limit(len(current.columns))
    report = Report([DataDriftPreset(
        num_method="ks", num_threshold=limit, cat_method="chisquare", cat_threshold=limit
    )]).run(
        Dataset.from_pandas(current, columns), Dataset.from_pandas(reference[list(current)], columns)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    report.save_html(str(path))
    p_values = {
        m["config"]["column"]: float(m["value"])
        for m in report.dict()["metrics"] if "column" in m["config"]
    }
    results = {}
    for column, p in p_values.items():
        size = psi(reference[column], current[column], number=column in numbers)
        results[column] = {
            "p_value": round(p, 5), "psi": round(size, 4), "drifted": p < limit and size >= PSI_LIMIT
        }
    return results


def psi(reference: pd.Series, current: pd.Series, number: bool) -> float:
    """Population stability index: how much the shares of the boxes differ. 0 means not at all.

    Numbers go into 10 boxes with the same number of reference rows each (fewer if many rows have
    the same value). Every category is a box.
    """
    reference, current = reference.dropna(), current.dropna()
    if number:
        edges = np.unique(np.quantile(reference, np.linspace(0, 1, PSI_BOXES + 1)[1:-1]))
        reference = pd.Series(np.searchsorted(edges, reference))
        current = pd.Series(np.searchsorted(edges, current))
    shares = pd.concat(
        [reference.value_counts(normalize=True), current.value_counts(normalize=True)], axis=1
    ).fillna(0).clip(lower=_EMPTY_BOX)
    before, now = shares.iloc[:, 0], shares.iloc[:, 1]
    return float(((now - before) * np.log(now / before)).sum())
