"""The page itself is tried by hand in a browser; these tests catch it drifting from the API."""
import json
import re

from loan_default.api.pages import WEB
from loan_default.constants import (
    CREDIT_RATING_VALUES,
    HOME_OWNERSHIP_VALUES,
    INTEREST_RATES,
    LOAN_INTENT_VALUES,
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


def test_choices_are_the_ones_the_api_accepts():
    assert keys("HOMES") == set(HOME_OWNERSHIP_VALUES)
    assert keys("PURPOSES") == set(LOAN_INTENT_VALUES)
    assert keys("TENURES") == {str(t) for t in TENURES}
    assert keys("RATINGS") == set(CREDIT_RATING_VALUES)
    assert keys("STATUSES") == set(STATUSES)
    for rating, rate in INTEREST_RATES.items():
        assert f'{rating}: "{rating} ({rate:g}%)"' in SCRIPT


def test_every_request_in_the_script_is_a_real_route(client):
    real = {
        (method.upper(), re.sub(r"\{\w+\}", "*", path))
        for path, methods in client.get("/openapi.json").json()["paths"].items()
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
