from datetime import timedelta

import pytest
from database_helpers import PASSWORD
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware


def try_login(client, password="wrong password"):
    return client.post("/login", data={"username": "ravi@example.com", "password": password})


def test_one_address_gets_20_logins_a_minute(client, customer, clock):
    # The customer fixture already logged in once.
    assert [try_login(client, PASSWORD).status_code for _ in range(19)] == [200] * 19
    clock.now += timedelta(seconds=20)
    answer = try_login(client, PASSWORD)
    assert answer.status_code == 429
    assert 0 < int(answer.headers["Retry-After"]) <= 41
    clock.now += timedelta(seconds=int(answer.headers["Retry-After"]))
    assert try_login(client, PASSWORD).status_code == 200


# --- Wrong passwords lock the account --------------------------------------------


def from_address(client, number):
    return TestClient(client.app, client=(f"10.0.0.{number}", 50000))


def test_five_wrong_passwords_lock_the_account_for_every_address(client, customer, clock):
    number = client.get("/me", headers=customer).json()["customer_id"]
    answers = [try_login(from_address(client, i)).status_code for i in range(4)]
    # The customer ID is the same account as the email.
    form = {"username": number.lower(), "password": "wrong password"}
    answers.append(client.post("/login", data=form).status_code)
    assert answers == [401] * 5
    locked = try_login(from_address(client, 9), PASSWORD)
    assert locked.status_code == 429 and "wait 15 minutes" in locked.json()["detail"][0]["message"]
    assert client.get("/me", headers=customer).status_code == 200  # who is logged in stays so
    clock.now += timedelta(minutes=15)
    assert try_login(client, PASSWORD).status_code == 200


def test_correct_password_clears_the_count(client, customer):
    for _ in range(3):
        assert [try_login(client).status_code for _ in range(4)] == [401] * 4
        assert try_login(client, PASSWORD).status_code == 200


def test_unknown_name_is_locked_in_the_same_way(client):
    form = {"username": "nobody@example.com", "password": "wrong password"}
    answers = [client.post("/login", data=form) for _ in range(6)]
    assert [a.status_code for a in answers] == [401] * 5 + [429]
    assert "wrong passwords" in answers[-1].json()["detail"][0]["message"]


def test_new_password_unlocks_the_account(client, customer, mails):
    while try_login(client).status_code != 429:
        pass
    client.post("/forgot-password", json={"email": "ravi@example.com"})
    code = mails[-1][2].split("code is ")[1].split(".")[0]
    form = {"email": "ravi@example.com", "code": code, "new_password": "another password"}
    assert client.post("/reset-password", json=form).status_code == 200
    assert try_login(client, "another password").status_code == 200


# --- The other limits ------------------------------------------------------------


def test_sixth_registration_in_a_minute_waits_and_wrong_forms_count(client):
    answers = [client.post("/register", json={}).status_code for _ in range(6)]
    assert answers == [422] * 5 + [429]
    assert try_login(client).status_code == 401  # login has its own count


def test_other_addresses_and_other_routes_are_not_blocked(client, customer):
    while try_login(client, PASSWORD).status_code != 429:
        pass
    assert try_login(from_address(client, 2), PASSWORD).status_code == 200
    for _ in range(10):
        assert client.get("/me", headers=customer).status_code == 200


@pytest.fixture
def applicant():
    return {"Age": 30, "Income": 50000, "Home_ownership": "Rent", "Employment_length": 5,
            "Loan_intent": "Education", "internal_credit_rating": "B", "Loan_amount": 10000,
            "Interest_rate": 11, "Default": "N", "Credit_history_length": 8}


def test_refresh_and_model_routes_have_a_limit_too(client, staff, applicant):
    def answers(path, body, times):
        return [client.post(path, json=body, headers=team).status_code for _ in range(times)]

    team = staff("team")
    assert set(answers("/session/refresh", {"session_id": 1}, 60)) == {401}
    assert answers("/session/refresh", {"session_id": 1}, 1) == [429]
    assert set(answers("/predict", applicant, 60)) == {200} and answers("/predict", applicant, 1) == [429]
    batch = {"applicants": [applicant]}
    assert set(answers("/predict_batch", batch, 10)) == {200} and answers("/predict_batch", batch, 1) == [429]
    # Another member at the same address has their own count.
    assert client.post("/predict", json=applicant, headers=staff("admin")).status_code == 200


def test_only_a_trusted_proxy_may_say_who_the_visitor_is(client):
    """What uvicorn does with TRUSTED_PROXY. The proxy is 10.0.0.1, the visitors are 203.0.113.x."""
    def visit(trusted, visitor):
        app = ProxyHeadersMiddleware(client.app, trusted_hosts=trusted)
        header = {"X-Forwarded-For": f"203.0.113.{visitor}"}
        return TestClient(app, client=("10.0.0.1", 50000)).post("/register", json={}, headers=header).status_code

    assert [visit("10.0.0.1", 1) for _ in range(6)] == [422] * 5 + [429]
    assert visit("10.0.0.1", 2) == 422  # another visitor behind the same proxy
    # Not trusted: a made-up header gives nobody extra tries.
    assert [visit("127.0.0.1", n) for n in range(6)] == [422] * 5 + [429]


def test_old_tries_are_forgotten(client, clock):
    client.post("/forgot-password", json={})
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
