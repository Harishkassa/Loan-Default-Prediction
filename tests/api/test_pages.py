"""The page itself is tried by hand in a browser; these tests catch it drifting from the API."""
import json
import re

from fastapi.testclient import TestClient

from loan_default.api.main import create_app
from loan_default.api.pages import WEB
from loan_default.constants import (
    HOME_OWNERSHIP_VALUES,
    INTEREST_RATES,
    LOAN_INTENT_VALUES,
    MONEY_READY_AFTER_DAYS,
    OFFER_VALID_DAYS,
    TENURES,
)
from loan_default.database.tables import STATUSES

SCRIPT = (WEB / "app.js").read_text(encoding="utf-8")


def keys(name):
    """The names in one of the script's `const NAME = { key: ... }` lists."""
    body = re.search(rf"const {name} = \{{(.*?)\}};", SCRIPT, re.S).group(1)
    return set(re.findall(r"(?:^|[,{\s])(\w+):", re.sub(r'"[^"]*"', '""', body)))


def test_page_and_files_are_served_with_safe_headers(client):
    page = client.get("/")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "default-src 'self'" in page.headers["Content-Security-Policy"]
    # The policy would block inline script and style.
    assert not re.search(r"<style|\sstyle=|\son\w+=|<script>", page.text)
    for link in re.findall(r'(?:src|href)="(/[^"]+)"', page.text):
        file = client.get(link)
        assert (file.status_code, file.headers["Cache-Control"]) == (200, "no-cache")
    assert client.get("/static/../accounts.py").status_code == 404


def test_every_other_answer_has_safe_headers_too(client):
    @client.app.get("/broken")
    def broken():
        raise RuntimeError

    for path, status in {"/rules": 200, "/me": 401, "/nothing": 404, "/broken": 500}.items():
        answer = client.get(path)
        assert answer.status_code == status
        assert answer.headers["X-Content-Type-Options"] == "nosniff"
        assert answer.headers["Cache-Control"] == "no-store"  # personal data stays in no cache
        assert "default-src 'none'" in answer.headers["Content-Security-Policy"]
        assert answer.headers["Referrer-Policy"] == "no-referrer"


def test_list_of_routes_is_only_for_development(client, api_engine, model, monkeypatch):
    assert {client.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")} == {404}
    monkeypatch.setenv("SHOW_DOCS", "on")
    open_docs = TestClient(create_app(api_engine, secret="s" * 32, predictor=model))
    assert open_docs.get("/openapi.json").status_code == 200
    assert "Content-Security-Policy" not in open_docs.get("/docs").headers


def test_choices_are_the_ones_the_api_accepts():
    assert keys("HOMES") == set(HOME_OWNERSHIP_VALUES)
    assert keys("PURPOSES") == set(LOAN_INTENT_VALUES)
    assert keys("STATUSES") == set(STATUSES)


def test_rule_numbers_are_typed_only_in_the_constants(client):
    rules = client.get("/rules").json()
    assert rules["interest_rates"] == INTEREST_RATES and rules["tenures"] == list(TENURES)
    assert (rules["offer_valid_days"], rules["money_ready_after_days"]) == (
        OFFER_VALID_DAYS, MONEY_READY_AFTER_DAYS)
    used = set(re.findall(r"\brules\.(\w+)", SCRIPT))
    assert used == set(rules)  # none is missing, and none is sent for nothing
    texts = re.sub(r"^\s*//.*$", "", SCRIPT, flags=re.M)
    assert not re.findall(r"\d+ (?:days|months|minutes|characters)|\d%", texts)


def test_every_request_in_the_script_is_a_real_route(client):
    real = {
        (method.upper(), re.sub(r"\{\w+\}", "*", path))
        for path, methods in client.app.openapi()["paths"].items()
        for method in methods
    }
    used = {
        (method, re.sub(r"\$\{[^}]+\}", "*", path))
        for method, path in re.findall(r'(?:api|send)\("(\w+)", ["`]([^"`]+)["`]', SCRIPT)
    }
    used |= {("GET", path) for path in re.findall(r'pagedList\("([^"]+)"', SCRIPT)}
    assert len(used) >= 11, json.dumps(sorted(used))
    assert used <= real


def test_pages_in_the_menu_are_defined_before_the_menu_is_made():
    menu = SCRIPT[SCRIPT.index("const TABS = {"):SCRIPT.index("const byId")]
    pages = re.findall(r'", (\w+Page)\b', menu)
    assert len(pages) >= 14
    for page in pages:  # unlike a const, a function exists from the first line on
        assert re.search(rf"^(async )?function {page}\(", SCRIPT, re.M), page


def test_script_never_builds_html_from_text():
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(", SCRIPT)
