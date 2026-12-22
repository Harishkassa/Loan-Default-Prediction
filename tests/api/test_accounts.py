from datetime import datetime, timedelta, timezone

import jwt
import pytest
from database_helpers import PASSWORD
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from loan_default.api.main import create_app
from loan_default.data.old_customers import add_demo_logins
from loan_default.database.tables import CustomerProfile, LoginSession, User
from loan_default.errors import ConfigError
from loan_default.services.tokens import create_token, read_token

SECRET = "s" * 32


def field(answer):
    return answer.json()["detail"][0]["field"]


def count(engine, table):
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(table))


def test_register_and_log_in_with_email_or_customer_id(client, new_customer, log_in, register):
    answer = register(new_customer)
    assert answer.status_code == 201
    account = answer.json()
    assert account["customer_id"].startswith("CUST_")
    assert (account["email"], account["phone"], account["role"]) == (
        "ravi@example.com", "9876543210", "customer")
    assert "password" not in answer.text

    for name in ("ravi@example.com", " RAVI@example.com", account["customer_id"].lower()):
        assert client.get("/me", headers=log_in(name)).json() == account


def test_password_is_saved_only_as_a_hash(client, api_engine, new_customer, register):
    register(new_customer)
    with Session(api_engine) as session:
        saved = session.scalars(select(User)).one().password_hash
    assert saved.startswith("$argon2id$") and PASSWORD not in saved


def test_same_phone_cannot_register_again(api_engine, new_customer, register):
    register(new_customer)
    answer = register({**new_customer, "email": "other@example.com", "phone": "09876543210"})
    assert answer.status_code == 409
    assert count(api_engine, User) == count(api_engine, CustomerProfile) == 1  # nothing half-saved


@pytest.mark.parametrize("changes, wrong", [
    ({"date_of_birth": (datetime.now() - timedelta(days=20 * 365)).strftime("%Y-%m-%d")}, "date_of_birth"),
    ({"date_of_birth": None}, "date_of_birth"), ({"employment_length": 25}, "employment_length"),
    ({"first_credit_year": 1990}, "first_credit_year"), ({"first_credit_year": None}, None),
    ({"never_had_credit": True}, None), ({"password": "short"}, "password"),
    ({"phone": "12345"}, "phone"), ({"phone": "0000000002"}, "phone"), ({"email": "ravi"}, "email"),
    ({"income": 0}, "income"), ({"role": "admin"}, "role"), ({"customer_id": "CUST_000001"}, "customer_id"),
    ({"defaulted_before": None}, "defaulted_before"),
])
def test_wrong_registration_is_refused(client, api_engine, new_customer, changes, wrong):
    answer = client.post("/register/code", json={**new_customer, **changes})
    assert answer.status_code == 422
    assert field(answer) == wrong
    assert count(api_engine, User) == 0


def test_errors_never_repeat_what_was_typed(client, new_customer):
    answer = client.post("/register/code", json={**new_customer, "password": "secret1"})
    assert answer.status_code == 422 and "secret1" not in answer.text


@pytest.mark.parametrize("name, password", [
    ("ravi@example.com", "wrong password"), ("nobody@example.com", PASSWORD),
    ("CUST_999999", PASSWORD), ("' OR 1=1 --", PASSWORD),
])
def test_wrong_login_gives_one_answer(client, customer, name, password):
    answer = client.post("/login", data={"username": name, "password": password})
    assert answer.status_code == 401
    assert answer.json() == {"detail": [
        {"field": None, "message": "Wrong email, customer ID or password"}]}


def test_bad_tokens_are_refused(client, customer, api_engine):
    now = datetime.now(timezone.utc)
    with Session(api_engine) as session:
        user_id = session.scalars(select(User.id)).one()
        login_id = session.scalars(select(LoginSession.id)).one()
    good = create_token(user_id, login_id, SECRET, now)
    assert read_token(good, SECRET) == (user_id, login_id)
    assert client.get("/me", headers={"Authorization": f"Bearer {good}"}).status_code == 200
    claims = {"sub": str(user_id), "sid": login_id}
    bad = [
        create_token(user_id, login_id, SECRET, now - timedelta(minutes=15, seconds=1)),  # expired
        create_token(user_id, login_id, "x" * 32, now),  # signed by someone else
        create_token(user_id + 1000, login_id, SECRET, now),  # not the user of this login
        create_token(user_id, login_id + 1000, SECRET, now),  # no such login
        jwt.encode({**claims, "exp": now + timedelta(hours=1)}, None, algorithm="none"),
        jwt.encode(claims, SECRET, algorithm="HS256"),  # never expires
        jwt.encode({"sub": str(user_id), "exp": now + timedelta(hours=1)}, SECRET, algorithm="HS256"),
        "nonsense",
    ]
    for token in bad:
        assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.get("/me").status_code == 401


def test_profile_shows_only_the_own_details(client, customer, new_customer, log_in, register):
    register({**new_customer, "email": "sita@example.com",
                                   "phone": "9876543211", "income": 90000})
    assert client.get("/me/profile", headers=customer).json()["income"] == 50000
    assert client.get("/me/profile", headers=log_in("sita@example.com")).json()["income"] == 90000


def test_edit_changes_only_what_is_sent_and_keeps_the_old_version(client, customer, api_engine):
    before = client.get("/me/profile", headers=customer).json()
    after = client.patch("/me/profile", headers=customer, json={"income": 80000}).json()
    assert after == {**before, "income": 80000, "version": 2}
    assert client.patch("/me/profile", headers=customer, json={"income": 80000}).json()["version"] == 2
    with Session(api_engine) as session:
        saved = session.scalars(select(CustomerProfile.income).order_by(CustomerProfile.version))
        assert list(saved) == [50000, 80000]


@pytest.mark.parametrize("edit, wrong", [
    ({"date_of_birth": "1997-05-01"}, "date_of_birth"), ({"employment_length": 25}, "employment_length"),
    ({"first_credit_year": 1990}, "first_credit_year"), ({"income": None}, "income"),
    ({"customer_id": "CUST_000001"}, "customer_id"), ({"defaulted_before": False}, "defaulted_before"),
    ({"phone": "9876500000"}, "phone"), ({"first_credit_year": 2018, "never_had_credit": True}, None),
])
def test_wrong_edit_is_refused(client, customer, edit, wrong):
    answer = client.patch("/me/profile", headers=customer, json=edit)
    assert (answer.status_code, field(answer)) == (422, wrong)
    assert client.get("/me/profile", headers=customer).json()["version"] == 1


def test_first_credit_and_never_replace_each_other(client, customer):
    answer = client.patch("/me/profile", headers=customer, json={"never_had_credit": True}).json()
    assert (answer["first_credit_year"], answer["never_had_credit"]) == (None, True)
    answer = client.patch("/me/profile", headers=customer, json={"first_credit_year": 2020}).json()
    assert (answer["first_credit_year"], answer["never_had_credit"]) == (2020, False)


def test_old_customer_fills_in_the_blanks_once(client, api_engine, log_in):
    with Session(api_engine) as session, session.begin():
        session.add(CustomerProfile(customer_id="CUST_000002", version=1, home_ownership="Own",
                                    income=9600, defaulted_before=True, source="csv"))
        add_demo_logins(session, ["CUST_000002"], PASSWORD)
    header = log_in("CUST_000002")
    # One detail at a time is fine; the rest may stay blank until they apply.
    assert client.patch("/me/profile", headers=header, json={"income": 12000}).status_code == 200
    answer = client.patch("/me/profile", headers=header, json={"date_of_birth": "1995-01-01"})
    assert answer.json()["date_of_birth"] == "1995-01-01"
    assert answer.json()["defaulted_before"] is True
    answer = client.patch("/me/profile", headers=header, json={"date_of_birth": "1996-01-01"})
    assert (answer.status_code, field(answer)) == (422, "date_of_birth")


def test_each_role_gets_only_its_own_routes(client, customer, staff):
    team, admin = staff("team"), staff("admin")
    form = {"email": "new.team@example.com", "password": PASSWORD}
    assert client.post("/team-accounts", json=form).status_code == 401
    for header in (customer, team):
        assert client.post("/team-accounts", json=form, headers=header).status_code == 403
    for header in (team, admin):
        assert client.get("/me/profile", headers=header).status_code == 403
        assert client.patch("/me/profile", json={"income": 1}, headers=header).status_code == 403

    answer = client.post("/team-accounts", json=form, headers=admin)
    assert answer.status_code == 201
    assert (answer.json()["role"], answer.json()["customer_id"]) == ("team", None)
    assert client.post("/team-accounts", json=form, headers=admin).status_code == 409
    # An admin cannot make another admin here.
    answer = client.post("/team-accounts", json={**form, "role": "admin"}, headers=admin)
    assert answer.status_code == 422


def test_changed_role_works_at_once(client, staff, api_engine):
    header = staff("admin")
    with api_engine.begin() as connection:
        connection.execute(text("UPDATE users SET role = 'team'"))
    answer = client.post("/team-accounts", headers=header,
                         json={"email": "x@example.com", "password": PASSWORD})
    assert answer.status_code == 403


# --- An admin changes an account -------------------------------------------------


@pytest.fixture
def change(client, staff):
    """Send a change as the admin. Returns the answer."""
    admin = staff("admin")
    return lambda account, **changes: client.patch(
        "/accounts", json={"account": account, **changes}, headers=admin
    )


def test_switched_off_account_is_out_at_once_and_can_come_back(client, customer, change, mails):
    number = client.get("/me", headers=customer).json()["customer_id"]
    answer = change(number, active=False)
    assert answer.status_code == 200 and answer.json()["active"] is False
    assert client.get("/me", headers=customer).status_code == 401
    form = {"username": "ravi@example.com", "password": PASSWORD}
    answer = client.post("/login", data=form)
    assert answer.status_code == 403 and "switched off" in answer.json()["detail"][0]["message"]
    # Only someone who knows the password is told so, and no reset code is sent.
    assert client.post("/login", data={**form, "password": "wrong password"}).status_code == 401
    before = len(mails)
    client.post("/forgot-password", json={"email": "ravi@example.com"})
    assert len(mails) == before

    assert change("ravi@example.com", active=True).json()["active"] is True
    assert client.get("/me", headers=customer).status_code == 401  # the old login stays over
    assert client.post("/login", data=form).status_code == 200


def test_role_change_works_at_once_and_is_in_the_history(client, staff, change, log_in):
    team = staff("team")
    assert change("team@example.com", role="admin").json()["role"] == "admin"
    assert client.get("/me", headers=team).status_code == 401
    entry = client.get("/history", headers=log_in("team@example.com")).json()[0]
    assert (entry["who"], entry["action"], entry["subject"], entry["details"]) == (
        "admin@example.com", "role changed", "team@example.com", "team changed to admin")


def test_what_an_admin_cannot_change(client, customer, staff, change):
    assert change("admin@example.com", active=False).status_code == 409  # themselves
    assert change("admin@example.com", role="team").status_code == 409
    assert change("ravi@example.com", role="team").status_code == 409
    assert change("nobody@example.com", active=False).status_code == 404
    assert change("ravi@example.com").status_code == change("ravi@example.com", role="customer").status_code == 422
    form = {"account": "admin@example.com", "active": False}
    for header, status in ((customer, 403), (staff("team"), 403), ({}, 401)):
        assert client.patch("/accounts", json=form, headers=header).status_code == status
    assert client.get("/me", headers=customer).status_code == 200


def test_no_change_ends_no_login(client, customer, change):
    assert change("ravi@example.com", active=True).status_code == 200
    assert client.get("/me", headers=customer).status_code == 200


# ---------------------------------------------------------------------------------


def test_every_route_needs_a_login_except_these(client):
    open_routes = set()
    for path, methods in client.app.openapi()["paths"].items():
        for method, route in methods.items():
            if "security" not in route:
                open_routes.add(f"{method} {path}")
    assert open_routes == {"post /register", "post /login", "get /health", "get /rules",
                           "post /forgot-password", "post /reset-password",
                           "post /register/code", "post /session/refresh"}


def test_short_secret_stops_the_start(api_engine):
    with pytest.raises(ConfigError):
        create_app(api_engine, secret="short")
