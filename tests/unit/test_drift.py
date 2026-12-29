"""A drift warning needs both: a change that is not chance (p-value) and a big one (PSI)."""
import numpy as np
import pandas as pd
import pytest

from loan_default.monitoring.drift import PSI_LIMIT, drift_limit, psi, run_drift_report


def people(n, seed, income_times=1.0, renters=0.5):
    r = np.random.default_rng(seed)
    return pd.DataFrame({
        "Income": r.lognormal(11, 0.5, n) * income_times,
        "Home_ownership": r.choice(["RENT", "OWN"], n, p=[renters, 1 - renters]),
    })


@pytest.fixture
def check(tmp_path):
    training = people(20_000, seed=1)
    return lambda current: run_drift_report(training, current, tmp_path / "drift.html")


def test_a_small_change_gives_no_warning_even_if_it_is_not_chance(check):
    for column, result in check(people(5_000, seed=2, income_times=1.1, renters=0.55)).items():
        assert result["p_value"] < drift_limit(2), column  # the p-value alone would warn
        assert 0 < result["psi"] < PSI_LIMIT and not result["drifted"], column


def test_a_big_change_gives_a_warning(check):
    for column, result in check(people(300, seed=2, income_times=1.6, renters=0.8)).items():
        assert result["p_value"] < drift_limit(2), column
        assert result["psi"] >= PSI_LIMIT and result["drifted"], column


def test_a_big_psi_that_may_be_chance_gives_no_warning(check):
    result = check(people(15, seed=2))["Income"]
    assert result["psi"] >= PSI_LIMIT and result["p_value"] > drift_limit(2)
    assert not result["drifted"]


def test_psi_of_categories():
    before = pd.Series(["RENT"] * 50 + ["OWN"] * 50)
    now = pd.Series(["RENT"] * 80 + ["OWN"] * 20 + [None] * 40)  # blanks are left out
    assert psi(before, before, number=False) == 0
    assert psi(before, now, number=False) == pytest.approx(0.3 * np.log(1.6) - 0.3 * np.log(0.4))
    new = pd.Series(["RENT"] * 50 + ["OTHER"] * 50)  # one category is new, one is gone
    assert np.isfinite(psi(before, new, number=False)) and psi(before, new, number=False) > PSI_LIMIT


def test_psi_boxes_of_numbers_come_from_the_training_rows():
    training = pd.Series(range(1, 101))  # boxes 1-10, 11-20, ...
    assert psi(training, pd.Series(range(5, 101, 10)), number=True) == pytest.approx(0)
    lowest_two = pd.Series([5] * 50 + [15] * 50)
    expected = 2 * 0.4 * np.log(5) + 8 * (0.0001 - 0.1) * np.log(0.001)
    assert psi(training, lowest_two, number=True) == pytest.approx(expected)
    mostly_zero = pd.Series([0.0] * 80 + [1.0] * 20)  # the same value fills several boxes
    assert psi(mostly_zero, mostly_zero, number=True) == 0
    assert psi(mostly_zero, 1 - mostly_zero, number=True) > PSI_LIMIT
