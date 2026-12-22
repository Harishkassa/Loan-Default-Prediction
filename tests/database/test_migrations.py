from alembic import command
from database_helpers import describe, migrate

from loan_default.database.tables import Base


def test_migrations_build_exactly_what_tables_py_says(engine, empty_engine):
    Base.metadata.create_all(empty_engine)
    assert describe(engine) == describe(empty_engine)


def test_migrations_can_be_undone(empty_engine):
    migrate(empty_engine, command.upgrade, "head")
    migrate(empty_engine, command.downgrade, "base")
    assert describe(empty_engine) == []


def test_one_step_back_and_forward_gives_the_same_tables(empty_engine):
    migrate(empty_engine, command.upgrade, "0001")
    first = describe(empty_engine)
    migrate(empty_engine, command.upgrade, "head")
    latest = describe(empty_engine)
    migrate(empty_engine, command.downgrade, "0001")
    assert describe(empty_engine) == first != latest
    migrate(empty_engine, command.upgrade, "head")
    assert describe(empty_engine) == latest
