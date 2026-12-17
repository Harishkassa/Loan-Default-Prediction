"""Connect to PostgreSQL with the settings in .env (or the same environment variables)."""
from pathlib import Path

from sqlalchemy import URL, Engine, create_engine

from loan_default.errors import ConfigError
from loan_default.settings import ENV_FILE, read_settings

SETTINGS = ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")


def database_url(env_file: str | Path = ENV_FILE) -> URL:
    """Build the address. Printing it hides the password."""
    values = read_settings(*SETTINGS, env_file=env_file)
    if not values["DB_PORT"].isdigit():
        raise ConfigError("DB_PORT in .env must be a number")
    return URL.create(
        "postgresql+psycopg",
        username=values["DB_USER"],
        password=values["DB_PASSWORD"],
        host=values["DB_HOST"],
        port=int(values["DB_PORT"]),
        database=values["DB_NAME"],
    )


def make_engine(url: URL | None = None, **options) -> Engine:
    # hide_parameters keeps applicant values out of error messages and logs.
    return create_engine(url or database_url(), hide_parameters=True, **options)
