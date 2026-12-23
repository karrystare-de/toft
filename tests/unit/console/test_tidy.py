"""The console deletes for good, as it starts, the documents whose time in the trash is over
(`docs.gc`): personal's and each tenant's that is not archived. A level where that fails stops
nothing, and is told."""

from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import closing

from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session, TenantCommands

from .conftest import Browser, failed, make_tenants, over_own_sessions, result

GC = "docs.gc"


def _until(true) -> None:
    by = time.monotonic() + 30
    while not true():
        assert time.monotonic() < by, "it did not come to be"
        time.sleep(0.01)


def trashed_long_ago(level: str, title: str = "old plan") -> str:
    """A document of `level` that was deleted two months ago; its id."""
    with Session(level, opened_by="script") as s:
        id_ = s.dispatch("docs.new", title=title).raise_for_error().report["id"]
        s.dispatch("docs.delete", doc=id_).raise_for_error()
    place = toft_home() / "tenants" / level / "catalogs" / "docs.sqlite"
    with closing(sqlite3.connect(place)) as catalog, catalog:
        catalog.execute("UPDATE documents SET trashed_at = '2026-01-01T00:00:00.000+00:00'")
    return id_


def in_trash(browser: Browser, level: str) -> int:
    said = browser.get(f"/api/levels/{level}/documents?status=trashed")
    assert said.status == 200, said.text
    return len(said.json()["documents"])


def runs_of(level: str) -> list[str]:
    with Session(level, record=False, runs=False) as s:
        rows = s.dispatch("runs.list", limit=1000).raise_for_error().report["runs"]
    return [row["operation"] for row in rows if row["operation"] == GC]


def test_what_is_long_in_the_trash_goes_as_the_console_starts():
    make_tenants("acme", "beta", "gone")
    for level in ("personal", "acme", "gone"):
        trashed_long_ago(level)
    with Session("acme", opened_by="script") as s:
        kept = s.dispatch("docs.new", title="deleted today").raise_for_error().report["id"]
        s.dispatch("docs.delete", doc=kept).raise_for_error()
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="gone").raise_for_error()
    with over_own_sessions(tidies=True) as browser:
        _until(lambda: browser.console.tidy.ended)
        assert browser.console.tidy.failed == {}
        assert in_trash(browser, "personal") == 0
        assert in_trash(browser, "acme") == 1
        assert in_trash(browser, "gone") == 1  # an archived tenant is changed by nothing
    # a change is a run of its level, and a level with nothing to delete gets none
    assert runs_of("personal") == [GC] and runs_of("acme") == [GC]
    assert runs_of("beta") == [] and runs_of("gone") == []


def test_a_level_where_it_fails_stops_neither_the_console_nor_the_others(start):
    done, told = [], []

    def gc(s, dry_run=False) -> ExecutionResult:
        if s.level == "personal":
            raise RuntimeError("a bug with a secret in it")
        if s.level == "acme":
            return failed(GC, "CATALOG_BUSY", ErrorCategory.RESOURCE, "locked", "Try again.")
        done.append((s.level, dry_run))
        return result(GC, {"deleted": 2})

    up = start(
        {GC: gc, "docs.list": {"documents": []}},
        tidies=lambda level, issue: told.append((level, issue.code)),
    )
    _until(lambda: up.console.tidy.ended)
    assert done == [("beta", True), ("beta", False)]
    assert told == [("personal", "INTERNAL_ERROR"), ("acme", "CATALOG_BUSY")]
    said = up.browser.get("/api/levels/acme/documents?status=trashed")
    assert [w["code"] for w in said.json()["warnings"]] == ["TRASH_NOT_EMPTIED"]
    assert "CATALOG_BUSY" in said.json()["warnings"][0]["message"]
    assert "secret" not in str(up.console.tidy.failed)
    assert up.browser.get("/api/levels/beta/documents?status=trashed").json()["warnings"] == []
    assert up.browser.get("/api/levels/acme/documents").json()["warnings"] == []


def test_levels_that_cannot_be_listed_are_told_too(start):
    told = []
    listed = failed("tenant.list", "CATALOG_BUSY", ErrorCategory.RESOURCE)
    up = start(tenants=listed, tidies=lambda level, issue: told.append((level, issue.code)))
    _until(lambda: up.console.tidy.ended)
    assert told == [("", "CATALOG_BUSY")]
    assert up.browser.get("/").status == 200


def test_the_console_answers_while_it_goes_on_and_stops_without_waiting_for_it(start):
    goes_on, held = threading.Event(), threading.Event()

    def gc(s, dry_run=False):
        held.set()
        goes_on.wait(30)
        return {"deleted": 0}

    up = start({GC: gc}, tidies=True)
    try:
        assert held.wait(30)
        for level in ("personal", "acme"):  # also the level it is at
            began = time.monotonic()
            assert up.browser.get(f"/api/levels/{level}/runs").status == 200
            assert time.monotonic() - began < 5
        up.stop()
    finally:
        goes_on.set()


def test_it_opens_no_session_where_nothing_waits(start):
    up = start({GC: {"deleted": 0}}, tidies=True)
    _until(lambda: up.console.tidy.ended)
    assert up.opened == [] or all(s.closed for s in up.opened)
    assert {s.level for s in up.opened} == {"personal", "acme", "beta"}
    assert [c for c in up.calls if c[2].get("dry_run") is not True] == []
