"""Connect to PostgreSQL with the settings in .env (or the same environment variables)."""
from pathlib import Path

from sqlalchemy import URL, Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from loan_default.errors import ConfigError
from loan_default.settings import ENV_FILE, read_settings

# Up to 15 connections for one server process: 5 stay open, 10 more open when it is busy.
POOL = {
    "pool_size": 5,
    "max_overflow": 10,
    "pool_timeout": 10,  # seconds to wait for a free one; then the answer is 503
    "pool_recycle": 1800,  # seconds; a firewall may silently cut older ones
    "pool_pre_ping": True,  # replaces a dead connection instead of failing the request
}
CONNECT_TIMEOUT = 5  # seconds
# Only for the API: a query that takes longer is stopped, and the answer is 503. Scripts, such as the
# import of the old customers, may take longer.
QUERY_TIMEOUT = 5  # seconds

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


def make_engine(
    url: URL | None = None, query_timeout: float | None = None, **options
) -> Engine:
    connect_args = {"connect_timeout": CONNECT_TIMEOUT, **options.pop("connect_args", {})}
    if query_timeout:
        limit = f"-c statement_timeout={int(query_timeout * 1000)}"
        connect_args["options"] = f"{connect_args.get('options', '')} {limit}".strip()
    options["connect_args"] = connect_args
    # hide_parameters keeps applicant values out of error messages and logs.
    return create_engine(url or database_url(), hide_parameters=True, **{**POOL, **options})


def database_answers(engine: Engine) -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return False
    return True
