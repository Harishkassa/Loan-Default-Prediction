import numpy as np
import pandas as pd
import pytest
from sqlalchemy import func, select

from loan_default.data.old_customers import add_demo_logins, import_old_customers
from loan_default.data.split import drop_duplicates
from loan_default.database.tables import (
    CustomerProfile,
    LoanApplication,
    LoanOutcome,
    PredictionRecord,
    User,
)
from loan_default.services.passwords import verify_password


@pytest.fixture
def old_rows():
    """Three rows as load_raw gives them: wrong job years, blanks and a wrong age, a normal one."""
    return pd.DataFrame({
        "Age": [22, 144, 30], "Income": [59000, 200000, 50000],
        "Home_ownership": ["Rent", "Mortgage", "Own"], "Employment_length": [123.0, np.nan, 5.0],
        "Loan_intent": ["Personal", "Education", "Medical"],
        "internal_credit_rating": ["D", "B", "A"], "Loan_amount": [35000, 6000, 5000],
        "Interest_rate": [16.02, np.nan, 7.5], "Loan_status": [1, 0, 0],
        "Loan_percent_income": [0.59, 0.03, 0.1], "Default": ["Y", "N", "Y"],
        "Credit_history_length": [3, 2, 8],
    }, index=[0, 7, 9])  # gaps, as after dropping duplicates


def test_rows_become_finished_loans(session, old_rows):
    assert import_old_customers(session, old_rows) == 3

    profiles = session.scalars(select(CustomerProfile).order_by(CustomerProfile.customer_id)).all()
    assert [p.customer_id for p in profiles] == ["CUST_000001", "CUST_000002", "CUST_000003"]
    assert [p.employment_length for p in profiles] == [None, None, 5]  # never filled in
    assert [p.defaulted_before for p in profiles] == [True, False, True]
    assert all(p.date_of_birth is None and p.first_credit_year is None for p in profiles)

    loans = session.scalars(select(LoanApplication).order_by(LoanApplication.customer_id)).all()
    assert [a.status for a in loans] == ["defaulted", "repaid", "repaid"]
    assert [a.interest_rate for a in loans] == [16.02, None, 7.5]
    assert [a.age for a in loans] == [22, 144, 30]
    assert all(a.applied_at is None and a.loan_start_date is None for a in loans)
    assert all(a.cibil_score is None for a in loans)
    for loan in loans:
        assert session.get(LoanOutcome, loan.id).outcome == loan.status
    assert session.scalar(select(func.count()).select_from(PredictionRecord)) == 0


def test_second_import_is_refused(session, old_rows):
    import_old_customers(session, old_rows)
    with pytest.raises(ValueError, match="already"):
        import_old_customers(session, old_rows)


def test_input_is_not_changed(session, old_rows):
    before = old_rows.copy()
    import_old_customers(session, old_rows)
    pd.testing.assert_frame_equal(old_rows, before)


def test_demo_login(session, old_rows):
    import_old_customers(session, old_rows)
    add_demo_logins(session, ["CUST_000002"], "made-up password")
    user = session.scalars(select(User)).one()
    assert (user.email, user.phone) == ("cust_000002@example.com", "0000000002")
    assert (user.role, user.customer_id) == ("customer", "CUST_000002")
    assert verify_password("made-up password", user.password_hash)


def test_whole_dataset_comes_back_unchanged(session, raw):
    """Read the saved loans back and compare every value with the CSV."""
    df = drop_duplicates(raw).reset_index(drop=True)
    assert import_old_customers(session, df) == 32416

    a = LoanApplication
    columns = {
        "Age": a.age, "Income": a.income, "Home_ownership": a.home_ownership,
        "Employment_length": a.employment_length, "Loan_intent": a.loan_intent,
        "internal_credit_rating": a.internal_credit_rating, "Loan_amount": a.requested_amount,
        "Interest_rate": a.interest_rate, "Loan_percent_income": a.loan_percent_income,
        "Credit_history_length": a.credit_history_length,
    }
    query = select(*(c.label(name) for name, c in columns.items())).order_by(a.customer_id)
    saved = pd.DataFrame(session.execute(query).mappings().all())[list(columns)]
    expected = df[list(columns)].copy()
    wrong = expected["Employment_length"] == 123
    assert wrong.sum() == 2
    expected.loc[wrong, "Employment_length"] = np.nan
    pd.testing.assert_frame_equal(saved, expected, check_dtype=False)

    defaults = (df["Default"] == "Y").astype(int) + df["Loan_status"]
    in_database = session.execute(
        select(CustomerProfile.defaulted_before, LoanOutcome.outcome)
        .join(a, a.customer_id == CustomerProfile.customer_id)
        .join(LoanOutcome, LoanOutcome.application_id == a.id)
        .order_by(CustomerProfile.customer_id)
    ).all()
    assert [int(before) + (outcome == "defaulted") for before, outcome in in_database] == list(defaults)
