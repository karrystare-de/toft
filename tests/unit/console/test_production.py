"""A production profile, wherever a page uses one: it asks first, each time, and the call runs in
a session of the profile's environment, so the console itself stays where it is."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.console.screens.commands import why_not
from toft.console.screens.fields import choices_of
from toft.console.screens.production import NAMED_IN, TELLS
from toft.console.starts import Starts
from toft.core.params import describe
from toft.session import operations
from toft.testing import add_profile, inline_session, make_tenants
from toft_pipeline.ops import OPS

from ..conftest import opens
from .conftest import Browser, over_own_sessions
from .test_commands import LISTED, begin, ended

ACME = "/api/levels/acme/"
PROD = "This uses production: `shop-prod` is a profile of prod."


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


def touch(name: str) -> None:
    """Make a profile the one that `@last` names."""
    with session("acme") as s:
        s.dispatch("vault.edit", name=name, settings={"note": "x"}).raise_for_error()


def taking_a_profile() -> dict[str, dict[str, str]]:
    """Every operation with a form that takes a profile: a value for each other param it needs."""
    found = {}
    for info in operations():
        if info.hidden or info.child_only or not info.needs_tenant or why_not(info):
            continue
        if not opens(info.handler):  # a kit that is not ready
            continue
        fields = describe(info.params_cls)
        marked = {f.name for f in fields if f.complete == "profile"}
        named_so = {f.name for f in fields if "profile" in f.name}
        assert named_so <= marked, f"{info.name} takes a profile that its field does not say"
        if marked and info.name not in TELLS:
            others = [f for f in fields if f.required and f.name not in marked]
            needed = {f.name: next(iter(choices_of(f)), "1") for f in others}
            found[info.name] = needed | dict.fromkeys(marked, "PROFILE")
    return found


def test_every_operation_that_takes_a_profile_asks_by_each_way_of_naming_it(page):
    touch("shop-prod")
    asking = taking_a_profile()
    assert {"db.list", "vault.edit", "vault.archive", "toolkit.pdftools"} <= asking.keys()
    for operation, needed in asking.items():
        for word in ("shop-prod", "SHOP-PROD", "@last"):
            given = {k: word if v == "PROFILE" else v for k, v in needed.items()}
            said = begin(page, operation, **given).json()
            assert said["started"] is None and said["problems"] == [], (operation, word, said)
            assert any("is a profile of prod" in one for one in said["asks"]), (operation, word)


def test_none_that_takes_a_profile_needs_the_level_to_itself():
    """Such a call is made in the level's own session, which is in no profile's environment."""
    assert [o.name for o in LISTED if o.needs_level_alone and o.name in taking_a_profile()] == []


@pytest.mark.parametrize("way", ["id", "artifact_id", "first", "personal", "missing"])
def test_what_names_no_profile_to_the_console_names_none_to_the_vault(page, way):
    """Were it taken by an operation, `used_by` would have to know it too."""
    with session("acme") as s:
        shown = s.dispatch("vault.show", name="shop-prod").report
    ways = {"first": "shop-p", "personal": "personal:shop-prod", "missing": "shop-uat"}
    word = ways.get(way) or shown[way]
    asks = begin(page, "vault.archive", name=word).json()["asks"]
    assert not any("production" in one for one in asks)
    begun = begin(page, "vault.archive", "k1", asks, name=word).json()
    (error,) = ended(page, begun["started"])["errors"]
    assert error["code"] == "PROFILE_NOT_FOUND"


def test_the_call_gets_the_profile_that_was_confirmed_and_not_a_later_one(page):
    touch("shop-dev")
    asks = begin(page, "vault.archive", name="@last").json()["asks"]
    assert asks[1:] == ["`@last` is `shop-dev`."]
    touch("shop-prod")  # another window, a script
    again = begin(page, "vault.archive", "k1", asks, name="@last").json()
    assert again["started"] is None
    assert again["asks"][1:] == [PROD, "`@last` is `shop-prod`."]
    touch("local")
    third = begin(page, "vault.archive", "k1", again["asks"], name="@last").json()
    assert third["asks"][1:] == ["`@last` is `local`."]
    begun = begin(page, "vault.archive", "k1", third["asks"], name="@last").json()
    assert ended(page, begun["started"])["report"]["name"] == "local"


@pytest.mark.parametrize("by", ["form", "preset"])
def test_a_call_that_is_on_its_way_keeps_the_profile_that_was_confirmed(page, monkeypatch, by):
    touch("shop-dev")
    path = f"{ACME}commands/vault.archive/start"
    body: dict[str, Any] = {"params": {"name": "@last"}, "once": "1"}
    if by == "preset":
        given = {"operation": "vault.archive", "params": {"name": "local"}, "name": "tidy"}
        assert page.post(f"{ACME}presets", given).status == 200
        path = f"{ACME}presets/tidy/run"
        body["saved_at"] = page.get(path).json()["saved_at"]
    asks = page.post(path, body).json()["asks"]
    assert asks[1:] == ["`@last` is `shop-dev`."]
    start = Starts.start

    def later(*args: Any, **more: Any) -> Any:  # another window uses one before the call runs
        touch("shop-prod")
        return start(*args, **more)

    monkeypatch.setattr(Starts, "start", later)
    begun = page.post(path, {**body, "confirmed": asks}).json()
    assert ended(page, begun["started"])["report"]["name"] == "shop-dev"


def test_a_profile_that_turned_production_since_the_question_is_asked_about_again(page):
    asks = begin(page, "vault.archive", name="shop-dev").json()["asks"]
    with session("acme") as s:
        s.dispatch("vault.edit", name="shop-dev", tag="prod").raise_for_error()
    again = begin(page, "vault.archive", "k1", asks, name="shop-dev").json()
    assert again["started"] is None and "production" in again["asks"][1]


def test_a_word_that_names_nothing_yet_is_refused_before_anything_is_asked(page):
    refused = begin(page, "storage.trash", scope="@last")
    assert refused.status == 404 and refused.json()["error"]["code"] == "NO_ARTIFACTS"


def test_a_query_that_is_read_by_a_shortcut_word_asks_too(page):
    touch("shop-prod")
    body = {"profile": "@last", "size": 50, "once": "1", "binds": [], "sql": "SELECT 1"}
    said = page.post(f"{ACME}query/orders/rows", body).json()
    assert "This reads production: `shop-prod` is a profile of prod." in said["asks"]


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


def again(browser: Browser, run_id: str, **more: Any) -> dict[str, Any]:
    body = {"params": {}, "once": "1", **more}
    return browser.post(f"{ACME}runs/{run_id}/rerun", body).json()


def test_a_run_is_made_again_only_in_its_own_environment(page):
    with session("acme") as s:
        refused = s.dispatch("db.list", profile="shop-prod").run_id
    with session("acme", "prod") as s:
        made = s.dispatch("db.list", profile="shop-prod").raise_for_error().run_id
    asks = again(page, refused)["asks"]
    assert asks == [PROD]
    begun = again(page, refused, confirmed=asks)  # in no environment, as it was
    (error,) = ended(page, begun["started"])["errors"]
    assert error["code"] == "PROFILE_WRONG_ENVIRONMENT"
    assert "toft --environment prod runs rerun" in again(page, made)["error"]["hint"]


@pytest.mark.parametrize("told", ["prod", None])  # by --environment; by TOFT_ENVIRONMENT alone
def test_a_run_again_in_production_asks_whatever_put_the_console_there(page, told):
    def there(level: str) -> Any:
        return session(level, "prod")

    with there("acme") as s:
        made = s.dispatch("db.list", profile="shop-prod").raise_for_error().run_id
    with over_own_sessions(there, open_in=session, environment=told) as browser:
        asks = again(browser, made)["asks"]
        assert asks == [PROD]
        begun = again(browser, made, confirmed=asks)
        assert ended(browser, begun["started"])["status"] == "success"


def test_a_run_again_and_a_preset_that_change_a_production_profile_ask(page):
    """The vault lets any session archive one: only the question stands before it."""
    with session("acme") as s:
        made = s.dispatch("vault.archive", name="shop-uat").run_id
        s.dispatch(
            "runs.preset_save", name="drop", operation="vault.archive", params={"name": "x"}
        ).raise_for_error()
    touch("shop-prod")
    saved = page.get(f"{ACME}presets/drop/run").json()["saved_at"]
    for word in ("shop-prod", "@last"):
        asked = {
            "a run": again(page, made, params={"name": word}),
            "a preset": page.post(
                f"{ACME}presets/drop/run",
                {"params": {"name": word}, "once": "2", "saved_at": saved},
            ).json(),
        }
        for what, said in asked.items():
            assert PROD in said["asks"], (what, word, said)
    touch("shop-dev")
    begun = again(page, made, params={"name": "@last"}, confirmed=said["asks"])
    assert begun["started"] is None and "`@last` is `shop-dev`." in begun["asks"]
    done = again(page, made, params={"name": "@last"}, confirmed=begun["asks"])
    assert ended(page, done["started"])["status"] == "success"
    with session("acme") as s:
        left = [p["name"] for p in s.read("vault.list").report["profiles"]]
    assert left == ["local", "shop-prod"]


def test_the_command_a_form_copies_names_the_profiles_environment(page):
    def line(profile: str) -> str:
        path = f"{ACME}commands/db.list/command"
        return page.post(path, {"params": {"profile": profile}}).json()["command"]

    assert "--environment prod" in line("shop-prod")
    assert "--environment" not in line("local")


# -- a pipeline, whose document names its profiles ---------------------------------------------


def reading(op: str, profile: str, **args: Any) -> dict[str, Any]:
    """A pipeline whose second source is on `profile`."""
    first = {"id": "here", "op": "source", "args": {"profile": "local", "query": ORDERS}}
    second = {"id": "there", "op": op, "args": {"profile": profile, **args}}
    steps = [{**step, "inputs": []} for step in (first, second)]
    return {"schema_version": 1, "name": "daily", "vars": {}, "steps": steps}


ORDERS = "SELECT id FROM orders"
SHOP = reading("source", "SHOP-PROD", query=ORDERS)
PIPELINE_ASKS = "This uses production: `SHOP-PROD` is a profile of prod."


@pytest.fixture
def daily(page) -> Browser:
    with session("acme") as s:
        s.dispatch("pipeline.save", document=SHOP).raise_for_error()
    return page


@pytest.mark.parametrize("dry", [{"dry_run": True}, {}], ids=["dry run", "real run"])
def test_a_pipeline_with_a_source_in_production_asks_and_runs_there(daily, dry):
    asks = begin(daily, "pipeline.run", name="daily", **dry).json()
    assert (asks["started"], asks["asks"]) == (None, [PIPELINE_ASKS])
    assert environments("pipeline.run") == []
    begun = begin(daily, "pipeline.run", "k1", asks["asks"], name="daily", **dry).json()
    done = ended(daily, begun["started"])
    assert done["status"] == "success", done["errors"]
    assert [step["id"] for step in done["report"]["steps"]] == ["here", "there"]
    assert environments("pipeline.run") == ["prod"]


def test_the_revision_that_runs_is_the_one_that_is_asked_about(daily):
    with session("acme") as s:
        s.dispatch(
            "pipeline.save", document=reading("source", "shop-dev", query=ORDERS)
        ).raise_for_error()
    begun = begin(daily, "pipeline.run", name="daily").json()
    assert begun["asks"] == [] and ended(daily, begun["started"])["status"] == "success"
    assert environments("pipeline.run") == ["dev"]
    assert begin(daily, "pipeline.run", "k2", name="daily", rev="1").json()["asks"]


@pytest.mark.parametrize("op", ["source", "api"])
def test_a_document_that_was_never_saved_asks_too(page, op):
    args = {"query": ORDERS} if op == "source" else {"path": "v1/orders"}
    document = json.dumps(reading(op, "shop-prod", **args))
    said = begin(page, "pipeline.run", document=document, dry_run=True).json()
    assert (said["started"], said["asks"]) == (None, [PROD])


def test_a_pipeline_asks_from_a_preset_and_as_its_run_is_made_again(daily):
    given = {"operation": "pipeline.run", "params": {"name": "daily"}, "name": "each-day"}
    assert daily.post(f"{ACME}presets", given).status == 200
    path = f"{ACME}presets/each-day/run"
    body = {"params": {}, "once": "1", "saved_at": daily.get(path).json()["saved_at"]}
    assert daily.post(path, body).json()["asks"] == [PIPELINE_ASKS]
    with session("acme") as s:
        made = s.dispatch("pipeline.run", name="daily").run_id  # refused: in no environment
    assert again(daily, made)["asks"] == [PIPELINE_ASKS]


def test_the_command_a_pipeline_s_form_copies_names_the_environment(daily):
    body = {"params": {"name": "daily"}}
    line = daily.post(f"{ACME}commands/pipeline.run/command", body).json()["command"]
    assert "--environment prod" in line


@pytest.mark.parametrize("given", [{"name": "daily"}, {"name": "daily", "rev": "7"}])
def test_a_pipeline_that_is_not_there_is_refused_before_anything_is_asked(page, given):
    if "rev" in given:
        with session("acme") as s:
            s.dispatch("pipeline.save", document=SHOP).raise_for_error()
    refused = begin(page, "pipeline.run", **given)
    assert refused.status == 404 and "NOT_FOUND" in refused.json()["error"]["code"]


@pytest.mark.parametrize("steps", [None, 7, ["x"], [{"args": 7}], [{"args": {"profile": ["x"]}}]])
def test_a_document_of_another_shape_is_refused_as_the_run_refuses_it(page, steps):
    """And before a run of it starts: nobody can say which day its date words are."""
    document = {"schema_version": 1, "name": "daily", "steps": steps}
    said = begin(page, "pipeline.run", document=json.dumps(document), dry_run=True)
    with session("acme") as s:
        (error,) = s.dispatch("pipeline.run", document=document, dry_run=True).errors
        made = s.dispatch("runs.list", operation="pipeline.run").raise_for_error().report["runs"]
    assert said.json()["error"] == {
        "code": error.code, "message": error.message, "hint": error.hint
    }  # fmt: skip
    assert len(made) == 1  # the one that was made here


def test_every_step_names_its_profile_where_the_console_looks(page):
    """Were a step to name one elsewhere, or another operation in a document, none would ask."""
    named_so = {op.name for op in OPS.values() if "profile" in {f.name for f in describe(op.args)}}
    assert named_so == {"source", "api"}
    for op in OPS.values():
        wide = {f.name for f in describe(op.args) if "profile" in f.name}
        assert wide <= {"profile"}, op.name
    may = {o.name for o in operations() if o.handler.may_be_job}
    assert may == NAMED_IN.keys()
