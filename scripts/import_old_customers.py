"""Put the old dataset and 10 demo logins into the database. Stops if they are already there.

The demo password is written to .env as DEMO_PASSWORD, which Git ignores. Run once, after
create_database.py: python scripts/import_old_customers.py
"""
from pathlib import Path

from sqlalchemy.orm import Session

from loan_default.data.ingest import load_raw
from loan_default.data.old_customers import add_demo_logins, import_old_customers
from loan_default.data.split import drop_duplicates
from loan_default.database.connection import make_engine
from loan_default.database.tables import format_customer_id
from loan_default.settings import saved_or_new_secret

RAW = Path(__file__).resolve().parents[1] / "data" / "raw" / "credit_risk_dataset.csv"


def choose_demo_customers(df) -> list[str]:
    """Ten customers that show the different rules: 0, 1 and 2 past defaults, blank job years."""
    defaults = (df["Default"] == "Y").astype(int) + df["Loan_status"]
    blank_job = df["Employment_length"].isna()
    groups = [(defaults == 0) & ~blank_job, (defaults == 1) & ~blank_job,
              (defaults == 2) & ~blank_job, blank_job]
    positions = []
    for group, size in zip(groups, (4, 3, 2, 1), strict=True):
        positions += list(group.to_numpy().nonzero()[0][:size])
    return [format_customer_id(position + 1) for position in sorted(positions)]


def main() -> None:
    df = drop_duplicates(load_raw(RAW))
    engine = make_engine()
    with Session(engine) as session, session.begin():
        count = import_old_customers(session, df)
        users = add_demo_logins(session, choose_demo_customers(df), saved_or_new_secret("DEMO_PASSWORD", 12))
        print(f"Imported {count} old customers. Demo logins (password: DEMO_PASSWORD in .env):")
        for user in users:
            print(" ", user.email)
    engine.dispose()


if __name__ == "__main__":
    main()
