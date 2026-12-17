import pytest

from loan_default.errors import ConfigError
from loan_default.settings import read_settings, saved_or_new_secret


def test_new_secret_is_added_once_and_the_rest_stays(tmp_path):
    path = tmp_path / ".env"
    path.write_text("DB_USER=postgres", encoding="utf-8")  # no line end, as editors may leave it
    secret = saved_or_new_secret("MADE_UP_SECRET", env_file=path)
    assert len(secret) >= 32
    assert saved_or_new_secret("MADE_UP_SECRET", env_file=path) == secret
    assert path.read_text(encoding="utf-8") == f"DB_USER=postgres\nMADE_UP_SECRET={secret}\n"


def test_missing_setting_is_named(tmp_path):
    with pytest.raises(ConfigError, match="MADE_UP_SETTING"):
        read_settings("MADE_UP_SETTING", env_file=tmp_path / ".env")
