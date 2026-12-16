"""Connect to PostgreSQL with the settings in .env (or the same environment variables)."""
import os
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import URL, Engine, create_engine

from loan_default.errors import DatabaseConfigError

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
SETTINGS = ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")


def database_url(env_file: str | Path = ENV_FILE) -> URL:
    """Build the address. Environment variables win over the file. Printing it hides the password."""
    values = {**dotenv_values(env_file), **os.environ}
    missing = [name for name in SETTINGS if not values.get(name)]
    if missing:
        raise DatabaseConfigError(f"Not set in .env: {', '.join(missing)}")
    if not values["DB_PORT"].isdigit():
        raise DatabaseConfigError("DB_PORT in .env must be a number")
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
