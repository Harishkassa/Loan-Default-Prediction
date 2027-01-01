"""Where MLflow keeps the training runs and the monthly reports."""
from pathlib import Path

from loan_default.training import tracking

ROOT = Path(__file__).resolve().parents[2]


def test_the_records_go_into_the_folder_that_git_ignores():
    # The saved bundles contain rows of the training data, and .gitignore has only /mlruns.
    assert ROOT / "mlruns" == tracking.FOLDER
