import pytest

from loan_default.database.connection import SETTINGS, database_url
from loan_default.errors import DatabaseConfigError


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"

    def write(**changes):
        values = {"DB_HOST": "localhost", "DB_PORT": "5433", "DB_NAME": "loan_default",
                  "DB_USER": "postgres", "DB_PASSWORD": "made-up@pass/word", **changes}
        path.write_text("".join(f"{name}={value}\n" for name, value in values.items()))
        return path
    return write


def test_settings_are_read_and_password_is_hidden(env_file):
    url = database_url(env_file())
    assert (url.host, url.port, url.database) == ("localhost", 5433, "loan_default")
    assert url.password == "made-up@pass/word"
    assert "made-up" not in str(url) and "made-up" not in repr(url)


def test_environment_variable_wins(env_file, monkeypatch):
    monkeypatch.setenv("DB_HOST", "database")  # as Docker will do
    assert database_url(env_file()).host == "database"


def test_blank_password_is_named(env_file):
    with pytest.raises(DatabaseConfigError, match="DB_PASSWORD"):
        database_url(env_file(DB_PASSWORD=""))


def test_port_must_be_a_number(env_file):
    with pytest.raises(DatabaseConfigError, match="DB_PORT"):
        database_url(env_file(DB_PORT="abc"))
