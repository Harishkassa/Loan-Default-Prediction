"""Create the database named in .env and bring its tables up to date. Safe to run again.

Run from anywhere: python scripts/create_database.py
"""
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from loan_default.database.connection import database_url, make_engine
from loan_default.settings import saved_or_new_secret

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def main() -> None:
    url = database_url()
    # A new database can only be created from another one; "postgres" always exists.
    server = make_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as connection:
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
        )
        if not exists:
            name = server.dialect.identifier_preparer.quote(url.database)
            connection.execute(text(f"CREATE DATABASE {name} ENCODING 'UTF8' TEMPLATE template0"))
    server.dispose()

    engine = make_engine(url)
    command.upgrade(Config(ALEMBIC_INI), "head")
    saved_or_new_secret("AUTH_SECRET")  # signs the login tokens
    saved_or_new_secret("REDIS_PASSWORD")  # used by compose.yaml and messaging/redis_connection.py
    print(f"Database {url.database}: {'already there' if exists else 'created'}")
    print("Tables:", ", ".join(sorted(inspect(engine).get_table_names())))
    engine.dispose()


if __name__ == "__main__":
    main()
