"""Read a database backup back, into a new database next to the live one.

    python scripts/restore_backup.py backups/database_2026-12-22_10-00.dump

The live database is never touched. The new one is called loan_default_restored_<date>. To use it,
set DB_NAME in .env to that name and run docker compose up -d. Docker must be running.

The models and MLflow runs are normal archives: tar -xzf artifacts_<fingerprint>.tar.gz
"""
import argparse
import subprocess
from datetime import datetime
from pathlib import Path

from sqlalchemy import text

from loan_default.database.connection import database_url, make_engine

COMPOSE = Path(__file__).resolve().parents[1] / "compose.yaml"


def in_database_container(*command: str, stdin=None) -> None:
    subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE), "exec", "-T", "db", *command],
        stdin=stdin, check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("file", type=Path)
    file = parser.parse_args().file
    if not file.is_file():
        raise SystemExit(f"There is no file {file}")

    url = database_url()
    name = f"{url.database}_restored_{datetime.now():%Y%m%d_%H%M%S}"
    in_database_container("createdb", "-U", str(url.username), "-T", "template0", name)
    with file.open("rb") as dump:
        in_database_container(
            "pg_restore", "-U", str(url.username), "-d", name, "--no-owner", "--exit-on-error",
            stdin=dump,
        )

    engine = make_engine(url.set(database=name))
    with engine.connect() as connection:
        tables = connection.scalars(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
        )).all()
        quote = engine.dialect.identifier_preparer.quote
        for table in tables:
            count = connection.scalar(text(f"SELECT count(*) FROM {quote(table)}"))  # noqa: S608
            print(f"  {table}: {count:,} rows")
    engine.dispose()
    print(f"Restored into the new database {name}. The live one was not changed.")


if __name__ == "__main__":
    main()
