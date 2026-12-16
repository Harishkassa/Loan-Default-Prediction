"""Alembic runs this for every command. Commands: see migrations/README.md."""
from alembic import context

from loan_default.database.connection import make_engine
from loan_default.database.tables import Base


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline mode is not supported: run the migrations on a database.")

# Tests and scripts pass their own connection; the command line uses .env.
given = context.config.attributes.get("connection")
if given is not None:
    run(given)
else:
    engine = make_engine()
    with engine.connect() as connection:
        run(connection)
    engine.dispose()
