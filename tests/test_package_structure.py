"""Smoke test: the package installs and every planned module can be imported."""
import importlib

import loan_default

MODULES = [
    "constants", "schemas", "errors", "cleaning", "features", "encoding", "bundle",
    "predictor", "loan_rules", "applications", "logging_store", "outcomes",
    "data", "data.ingest", "data.split",
    "database", "database.connection", "database.tables", "database.old_customers",
    "database.customers", "auth", "auth.passwords", "auth.tokens", "accounts", "settings", "mail", "password_reset", "email_codes",
    "training", "training.train", "training.threshold", "training.evaluate", "training.promote",
    "monitoring", "monitoring.drift",
    "stages",
    "api", "api.main", "api.routes", "api.deps", "api.account_routes", "api.rate_limit", "api.application_routes", "api.team_routes", "api.pages",
]


def test_version():
    assert loan_default.__version__ == "0.1.0"


def test_all_modules_import():
    for name in MODULES:
        importlib.import_module(f"loan_default.{name}")
