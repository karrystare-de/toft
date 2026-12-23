"""A production profile, wherever a page uses one: it asks first, each time, and the call runs in
a session of the profile's environment, so the console itself stays where it is."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.testing import add_profile, inline_session, make_tenants

from .conftest import Browser, over_own_sessions
from .test_commands import begin, ended

ACME = "/api/levels/acme/"


def session(level: str, environment: str | None = None) -> Any:
    return inline_session(level, environment=environment)


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Browser]:
    """A browser in a console on acme, with a profile of no environment and one each of prod and
    dev, on one file."""
    make_tenants("acme")
    shop = tmp_path / "shop.db"
    with closing(sqlite3.connect(shop)) as db:
        db.execute("CREATE TABLE orders (id INTEGER)")
    with session("acme") as s:
        for name, environment in (("local", None), ("shop-prod", "prod"), ("shop-dev", "dev")):
            add_profile(s, name, "sqlite", settings={"path": str(shop)}, environment=environment)
    with over_own_sessions(session, open_in=session) as browser:
        yield browser


def environments(operation: str) -> list[str | None]:
    """Of each run of the operation in acme, the newest first."""
    with session("acme") as s:
        found = s.read("runs.list", operation=operation, exact=True, wide=True, all=True)
    return [run["environment"] for run in found.report["runs"]]


def test_a_form_asks_before_it_uses_a_production_profile_and_runs_in_production(page):
    asks = begin(page, "db.list", profile="shop-prod").json()
    assert asks["started"] is None and asks["problems"] == []
    assert asks["asks"] == ["This uses production: `shop-prod` is a profile of prod."]
    assert begin(page, "db.list", "k1", ["yes"], profile="shop-prod").json() == asks
    assert environments("db.list") == []
    begun = begin(page, "db.list", "k1", asks["asks"], profile="shop-prod").json()
    assert ended(page, begun["started"])["status"] == "success"
    assert environments("db.list") == ["prod"]
    # each time, and however its name is typed
    assert begin(page, "db.list", "k2", profile="SHOP-PROD").json()["asks"]


@pytest.mark.parametrize(("profile", "environment"), [("shop-dev", "dev"), ("local", None)])
def test_a_profile_of_no_production_is_used_in_its_environment_at_once(page, profile, environment):
    begun = begin(page, "db.list", profile=profile).json()
    assert ended(page, begun["started"])["status"] == "success"
    assert environments("db.list") == [environment]


def test_a_profile_that_is_not_there_is_refused_by_the_vault(page):
    begun = begin(page, "db.list", profile="shop-uat").json()
    (error,) = ended(page, begun["started"])["errors"]
    assert error["code"] == "PROFILE_NOT_FOUND"


def test_what_an_operation_asks_itself_is_asked_with_it(page):
    asks = begin(page, "vault.archive", name="shop-prod").json()["asks"]
    assert len(asks) == 2 and "secret is deleted" in asks[0] and "production" in asks[1]


def test_to_show_what_the_vault_holds_of_one_asks_nothing(page):
    begun = begin(page, "vault.show", name="shop-prod").json()
    assert ended(page, begun["started"])["report"]["environment"] == "prod"


def test_a_preset_asks_as_the_form_does(page):
    given = {"operation": "db.list", "params": {"profile": "shop-prod"}, "name": "tables"}
    assert page.post(f"{ACME}presets", given).status == 200
    path = f"{ACME}presets/tables/run"
    body = {"params": {}, "once": "1", "saved_at": page.get(path).json()["saved_at"]}
    asks = page.post(path, body).json()["asks"]
    assert len(asks) == 1 and "production" in asks[0]
    begun = page.post(path, {**body, "confirmed": asks}).json()
    assert ended(page, begun["started"])["status"] == "success"
    assert environments("db.list") == ["prod"]


def test_a_run_is_made_again_only_in_its_own_environment(page):
    def again(browser: Browser, run_id: str, **more: Any) -> dict[str, Any]:
        body = {"params": {}, "once": "1", **more}
        return browser.post(f"{ACME}runs/{run_id}/rerun", body).json()

    with session("acme") as s:
        refused = s.dispatch("db.list", profile="shop-prod").run_id
    with session("acme", "prod") as s:
        made = s.dispatch("db.list", profile="shop-prod").raise_for_error().run_id
    # a console in no environment uses no production, so it asks nothing, and the vault says why
    (error,) = ended(page, again(page, refused)["started"])["errors"]
    assert error["code"] == "PROFILE_WRONG_ENVIRONMENT"
    assert "toft --environment prod runs rerun" in again(page, made)["error"]["hint"]

    def there(level: str) -> Any:
        return session(level, "prod")

    with over_own_sessions(there, open_in=session, environment="prod") as browser:
        asks = again(browser, made)["asks"]
        assert len(asks) == 1 and "production" in asks[0]
        begun = again(browser, made, confirmed=asks)
        assert ended(browser, begun["started"])["status"] == "success"


def test_the_command_a_form_copies_names_the_profiles_environment(page):
    def line(profile: str) -> str:
        path = f"{ACME}commands/db.list/command"
        return page.post(path, {"params": {"profile": profile}}).json()["command"]

    assert "--environment prod" in line("shop-prod")
    assert "--environment" not in line("local")
