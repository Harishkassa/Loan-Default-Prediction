"""New secrets, tried on a made-up database user and a made-up .env."""
import importlib.util
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from loan_default.database.connection import database_url, make_engine

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "change_secrets.py"
USER = "test_change_secrets"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("change_secrets", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def login(engine):
    """A user of its own. Returns an engine that logs in with the password given."""
    with engine.begin() as connection:
        connection.execute(text(f"DROP ROLE IF EXISTS {USER}"))
        connection.execute(text(f"CREATE ROLE {USER} LOGIN PASSWORD 'old'"))
    engines = []

    def run(password):
        engines.append(make_engine(database_url().set(username=USER, password=password)))
        return engines[-1]
    yield run
    for used in engines:
        used.dispose()
    with engine.begin() as connection:
        connection.execute(text(f"DROP ROLE {USER}"))


def can_log_in(engine):
    try:
        with engine.connect():
            return True
    except OperationalError:
        return False


def test_all_three_change_and_the_rest_stays(script, login, tmp_path):
    env = tmp_path / ".env"
    env.write_text("DB_USER=x\nDB_PASSWORD=old\nAUTH_SECRET=old\nREDIS_PASSWORD=old\nSMTP_PASSWORD=a b c\n")
    script.change(list(script.NAMES), login("old"), env)
    values = dotenv_values(env)
    assert (values["DB_USER"], values["SMTP_PASSWORD"]) == ("x", "a b c")
    new = [values[name] for name in script.NAMES]
    assert len(set(new)) == 3 and all(len(value) >= 32 for value in new)
    assert can_log_in(login(values["DB_PASSWORD"])) and not can_log_in(login("old"))


def test_old_database_password_comes_back_if_the_file_cannot_be_written(script, login, tmp_path, monkeypatch):
    def fail(*_, **__):
        raise OSError
    monkeypatch.setattr(script, "set_key", fail)
    with pytest.raises(OSError):
        script.change(["DB_PASSWORD"], login("old"), tmp_path / ".env")
    assert can_log_in(login("old"))
