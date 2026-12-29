import shutil
from dataclasses import replace
from datetime import datetime, timedelta

import pandas as pd
import pytest
from database_helpers import PASSWORD
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from loan_default.api.main import BUNDLES, create_app
from loan_default.constants import INPUT_FIELDS
from loan_default.data.old_customers import add_demo_logins
from loan_default.database.tables import CustomerProfile, LoanApplication, PredictionRecord
from loan_default.errors import ArtifactLoadError
from loan_default.ml.bundle import ModelBundle
from loan_default.ml.features import build_features
from loan_default.settings import live_version

LOAN = {"loan_amount": 40000, "loan_intent": "Education", "tenure_months": 12,
        "income": 50000, "employment_length": 5, "cibil_score": 780}
APPLICANT = {"Age": 30, "Income": 50000, "Home_ownership": "Rent", "Employment_length": 5,
             "Loan_intent": "Education", "internal_credit_rating": "B", "Loan_amount": 10000,
             "Interest_rate": 11, "Default": "N", "Credit_history_length": 8}


def days_between(earlier, later):
    return (datetime.fromisoformat(later) - datetime.fromisoformat(earlier)).days


def test_apply_accept_and_receive_the_money(client, customer, clock):
    answer = client.post("/applications", json=LOAN, headers=customer)
    assert answer.status_code == 201
    loan = answer.json()
    assert (loan["status"], loan["requested_amount"], loan["offered_amount"]) == ("offered", 40000, 12500)
    assert (loan["internal_credit_rating"], loan["interest_rate"]) == ("B", 11)
    assert days_between(loan["decided_at"], loan["offer_ends_at"]) == 7
    assert not {"score", "threshold", "recommendation", "past_defaults"} & set(loan)

    url = f"/applications/{loan['id']}/answer"
    accepted = client.post(url, json={"accept": True}, headers=customer).json()
    assert (accepted["status"], accepted["offer_ends_at"], accepted["loan_start_date"]) == ("accepted", None, None)
    assert days_between(accepted["money_ready_at"], accepted["receive_before"]) == 7
    assert client.post(url, json={"accept": False}, headers=customer).status_code == 409
    assert client.post("/applications", json=LOAN, headers=customer).status_code == 409

    receive = f"/applications/{loan['id']}/receive"
    clock.now += timedelta(days=2, seconds=-1)
    early = client.post(receive, headers=customer)
    assert early.status_code == 409 and "not ready yet" in early.json()["detail"][0]["message"]
    clock.now += timedelta(seconds=1)
    started = client.post(receive, headers=customer).json()
    assert (started["status"], started["money_ready_at"]) == ("running", None)
    assert started["loan_start_date"] is not None
    assert client.get("/applications", headers=customer).json() == [started]
    assert client.post(receive, headers=customer).status_code == 409
    assert client.post(f"/applications/{loan['id']}/cancel", headers=customer).status_code == 409
    again = client.post("/applications", json=LOAN, headers=customer)
    assert (again.status_code, again.json()["detail"][0]["message"]) == (409, "Please repay your current loan first")


@pytest.mark.parametrize("days", [0, 2])  # before and after the money is ready
def test_cancel_before_receiving_the_money(client, customer, clock, days):
    url = f"/applications/{client.post('/applications', json=LOAN, headers=customer).json()['id']}"
    assert client.post(f"{url}/cancel", headers=customer).status_code == 409  # nothing accepted yet
    client.post(f"{url}/answer", json={"accept": True}, headers=customer)
    clock.now += timedelta(days=days)
    cancelled = client.post(f"{url}/cancel", headers=customer).json()
    assert (cancelled["status"], cancelled["loan_start_date"]) == ("cancelled", None)
    clock.now += timedelta(days=3)
    assert client.post(f"{url}/receive", headers=customer).status_code == 409
    assert client.post("/applications", json=LOAN, headers=customer).status_code == 201  # no wait


def test_money_not_received_in_time_cancels_the_loan(client, customer, clock):
    url = f"/applications/{client.post('/applications', json=LOAN, headers=customer).json()['id']}"
    client.post(f"{url}/answer", json={"accept": True}, headers=customer)
    clock.now += timedelta(days=9)
    late = client.post(f"{url}/receive", headers=customer)
    assert (late.status_code, late.json()["status"]) == (200, "cancelled")
    assert client.get("/applications", headers=customer).json()[0]["status"] == "cancelled"


def test_rejected_customer_sees_when_to_come_back(client, customer, model):
    model.score = 0.9
    loan = client.post("/applications", json=LOAN, headers=customer).json()
    assert (loan["status"], loan["offered_amount"]) == ("rejected", None)
    assert days_between(loan["decided_at"], loan["may_apply_again_at"]) == 30
    assert client.post("/applications", json=LOAN, headers=customer).status_code == 409


def test_no_cibil_score_goes_to_manual_review(client, customer):
    form = {**LOAN, "cibil_score": None, "no_cibil_score": True}
    loan = client.post("/applications", json=form, headers=customer).json()
    assert (loan["status"], loan["interest_rate"], loan["offer_ends_at"]) == ("manual_review", None, None)


def test_unanswered_offer_shows_as_expired_and_stays_so(client, customer, clock, api_engine):
    loan = client.post("/applications", json=LOAN, headers=customer).json()
    clock.now += timedelta(days=7)
    answer = client.post(f"/applications/{loan['id']}/answer", json={"accept": True}, headers=customer)
    assert (answer.status_code, answer.json()["status"]) == (200, "expired")
    with Session(api_engine) as session:
        assert session.scalar(select(LoanApplication.status)) == "expired"


def test_list_expires_old_offers_and_is_newest_first(client, customer, clock):
    first = client.post("/applications", json=LOAN, headers=customer).json()["id"]
    clock.now += timedelta(days=8)
    assert client.get("/applications", headers=customer).json()[0]["status"] == "expired"
    second = client.post("/applications", json=LOAN, headers=customer).json()["id"]
    listed = client.get("/applications", headers=customer).json()
    assert [a["id"] for a in listed] == [second, first]


def test_other_customers_loan_looks_like_it_does_not_exist(client, customer, new_customer, log_in, register):
    loan = client.post("/applications", json=LOAN, headers=customer).json()
    register({**new_customer, "email": "sita@example.com", "phone": "9876543211"})
    sita = log_in("sita@example.com")
    assert client.get("/applications", headers=sita).json() == []
    answers = [client.post(f"/applications/{number}/answer", json={"accept": True}, headers=sita)
               for number in (loan["id"], loan["id"] + 1000)]
    assert [a.status_code for a in answers] == [404, 404]
    assert answers[0].json() == answers[1].json()
    for step in ("receive", "cancel"):
        assert client.post(f"/applications/{loan['id']}/{step}", headers=sita).status_code == 404
    assert client.get("/applications", headers=customer).json()[0]["status"] == "offered"


@pytest.mark.parametrize("changes, field", [
    ({"cibil_score": None}, None), ({"cibil_score": 200}, "cibil_score"), ({"tenure_months": 18}, "tenure_months"),
    ({"employment_length": 25}, "employment_length"), ({"loan_amount": 0}, "loan_amount"),
    ({"interest_rate": 1}, "interest_rate"), ({"internal_credit_rating": "A"}, "internal_credit_rating"),
])
def test_wrong_form_saves_nothing(client, customer, api_engine, changes, field):
    answer = client.post("/applications", json={**LOAN, "income": 80000, **changes}, headers=customer)
    assert (answer.status_code, answer.json()["detail"][0]["field"]) == (422, field)
    assert client.get("/me/profile", headers=customer).json()["version"] == 1
    with Session(api_engine) as session:
        assert session.scalar(select(func.count()).select_from(LoanApplication)) == 0


@pytest.mark.parametrize("number, body", [("0", {"accept": True}), ("99999999999", {"accept": True}),
                                          ("abc", {"accept": True}), ("1", {}), ("1", {"accept": "yes"})])
def test_wrong_answer_is_refused(client, customer, number, body):
    assert client.post(f"/applications/{number}/answer", json=body, headers=customer).status_code == 422


def test_old_customer_must_fill_in_the_blanks_first(client, api_engine, log_in):
    with Session(api_engine) as session, session.begin():
        session.add(CustomerProfile(customer_id="CUST_000002", version=1, home_ownership="Own",
                                    income=50000, defaulted_before=False, source="csv"))
        add_demo_logins(session, ["CUST_000002"], PASSWORD)
    header = log_in("CUST_000002")
    for field, value in (("date_of_birth", "1995-01-01"), ("first_credit_year", 2015)):
        answer = client.post("/applications", json=LOAN, headers=header)
        assert (answer.status_code, answer.json()["detail"][0]["field"]) == (422, field)
        assert client.patch("/me/profile", json={field: value}, headers=header).status_code == 200
    assert client.post("/applications", json=LOAN, headers=header).json()["status"] == "offered"


def test_roles(client, customer, staff):
    team, admin = staff("team"), staff("admin")
    for header in (team, admin):
        assert client.post("/applications", json=LOAN, headers=header).status_code == 403
        assert client.get("/applications", headers=header).status_code == 403
    for header, status in ((customer, 403), (team, 200), (admin, 200)):
        assert client.post("/predict", json=APPLICANT, headers=header).status_code == status
        batch = {"applicants": [APPLICANT]}
        assert client.post("/predict_batch", json=batch, headers=header).status_code == status


def test_predict_only_calculates(client, staff, api_engine, model):
    model.score = 0.7
    answer = client.post("/predict", json=APPLICANT, headers=staff("team"))
    assert answer.json() == {"score": 0.7, "recommendation": "reject", "model_version": "v1", "threshold": 0.62}
    with Session(api_engine) as session:
        assert session.scalar(select(func.count()).select_from(PredictionRecord)) == 0


def test_batch_and_its_limits(client, staff, model):
    team = staff("team")

    def send(applicants):
        return client.post("/predict_batch", json={"applicants": applicants}, headers=team)

    assert len(send([APPLICANT] * 1000).json()["results"]) == 1000
    model.asked.clear()
    assert send([APPLICANT] * 1001).status_code == send([]).status_code == 422
    answer = send([APPLICANT, {**APPLICANT, "Age": 20}])
    assert (answer.status_code, answer.json()["detail"][0]["field"]) == (422, "applicants.1.Age")
    assert model.asked == []


def test_health(client, api_engine):
    assert client.get("/health").json() == {"status": "ok", "model_version": "v1"}
    client.app.state.engine = create_engine("postgresql+psycopg://x:secret@127.0.0.1:1/x")
    answer = client.get("/health")
    assert answer.status_code == 503 and "secret" not in answer.text


def test_server_does_not_start_without_its_bundle(api_engine, tmp_path, monkeypatch):
    monkeypatch.setattr("loan_default.api.main.BUNDLES", tmp_path)
    with pytest.raises(ArtifactLoadError):
        create_app(api_engine, secret="s" * 32)


@pytest.fixture
def start_with(client, api_engine, made_up_bundles, tmp_path, monkeypatch):
    """Start the server again with this version from configs/live_model.txt, on a small made-up model."""
    folder = tmp_path / "bundles"
    shutil.copytree(made_up_bundles, folder)
    v1 = ModelBundle.load(folder / "v1")
    replace(v1, version="v2", threshold=0.01).save(folder / "v2")
    file = tmp_path / "live_model.txt"
    monkeypatch.setattr("loan_default.api.main.BUNDLES", folder)
    monkeypatch.setattr("loan_default.api.main.live_version", lambda: live_version(file))

    def run(version):
        file.write_text(version)
        client.app.state.predictor = create_app(api_engine, secret="s" * 32).state.predictor
        return client.app.state.predictor.bundle
    return run


def test_made_up_model_through_the_api(client, customer, staff, api_engine, start_with):
    """The way from the saved files to an answer, also on GitHub where the real model is missing."""
    bundle, team = start_with("v1"), staff("team")
    people = [{**APPLICANT, "Loan_amount": amount} for amount in (3000, 24000)]  # 6% and 48% of the income
    answers = client.post("/predict_batch", json={"applicants": people}, headers=team).json()["results"]
    assert [a["recommendation"] for a in answers] == ["approve", "reject"]
    rows = pd.DataFrame(people).assign(Loan_percent_income=[0.06, 0.48])[[*INPUT_FIELDS]]
    features = bundle.encoder.transform(build_features(bundle.cleaner.transform(rows)))
    assert [a["score"] for a in answers] == pytest.approx(bundle.model.predict_proba(features)[:, 1])

    loan = client.post("/applications", json={**LOAN, "loan_amount": 3000}, headers=customer).json()
    with Session(api_engine) as session:
        saved = session.scalars(select(PredictionRecord)).one()
    assert loan["status"] == "offered" and saved.model_version == "v1" and 0 < saved.score < 0.62


def test_another_live_model_needs_only_a_restart(client, staff, start_with):
    team = staff("team")
    for version, answer in (("v1", "approve"), ("v2", "reject"), ("v1", "approve")):
        start_with(version)
        assert client.get("/health").json()["model_version"] == version
        result = client.post("/predict", json={**APPLICANT, "Loan_amount": 3000}, headers=team).json()
        assert (result["model_version"], result["recommendation"]) == (version, answer)


def test_real_model_through_the_api(client, customer, api_engine):
    if not (BUNDLES / live_version()).exists():
        pytest.skip("the model bundle is not on this computer")
    client.app.state.predictor = create_app(api_engine, secret="s" * 32).state.predictor
    loan = client.post("/applications", json={**LOAN, "loan_amount": 5000}, headers=customer).json()
    with Session(api_engine) as session:
        saved = session.scalars(select(PredictionRecord)).one()
    assert saved.model_version == live_version() and 0 < saved.score < 1
    assert loan["status"] == ("offered" if saved.score < saved.threshold else "rejected")
