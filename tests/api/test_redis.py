"""The try limit, the codes and the email queue. Uses its own database number in the real Redis."""
import smtplib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from database_helpers import PASSWORD
from redis import Redis, RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry

from loan_default.api.rate_limit import RateLimiter, RedisRateLimiter
from loan_default.errors import InvalidInputError
from loan_default.messaging import mail_queue
from loan_default.messaging.redis_connection import ERROR_COUNT, redis_url
from loan_default.services.email_codes import EmailCodes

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
    return Redis(port=1, socket_connect_timeout=0.2, retry=Retry(NoBackoff(), 0))  # as in the app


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
    assert [client.post("/register", json={}).status_code for _ in range(6)] == [422] * 5 + [429]
    assert "counted here" in caplog.text


def test_wrong_passwords_are_counted_in_redis_without_the_name(client, customer, redis):
    client.app.state.rate_limiter = RedisRateLimiter(redis)
    form = {"username": EMAIL, "password": "wrong password"}
    client.post("/login", data=form)
    (key,) = redis.keys("tries:wrong-passwords*")
    assert "ravi" not in key and 890 < redis.ttl(key) <= 900
    client.post("/login", data={**form, "password": PASSWORD})
    assert not redis.keys("tries:wrong-passwords*")


def test_unexpected_errors_are_counted_for_the_alert(client, redis, dead_redis):
    @client.app.get("/broken")
    def broken():
        raise RuntimeError

    for used in (redis, redis, dead_redis, None):
        client.app.state.redis = used
        assert client.get("/broken").status_code == 500
    client.app.state.redis = redis
    assert client.get("/nothing-here").status_code == 404
    assert redis.get(ERROR_COUNT) == "2" and redis.ttl(ERROR_COUNT) > 0


# --- One-time codes ---------------------------------------------------------------

EMAIL = "ravi@example.com"


@pytest.fixture
def codes(redis):
    return EmailCodes(redis)


def is_accepted(codes, code, purpose="reset", email=EMAIL):
    try:
        with codes.use(purpose, email, code):
            return True
    except InvalidInputError:
        return False


def test_code_works_once_and_only_where_it_belongs(codes, redis):
    code = codes.new("reset", EMAIL)
    assert not is_accepted(codes, code, purpose="register")
    assert not is_accepted(codes, code, email="sita@example.com")
    assert is_accepted(codes, code) and not is_accepted(codes, code)
    assert not redis.exists(f"code:reset:{EMAIL}")


def test_redis_ends_a_code_after_five_minutes_and_the_wait_after_one(codes, redis):
    code = codes.new("reset", EMAIL)
    assert 295 < redis.ttl(f"code:reset:{EMAIL}") <= 300
    assert 55 < redis.ttl(f"code-wait:reset:{EMAIL}") <= 60
    assert codes.new("reset", EMAIL) is None
    redis.pexpire(f"code:reset:{EMAIL}", 1)
    assert not is_accepted(codes, code)


def test_new_code_replaces_the_old_one(codes, redis):
    old = codes.new("reset", EMAIL)
    redis.delete(f"code-wait:reset:{EMAIL}")  # a minute later
    new = codes.new("reset", EMAIL)
    assert not is_accepted(codes, old) and is_accepted(codes, new)


def test_code_comes_back_for_the_rest_of_its_time_if_the_work_fails(codes, redis):
    code = codes.new("reset", EMAIL)
    redis.expire(f"code:reset:{EMAIL}", 100)
    with pytest.raises(ZeroDivisionError), codes.use("reset", EMAIL, code):
        assert not is_accepted(codes, code)  # nobody else can use it meanwhile
        1 / 0
    assert 95 < redis.ttl(f"code:reset:{EMAIL}") <= 100
    assert is_accepted(codes, code)


def test_same_code_twice_at_the_same_moment_works_once(codes):
    code, start = codes.new("reset", EMAIL), Barrier(8)

    def click(_):
        start.wait()
        return is_accepted(codes, code)

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(click, range(8))) == 1


def test_two_requests_at_the_same_moment_make_one_code(codes):
    start = Barrier(8)

    def click(_):
        start.wait()
        return codes.new("reset", EMAIL)

    with ThreadPoolExecutor(8) as pool:
        assert sum(code is not None for code in pool.map(click, range(8))) == 1


def test_code_that_was_never_sent_can_be_replaced_at_once(codes):
    codes.new("reset", EMAIL)
    codes.forget("reset", EMAIL)
    assert codes.new("reset", EMAIL) is not None


def test_without_redis_codes_stop_but_logins_work(client, customer, new_customer, dead_redis, mails, caplog):
    before = len(mails)
    for codes in (EmailCodes(dead_redis), None):  # down, or not set up at all
        client.app.state.codes = codes
        client.app.state.rate_limiter = RateLimiter()
        for path, form in {
            "/register/code": new_customer,
            "/register": {**new_customer, "code": "AAAA-2222"},
            "/forgot-password": {"email": EMAIL},
            "/reset-password": {"email": EMAIL, "code": "AAAA-2222", "new_password": "another password"},
        }.items():
            answer = client.post(path, json=form)
            assert answer.status_code == 503 and "Codes by email" in answer.json()["detail"][0]["message"]
        login = {"username": EMAIL, "password": PASSWORD}
        assert client.post("/login", data=login).status_code == 200
    assert len(mails) == before and "ravi" not in caplog.text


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
