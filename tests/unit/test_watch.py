"""The alerts: each problem is told once, and once more when it is over."""
import http.server
import os
import smtplib
import threading
from datetime import datetime, timedelta, timezone

import pytest
from redis import RedisError

from loan_default.messaging.mail_queue import WORKER_SIGN
from loan_default.monitoring.watch import (
    BAD_IN_A_ROW,
    ERROR_COUNT,
    Watch,
    api_check,
    backup_check,
    redis_check,
    report_errors,
    teller,
    worker_check,
)

NOW = datetime(2027, 1, 10, tzinfo=timezone.utc)


@pytest.fixture
def told():
    return []


@pytest.fixture
def tell(told):
    return lambda subject, text: told.append(subject)


def test_problem_is_told_once_and_again_when_it_is_over(told, tell):
    problem = ["The API does not answer"]
    watch = Watch({"API": lambda: problem[0], "Redis": lambda: None}, tell)
    for _ in range(BAD_IN_A_ROW - 1):
        watch.look()
    assert told == []  # perhaps only a restart
    for _ in range(10):
        watch.look()
    assert told == ["Problem: API"]
    problem[0] = None
    watch.look()
    watch.look()
    assert told == ["Problem: API", "Works again: API"]


def test_short_break_is_not_told(told, tell):
    answers = iter(["down", "down", None, "down", "down", None])
    watch = Watch({"API": lambda: next(answers)}, tell)
    for _ in range(6):
        watch.look()
    assert told == []


@pytest.mark.parametrize("status, words", [(200, None), (503, "database"), (500, "error (500)")])
def test_what_the_api_answers(status, words):
    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(status)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.handle_request, daemon=True).start()
    problem = api_check(f"http://127.0.0.1:{server.server_port}")
    server.server_close()
    assert problem is None if words is None else words in problem
    assert api_check(f"http://127.0.0.1:{server.server_port}") == "The API does not answer"


def test_backup_must_be_newer_than_two_days(tmp_path):
    assert backup_check(tmp_path, NOW) == "There is no database backup"
    (tmp_path / "unfinished.dump").touch()
    assert backup_check(tmp_path, NOW) == "There is no database backup"
    for days, name in ((9, "database_old.dump"), (3, "database_new.dump")):
        (tmp_path / name).touch()
        os.utime(tmp_path / name, times=((NOW - timedelta(days=days)).timestamp(),) * 2)
    assert backup_check(tmp_path, NOW) == "The newest database backup is from 07 January 2027"
    assert backup_check(tmp_path, NOW - timedelta(days=2)) is None


class SmallRedis:
    def __init__(self, **values):
        self.values = values

    def ping(self):
        return True

    def exists(self, key):
        return key in self.values

    def getdel(self, key):
        return self.values.pop(key, None)

    def set(self, key, value, ex):
        self.values[key] = value


class DeadRedis:
    def __getattr__(self, name):
        def fail(*_, **__):
            raise RedisError
        return fail


def test_redis_and_the_worker():
    assert redis_check(SmallRedis()) is None and "Redis" in redis_check(DeadRedis())
    assert worker_check(SmallRedis(**{WORKER_SIGN: "1"})) is None
    assert worker_check(SmallRedis()) == "The email worker is not running"
    assert worker_check(DeadRedis()) is None  # one email for one problem


def test_many_errors_are_one_email_and_then_there_is_a_pause(told, tell):
    redis = SmallRedis(**{ERROR_COUNT: "7"})
    report_errors(redis, tell)
    assert told == ["7 unexpected errors in the API"]
    redis.values[ERROR_COUNT] = "1"
    report_errors(redis, tell)
    assert len(told) == 1  # within 15 minutes
    del redis.values[f"{ERROR_COUNT}-told"]
    report_errors(redis, tell)
    report_errors(redis, tell)
    assert told[1:] == ["1 unexpected error in the API"]
    report_errors(DeadRedis(), tell)


def test_alert_is_emailed_and_a_dead_mail_server_does_not_stop_the_watch(caplog):
    sent = []
    teller(lambda *mail: sent.append(mail), "me@example.com")("Problem: API", "It is down.")
    assert sent == [("me@example.com", "[Loan app] Problem: API", "It is down.")]

    def broken(*_):
        raise smtplib.SMTPServerDisconnected
    teller(broken, "me@example.com")("Problem: API", "It is down.")
    teller(None, "")("Problem: API", "It is down.")
    assert "could not be emailed" in caplog.text and "me@example.com" not in caplog.text
