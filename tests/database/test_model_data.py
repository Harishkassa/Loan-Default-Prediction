"""From the database to the model: own finished loans, the whole pipeline, the monthly report."""
import json
from datetime import date, datetime, timedelta, timezone

import mlflow
import pandas as pd
import pytest
from alembic import command
from database_helpers import migrate
from hydra import compose, initialize_config_dir
from made_up import made_up_people
from sqlalchemy.orm import Session

from loan_default.constants import (
    INPUT_FIELDS,
    RAW_COLUMN_NAMES,
    TARGET,
)
from loan_default.database.tables import LoanOutcome
from loan_default.ml.bundle import ModelBundle
from loan_default.monitoring import monthly
from loan_default.monitoring.report_page import report_page
from loan_default.stages import ROOT, collect, evaluate, prepare, split, train
from loan_default.training import tracking
from loan_default.training.own_loans import finished_loans

TODAY = date(2028, 3, 15)
A_YEAR_AGO = date(2027, 3, 15)


@pytest.fixture
def add(session, make_profile, make_application):
    """Add a customer with one application. Returns the application."""
    count = iter(range(1, 10_000))

    def run(outcome=None, **changes):
        customer = f"CUST_{900000 + next(count)}"
        session.add(make_profile(customer_id=customer))
        session.flush()
        application = make_application(customer_id=customer, **changes)
        session.add(application)
        session.flush()
        if outcome:
            session.add(LoanOutcome(
                application_id=application.id, source="app", outcome=outcome,
                outcome_date=TODAY, default_repaid_on=TODAY if outcome == "defaulted" else None))
            session.flush()
        return application
    return run


# --- Own finished loans ------------------------------------------------------------


def test_only_loans_from_a_year_ago_count_and_a_paid_back_default_is_a_default(session, add):
    add(status="running", loan_start_date=A_YEAR_AGO, income=1)
    add("defaulted", status="defaulted", loan_start_date=A_YEAR_AGO - timedelta(1), income=2)
    add("repaid", status="repaid", loan_start_date=A_YEAR_AGO - timedelta(2), income=3)
    add("defaulted", status="defaulted", loan_start_date=A_YEAR_AGO + timedelta(1))  # too new
    for status in ("rejected", "offered", "accepted", "cancelled"):
        add(status=status, loan_start_date=A_YEAR_AGO)
    loans = finished_loans(session, TODAY, 12)
    assert loans["Income"].tolist() == [3, 2, 1]  # the oldest first
    assert loans[TARGET].tolist() == [0, 1, 0]


def test_training_uses_what_the_model_saw(session, add):
    add(status="running", loan_start_date=A_YEAR_AGO, requested_amount=15000, offered_amount=10000,
        past_defaults=1, credit_history_length=0)
    row = finished_loans(session, TODAY, 12).iloc[0]
    assert (row["Loan_amount"], row["Loan_percent_income"], row["Default"]) == (10000, 0.2, "Y")
    assert row["Credit_history_length"] == 2


# --- The whole pipeline ------------------------------------------------------------


@pytest.fixture
def run_pipeline(tmp_path, empty_engine, monkeypatch):
    """Run all five steps on made-up data in a temporary folder. Returns that folder."""
    raw = made_up_people(900, seed=1).rename(columns={v: k for k, v in RAW_COLUMN_NAMES.items()})
    raw.to_csv(tmp_path / "raw.csv", index=False)
    monkeypatch.setattr(collect, "make_engine", lambda: empty_engine)
    monkeypatch.setattr(evaluate, "BUNDLES", tmp_path / "bundles")
    monkeypatch.setattr(evaluate, "live_version", lambda: "v1")
    monkeypatch.setattr(tracking, "FOLDER", tmp_path / "mlruns")
    work = tmp_path / "work"

    def run(**changes):
        with initialize_config_dir(str(ROOT / "configs"), version_base="1.3"):
            cfg = compose("config", overrides=[
                f"work='{work.as_posix()}'", f"data.raw='{(tmp_path / 'raw.csv').as_posix()}'",
                *(f"retraining.{k}={v}" for k, v in changes.items())])
        for step in (collect, split, prepare, train):
            step.main(cfg)
        live = tmp_path / "bundles" / "v1"
        if not live.exists():  # the first candidate plays the live model
            ModelBundle.load(work / "candidate").save(live)
        evaluate.main(cfg)
        return work
    return run


def test_pipeline_with_and_without_enough_own_loans(run_pipeline, empty_engine, make_profile, make_application):
    migrate(empty_engine, command.upgrade, "head")
    people = made_up_people(200, seed=2)
    with Session(empty_engine) as session, session.begin():
        for i in people.index:
            session.add(make_profile(customer_id=f"CUST_{900000 + i}"))
        session.flush()
        for i, p in people.iterrows():
            loan = make_application(
                customer_id=f"CUST_{900000 + i}", status="defaulted" if p[TARGET] else "repaid",
                age=max(21, p["Age"]), income=p["Income"], internal_credit_rating=p["internal_credit_rating"],
                interest_rate=p["Interest_rate"], requested_amount=p["Loan_amount"],
                offered_amount=p["Loan_amount"], loan_start_date=date(2020, 1, 1) + timedelta(int(i)))
            session.add(loan)
            session.flush()
            session.add(LoanOutcome(
                application_id=loan.id, source="app", outcome_date=date(2021, 1, 1),
                outcome="defaulted" if p[TARGET] else "repaid"))

    work = run_pipeline()  # 1,000 are needed
    first = pd.read_parquet(work / "train.parquet")
    assert len(first) == 720 and len(pd.read_parquet(work / "new_check.parquet")) == 0
    report = json.loads((work / "report.json").read_text())
    assert list(report["candidate"]["checks"]) == ["test"]
    assert not report["better"]  # the same model is not better

    work = run_pipeline(min_loans=100, min_defaults=10)
    again = pd.read_parquet(work / "train.parquet")
    assert len(again) == 720 + 160
    check = pd.read_parquet(work / "new_check.parquet")
    assert check["Income"].tolist() == people["Income"].tail(40).tolist()  # the newest
    assert len(pd.read_parquet(work / "test.parquet")) == 180  # the same old test rows
    report = json.loads((work / "report.json").read_text())
    assert report["candidate"]["checks"]["new_loans"]["n_rows"] == 40
    assert report["live"]["checks"]["new_loans"]["n_rows"] == 40

    runs = mlflow.search_runs(experiment_names=["training"])
    assert len(runs) == 2 and "metrics.candidate.new_loans.roc_auc" in runs
    assert runs["tags.compared_with"].tolist() == ["v1", "v1"]


# --- The monthly report ------------------------------------------------------------


@pytest.fixture
def applications(add):
    """Add applications of one month that look like the training rows, unless changed."""
    def run(month, n=300, **changes):
        for _, p in made_up_people(n, seed=month.toordinal()).iterrows():
            add(**{
                "status": "offered", "age": max(21, int(p["Age"])), "income": p["Income"],
                "home_ownership": p["Home_ownership"], "employment_length": p["Employment_length"],
                "loan_intent": p["Loan_intent"], "internal_credit_rating": p["internal_credit_rating"],
                "interest_rate": p["Interest_rate"], "loan_percent_income": p["Loan_percent_income"],
                "credit_history_length": int(p["Credit_history_length"]),
                "past_defaults": int(p["Default"] == "Y"), "requested_amount": p["Loan_amount"],
                "offered_amount": p["Loan_amount"],
                "applied_at": datetime(month.year, month.month, 10, tzinfo=timezone.utc), **changes})
    return run


@pytest.fixture
def report(session, tmp_path):
    training = made_up_people(2000, seed=5).assign(Age=lambda d: d["Age"].clip(lower=21))
    return lambda month: monthly.monthly_report(session, training, month, tmp_path)


def test_too_few_applications_are_not_judged(applications, report, tmp_path):
    applications(date(2027, 1, 1), n=5)
    summary = report(date(2027, 1, 1))
    assert summary["applications"] == 5 and "fewer than 300" in summary["note"]
    assert "drift" not in summary and "approval" not in summary and summary["note"] in report_page(summary)
    assert report(date(2026, 5, 1))["applications"] == 0


def test_a_month_needs_300_applications(applications, report):
    month = date(2027, 1, 1)
    applications(month, n=299)
    summary = report(month)
    assert summary["applications"] == 299 and "fewer than 300" in summary["note"]
    assert "drift" not in summary and "approval" not in summary
    applications(month, n=1)
    summary = report(month)
    assert summary["applications"] == 300 and "note" not in summary
    assert summary["drift"]["columns"] and summary["approval"]["groups"]


def test_our_own_first_months_need_300_applications(applications, report):
    month = date(2027, 5, 1)
    applications(month)
    applications(date(2027, 1, 1), n=299)
    assert report(month)["drift"]["not_judged_yet"] == ["Interest_rate", "Loan_percent_income"]
    applications(date(2027, 2, 1), n=1)
    drift = report(month)["drift"]
    assert drift["not_judged_yet"] == [] and len(drift["columns"]) == len(INPUT_FIELDS)


def test_same_customers_give_no_warning_and_own_rules_wait_three_months(applications, report, tmp_path):
    applications(date(2027, 1, 1))
    summary = report(date(2027, 1, 1))
    drift = summary["drift"]
    assert drift["warnings"] == summary["approval"]["warnings"] == []
    assert (tmp_path / "drift.html").stat().st_size > 10_000
    assert drift["not_judged_yet"] == ["Interest_rate", "Loan_percent_income"]
    assert len(drift["columns"]) == len(INPUT_FIELDS) - 2 and drift["limit"] == 0.05 / 9
    page = report_page(summary)
    assert page.count("Not judged yet") == 2
    assert all(f"<td>{result['psi']:.3f}</td>" in page for result in drift["columns"].values())

    applications(date(2027, 5, 1), interest_rate=25)
    drift = report(date(2027, 5, 1))["drift"]
    assert drift["not_judged_yet"] == [] and drift["columns"]["Interest_rate"]["drifted"]
    assert not drift["columns"]["Loan_percent_income"]["drifted"]


def test_own_reference_grows_until_it_has_300_applications(applications, report):
    applications(date(2027, 1, 1), n=299)
    applications(date(2027, 5, 1), interest_rate=25)
    # The first three months hold only 299, so May can't be judged by them.
    assert report(date(2027, 5, 1))["drift"]["not_judged_yet"] == ["Interest_rate", "Loan_percent_income"]
    # The first application was on 10 January, so the period now runs to 10 June and holds 599.
    applications(date(2027, 7, 1))
    drift = report(date(2027, 7, 1))["drift"]
    assert drift["not_judged_yet"] == [] and "Interest_rate" in drift["columns"]


def test_changed_customers_and_an_unlucky_age_group_give_warnings(applications, report):
    month = date(2027, 1, 1)
    applications(month, n=150, age=24, income=500_000)
    applications(date(2027, 1, 1), n=150, age=40, income=500_000, status="rejected", offered_amount=None)
    summary = report(month)
    drift, approval = summary["drift"], summary["approval"]
    # Each warning stands with its own check.
    assert any(w.startswith("Income has changed") for w in drift["warnings"])
    assert approval["warnings"] == ["Age 36-45: 0% approved, against 100% in the best group"]
    assert not any("approved" in w for w in drift["warnings"])

    page = report_page(summary)
    first, second = page.split('<section id="approval">')
    assert "<td>Income</td>" in first and "<td>36-45</td>" not in first
    assert "<td>36-45</td>" in second and "<td>Income</td>" not in second


def test_approval_limit_is_80_percent_of_the_best_group():
    def group(age, approved, n=100):
        return [{"Age": age, "status": "offered" if i < approved else "rejected"} for i in range(n)]

    rows = pd.DataFrame(group(24, 50) + group(30, 40) + group(40, 39) + group(60, 0, n=29))
    check = monthly.approval_check(rows)
    assert (check["best"], check["lowest_allowed"]) == (0.5, 0.4)
    assert [g["status"] for g in check["groups"].values()] == ["ok", "ok", "warning", "too few"]
    assert len(check["warnings"]) == 1


def test_month_is_counted_in_indian_time(session, add):
    add(applied_at=datetime(2027, 1, 31, 18, 29, tzinfo=timezone.utc), income=1)
    add(applied_at=datetime(2027, 1, 31, 18, 30, tzinfo=timezone.utc), income=2)  # 1 February
    rows = monthly.applications_between(session, date(2027, 1, 1), date(2027, 2, 1))
    assert rows["Income"].tolist() == [1]


def test_what_the_customer_did_not_have_stays_blank_and_waiting_ones_are_not_decided(session, add):
    add(status="manual_review", internal_credit_rating=None, interest_rate=None, cibil_score=None)
    add(status="rejected", offered_amount=None)
    today = datetime.now(timezone.utc).date()
    rows = monthly.applications_between(session, today - timedelta(2), today + timedelta(2))
    assert rows["Interest_rate"].isna().sum() == rows["internal_credit_rating"].isna().sum() == 1
    assert monthly.approval_rates(rows) == {"26-35": {"decided": 1, "rate": 0.0}}
