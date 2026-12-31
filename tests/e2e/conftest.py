"""The real website in a real browser, on its own empty database, with every step recorded.

Not part of the normal tests. Docker and Google Chrome are needed, and once:
    pip install playwright
    playwright install ffmpeg        (records the videos)
Then:
    $env:RUN_E2E = "on"; pytest tests/e2e

Everything is real except three things: the emails are kept in a list instead of being sent, the
people are invented, and the clock of the app and the browser jumps over the two days until the
money is ready.
RUN_E2E = "voice" makes the videos with voice and subtitles instead: see narrate.py.

The app's own database and Redis are never used: two containers are started here and removed again.
"""
import os
import socket
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DB_PORT, REDIS_PORT = "5544", "6391"

MODE = os.environ.get("RUN_E2E")  # "on", or "voice" for the videos with voice (narrate.py)
if MODE in ("on", "voice"):
    from recorder import OUTPUT, PASSWORD, POINTER, Recorder, VoicedRecorder
else:
    collect_ignore_glob = ["test_*.py"]


def _docker(*command, check=True):
    return subprocess.run(["docker", *command], check=check, capture_output=True, text=True)


def _wait_for(ready, what, seconds=60):
    end = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > end:
            raise RuntimeError(f"{what} did not start")
        time.sleep(0.5)


@pytest.fixture(scope="session")
def services():
    """An empty PostgreSQL and Redis, and the settings that point the app to them."""
    names = [f"loan-default-e2e-{os.getpid()}-{part}" for part in ("db", "redis")]
    patch = pytest.MonkeyPatch()
    for name, value in {
        "DB_HOST": "127.0.0.1", "DB_PORT": DB_PORT, "DB_NAME": "e2e", "DB_USER": "postgres",
        "DB_PASSWORD": "only-for-this-run", "REDIS_HOST": "127.0.0.1", "REDIS_PORT": REDIS_PORT,
        "REDIS_PASSWORD": "only-for-this-run", "AUTH_SECRET": "only-for-this-run" * 3,
    }.items():
        patch.setenv(name, value)
    try:
        _docker("run", "-d", "--rm", "--name", names[0], "-p", f"127.0.0.1:{DB_PORT}:5432",
                "-e", "POSTGRES_DB=e2e", "-e", "POSTGRES_PASSWORD=only-for-this-run", "postgres:18-alpine")
        _docker("run", "-d", "--rm", "--name", names[1], "-p", f"127.0.0.1:{REDIS_PORT}:6379",
                "redis:8.10.1-alpine", "redis-server", "--save", "", "--requirepass", "only-for-this-run")
        # Over TCP: PostgreSQL answers on its socket already before it is really ready.
        _wait_for(lambda: _docker("exec", names[0], "pg_isready", "-h", "127.0.0.1", check=False).returncode == 0,
                  "PostgreSQL")
        yield
    finally:
        _docker("stop", *names, check=False)
        patch.undo()


@pytest.fixture(scope="session")
def mails():
    """Every email the app sends: (to, subject, text)."""
    return []


class Clock:
    """The real time, plus the days that were jumped over. It is never set back."""

    ahead = timedelta(0)

    def now(self):
        return datetime.now(timezone.utc) + self.ahead


@pytest.fixture(scope="session")
def clock():
    return Clock()


@pytest.fixture(scope="session")
def engine(services):
    from alembic import command
    from alembic.config import Config

    from loan_default.database.connection import make_engine

    engine = make_engine()
    command.upgrade(Config(ROOT / "alembic.ini"), "head")
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def address(engine, mails, clock):
    """The app itself with the live model, on a free port. Returns its address."""
    import uvicorn

    from loan_default.api.deps import get_now
    from loan_default.api.main import create_app

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    app = create_app(send_mail=lambda *mail: mails.append(mail))
    app.dependency_overrides[get_now] = clock.now
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _wait_for(lambda: server.started, "The API")
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(10)


@pytest.fixture(scope="session")
def staff(engine):
    """A team member and an admin, made the way scripts/create_admin.py makes them."""
    from sqlalchemy.orm import Session

    from loan_default.services.accounts import create_staff_account

    with Session(engine) as session, session.begin():
        for role in ("team", "admin"):
            create_staff_account(session, f"{role}@example.com", PASSWORD, role, None, datetime.now(timezone.utc))


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", slow_mo=0 if MODE == "voice" else 250)
        yield browser
        browser.close()


@pytest.fixture
def record(browser, address, mails, clock, tmp_path):
    """Open a recorded window: record("01_name"). The video is saved when the test ends."""
    windows, errors = [], []

    def run(name, phone=False):
        size = {"width": 390, "height": 844} if phone else {"width": 1280, "height": 800}
        options = {"is_mobile": True, "has_touch": True} if phone else {}
        if MODE == "voice":  # 1920 x 972 sharp points; the subtitles have the 108 lines below
            size = {"width": 390, "height": 648} if phone else {"width": 1280, "height": 648}
            options |= {"device_scale_factor": 1.5}
        else:
            options |= {"record_video_dir": tmp_path, "record_video_size": size}
        context = browser.new_context(viewport=size, locale="en-IN", **options)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        if clock.ahead:
            page.clock.set_fixed_time(clock.now())
        if MODE == "voice":
            page.add_init_script(POINTER)
        page.goto(address)
        page.get_by_role("button", name="Forgot password?").wait_for()
        me = (VoicedRecorder if MODE == "voice" else Recorder)(page, name, mails, clock)
        windows.append(me)
        me.start()
        return me

    for part in ("screenshots", "videos"):
        (OUTPUT / part).mkdir(parents=True, exist_ok=True)
    yield run
    for me in windows:
        me.finish()
        me.page.context.close()
        if MODE == "on":
            me.page.video.save_as(OUTPUT / "videos" / f"{me.name}.webm")
    assert errors == [], "The page had errors"
