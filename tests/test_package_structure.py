"""Every module can be imported, and each folder uses only the folders it may use."""
import ast
import importlib
import pkgutil
from pathlib import Path

import pytest

import loan_default

ROOT = Path(loan_default.__file__).parent
MODULES = [m.name for m in pkgutil.walk_packages([str(ROOT)], "loan_default.")]

# What each folder may import. The files beside the folders (constants, errors, settings, schemas,
# cleaning) are "shared": every folder may use them, and they use nothing but each other.
MAY_USE = {
    "shared": set(),
    # the running app, from the bottom up
    "database": set(),
    "messaging": set(),
    "ml": set(),
    "services": {"database", "messaging", "ml"},
    "api": {"services", "database", "messaging", "ml"},
    # the work beside it: old data, training and reports. The app never needs these.
    "data": {"services", "database"},
    "training": {"services", "database", "ml"},
    "monitoring": {"services", "database", "messaging", "training"},
    "stages": {"services", "database", "ml", "data", "training"},
}


def folder_of(module):
    """loan_default.api.main -> api; loan_default.errors -> shared"""
    parts = module.split(".")
    return parts[1] if len(parts) > 1 and (ROOT / parts[1]).is_dir() else "shared"


def imports_of(file):
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            # "from loan_default.services import loans" and "from loan_default import services"
            yield from (f"{node.module}.{name.name}" for name in node.names)
        elif isinstance(node, ast.Import):
            yield from (name.name for name in node.names)


def test_version():
    assert loan_default.__version__ == "0.1.0"


@pytest.mark.parametrize("name", MODULES)
def test_all_modules_import(name):
    importlib.import_module(name)


@pytest.mark.parametrize("file", sorted(ROOT.rglob("*.py")), ids=lambda f: f.relative_to(ROOT).as_posix())
def test_uses_only_what_it_may(file):
    own = folder_of(".".join(["loan_default", *file.relative_to(ROOT).with_suffix("").parts]))
    used = {folder_of(name) for name in imports_of(file) if name.startswith("loan_default.")}
    assert used <= {own, "shared"} | MAY_USE[own]


def test_live_model_needs_the_cleaner_where_it_is():
    """artifacts/bundles/v1/cleaner.pkl remembers this name. Moving the file breaks the live model."""
    from loan_default.cleaning import Cleaner

    assert Cleaner.__module__ == "loan_default.cleaning"
