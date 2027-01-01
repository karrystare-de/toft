"""The console deletes for good, as it starts, the documents whose time in the trash is over
(`docs.gc`): personal's and each tenant's that is not archived. A level where that fails stops
nothing, and is told."""

from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import closing

import pytest

from toft.console.command import _untidied
from toft.console.server import Limits
from toft.console.tidy import TRASH, Tidy
from toft.console.tidy import ZIPS as CLEANS_ZIPS
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session, TenantCommands

from .conftest import START_S, Browser, failed, make_tenants, over_own_sessions, result

GC, ZIPS = "docs.gc", "toolkit.gc"


def went(console) -> None:
    """Wait until it has been to every level."""
    console.tidy.closed(time.monotonic() + 30)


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
        went(browser.console)
        assert browser.console.tidy.failed == {}
        assert in_trash(browser, "personal") == 0
        assert in_trash(browser, "acme") == 1
        assert in_trash(browser, "gone") == 1  # an archived tenant is changed by nothing
    # a change is a run of its level, and a level with nothing to delete gets none
    assert runs_of("personal") == [GC] and runs_of("acme") == [GC]
    assert runs_of("beta") == [] and runs_of("gone") == []


def test_a_console_that_is_held_to_one_tenant_empties_that_one_alone(monkeypatch):
    """With `TOFT_TENANT` the other levels are out of its reach, and nobody is told of a fault."""
    make_tenants("acme", "beta")
    for level in ("personal", "acme", "beta"):
        trashed_long_ago(level)
    with monkeypatch.context() as held:
        held.setenv("TOFT_TENANT", "acme")
        with over_own_sessions(tidies=True) as browser:
            went(browser.console)
            assert browser.console.tidy.failed == {}
            assert in_trash(browser, "acme") == 1  # personal's, which a tenant shows too
    assert runs_of("acme") == [GC] and runs_of("personal") == runs_of("beta") == []


def test_the_librarys_trash_goes_too_where_no_document_waits():
    make_tenants("acme")
    with Session("personal", opened_by="script") as s:
        put = {"value": b"%PDF-1.4", "name": "old paper.pdf"}
        id_ = s.dispatch("docs.library_put", **put).raise_for_error().report["id"]
        s.dispatch("docs.library_delete", file=id_).raise_for_error()
    old = "UPDATE library_files SET trashed_at = '2026-01-01T00:00:00.000+00:00'"
    place = toft_home() / "tenants/personal/catalogs/docs.sqlite"
    with closing(sqlite3.connect(place)) as catalog, catalog:
        catalog.execute(old)
    with over_own_sessions(tidies=True) as browser:
        went(browser.console)
        assert browser.get("/api/levels/personal/library").json()["files"] == []
    assert runs_of("personal") == [GC]


def test_a_library_whose_trash_stays_too_long_says_why(start):
    def rows(restore_by: str) -> dict:
        return {"files": [{"id": "01A", "restore_by": restore_by}]}

    def told(restore_by: str) -> list[dict]:
        up = start(
            {
                GC: failed(GC, "CATALOG_BUSY", ErrorCategory.RESOURCE, "locked", "Try again."),
                "docs.library_list": lambda s, status, limit: (
                    rows(restore_by) if status == "trashed" else {"files": []}
                ),
                "docs.library_uses": {"uses": {}},
            },
            tidies=True,
        )
        went(up.console)
        return up.browser.get("/api/levels/acme/library").json()["warnings"]

    (why,) = told("2026-01-31T00:00:00.000+00:00")
    assert why["code"] == "TRASH_NOT_EMPTIED" and "library files" in why["message"]
    assert "CATALOG_BUSY" in why["message"] and "toft docs gc" in why["hint"]
    assert told("2999-01-31T00:00:00.000+00:00") == []  # none is over its time


def test_a_level_where_it_fails_stops_neither_the_console_nor_the_others(start):
    done, told = [], []

    def gc(s, dry_run=False) -> ExecutionResult:
        if s.level == "personal":
            raise RuntimeError("a bug with a secret in it")
        if s.level == "acme":
            return failed(GC, "CATALOG_BUSY", ErrorCategory.RESOURCE, "locked", "Try again.")
        done.append((s.level, dry_run))
        return result(GC, {"deleted": 2, "files": 0})

    up = start(
        {GC: gc, "docs.list": {"documents": []}},
        tidies=lambda level, issue, gc: told.append((level, issue.code)),
    )
    went(up.console)
    assert done == [("beta", True), ("beta", False)]
    assert told == [("personal", "INTERNAL_ERROR"), ("acme", "CATALOG_BUSY")]
    said = up.browser.get("/api/levels/acme/documents?status=trashed")
    assert [w["code"] for w in said.json()["warnings"]] == ["TRASH_NOT_EMPTIED"]
    assert "CATALOG_BUSY" in said.json()["warnings"][0]["message"]
    assert "secret" not in str(up.console.tidy.failed)
    assert up.browser.get("/api/levels/beta/documents?status=trashed").json()["warnings"] == []
    assert up.browser.get("/api/levels/acme/documents").json()["warnings"] == []


def test_a_level_where_only_some_of_it_went_is_told_why(start):
    told = []
    error = Issue("CATALOG_BUSY", "locked", "Try again.", ErrorCategory.RESOURCE)
    some = result(GC, {"deleted": 1, "files": 0}, status=Status.PARTIAL, errors=(error,))
    up = start({GC: some}, tidies=lambda level, issue, gc: told.append((level, issue.code)))
    went(up.console)
    assert set(told) == {(level, "CATALOG_BUSY") for level in ("personal", "acme", "beta")}


def test_the_zips_whose_days_are_over_go_too_and_their_fault_is_not_the_trashs(start):
    told, done = [], []

    def zips(s, dry_run=False):
        if s.level == "acme":
            return failed(ZIPS, "ZIP_IN_USE", ErrorCategory.RESOURCE, "in use", "Later.")
        done.append((s.level, dry_run))
        return {"deleted": 0, "halves": s.level == "personal", "anew": int(s.level == "beta")}

    answers = {GC: {"deleted": 0, "files": 0}, ZIPS: zips, "docs.list": {"documents": []}}
    up = start(
        answers, tidies=lambda level, issue, gc: told.append((level, issue.code, gc.operation))
    )
    went(up.console)
    assert done == [("personal", True), ("personal", False), ("beta", True), ("beta", False)]
    assert told == [("acme", "ZIP_IN_USE", ZIPS)] and up.console.tidy.failed == {}
    said = up.browser.get("/api/levels/acme/documents?status=trashed")
    assert said.json()["warnings"] == []


def test_what_is_told_in_the_terminal_names_what_stayed(capsys):
    why = Issue("CATALOG_BUSY", "locked", "Try again.", ErrorCategory.RESOURCE)
    _untidied("acme", why, TRASH)
    assert "documents of acme" in capsys.readouterr().err
    _untidied("acme", why, CLEANS_ZIPS)
    told = capsys.readouterr().err
    assert "zips of kits of acme" in told and "documents" not in told and "CATALOG_BUSY" in told
    stays = Issue("ZIP_FOLDER_STAYS", "a zip is deleted, and its folder X stays", "Delete it.")
    _untidied("acme", stays, CLEANS_ZIPS)
    assert capsys.readouterr().err == f"warning: {stays.message}. Delete it.\n"


def test_levels_that_cannot_be_listed_are_told_too(start):
    told = []
    listed = failed("tenant.list", "CATALOG_BUSY", ErrorCategory.RESOURCE)
    up = start(tenants=listed, tidies=lambda level, issue, gc: told.append((level, issue.code)))
    went(up.console)
    assert told == [("", "CATALOG_BUSY")]
    assert up.browser.get("/").status == 200


def test_the_console_answers_while_it_goes_on(start):
    goes_on, held = threading.Event(), threading.Event()

    def gc(s, dry_run=False):
        held.set()
        goes_on.wait(30)
        return {"deleted": 0, "files": 0}

    up = start({GC: gc}, tidies=True)
    try:
        assert held.wait(30)
        for level in ("personal", "acme"):  # also the level it is at
            began = time.monotonic()
            assert up.browser.get(f"/api/levels/{level}/runs").status == 200
            assert time.monotonic() - began < 5
    finally:
        goes_on.set()


@pytest.mark.parametrize("looks", [True, False], ids=["as it looks", "as it deletes"])
def test_a_console_that_stops_closes_its_session_and_goes_to_no_other_level(start, looks):
    """A call that ends in time ends as it would; one that does not loses its session."""
    goes_on, held = threading.Event(), threading.Event()

    def gc(s, dry_run=False):
        if dry_run is looks:
            held.set()
            goes_on.wait(30)
        return {"deleted": 1, "files": 0}

    up = start({GC: gc}, tidies=True, limits=Limits(close_s=0.3))
    try:
        assert held.wait(30)
        up.stop()
        assert up.opened and all(s.closed for s in up.opened) and not goes_on.is_set()
    finally:
        goes_on.set()
    went(up.console)
    assert {s.level for s in up.opened} == {"personal"}
    deletes = any(not c[2].get("dry_run") for c in up.calls)
    assert deletes is not looks  # nor does it begin to once it stops


def test_a_console_that_stops_waits_for_the_call_that_runs(start):
    held, ended = threading.Event(), []

    def gc(s, dry_run=False):
        if not dry_run:
            held.set()
            time.sleep(0.5)
            ended.append(s.closed)
        return {"deleted": 1, "files": 0}

    up = start({GC: gc}, tidies=True)
    assert held.wait(30)
    up.stop()
    assert ended == [False] and all(s.closed for s in up.opened)
    assert {s.level for s in up.opened} == {"personal"}


def test_it_opens_no_session_where_nothing_waits(start):
    up = start({GC: {"deleted": 0, "files": 0}}, tidies=True)
    went(up.console)
    assert up.opened == [] or all(s.closed for s in up.opened)
    assert {s.level for s in up.opened} == {"personal", "acme", "beta"}
    assert [c for c in up.calls if c[2].get("dry_run") is not True] == []


def test_a_restore_waits_for_the_level_it_is_in_and_it_waits_for_the_restore():
    """A session of its own in the level would be in the restore's way."""
    make_tenants("acme", "beta")
    seen: list[str] = []
    in_acme, go = threading.Event(), threading.Event()

    def look(level: str) -> Session:
        seen.append(level)
        if level == "acme":
            in_acme.set()
            assert go.wait(START_S)
        return Session(level, record=False, runs=False)

    tidy = Tidy(TenantCommands, look, Session, lambda level, why, gc: None)
    tidy.start()
    assert in_acme.wait(START_S)
    restores = threading.Event()

    def restore() -> None:
        with tidy.held():
            seen.append("a restore")
            restores.set()
            time.sleep(0.2)
            seen.append("its end")

    restoring = threading.Thread(target=restore)
    restoring.start()
    assert not restores.wait(0.2)
    go.set()
    restoring.join(START_S)
    tidy.closed(time.monotonic() + START_S)
    at = seen.index("a restore")
    assert seen[at + 1] == "its end" and sorted(set(seen)) == sorted(
        {"personal", "acme", "beta", "a restore", "its end"}
    )
