"""What is due when, and what is told. The jobs themselves are replaced, so nothing is trained."""
import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "scheduled_jobs.py"


@pytest.fixture
def place(tmp_path, monkeypatch):
    """Returns (go, ran, told, results). `results` says what the replaced jobs find or do."""
    spec = importlib.util.spec_from_file_location("scheduled_jobs", SCRIPT)
    jobs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(jobs)
    ran, told = [], []
    results = {"summary": {"applications": 5, "note": "Too few"}, "candidate": "new", "better": False,
               "broken": False}

    def run(*command):
        ran.append(command[-1])
        if results["broken"]:
            raise jobs.JobFailed("It stopped with error 1")
        if command[-1] == "repro":
            save(tmp_path / "pipeline" / "report.json", {
                "candidate": {"bundle_id": results["candidate"]}, "better": results["better"],
                "reasons_against": ["test: costs more"]})
        else:
            save(tmp_path / "reports" / "monthly" / command[-1] / "summary.json", results["summary"])

    def save(file, content):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(content), encoding="utf-8")

    monkeypatch.setattr(jobs, "run", run)

    def go(day):
        jobs.do_what_is_due(date.fromisoformat(day), tmp_path / "state.json",
                            lambda *mail: told.append(mail), tmp_path)
    return go, ran, told, results


def test_each_month_once_and_a_candidate_every_90_days(place):
    go, ran, _, _ = place
    go("2027-01-03")  # the computer was off on the 1st
    assert ran == ["2026-12", "repro"]
    for day in ("2027-01-04", "2027-01-31"):
        go(day)
    assert len(ran) == 2
    go("2027-02-01")
    assert ran[2:] == ["2027-01"]
    go("2027-04-02")  # 89 days after the training
    assert ran[3:] == ["2027-03"]
    go("2027-04-03")
    assert ran[4:] == ["repro"]


def test_warnings_are_in_the_email(place):
    go, _, told, results = place
    results["summary"] = {"applications": 400, "drift": {"warnings": ["Income has changed"]},
                          "approval": {"warnings": ["Age 18-25: 20% approved"]}}
    go("2027-01-01")
    subject, text = told[0]
    assert subject == "Monthly report December 2026: 2 warnings"
    assert "400 applications" in text and "Income has changed" in text and "Age 18-25" in text


def test_a_better_model_waits_for_a_person(place):
    go, ran, told, results = place
    results["better"] = True
    go("2027-01-01")
    assert told[1][0] == "A better model is ready" and "not live" in told[1][1]
    assert not [command for command in ran if "promote" in command]


def test_no_new_loans_is_not_worth_an_email(place):
    go, _, told, _ = place
    go("2027-01-01")
    go("2027-04-01")  # the candidate is still the same one
    assert [subject for subject, _ in told if "model" in subject] == [
        "A new model was trained, and the live one stays"]


def test_a_failed_job_is_told_once_and_tried_every_day(place):
    go, ran, told, results = place
    results["broken"] = True
    go("2027-01-01")
    go("2027-01-02")
    assert ran == ["2026-12", "repro"] * 2  # one failure does not stop the other job
    assert [subject for subject, _ in told] == ["Problem: monthly report", "Problem: training"]
    results["broken"] = False
    go("2027-01-03")
    assert len(ran) == 6
    results["broken"] = True
    go("2027-02-01")
    assert told[-1][0] == "Problem: monthly report"  # a new problem is told again
