"""Screen 26, Tools (ticket 101): every operation and every kit in one list, what a form's params
are kept as, and the command that makes its call."""

from __future__ import annotations

import shlex
from collections.abc import Iterator
from typing import Any

import pytest

from toft import modules
from toft.cli.flags import flag
from toft.console.screens import tools
from toft.contracts import Issue
from toft.core.errors import ErrorCategory
from toft.core.params import describe
from toft.dispatch import OperationInfo
from toft.session import Session, TenantCommands, operations
from toft.testing import make_tenants, run_cli

from ..conftest import opens
from ..runs.shop import SEEN, SHOP
from .conftest import Browser, failed, over_own_sessions, result
from .test_commands import begin, ended

ACME = "/api/levels/acme/"
MARK = "Zq7-plum-orchard-9931"  # a secret, a bound value
KITS = {
    "kits": [
        {"operation": "toolkit.csvdoctor", "title": "CSV doctor", "tags": ["files", "csv"],
         "ready": True, "standalone": 'uv run --project "/kit/csvdoctor" "/kit/csvdoctor.py"'},
        {"operation": "toolkit.activemq", "title": "ActiveMQ probe", "tags": ["messaging"],
         "ready": False, "standalone": 'uv run --project "/kit/activemq" "/kit/activemq.py"'},
    ]
}  # fmt: skip


def listed(browser: Browser) -> dict[str, dict[str, Any]]:
    reply = browser.get(f"{ACME}tools")
    assert reply.status == 200, reply.json()
    return {one["name"]: one for one in reply.json()["operations"]}


# -- the list --------------------------------------------------------------------------------------


def test_the_list_has_every_operation_a_level_may_call_by_name(start):
    found = listed(start({"toolkit.list": KITS}).browser)
    there = {o.name for o in operations() if not (o.hidden or o.child_only) and o.needs_tenant}
    assert found.keys() == there and [*found] == sorted(found)
    one = found["storage.create"]
    assert (one["tier"], one["in"], one["no_form"], one["kit"]) == ("S1", "main", None, None)
    assert one["help"].startswith("Create")
    assert found["pipeline.run"]["in"] == "either"
    for hidden in ("runs.kept", "sessions.open", "tenant.create"):
        assert hidden not in found


@pytest.mark.parametrize(
    ("operation", "where", "how"),
    [
        ("db.fetch_all", "python", "s.db.fetch_all(...)"),
        ("dataset.write", "python", "s.dataset.write(...)"),
        ("storage.write_file", "python", "s.storage.write_file(...)"),
        ("docs.edit", "terminal", "docs edit"),
        ("runs.rerun", "runs", None),
        ("runs.preset_run", "runs", None),
        ("toolkit.activemq", "alone",
         'uv run --project "/kit/activemq" "/kit/activemq.py" --help'),
    ],
)  # fmt: skip
def test_what_has_no_form_says_where_it_starts(start, operation, where, how):
    found = listed(start({"toolkit.list": KITS}).browser)[operation]["no_form"]
    assert (found["where"], found["how"]) == (where, how) and found["why"]


@pytest.mark.parametrize(
    ("operation", "tier", "does", "changes_with"),
    [
        ("storage.list", "S0", "reads", []),
        ("db.list", "S0", "keeps", []),
        ("storage.create", "S1", "changes", []),
        ("storage.trash", "S1", "loses", []),
        ("runtimes.remove", "S2", "loses", []),
        ("notebook.stop", "S0", "loses", []),  # what its kernels hold is gone
        ("dataset.doctor", "S0", "changes", ["--repair"]),
        ("artifacts.views", "S0", "changes", ["ACTION other than list"]),
        ("db.fetch_all", "S0", "changes", ["--to"]),
        ("storage.lint", "S0", "changes", ["ARGS with --fix"]),
    ],
)
def test_what_an_operation_does_is_said_by_one_rule(start, operation, tier, does, changes_with):
    up = start({"toolkit.list": KITS})
    found = listed(up.browser)[operation]
    assert (found["tier"], found["does"], found["changes_with"]) == (tier, does, changes_with)
    form = up.browser.get(f"/api/levels/acme/commands/{operation}")
    if form.status == 200:  # its page and a preset's say the same
        assert {k: form.json()[k] for k in ("tier", "does", "changes_with")} == {
            "tier": tier, "does": does, "changes_with": changes_with,
        }  # fmt: skip


def test_an_operation_that_only_changes_when_asked_says_by_which_param():
    """Its tier says that it reads. Each param that saves, deletes, repairs or writes is named."""
    changing = {"repair", "write", "to"}
    passed_on = {"storage.lint": ["ARGS"]}  # words that go to the project's own ruff
    for info in operations():
        if not opens(info.handler):
            continue
        said = [text.split()[0] for text in info.handler.changes_with]
        if info.safety_tier != "S0" or info.handler.reads_only:
            assert said == [], info.name  # its tier says it, or nothing does
            continue
        fields = describe(info.params_cls)
        by = [flag(f) for f in fields if f.name in changing or f.asks_first]
        assert said == passed_on.get(info.name, by), info.name


def test_a_kit_is_an_operation_with_what_it_is_about(start):
    found = listed(start({"toolkit.list": KITS}).browser)
    assert found["toolkit.csvdoctor"]["kit"] == {"title": "CSV doctor", "tags": ["files", "csv"]}
    assert found["toolkit.csvdoctor"]["no_form"] is None
    assert found["toolkit.list"]["kit"] is None  # the toolkit's own


def test_the_list_reads_no_params_and_makes_no_run(start, monkeypatch):
    def refuse(info: OperationInfo) -> Any:
        raise AssertionError(f"the params of {info.name} were read")

    monkeypatch.setattr(OperationInfo, "params_cls", property(refuse))
    up = start({"toolkit.list": KITS})
    assert listed(up.browser)
    assert up.calls == [("read", "toolkit.list", {})]


def test_kits_that_cannot_be_listed_keep_no_operation_from_the_list(start):
    error = failed("toolkit.list", "KIT_INDEX_GONE", ErrorCategory.INVALID_INPUT, "no index")
    up = start({"toolkit.list": error})
    reply = up.browser.get(f"{ACME}tools").json()
    assert [w["code"] for w in reply["warnings"]] == ["KIT_INDEX_GONE"]
    assert "toolkit.csvdoctor" in {one["name"] for one in reply["operations"]}


def test_what_is_wrong_with_a_kit_is_said(start):
    stale = Issue("KIT_INDEX_STALE", "a kit was changed", "Write it again.")
    up = start({"toolkit.list": result("toolkit.list", KITS, warnings=(stale,))})
    (warning,) = up.browser.get(f"{ACME}tools").json()["warnings"]
    assert warning["code"] == "KIT_INDEX_STALE" and warning["hint"] == "Write it again."


def test_a_checkout_without_the_toolkit_has_a_list_too(start, monkeypatch):
    monkeypatch.setattr(tools, "KITS", "toolkit.not_there")
    up = start()
    assert "storage.create" in listed(up.browser) and up.calls == []


def test_every_real_kit_is_in_the_list(real):
    found = listed(real)
    with Session("acme", record=False) as s:
        kits = s.read("toolkit.list").report["kits"]
    assert len(kits) > 100
    for kit in kits:
        one = found[kit["operation"]]
        assert one["kit"]["tags"] == kit["tags"]
        assert (one["no_form"] is None) == kit["ready"]
        if not kit["ready"]:
            assert one["no_form"]["how"] == f"{kit['standalone']} --help"
    assert real.get(f"{ACME}runs").json()["runs"] == []


# -- a form's params as a preset -------------------------------------------------------------------


@pytest.fixture
def shop(monkeypatch) -> Iterator[Browser]:
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, SHOP), raising=False)
    SEEN.clear()
    make_tenants("acme", "beta")
    with over_own_sessions() as found:
        yield found


def typed(browser: Browser, name: str, params: dict[str, Any], **more: Any):
    body = {"name": name, "operation": "shop.order", "params": params, **more}
    return browser.post(f"{ACME}presets", body)


def presets(browser: Browser) -> dict[str, dict[str, Any]]:
    return {one["name"]: one for one in browser.get(f"{ACME}presets").json()["presets"]}


def test_a_forms_params_are_saved_as_a_preset_and_run(shop):
    given = {"name": "pens", "count": "3", "sizes": ["1", "2"], "tags": ["a"]}
    reply = typed(shop, "pens-3", given, description="none")
    assert reply.status == 200, reply.json()
    line = presets(shop)["pens-3"]
    assert (line["operation"], line["about"], line["asks_for"]) == ("shop.order", "pens", ["tags"])
    assert line["description"] == "none"  # as typed: a form has no word for nothing
    form = shop.get(f"{ACME}presets/pens-3/run").json()
    assert form["values"] == {"name": "pens", "count": "3", "sizes": ["1", "2"]}
    assert SEEN == []  # saving a call makes none


def test_what_is_wrong_in_a_form_is_said_on_its_field_and_nothing_is_saved(shop):
    said = typed(shop, "mine", {"count": "many"}).json()
    assert {p["field"]: p["message"] for p in said["problems"]} == {
        "name": "This is required",
        "count": "This is not a whole number",
    }
    assert presets(shop) == {}


def test_a_secret_that_is_typed_or_left_empty_is_asked_for_each_time(shop):
    reply = typed(shop, "with", {"name": "pens", "token": MARK, "binds": [f"id={MARK}"]})
    assert reply.json()["asks_for"] == ["token", "binds"] and MARK not in reply.text
    body = {"name": "login", "operation": "shop.sign_in", "params": {"user": "me"}}
    assert shop.post(f"{ACME}presets", body).json()["asks_for"] == ["password"]
    shown = shop.get(f"{ACME}presets").text + shop.get(f"{ACME}presets/with").text
    assert MARK not in shown
    held = typed(shop, "zq7-plum-orchard-9931", {"name": "pens", "token": MARK})
    assert held.error["code"] == "SECRET_IN_TEXT" and MARK not in held.text


def test_a_name_that_is_taken_is_replaced_only_when_it_may_be(shop):
    assert typed(shop, "mine", {"name": "pens"}).status == 200
    taken = typed(shop, "mine", {"name": "ink"})
    assert taken.error["code"] == "PRESET_EXISTS" and presets(shop)["mine"]["about"] == "pens"
    for unsure in ("yes", 1, "false", [0]):  # only a plain yes gives up what it keeps
        assert typed(shop, "mine", {"name": "ink"}, replace=unsure).status == 409
    assert typed(shop, "mine", {"name": "ink"}, replace=True).status == 200
    assert presets(shop)["mine"]["about"] == "ink"


def test_a_preset_is_saved_from_one_thing_and_of_what_the_console_runs(shop):
    of = {"operation": "shop.order", "of": "other", "params": {}}
    refused = shop.post(f"{ACME}presets", {"name": "x", **of})
    assert refused.error["code"] == "INVALID_REQUEST"
    for operation, code in (
        ("shop.rows", "OPERATION_NOT_OFFERED"),
        ("shop.nothing", "UNKNOWN_OPERATION"),
    ):
        body = {"name": "x", "operation": operation, "params": {}}
        assert shop.post(f"{ACME}presets", body).error["code"] == code
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="acme").raise_for_error()
    assert typed(shop, "x", {"name": "pens"}).error["code"] == "TENANT_ARCHIVED"


# -- a form's call as a command --------------------------------------------------------------------


def command(browser: Browser, operation: str, **params: Any):
    return browser.post(f"{ACME}commands/{operation}/command", {"params": params})


def test_the_command_of_a_form_makes_the_same_call(shop, capsys, monkeypatch):
    given = {"name": "blue pens", "count": "3", "sizes": ["1", "2"], "note": "it's"}
    said = command(shop, "shop.order", **given).json()
    assert said["lacks"] == [] and said["folder"] is False
    words = shlex.split(said["command"])
    assert words[:3] == ["toft", "--tenant", "acme"]
    ended(shop, begin(shop, "shop.order", **given).json()["started"])
    assert run_cli(words[1:], capsys, monkeypatch)[0] == 0
    assert SEEN[-1] == SEEN[-2] and len(SEEN) == 2


def test_the_command_of_a_form_holds_no_secret(shop):
    reply = command(shop, "shop.order", name="pens", token=MARK, binds=[f"id={MARK}"])
    assert reply.json()["lacks"] == ["token", "binds"] and MARK not in reply.text
    # one it needs, and was not given yet
    assert command(shop, "shop.sign_in", user="me").json()["lacks"] == ["password"]


def test_a_command_is_made_of_a_form_with_nothing_wrong_and_makes_no_run(shop):
    said = command(shop, "shop.order", count="many").json()
    assert {p["field"] for p in said["problems"]} == {"name", "count"} and "command" not in said
    assert command(shop, "shop.rows").error["code"] == "OPERATION_NOT_OFFERED"
    assert command(shop, "shop.order", name="pens").status == 200
    assert shop.get(f"{ACME}runs?all=true").json()["runs"] == [] and SEEN == []
