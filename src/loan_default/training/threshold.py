"""Choose the score from which an applicant is rejected (notebook 06)."""
import numpy as np


def business_cost(y, rejected, missed_defaulter: float, wrongly_rejected: float) -> int:
    """Rs. lost by approved defaulters and rejected good customers."""
    y, rejected = np.asarray(y, dtype=bool), np.asarray(rejected, dtype=bool)
    return int((y & ~rejected).sum() * missed_defaulter + (~y & rejected).sum() * wrongly_rejected)


def find_cost_optimal_threshold(
    y, scores, missed_defaulter: float, wrongly_rejected: float
) -> float:
    """The cheapest of 0.05, 0.06 ... 0.95 (the lowest of equals). Use validation rows, never test."""
    candidates = np.round(np.arange(0.05, 0.951, 0.01), 2)
    scores = np.asarray(scores)
    costs = [business_cost(y, scores >= t, missed_defaulter, wrongly_rejected) for t in candidates]
    return float(candidates[int(np.argmin(costs))])
