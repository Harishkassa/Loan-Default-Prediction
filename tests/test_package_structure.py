"""Smoke test: the package installs and every planned module can be imported."""
import importlib

import loan_default

MODULES = [
    "constants", "schemas", "errors", "cleaning", "features", "encoding", "bundle",
    "predictor", "logging_store", "outcomes",
    "data", "data.ingest", "data.split",
    "database", "database.connection", "database.tables",
    "training", "training.train", "training.threshold", "training.evaluate", "training.promote",
    "monitoring", "monitoring.drift",
    "stages",
    "api", "api.main", "api.routes", "api.deps",
]


def test_version():
    assert loan_default.__version__ == "0.1.0"


def test_all_modules_import():
    for name in MODULES:
        importlib.import_module(f"loan_default.{name}")
