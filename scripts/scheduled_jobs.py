"""The work that must not be forgotten: the monthly report, and a new candidate every 90 days.

    python scripts/scheduled_jobs.py              do what is due now
    python scripts/scheduled_jobs.py --install    let Windows do that every day at 11:00
    python scripts/scheduled_jobs.py --remove     stop that

If the computer was off at 11:00, Windows starts it as soon as possible. Docker must be running,
because the applications are in the database; if a job fails it is tried again the next day.

The result goes by email to ALERT_EMAIL (or SMTP_USER) and into reports/scheduled_jobs.log.
Nothing goes live here: a better candidate waits until a person runs scripts/promote.py.
"""
import argparse
import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import dotenv_values

from loan_default.messaging.mail import mail_sender
from loan_default.monitoring.watch import teller
from loan_default.services.loan_rules import add_months, day_in_india
from loan_default.settings import ENV_FILE

ROOT = Path(__file__).resolve().parents[1]
TASK = "Loan default scheduled jobs"
TRAIN_EVERY = timedelta(days=90)
LONGEST_JOB = 60 * 60  # seconds
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # only exists on Windows

_log = logging.getLogger("scheduled_jobs")

Tell = Callable[[str, str], None]


class JobFailed(Exception):
    pass


def run(*command: str) -> None:
    """Run one of our own commands. What it prints goes into the log."""
    # DVC starts "python" itself, and that must be the one of this environment.
    path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}"
    try:
        done = subprocess.run(
            [str(Path(sys.executable).with_name("python.exe" if os.name == "nt" else "python")), *command],
            cwd=ROOT, env={**os.environ, "PATH": path, "PYTHONIOENCODING": "utf-8"},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", timeout=LONGEST_JOB, creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        raise JobFailed(f"It took longer than {LONGEST_JOB // 60} minutes") from None
    _log.info("%s\n%s", " ".join(command), done.stdout.strip())
    if done.returncode:
        raise JobFailed(f"It stopped with error {done.returncode}")


def monthly_report(today: date, tell: Tell, root: Path = ROOT) -> bool:
    """The report of last month, unless it is there already. False = it was not due."""
    month = add_months(today.replace(day=1), -1)
    folder = root / "reports" / "monthly" / f"{month:%Y-%m}"
    if (folder / "summary.json").exists():
        return False
    run("scripts/monthly_report.py", "--month", f"{month:%Y-%m}")
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    warnings = [w for check in ("drift", "approval") for w in summary.get(check, {}).get("warnings", [])]
    lines = [summary["note"]] if "note" in summary else warnings or ["No warnings."]
    lines = [f"{summary['applications']} applications.", *lines, "", f"Open {folder / 'report.html'}"]
    tell(f"Monthly report {month:%B %Y}: {len(warnings)} warnings", "\n".join(lines))
    return True


def new_candidate(today: date, state: dict, tell: Tell, root: Path = ROOT) -> bool:
    """Every 90 days: train on the data there is now. False = it was not due."""
    if today - date.fromisoformat(state.get("last_training", "2000-01-01")) < TRAIN_EVERY:
        return False
    file = root / "pipeline" / "report.json"
    before = _candidate(file)
    run("-m", "dvc", "repro")
    state["last_training"] = today.isoformat()
    if _candidate(file) == before:
        _log.info("There is nothing new to learn from, so there is no new candidate")
        return True
    report = json.loads(file.read_text(encoding="utf-8"))
    if report["better"]:
        tell("A better model is ready",
             "It is not live. To compare the two and decide, run: python scripts/promote.py")
    else:
        tell("A new model was trained, and the live one stays", "\n".join(report["reasons_against"]))
    return True


def _candidate(file: Path) -> str | None:
    if not file.exists():
        return None
    return json.loads(file.read_text(encoding="utf-8"))["candidate"]["bundle_id"]


def do_what_is_due(today: date, state_file: Path, tell: Tell, root: Path = ROOT) -> None:
    """Every job is tried, also if the one before failed. A failure is told once, not every day."""
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    jobs = {
        "monthly report": lambda: monthly_report(today, tell, root),
        "training": lambda: new_candidate(today, state, tell, root),
    }
    failed = set(state.get("failed", []))
    for name, job in jobs.items():
        try:
            _log.info("%s: %s", name, "done" if job() else "not due")
            failed.discard(name)
        except (JobFailed, OSError, ValueError, KeyError) as error:
            _log.error("%s: %s", name, error)
            if name not in failed:
                tell(f"Problem: {name}", f"{error}. It is tried again every day.\n\n"
                                         "Is Docker running? Look at: reports/scheduled_jobs.log")
            failed.add(name)
    state["failed"] = sorted(failed)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")


def install() -> None:
    """A task of this Windows user. It runs while they are logged in, without a window."""
    # The text goes in through the environment, so no quote in a path can change the command.
    script = """
    $action = New-ScheduledTaskAction -Execute $env:JOB_PYTHON -Argument $env:JOB_SCRIPT `
        -WorkingDirectory $env:JOB_FOLDER
    $trigger = New-ScheduledTaskTrigger -Daily -At 11:00
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 3)
    Register-ScheduledTask -TaskName $env:JOB_NAME -Action $action -Trigger $trigger `
        -Settings $settings -Description 'Monthly report, and a new candidate model every 90 days' `
        -Force -ErrorAction Stop | Out-Null
    """
    _powershell(script)
    print(f'Windows runs "{TASK}" every day at 11:00. Stop it with --remove')


def remove() -> None:
    _powershell("Unregister-ScheduledTask -TaskName $env:JOB_NAME -Confirm:$false -ErrorAction Stop")
    print(f'"{TASK}" is removed')


def _powershell(script: str) -> None:
    if os.name != "nt":
        raise SystemExit("This is for Windows. On Linux, start this script once a day with cron")
    values = {
        "JOB_NAME": TASK, "JOB_FOLDER": str(ROOT), "JOB_SCRIPT": f'"{Path(__file__).resolve()}"',
        "JOB_PYTHON": str(Path(sys.executable).with_name("pythonw.exe")),
    }
    done = subprocess.run(["powershell", "-NoProfile", "-Command", script], env={**os.environ, **values})
    if done.returncode:
        raise SystemExit("Windows refused. Nothing was changed")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--install", action="store_true")
    choice.add_argument("--remove", action="store_true")
    arguments = parser.parse_args()
    if arguments.install:
        return install()
    if arguments.remove:
        return remove()

    log_file = ROOT / "reports" / "scheduled_jobs.log"
    log_file.parent.mkdir(exist_ok=True)
    handlers: list[logging.Handler] = [logging.FileHandler(log_file, encoding="utf-8")]
    if sys.stdout:  # the task has none
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    settings = {**dotenv_values(ENV_FILE), **os.environ}
    tell = teller(mail_sender(), settings.get("ALERT_EMAIL") or settings.get("SMTP_USER") or "")
    today = day_in_india(datetime.now(timezone.utc))
    do_what_is_due(today, ROOT / "reports" / "scheduled_jobs.json", tell)


if __name__ == "__main__":
    main()
