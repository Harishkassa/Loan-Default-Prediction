"""Invented people, for tests that must also run on GitHub, where there is no data and no model."""
import numpy as np
import pandas as pd

from loan_default.constants import (
    CREDIT_RATING_VALUES,
    HOME_OWNERSHIP_VALUES,
    INTEREST_RATES,
    LOAN_INTENT_VALUES,
    TARGET,
)


def made_up_people(n, seed):
    """Who asks for more than about 35% of the income mostly defaults."""
    r = np.random.default_rng(seed)
    age, income = r.integers(20, 70, n), r.integers(20, 200, n) * 1000
    share = r.uniform(0.05, 0.5, n).round(2)
    rating = r.choice(CREDIT_RATING_VALUES, n)
    return pd.DataFrame({
        "Age": age, "Income": income, "Home_ownership": r.choice(HOME_OWNERSHIP_VALUES, n),
        "Employment_length": r.integers(0, 5, n).astype(float),
        "Loan_intent": r.choice(LOAN_INTENT_VALUES, n), "internal_credit_rating": rating,
        "Loan_amount": (income * share).round(), "Interest_rate": [INTEREST_RATES[x] for x in rating],
        "Loan_percent_income": share, "Default": r.choice(["Y", "N"], n),
        "Credit_history_length": r.integers(2, 15, n),
        TARGET: (share + r.normal(0, 0.1, n) > 0.35).astype(int),
    })
