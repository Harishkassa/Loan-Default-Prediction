"""Give the app new secrets. Do this once a year, and at once if someone may have seen them.

    python scripts/change_secrets.py AUTH_SECRET REDIS_PASSWORD DB_PASSWORD

What each change does, after the restart that is printed at the end:
- AUTH_SECRET: signs the 15-minute access tokens. Nobody is logged out, the page gets new ones.
- REDIS_PASSWORD: codes and emails that are waiting are lost; a customer asks for a new code.
- DB_PASSWORD: changed in PostgreSQL first and then in .env.

The mail password (SMTP_PASSWORD) is made by the mail provider: change it there and then in .env.
"""
import argparse
import secrets
from pathlib import Path

from dotenv import set_key
from sqlalchemy import Engine

from loan_default.database.connection import make_engine
from loan_default.settings import ENV_FILE

NAMES = ("AUTH_SECRET", "REDIS_PASSWORD", "DB_PASSWORD")


def change_database_password(engine: Engine, password: str) -> None:
    """For the user in .env. PostgreSQL gets only a hash, so the password is in none of its logs."""
    with engine.connect() as connection:
        server = connection.connection.driver_connection.pgconn
        server.change_password(str(engine.url.username).encode(), password.encode())


def change(names: list[str], engine: Engine | None = None, env_file: Path = ENV_FILE) -> None:
    for name in names:
        value = secrets.token_urlsafe(32)
        if name != "DB_PASSWORD":
            set_key(env_file, name, value, quote_mode="never", encoding="utf-8")
            continue
        engine = engine or make_engine()
        change_database_password(engine, value)
        try:
            set_key(env_file, name, value, quote_mode="never", encoding="utf-8")
        except OSError:  # otherwise nobody would know the new password
            change_database_password(engine, str(engine.url.password))
            raise


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("names", nargs="+", choices=NAMES)
    names = parser.parse_args().names
    if input(f"Change {', '.join(names)}? Type yes: ") != "yes":
        raise SystemExit("Nothing was changed.")
    change(names)
    print("Changed in .env. Now open a new terminal and run: docker compose up -d --force-recreate")


if __name__ == "__main__":
    main()
