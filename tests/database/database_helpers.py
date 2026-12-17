"""Throwaway schemas for the database tests, so the real tables are never touched."""
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text

from loan_default.database.connection import database_url, make_engine
from loan_default.errors import ConfigError

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
PASSWORD = "made-up password"  # for every login the tests create


def migrate(engine, action, revision):
    """Run an Alembic command on this engine's schema."""
    config = Config(ALEMBIC_INI)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        action(config, revision)
        connection.commit()


@contextmanager
def throwaway_schema():
    """An engine that sees one new, empty schema, which is dropped at the end."""
    try:
        url = database_url()
    except ConfigError as error:
        pytest.skip(f"no database in this checkout: {error}")
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = make_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f"CREATE SCHEMA {schema}"))
    # Only this schema is on the search path, so "public" cannot be reached by accident.
    engine = make_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def describe(engine) -> list[tuple]:
    """Every column, rule, index and sequence in the schema, as PostgreSQL sees them."""
    queries = (
        "SELECT 'column', table_name, column_name, data_type, character_maximum_length::text,"
        " numeric_precision::text, numeric_scale::text, is_nullable, column_default, is_identity"
        " FROM information_schema.columns WHERE table_schema = current_schema()",
        "SELECT 'rule', conrelid::regclass::text, conname, pg_get_constraintdef(oid)"
        " FROM pg_constraint WHERE connamespace = current_schema()::regnamespace",
        "SELECT 'index', tablename, replace(indexdef, current_schema() || '.', '')"
        " FROM pg_indexes WHERE schemaname = current_schema()",
        "SELECT 'sequence', sequencename, start_value::text, data_type::text"
        " FROM pg_sequences WHERE schemaname = current_schema()",
    )
    with engine.connect() as connection:
        rows = [tuple(row) for query in queries for row in connection.execute(text(query))]
    return sorted((row for row in rows if "alembic_version" not in row), key=str)
