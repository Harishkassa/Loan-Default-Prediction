import re
import smtplib
from datetime import timedelta

import pytest
from database_helpers import PASSWORD

from loan_default.errors import ConfigError
from loan_default.messaging import mail

NEW = "another password"


@pytest.fixture
def ask(client, mails):
    """Ask for a code and return it as it stands in the email, or None if none was sent."""
    def run(email="ravi@example.com"):
        before = len(mails)
        answer = client.post("/forgot-password", json={"email": email})
        assert answer.status_code == 202
        if len(mails) == before:
            return None
        return re.search(r"code is (\S+)\. ", mails[-1][2]).group(1)
    return run


@pytest.fixture
def reset(client):
    def run(code, email="ravi@example.com", password=NEW):
        form = {"email": email, "code": code, "new_password": password}
        return client.post("/reset-password", json=form)
    return run


def test_reset_changes_the_password_and_ends_old_logins(client, customer, ask, reset, log_in, mails, clock):
    clock.now += timedelta(seconds=5)
    code = ask("RAVI@example.com")
    assert mails[-1][0] == "ravi@example.com"
    assert client.get("/me", headers=customer).status_code == 200  # asking alone changes nothing
    assert reset(code.lower().replace("-", " ")).status_code == 200

    assert client.get("/me", headers=customer).status_code == 401
    old = client.post("/login", data={"username": "ravi@example.com", "password": PASSWORD})
    assert old.status_code == 401
    assert client.get("/me", headers=log_in("ravi@example.com", NEW)).status_code == 200


def test_code_works_once(customer, ask, reset):
    code = ask()
    assert reset(code).status_code == 200
    answer = reset(code)
    assert (answer.status_code, answer.json()["detail"][0]["field"]) == (422, "code")


def test_code_ends_after_five_minutes(customer, ask, reset, clock):
    code = ask()
    clock.now += timedelta(minutes=5)
    assert reset(code).status_code == 422


def test_new_code_replaces_the_old_one_after_a_minute(customer, ask, reset, clock):
    first = ask()
    assert ask() is None  # too soon: nobody can flood a mailbox
    clock.now += timedelta(minutes=1)
    second = ask()
    assert reset(first).status_code == 422
    assert reset(second).status_code == 200


def test_unknown_email_gets_the_same_answer(client, customer, ask, reset):
    known = client.post("/forgot-password", json={"email": "ravi@example.com"})
    unknown = client.post("/forgot-password", json={"email": "nobody@example.com"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    wrong = [reset("AAAA-2222"), reset("AAAA-2222", email="nobody@example.com")]
    assert wrong[0].status_code == 422 and wrong[0].json() == wrong[1].json()


def test_code_of_one_account_does_not_open_another(client, customer, new_customer, ask, reset, register):
    register({**new_customer, "email": "sita@example.com", "phone": "9876543211"})
    assert reset(ask("sita@example.com"), email="ravi@example.com").status_code == 422


def test_weak_password_keeps_the_code(customer, ask, reset):
    code = ask()
    answer = reset(code, password="short")
    assert answer.json()["detail"][0]["field"] == "new_password"
    assert reset(code).status_code == 200


def test_registration_code_does_not_reset_a_password(client, customer, ask, reset, new_customer, mails):
    client.post("/register/code", json={**new_customer, "email": "sita@example.com"})
    code = re.search(r"code is (\S+)\. ", mails[-1][2]).group(1)
    assert reset(code, email="sita@example.com").status_code == 422


def test_only_a_hash_is_saved(customer, ask, code_redis):
    code = ask()
    saved = code_redis.get("code:reset:ravi@example.com")
    assert saved.startswith("$argon2id$") and code.replace("-", "") not in saved


def test_sixth_try_in_a_minute_waits(customer, reset):
    assert [reset("AAAA-2222").status_code for _ in range(6)] == [422] * 5 + [429]


def test_failed_email_is_logged_without_details(client, customer, caplog):
    def broken(*_):
        raise smtplib.SMTPServerDisconnected("to ravi@example.com")

    client.app.state.send_mail = broken
    assert client.post("/forgot-password", json={"email": "ravi@example.com"}).status_code == 202
    assert "could not be sent" in caplog.text and "ravi" not in caplog.text


def test_without_a_mail_account_it_says_so(client):
    client.app.state.send_mail = None
    answer = client.post("/forgot-password", json={"email": "ravi@example.com"})
    assert answer.status_code == 503


# --- mail.py -------------------------------------------------------------------


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)

    def write(text):
        path = tmp_path / ".env"
        path.write_text(text, encoding="utf-8")
        return path
    return write


@pytest.mark.parametrize("port, secure_from_start", [(587, False), (465, True)])
def test_email_is_sent_encrypted(env, monkeypatch, port, secure_from_start):
    steps = []

    class Server:
        def __init__(self, host, port, **options):
            steps.append(("open", host, port, "context" in options))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def starttls(self, context):
            steps.append(("starttls", context.check_hostname))

        def login(self, user, password):
            steps.append(("login", user, password))

        def send_message(self, message):
            steps.append(("send", message["To"], message.get_content().strip()))

    monkeypatch.setattr(smtplib, "SMTP", Server)
    monkeypatch.setattr(smtplib, "SMTP_SSL", Server)
    path = env(f"SMTP_HOST=mail.test\nSMTP_PORT={port}\nSMTP_USER=us@mail.test\nSMTP_PASSWORD=made-up\n")
    mail.mail_sender(path)("ravi@example.com", "Hello", "text")
    assert steps == [
        ("open", "mail.test", port, secure_from_start),
        *([] if secure_from_start else [("starttls", True)]),
        ("login", "us@mail.test", "made-up"),
        ("send", "ravi@example.com", "text"),
    ]


def test_half_filled_mail_settings_stop_the_start(env):
    assert mail.mail_sender(env("DB_USER=x\n")) is None
    with pytest.raises(ConfigError, match="SMTP_PASSWORD"):
        mail.mail_sender(env("SMTP_HOST=mail.test\nSMTP_PORT=587\nSMTP_USER=us@mail.test\n"))
    with pytest.raises(ConfigError, match="number"):
        mail.mail_sender(env("SMTP_HOST=h\nSMTP_PORT=x\nSMTP_USER=u\nSMTP_PASSWORD=p\n"))
