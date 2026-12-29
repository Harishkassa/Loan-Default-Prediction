"""How good and how fair a model's scores are (notebooks 06 and 07)."""
import numpy as np
import pandas as pd
from sklearn.metrics import auc, brier_score_loss, precision_recall_curve, roc_auc_score

from loan_default.constants import AGE_FIX, AGE_GROUP_BINS, AGE_GROUP_LABELS, ENTRY_ERROR_LIMIT
from loan_default.training.threshold import business_cost


def evaluate(
    y, scores, threshold: float, missed_defaulter: float, wrongly_rejected: float
) -> dict[str, float]:
    """The notebook's numbers. `y` must contain both defaults and repaid loans."""
    y, scores = np.asarray(y).astype(int), np.asarray(scores)
    rejected = scores >= threshold
    tp, fp = int((rejected & (y == 1)).sum()), int((rejected & (y == 0)).sum())
    precisions, recalls, _ = precision_recall_curve(y, scores)
    return {
        "roc_auc": round(float(roc_auc_score(y, scores)), 4),
        "pr_auc": round(float(auc(recalls, precisions)), 4),
        "brier_score": round(float(brier_score_loss(y, scores)), 4),
        "precision": round(tp / (tp + fp), 4) if tp + fp else 0.0,
        "recall": round(tp / int(y.sum()), 4),
        "missed_defaulters": int(y.sum()) - tp,
        "wrongly_rejected": fp,
        "business_cost": business_cost(y, rejected, missed_defaulter, wrongly_rejected),
        "n_rows": len(y),
    }


def age_groups(age: pd.Series) -> pd.Series:
    """The model's age groups, with 60+ joined to 46-60 because it has very few people."""
    fixed = age.where(age < ENTRY_ERROR_LIMIT, AGE_FIX)  # as the Cleaner does
    groups = pd.cut(fixed, bins=list(AGE_GROUP_BINS), labels=list(AGE_GROUP_LABELS))
    return groups.astype(str).replace("60+", "46-60")


def fairness_gap(y, rejected, age: pd.Series) -> float:
    """Equalized-odds gap: among people with the same real result, the largest difference between
    age groups in how often they are rejected. 0 = no difference."""
    rows = pd.DataFrame({
        "y": np.asarray(y), "rejected": np.asarray(rejected, dtype=float),
        "group": age_groups(age).to_numpy(),
    })
    rates = rows.groupby(["y", "group"])["rejected"].mean().unstack("y")
    return round(float((rates.max() - rates.min()).max()), 4)
