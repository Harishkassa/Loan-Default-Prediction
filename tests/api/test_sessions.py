"""Login sessions: refresh, stolen tokens and logging out on the server."""
from datetime import timedelta

import pytest
from database_helpers import PASSWORD
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from loan_default.database.tables import LoginSession


@pytest.fixture
def browser(client, customer):
    """A second browser that has just logged in: its client, headers and session number."""
    other = TestClient(client.app)
    answer = other.post("/login", data={"username": "ravi@example.com", "password": PASSWORD})
    tokens = answer.json()
    other.headers["Authorization"] = f"Bearer {tokens['access_token']}"
    other.session_id, other.login_answer = tokens["session_id"], answer
    return other


def refresh(browser, token=None):
    if token is not None:
        browser.cookies.set("refresh_token", token, path="/session")
    return browser.post("/session/refresh", json={"session_id": browser.session_id})


def saved_token(answer):
    return answer.cookies.get("refresh_token")


def test_cookie_is_safe_and_only_a_hash_is_saved(browser, api_engine):
    cookie = browser.login_answer.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/session" in cookie
    token = saved_token(browser.login_answer)
    assert token not in browser.login_answer.text
    with Session(api_engine) as session:
        assert token not in session.scalars(select(LoginSession.refresh_hash)).all()


def test_refresh_gives_new_tokens(browser):
    first = saved_token(browser.login_answer)
    answer = refresh(browser)
    assert answer.status_code == 200 and saved_token(answer) != first
    header = {"Authorization": f"Bearer {answer.json()['access_token']}"}
    assert browser.get("/me", headers=header).status_code == 200


def test_login_ends_after_an_idle_hour_or_twelve_hours(browser, clock):
    clock.now += timedelta(minutes=59)
    assert refresh(browser).status_code == 200
    clock.now += timedelta(minutes=60)
    assert refresh(browser).status_code == 401


def test_login_never_lasts_longer_than_twelve_hours(browser, clock):
    for _ in range(14):
        clock.now += timedelta(minutes=50)
        assert refresh(browser).status_code == 200
    clock.now += timedelta(minutes=20)
    assert refresh(browser).status_code == 401


def test_two_tabs_may_send_the_same_token_at_once(browser, clock):
    first = saved_token(browser.login_answer)
    refresh(browser)
    clock.now += timedelta(seconds=29)
    again = refresh(browser, first)
    assert again.status_code == 200 and saved_token(again) is None
    assert browser.get("/me").status_code == 200


def test_old_token_used_later_ends_the_whole_login(browser, clock):
    first = saved_token(browser.login_answer)
    newest = saved_token(refresh(browser))
    clock.now += timedelta(seconds=30)
    assert refresh(browser, first).status_code == 401
    assert browser.get("/me").status_code == 401
    browser.cookies.clear()
    assert refresh(browser, newest).status_code == 401


def test_wrong_token_or_other_session_is_refused_and_changes_nothing(browser):
    good = saved_token(browser.login_answer)
    browser.session_id += 1000
    assert refresh(browser).status_code == 401
    browser.session_id -= 1000
    browser.cookies.clear()
    assert refresh(browser).status_code == 401  # no cookie
    assert refresh(browser, "made-up").status_code == 401
    browser.cookies.clear()
    assert refresh(browser, good).status_code == 200


def test_logout_ends_only_this_login(client, customer, browser):
    assert browser.post("/session/logout").status_code == 200
    assert browser.get("/me").status_code == 401
    assert refresh(browser).status_code == 401
    assert client.get("/me", headers=customer).status_code == 200
    nobody = TestClient(client.app)  # without a cookie
    assert nobody.post("/session/logout", headers={"Authorization": "Bearer x"}).status_code == 401


def deletes_the_cookie(answer):
    cookie = answer.headers.get("set-cookie", "")
    return 'refresh_token=""' in cookie and "Max-Age=0" in cookie and "Path=/session" in cookie


def test_logout_deletes_the_cookie(browser):
    answer = browser.post("/session/logout")
    assert deletes_the_cookie(answer) and "refresh_token" not in browser.cookies


def test_cookie_alone_ends_the_login(browser):
    header = {"Authorization": browser.headers.pop("Authorization")}
    answer = browser.post("/session/logout")
    assert answer.status_code == 200 and deletes_the_cookie(answer)
    assert browser.get("/me", headers=header).status_code == 401


def test_logout_without_a_usable_login_deletes_the_cookie_too(client):
    client.cookies.set("refresh_token", "made up", path="/session")
    answer = client.post("/session/logout")
    assert answer.status_code == 401 and deletes_the_cookie(answer)


def test_logout_keeps_the_cookie_of_another_tab(browser):
    """Two tabs share the cookie. The second one logged in later, so the cookie is now its own."""
    first = dict(browser.headers)
    again = browser.post("/login", data={"username": "ravi@example.com", "password": PASSWORD})
    answer = browser.post("/session/logout", headers=first)
    assert answer.status_code == 200 and "set-cookie" not in answer.headers
    browser.session_id = again.json()["session_id"]
    assert refresh(browser).status_code == 200


def test_next_login_deletes_ended_ones(browser, log_in, api_engine):
    browser.post("/session/logout")
    log_in("ravi@example.com")
    with Session(api_engine) as session:
        assert browser.session_id not in session.scalars(select(LoginSession.id)).all()
