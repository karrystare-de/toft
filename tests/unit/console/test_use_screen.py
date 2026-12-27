"""Use here: the box over a page that shows something of personal's, and what the copy's page says
of the original, all of it over real sessions."""

from __future__ import annotations

import shutil
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.testing import inline_session, ok

from ..tenants.test_history import runs
from .conftest import START_S, over_own_sessions
from .test_tenants_screen import refused, said

ACME, PERSONAL = ("/api/levels/acme", "/api/levels/personal")


@pytest.fixture
def theirs(acme_and_beta: None) -> dict[str, str]:
    """What personal has, by name: its id."""
    ids = {}
    with inline_session("personal") as s:
        saved = s.dispatch("query.save", name="orders", sql="SELECT 1", engine="sqlite")
        ids["orders"] = ok(saved).report["id"]
        saved = s.dispatch(
            "runs.preset_save", name="fetch", operation="query.fetch_all",
            params={"name": "personal:orders", "profile": "erp"},
        )  # fmt: skip
        ids["fetch"] = ok(saved).report["id"]
        made = s.dispatch("docs.new", title="Order rules", text="# Rules\n", kind="design")
        ids["Order rules"] = ok(made).report["id"]
    return ids


@pytest.fixture
def browser(theirs: dict[str, str]) -> Iterator[Any]:
    with over_own_sessions() as one:
        yield one


def look(browser: Any, id_: str, **more: Any) -> Any:
    return said(browser.post(f"{ACME}/use/look", {"of": f"personal:{id_}", **more}))


def copy(browser: Any, id_: str, **more: Any) -> Any:
    return browser.post(f"{ACME}/use", {"of": f"personal:{id_}", **more})


def test_a_tenant_is_told_what_it_can_pick_from_personal_and_what_it_has_of_that(browser, theirs):
    here = lambda: said(browser.get(f"{ACME}/use/theirs"))  # noqa: E731
    orders, fetch = (
        {"id": f"personal:{theirs[name]}", "type": type_, "name": f"personal:{name}", "copy": None}
        for name, type_ in (("orders", "query"), ("fetch", "preset"))
    )
    assert (here()["theirs"], here()["more"]) == ([orders, fetch], False)  # and no document
    for name in ("mine", "again"):
        made = said(copy(browser, theirs["orders"], to=name))
    before = runs("acme")
    assert here()["theirs"] == [orders | {"copy": {"id": made["id"], "name": "again"}}, fetch]
    assert runs("acme") == before  # looking is no run


def test_only_so_many_of_each_type_are_listed_and_it_says_so(browser, theirs, monkeypatch):
    monkeypatch.setattr("toft.console.screens.use.SHOWN", 1)
    with inline_session("personal") as s:
        ok(s.dispatch("query.save", name="rates", sql="SELECT 1", engine="sqlite"))
    listed = said(browser.get(f"{ACME}/use/theirs"))
    assert [one["name"] for one in listed["theirs"]] == ["personal:orders", "personal:fetch"]
    assert listed["more"] is True


def test_what_is_not_listed_is_found_by_its_words(browser, theirs, monkeypatch):
    """A list that is cut says nothing of the rest: the server looks through all of it."""
    monkeypatch.setattr("toft.console.screens.use.SHOWN", 1)
    with inline_session("personal") as s:
        for name in ("rates", "rates-old", "zones"):
            ok(s.dispatch("query.save", name=name, sql="SELECT 1", engine="sqlite"))

    def found(words: str) -> tuple[list[str], bool]:
        listed = said(browser.get(f"{ACME}/use/theirs?words={words}"))
        return [one["name"] for one in listed["theirs"]], listed["more"]

    assert found("ZON") == (["personal:zones"], False)
    assert found("query%20zones") == (["personal:zones"], False)  # its type is a word of it too
    assert found("preset") == (["personal:fetch"], False)
    assert found("rates") == (["personal:rates"], True)
    assert found("nothing") == ([], False)


@pytest.mark.parametrize(
    ("breaks", "code"), [("older", "CATALOG_OUTDATED"), ("gone", "LEVEL_MISSING")]
)
def test_a_personal_that_can_t_be_read_is_not_said_to_have_nothing(browser, theirs, breaks, code):
    root = toft_home() / "tenants" / "personal"
    if breaks == "gone":
        shutil.rmtree(root)
    else:
        with closing(sqlite3.connect(root / "catalogs" / "artifacts.sqlite")) as con, con:
            con.execute("PRAGMA user_version = 1")
    listed = said(browser.get(f"{ACME}/use/theirs"))
    assert listed["theirs"] == []
    (why,) = listed["warnings"]
    assert why["code"] == code and why["hint"]


def test_a_look_says_what_a_copy_would_be_and_makes_none(browser, theirs):
    shown = look(browser, theirs["fetch"])
    assert (shown["type"], shown["name"], shown["taken"]) == ("preset", "fetch", False)
    assert [(one["type"], one["name"], one["here"]) for one in shown["names"]] == [
        ("query", "orders", False), ("profile", "erp", False),
    ]  # fmt: skip
    assert shown["names"][0]["get"] == "toft use personal:orders"
    assert (shown["id"], shown["earlier"], shown["problem"]) == (None, [], None)
    assert not shown.get("warnings")  # the box says each itself
    assert said(browser.get(f"{ACME}/presets"))["presets"][0]["name"] == "personal:fetch"
    assert [r["operation"] for r in runs("acme") if not r["parent_run_id"]] == ["tenant.use_here"]


def test_a_revision_that_the_original_keeps_to_is_said_in_the_box_and_after(browser, theirs):
    """The box says it itself; the notice of the copy says it with how to keep to one again."""
    with inline_session("personal") as s:
        ok(s.dispatch("query.save", name="orders", sql="SELECT 2", engine="sqlite"))
        kept = s.dispatch(
            "runs.preset_save", name="orders", operation="query.fetch_all",
            params={"name": "orders", "rev": 1, "profile": "erp"},
        )  # fmt: skip
        pinned = ok(kept).report["id"]
    shown = look(browser, pinned)
    (pin,) = shown["pins"]
    assert (pin["type"], pin["name"], pin["revision"]) == ("query", "orders", "1")
    assert pin["command"] == "toft query show orders" and "save the preset again" in pin["how"]
    assert shown["ambiguous"] is True  # the query has this name too
    assert not shown.get("warnings")
    warnings = said(copy(browser, pinned, to="then"))["warnings"]
    (one,) = (one for one in warnings if one["code"] == "COPY_NOT_PINNED")
    assert "rev 1 of the query orders" in one["message"] and one["hint"]


def test_a_copy_is_the_tenants_and_says_what_it_was_made_of(browser, theirs):
    made = said(copy(browser, theirs["orders"], to="orders"))
    assert (made["type"], made["name"]) == ("query", "orders") and made["id"] != theirs["orders"]
    said_of = said(browser.get(f"{ACME}/made-from/{made['id']}"))["original"]
    assert said_of["name"] == "personal:orders" and said_of["changed"] is False
    with inline_session("personal") as s:
        ok(s.dispatch("query.save", name="orders", sql="SELECT 2", engine="sqlite"))
    said_of = said(browser.get(f"{ACME}/made-from/{made['id']}"))["original"]
    assert (said_of["revision"], said_of["newest"], said_of["changed"]) == ("1", "2", True)
    said_of = said(browser.get(f"{ACME}/made-from/personal:{theirs['orders']}"))
    assert said_of["original"] is None


def test_what_the_copy_lacks_is_said_after_it_too(browser, theirs):
    made = said(copy(browser, theirs["fetch"], to="mine"))
    (told,) = made["warnings"]
    assert told["code"] == "COPY_NAMES_MISSING" and told["hint"] is None
    assert "the query orders, the profile erp" in told["message"]
    again = said(copy(browser, theirs["fetch"], to="mine-too"))
    assert [one["code"] for one in again["warnings"]] == ["COPY_NAMES_MISSING"]
    assert [one["name"] for one in look(browser, theirs["fetch"])["earlier"]] == [
        "mine-too",
        "mine",
    ]


def test_a_taken_name_is_refused_with_a_free_one_and_no_command(browser, theirs):
    said(copy(browser, theirs["orders"], to="orders"))
    shown = look(browser, theirs["orders"])
    assert (shown["taken"], shown["free"]) == (True, "orders-2") and not shown.get("warnings")
    error = refused(copy(browser, theirs["orders"], to="orders"), 409, "USE_NAME_TAKEN")
    assert error["hint"] == "Type another name: orders-2 is free."
    assert "the copy of this one that was made before" in error["message"]


def test_a_template_that_the_tenant_has_by_now_says_how_to_go_on(browser):
    """It can have no other name, so none is asked for."""
    save = {"template": "decision", "text": "## Why\n"}
    with inline_session("personal") as s:
        theirs = ok(s.dispatch("docs.template_save", **save)).report["id"]
    with inline_session("acme") as s:
        ok(s.dispatch("docs.template_save", **save))
    error = refused(copy(browser, theirs), 409, "USE_NAME_TAKEN")
    assert "Go back to the built-in one first" in error["hint"]
    assert "another name" not in error["hint"]


def test_a_document_is_copied_under_its_title_which_history_has_not(browser, theirs):
    made = said(copy(browser, theirs["Order rules"], to="Rules of the orders"))
    shown = said(browser.get(f"{ACME}/documents/{made['id']}"))
    assert (shown["title"], shown["kind"], shown["text"]) == (
        "Rules of the orders", "design", "# Rules\n",
    )  # fmt: skip
    assert "Rules of the orders" not in str(runs("acme"))


def test_none_is_typed_as_a_name_and_not_read_as_nothing(browser, theirs):
    assert said(copy(browser, theirs["orders"], to="none"))["name"] == "none"


def test_personal_takes_nothing_from_itself(browser, theirs):
    body = {"of": f"personal:{theirs['orders']}"}
    for path in ("use/look", "use"):
        refused(browser.post(f"{PERSONAL}/{path}", body), 400, "USE_IN_TENANT")


def test_a_run_of_it_is_made_again_from_its_page_which_asks_for_the_name(browser, theirs):
    said(copy(browser, theirs["orders"], to="orders"))
    run = next(run for run in runs("acme") if run["operation"] == "tenant.use_here")
    at = f"{ACME}/runs/{run['run_id']}"
    assert said(browser.get(at))["no_rerun"] is None  # as it is of a tenant command
    form = said(browser.get(f"{at}/rerun"))
    assert [one["field"] for one in form["again"]] == ["name", "to"]
    body = {"params": {"name": "personal:orders", "to": "again"}, "once": "a", "confirmed": []}
    began = said(browser.post(f"{at}/rerun", body))
    assert began["started"], began
    by = time.monotonic() + START_S
    while not (call := said(browser.get(f"{ACME}/started/{began['started']}")))["ended"]:
        assert time.monotonic() < by
        time.sleep(0.02)
    assert not call.get("errors")
    earlier = look(browser, theirs["orders"])["earlier"]
    assert [one["name"] for one in earlier] == ["again", "orders"]
