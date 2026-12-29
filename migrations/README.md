# Changing a table

1. Change `src/loan_default/database/tables.py`.
2. Write the migration: `alembic revision --autogenerate -m "what changed"`
3. Read the new file in `migrations/versions/`. Alembic does **not** notice changes to check rules (such as the allowed statuses or ages) or sequences; add those by hand.
4. Apply it: `alembic upgrade head`
5. Run `pytest`: one test fails if the migrations and `tables.py` differ, check rules included.
