from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from database_helpers import PASSWORD


def try_login(client, password="wrong password"):
    return client.post("/login", data={"username": "ravi@example.com", "password": password})


def test_sixth_login_in_a_minute_waits_even_with_the_right_password(client, customer, clock):
    # The customer fixture already logged in once.
    assert [try_login(client).status_code for _ in range(4)] == [401] * 4
    clock.now += timedelta(seconds=20)
    answer = try_login(client, PASSWORD)
    assert answer.status_code == 429
    assert 0 < int(answer.headers["Retry-After"]) <= 41
    clock.now += timedelta(seconds=int(answer.headers["Retry-After"]))
    assert try_login(client, PASSWORD).status_code == 200


def test_sixth_registration_in_a_minute_waits_and_wrong_forms_count(client):
    answers = [client.post("/register", json={}).status_code for _ in range(6)]
    assert answers == [422] * 5 + [429]
    assert try_login(client).status_code == 401  # login has its own count


def test_other_addresses_and_other_routes_are_not_blocked(client, customer):
    while try_login(client).status_code != 429:
        pass
    other = TestClient(client.app, client=("10.0.0.2", 50000))
    assert try_login(other, PASSWORD).status_code == 200
    for _ in range(10):
        assert client.get("/me", headers=customer).status_code == 200


def test_old_tries_are_forgotten(client, clock):
    try_login(client)
    clock.now += timedelta(minutes=2)
    client.post("/register", json={})
    assert list(client.app.state.rate_limiter._tries) == [("/register", "testclient")]


@pytest.mark.parametrize("method, path, status", [
    ("GET", "/me", 401), ("POST", "/team-accounts", 403), ("GET", "/nothing-here", 404),
    ("DELETE", "/me", 405), ("PATCH", "/me/profile", 422), ("POST", "/register", 409),
    ("GET", "/broken", 500),
])
def test_every_error_has_the_same_shape(
    client, customer, new_customer, mails, method, path, status
):
    @client.app.get("/broken")
    def broken():
        raise RuntimeError("inside detail")

    # A phone that is already registered, with a correct code for another email.
    other = {**new_customer, "email": "other@example.com"}
    client.post("/register/code", json=other)
    code = mails[-1][2].split("code is ")[1].split(".")[0]
    body = {"/register": {**other, "code": code}, "/me/profile": {"income": 0},
            "/team-accounts": {"email": "x@example.com", "password": PASSWORD}}.get(path)
    quiet = TestClient(client.app, raise_server_exceptions=False)
    answer = quiet.request(method, path, json=body, headers={} if status == 401 else customer)
    assert answer.status_code == status
    assert list(answer.json()) == ["detail"]
    for problem in answer.json()["detail"]:
        assert set(problem) == {"field", "message"} and isinstance(problem["message"], str)
    assert "inside detail" not in answer.text
    if status == 401:
        assert answer.headers["WWW-Authenticate"] == "Bearer"
