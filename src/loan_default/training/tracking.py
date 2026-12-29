"""Keep every training run and monthly report in MLflow, on this computer only.

See them in the browser (http://127.0.0.1:5000):

    mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db

The folder mlruns stays out of Git: the saved bundles contain rows of the training data.
"""
import os
import subprocess
from pathlib import Path

os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")  # sends nothing about us to MLflow
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")  # no advertisement in the output

import mlflow  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "mlruns"


def log_run(experiment: str, params: dict, metrics: dict, tags: dict, files: list[Path]) -> None:
    """`metrics` may be nested: {"live": {"test": {"recall": 0.7}}} becomes live.test.recall."""
    FOLDER.mkdir(exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{(FOLDER / 'mlflow.db').as_posix()}")
    if mlflow.get_experiment_by_name(experiment) is None:
        mlflow.create_experiment(experiment, (FOLDER / "files" / experiment).as_uri())
    mlflow.set_experiment(experiment)
    with mlflow.start_run(tags={**tags, "git_commit": _git_commit()}):
        mlflow.log_params(params)
        mlflow.log_metrics(_flat(metrics))
        for path in files:
            if path.is_dir():
                mlflow.log_artifacts(str(path), path.name)
            else:
                mlflow.log_artifact(str(path))


def _flat(values: dict, prefix: str = "") -> dict[str, float]:
    flat: dict[str, float] = {}
    for name, value in values.items():
        if isinstance(value, dict):
            flat |= _flat(value, f"{prefix}{name}.")
        else:
            flat[(prefix + name).replace("+", " plus")] = value
    return flat


def _git_commit() -> str:
    """Says "+ changes" if some code was not committed."""
    def git(*words: str) -> str:
        done = subprocess.run(["git", *words], cwd=ROOT, capture_output=True, text=True)
        return done.stdout.strip()

    return git("rev-parse", "--short", "HEAD") + (" + changes" if git("status", "--porcelain") else "")
