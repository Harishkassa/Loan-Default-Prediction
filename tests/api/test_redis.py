"""The try limit in Redis and the email queue. Uses its own database number in the real Redis."""
import smtplib
from datetime import datetime, timedelta, timezone

import pytest
from redis import Redis, RedisError

from loan_default import mail_queue
from loan_default.api.rate_limit import RedisRateLimiter
from loan_default.redis_connection import redis_url

MAIL = ("ravi@example.com", "Your code", "Your code is AAAA-2222")
KEY = ("/login", "10.0.0.1")


@pytest.fixture
def redis():
    client = Redis.from_url(redis_url().removesuffix("/0") + "/15", decode_responses=True)
    try:
        client.flushdb()
    except RedisError:
        pytest.skip("Redis is not running: docker compose up -d")
    yield client
    client.flushdb()


@pytest.fixture
def dead_redis():
    return Redis(port=1, socket_connect_timeout=0.2)


# --- The try limit ----------------------------------------------------------------


def test_sixth_try_waits_until_the_first_is_a_minute_old(redis):
    limiter, now = RedisRateLimiter(redis), datetime.now(timezone.utc)
    waits = [limiter.seconds_to_wait(KEY, now + timedelta(seconds=10 * i)) for i in range(6)]
    assert waits[:5] == [0] * 5 and 10 <= waits[5] <= 11
    assert limiter.seconds_to_wait(("/register", "10.0.0.1"), now) == 0
    assert limiter.seconds_to_wait(("/login", "10.0.0.2"), now) == 0
    assert limiter.seconds_to_wait(KEY, now + timedelta(seconds=61)) == 0


def test_two_server_processes_count_together(redis):
    one, other, now = RedisRateLimiter(redis), RedisRateLimiter(redis), datetime.now(timezone.utc)
    for limiter in (one, one, one, other, other):
        assert limiter.seconds_to_wait(KEY, now) == 0
    assert other.seconds_to_wait(KEY, now) > 0


def test_counts_disappear_by_themselves(redis):
    RedisRateLimiter(redis).seconds_to_wait(KEY, datetime.now(timezone.utc))
    assert 0 < redis.ttl("tries:/login 10.0.0.1") <= 60


def test_without_redis_the_limit_still_works(client, dead_redis, caplog):
    client.app.state.rate_limiter = RedisRateLimiter(dead_redis)
    form = {"username": "x@example.com", "password": "wrong password"}
    assert [client.post("/login", data=form).status_code for _ in range(6)] == [401] * 5 + [429]
    assert "counted here" in caplog.text


# --- The email queue --------------------------------------------------------------


@pytest.fixture
def waiting(monkeypatch):
    """What was put in the queue, without a real queue."""
    added = []
    monkeypatch.setattr(mail_queue.send_email, "apply_async", lambda args, **_: added.append(args))
    return added


def test_email_goes_to_the_worker_only_if_one_is_running(redis, mails, waiting):
    send = mail_queue.queued(lambda *mail: mails.append(mail), redis)
    send(*MAIL)
    assert (mails, waiting) == ([MAIL], [])
    redis.set(mail_queue.WORKER_SIGN, "1")
    send(*MAIL)
    assert (mails, waiting) == ([MAIL], [MAIL])


def test_email_is_sent_directly_when_redis_is_down(dead_redis, mails, waiting, caplog):
    mail_queue.queued(lambda *mail: mails.append(mail), dead_redis)(*MAIL)
    assert (mails, waiting) == ([MAIL], []) and "ravi" not in caplog.text


def test_nothing_is_queued_without_a_mail_account(redis):
    assert mail_queue.queued(None, redis) is None


def run_task(monkeypatch, error):
    """Run the task with a mail server that always fails. Returns the number of tries."""
    tries = []

    def send(*mail):
        tries.append(mail)
        raise error

    monkeypatch.setattr(mail_queue, "mail_sender", lambda: send)
    mail_queue.send_email.apply(MAIL)
    return len(tries)


def test_worker_tries_again_and_gives_up_without_personal_details(monkeypatch, caplog):
    assert run_task(monkeypatch, smtplib.SMTPServerDisconnected("to ravi@example.com")) == 4
    assert "after 4 tries: SMTPServerDisconnected" in caplog.text
    assert "ravi" not in caplog.text and "AAAA" not in caplog.text


@pytest.mark.parametrize("error", [
    smtplib.SMTPAuthenticationError(535, b"wrong login"),
    smtplib.SMTPRecipientsRefused({"ravi@example.com": (550, b"unknown")}),
])
def test_worker_does_not_repeat_what_can_never_work(monkeypatch, caplog, error):
    assert run_task(monkeypatch, error) == 1
    assert "ravi" not in caplog.text
