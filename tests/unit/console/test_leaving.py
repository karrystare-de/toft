"""A page that closes sends what was typed last once, and hears no answer. What the console can't
keep at once it keeps later, and what it can't keep at all it tells."""

from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from typing import Any

import pytest

from toft.console import leaving
from toft.console.command import _unkept
from toft.console.server import Limits
from toft.contracts import Issue
from toft.core import catalog
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session

from .conftest import failed, make_tenants, over_own_sessions, until

D = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
AT = f"/api/levels/acme/documents/{D}"
TYPED = "typed last, and told to nobody"
LEFT = {"text": TYPED, "base": 1, "writer": "w", "number": 4}
BUSY = failed("docs.draft", "CATALOG_BUSY", ErrorCategory.RESOURCE, "locked", "Close it.")
TOO_LARGE = failed("docs.draft", "TEXT_TOO_LARGE", ErrorCategory.INVALID_INPUT, "it is too long")
KEPT = {"kept": True, "edit": 2}
SAVED = {"version": 2, "edit": 2}


@pytest.fixture(autouse=True)
def _soon(monkeypatch) -> None:
    monkeypatch.setattr(leaving, "PAUSES", (0.05,))


class Lost(list[tuple[str, str, str]]):
    """What the terminal is told."""

    def __call__(self, level: str, id_: str, why: Issue) -> None:
        assert TYPED not in str(why)
        self.append((level, id_, why.code))


def warnings(browser, at: str = AT) -> list[str]:
    reply = browser.get(at)
    assert reply.status == 200 and TYPED not in str(reply.json()["warnings"])
    return [w["code"] for w in reply.json()["warnings"]]


@pytest.mark.parametrize("fails", [BUSY, RuntimeError(TYPED)], ids=["expected", "a bug"])
def test_what_fails_for_now_is_kept_later(start, fails):
    may, kept, lost = threading.Event(), [], Lost()

    def draft(session, **writing: Any):
        if may.is_set():
            kept.append(writing)
            return KEPT
        if isinstance(fails, Exception):
            raise fails
        return fails

    up = start({"docs.draft": draft, "docs.save": SAVED}, tells=lost)
    assert up.browser.post(f"{AT}/left", LEFT).json()["kept"] == "later"
    assert warnings(up.browser) == ["LAST_TEXT_WAITS"]
    assert warnings(up.browser, AT.replace("acme", "beta")) == []
    may.set()
    until(lambda: kept)
    until(lambda: not warnings(up.browser))
    assert kept == [{"id": D, **LEFT}] and lost == []
    assert all(s.closed for s in up.opened[1:] if s.level == "acme")  # each try has its own


def test_what_is_kept_later_is_not_kept_twice_when_it_arrives_twice(start, monkeypatch):
    monkeypatch.setattr(leaving, "PAUSES", (60.0,))  # it is tried by those that arrive alone
    up = start({"docs.draft": BUSY})
    key = f"{up.browser.get('/api/start').headers['Toft-Now']}.{'0' * 32}"
    said = [up.browser.post(f"{AT}/left", LEFT, toft_once=key) for _ in range(2)]
    assert [(one.status, one.json()["kept"]) for one in said] == [(200, "later")] * 2
    assert [op for _, op, _ in up.calls].count("docs.draft") == 1


def test_what_was_typed_for_a_query_is_kept_later_too(start):
    may, kept, lost = threading.Event(), [], Lost()

    def draft(session, **typed: Any):
        if not may.is_set():
            return failed("query.draft", "CATALOG_BUSY", ErrorCategory.RESOURCE, "locked")
        kept.append(typed)
        return {"of": D, **KEPT, "draft": True, "typed_at": None}

    up = start({"query.draft": draft}, tells=lost)
    left = {"sql": f"SELECT 1 -- {TYPED}", "after": 1, "rev": 1, "base": 1, "writer": "w"}
    at = f"/api/levels/acme/queries/{D}/left"
    assert up.browser.post(at, {**left, "number": 4}).json()["kept"] == "later"
    may.set()
    until(lambda: kept)
    assert kept == [{"of": D, **left, "number": 4}] and lost == []


def test_a_level_that_answers_another_call_holds_up_nothing_that_is_left(start):
    goes_on, lost = threading.Event(), Lost()

    def runs(session, **params):
        goes_on.wait(30)
        return {"runs": []}

    kept = []
    up = start(
        {"runs.list": runs, "docs.draft": lambda s, **w: kept.append(w) or KEPT,
         "docs.save": SAVED},
        limits=Limits(busy_s=0.2), tells=lost,
    )  # fmt: skip
    waits = threading.Thread(target=up.browser.get, args=("/api/levels/acme/runs",))
    waits.start()
    try:
        until(lambda: up.calls)
        assert up.browser.post(f"{AT}/left", LEFT).json()["kept"] == "later"
        until(lambda: kept)
    finally:
        goes_on.set()
        waits.join(30)


def test_what_can_never_be_kept_is_told_until_somebody_types_there_again(start):
    answers, lost = {"docs.draft": TOO_LARGE, "docs.save": SAVED}, Lost()
    up = start(answers, tells=lost)
    reply = up.browser.post(f"{AT}/left", LEFT)
    assert reply.error["code"] == "TEXT_TOO_LARGE" and lost == [("acme", D, "TEXT_TOO_LARGE")]
    assert warnings(up.browser) == warnings(up.browser) == ["LAST_TEXT_NOT_KEPT"]
    answers["docs.draft"] = KEPT
    assert up.browser.post(f"{AT}/draft", {**LEFT, "text": "again"}).status == 200
    assert warnings(up.browser) == []


def test_a_request_the_console_refuses_to_read_is_told_too(start):
    lost = Lost()
    up = start(tells=lost)
    left = {**LEFT, "text": f"see {up.console.link}"}
    assert up.browser.post(f"{AT}/left", left).error["code"] == "INVALID_REQUEST"
    assert lost == [("acme", D, "INVALID_REQUEST")] and up.calls == []


def test_it_may_turn_out_later_that_it_can_never_be_kept(start):
    lost, said = Lost(), [BUSY, BUSY, TOO_LARGE]
    up = start({"docs.draft": lambda s, **w: said.pop(0)}, tells=lost)
    assert up.browser.post(f"{AT}/left", LEFT).json()["kept"] == "later"
    until(lambda: lost)
    assert lost == [("acme", D, "TEXT_TOO_LARGE")]
    assert warnings(up.browser) == ["LAST_TEXT_NOT_KEPT"]


def test_a_text_that_is_a_draft_is_kept_though_no_version_is_made_of_it(start):
    lost = Lost()
    up = start({"docs.draft": KEPT, "docs.save": failed("docs.save", "CATALOG_BUSY",
                ErrorCategory.RESOURCE)}, tells=lost)  # fmt: skip
    assert up.browser.post(f"{AT}/left", LEFT).json()["kept"] == "draft"
    # and one that says nothing was typed since has nothing to lose
    assert up.browser.post(f"{AT}/left", {"writer": "w", "number": 5}).status == 500
    assert lost == [] and warnings(up.browser) == []


def test_a_console_that_stops_tries_again_and_says_what_it_could_not_keep(start, monkeypatch):
    monkeypatch.setattr(leaving, "PAUSES", (60.0,))
    said, lost, kept = [BUSY], Lost(), []

    def draft(session, **writing: Any):
        if session.level == "acme" and not said:
            kept.append(writing["text"])
            return KEPT
        return said.pop() if session.level == "acme" else BUSY

    up = start({"docs.draft": draft, "docs.save": SAVED}, limits=Limits(close_s=1.0), tells=lost)
    for level in ("acme", "beta"):
        at = AT.replace("acme", level)
        assert up.browser.post(f"{at}/left", LEFT).json()["kept"] == "later"
    up.stop()
    assert kept == [TYPED] and lost == [("beta", D, "CATALOG_BUSY")]
    assert all(s.closed for s in up.opened)


def test_a_console_that_stops_as_a_page_leaves_keeps_what_it_left(start):
    """Its request waits behind a call that goes on."""
    runs_now, goes_on, lost, kept = threading.Event(), threading.Event(), Lost(), []

    def runs(session, **params):
        runs_now.set()
        goes_on.wait(30)
        return {"runs": []}

    up = start(
        {"runs.list": runs, "docs.draft": lambda s, **w: kept.append(w["text"]) or KEPT,
         "docs.save": SAVED},
        limits=Limits(close_s=0.3), tells=lost,
    )  # fmt: skip
    asks = [
        threading.Thread(target=lambda: _quietly(up.browser.get, "/api/levels/acme/runs")),
        threading.Thread(target=lambda: _quietly(up.browser.post, f"{AT}/left", LEFT)),
    ]
    try:
        until(lambda: not up.console.answering)  # the one that entered may still count
        asks[0].start()
        until(runs_now.is_set)  # a text that comes before the call is kept at once
        asks[1].start()
        until(lambda: len(up.console.answering) == 2)
        up.stop()
        assert (kept, lost) == ([TYPED], [])
    finally:
        goes_on.set()
        for ask in asks:
            ask.join(30)


def _quietly(ask, *args: Any) -> None:
    try:
        ask(*args)
    except OSError:  # the console stopped
        return


@pytest.mark.parametrize("left", [LEFT, {}], ids=["a text", "no text"])
def test_a_call_that_hangs_as_the_console_stops_is_told_when_it_holds_a_text(start, left):
    goes_on, lost = threading.Event(), Lost()

    def hangs(session, **writing: Any):
        goes_on.wait(30)
        return KEPT

    up = start({"docs.draft": hangs, "docs.save": hangs}, limits=Limits(close_s=0.2), tells=lost)
    ask = threading.Thread(target=lambda: _quietly(up.browser.post, f"{AT}/left", left))
    ask.start()
    try:
        until(lambda: any(c[1] in ("docs.draft", "docs.save") for c in up.calls))
        up.stop()
        assert lost == ([("acme", D, "CONSOLE_STOPPING")] if left else [])
    finally:
        goes_on.set()
        ask.join(30)


def test_a_page_that_closes_sends_no_large_text(start):
    up = start()
    reply = up.browser.ask("POST", f"{AT}/left", b"", content_length=str(2 * 1024 * 1024))
    assert reply.status == 413


@contextmanager
def held(level: str):
    """Another program writes in the level's documents and does not end."""
    place = toft_home() / "tenants" / level / "catalogs" / "docs.sqlite"
    with closing(sqlite3.connect(place, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        yield
        other.execute("ROLLBACK")


def test_what_is_left_as_another_program_holds_the_documents_is_kept_when_it_ends(monkeypatch):
    monkeypatch.setattr(catalog, "BUSY_TIMEOUT_MS", 100)
    make_tenants("acme")
    with Session("acme", opened_by="script") as s:
        made = s.dispatch("docs.new", title="T", text="one").raise_for_error().report
    at = f"/api/levels/acme/documents/{made['id']}"
    left = {**LEFT, "base": made["edit"]}
    with over_own_sessions() as browser:
        assert warnings(browser, at) == []
        with held("acme"):
            assert browser.post(f"{at}/left", left).json()["kept"] == "later"
            time.sleep(0.5)
            assert warnings(browser, at) == ["LAST_TEXT_WAITS"]
        until(lambda: not warnings(browser, at))
        assert browser.get(at).json()["text"] == TYPED
        assert len(browser.get(f"{at}/versions").json()["versions"]) == 2


def records_of(level: str) -> int:
    """How many sessions the level has a record of."""
    place = toft_home() / "tenants" / level / "catalogs" / "sessions.sqlite"
    with closing(sqlite3.connect(place)) as there:
        return there.execute("SELECT count(*) FROM sessions").fetchone()[0]


def test_what_a_page_left_waits_while_its_tenant_is_archived():
    """The tenant can be brought back, and then the document takes it."""
    make_tenants("acme")
    with Session("acme", opened_by="script") as s:
        made = s.dispatch("docs.new", title="T", text="one").raise_for_error().report
    at, lost = f"/api/levels/acme/documents/{made['id']}", Lost()
    with over_own_sessions(unkept=lost) as browser:
        assert warnings(browser, at) == []
        assert browser.post("/api/tenants/acme/archive").status == 200
        assert browser.post(f"{at}/left", {**LEFT, "base": made["edit"]}).json()["kept"] == "later"
        assert warnings(browser, at) == ["LAST_TEXT_WAITS"]
        records = records_of("acme")
        time.sleep(0.5)  # several tries
        assert warnings(browser, at) == ["LAST_TEXT_WAITS"] and lost == []
        assert records_of("acme") == records  # they may be many, and leave nothing there
        assert browser.post("/api/tenants/acme/unarchive").status == 200
        until(lambda: not warnings(browser, at))
        assert browser.get(at).json()["text"] == TYPED and lost == []


def test_a_console_that_stops_before_the_tenant_is_back_says_that_it_is_lost(start):
    archived = failed("docs.draft", "TENANT_ARCHIVED", ErrorCategory.PERMISSION, "it is archived")
    lost = Lost()
    up = start({"docs.draft": archived}, limits=Limits(close_s=0.5), tells=lost)
    assert up.browser.post(f"{AT}/left", LEFT).json()["kept"] == "later" and lost == []
    up.stop()
    assert lost == [("acme", D, "TENANT_ARCHIVED")]


def test_the_terminal_says_which_document_it_was_and_not_what_it_said(capsys):
    _unkept("acme", D, Issue("CATALOG_BUSY", "it is locked", "Close the other program."))
    said = capsys.readouterr()
    assert said.out == "" and D in said.err and "acme" in said.err and "CATALOG_BUSY" in said.err
    _unkept("acme", "\x1b[2J", Issue("DOCUMENT_NOT_FOUND", "no document has that id", ""))
    _unkept("\x1b[2J", D, Issue("LEVEL_NOT_FOUND", "no level has that name", ""))
    assert "\x1b" not in capsys.readouterr().err
    _unkept("acme", f"work.update:{D}", Issue("CATALOG_BUSY", "it is locked", ""))
    assert f"in the form of artifact {D} of acme" in capsys.readouterr().err
    _unkept("acme", "work.create", Issue("CATALOG_BUSY", "it is locked", ""))
    assert "in a document, a query or a form of acme" in capsys.readouterr().err


# -- a query's draft goes the same way -------------------------------------------------------------


def test_what_a_closing_page_typed_for_a_query_is_kept_later_or_told(start):
    at, may, kept, lost = f"/api/levels/acme/queries/{D}", threading.Event(), [], Lost()
    left = {"sql": TYPED, "base": 1, "writer": "w", "number": 4}

    def draft(session, **typed: Any):
        if not may.is_set():
            return failed("query.draft", "CATALOG_BUSY", ErrorCategory.RESOURCE, "locked", "")
        kept.append(typed)
        return {"kept": True, "edit": 2}

    query = {"query.show": {"id": D, "name": "orders", "engine": "sqlite"},
             "query.typed": {"sql": None}, "artifacts.related": {"links": []},
             "vault.list": {"profiles": []}}  # fmt: skip
    up = start({"query.draft": draft, **query}, tells=lost)
    assert up.browser.post(f"{at}/left", left).json()["kept"] == "later"
    assert warnings(up.browser, "/api/levels/acme/query/orders") == ["LAST_TEXT_WAITS"]
    may.set()
    until(lambda: kept or None)
    assert kept == [{"of": D, **left}] and lost == []
    until(lambda: not warnings(up.browser, "/api/levels/acme/query/orders") or None)


def test_one_that_another_text_came_before_is_told_until_it_is_typed_in_again(start):
    at, lost = f"/api/levels/acme/queries/{D}", Lost()
    stale = failed("query.draft", "DRAFT_STALE", ErrorCategory.CONFLICT, "another was typed", "")
    answers: dict[str, Any] = {"query.draft": stale, "query.typed": {"sql": None}}
    up = start(answers, tells=lost)
    up.browser.post(f"{at}/left", {"sql": TYPED, "base": 1, "writer": "w", "number": 4})
    assert lost == [("acme", D, "DRAFT_STALE")]
    assert warnings(up.browser, f"{at}/typed") == ["LAST_TEXT_NOT_KEPT"]
    up.browser.post(f"{at}/draft", {"sql": TYPED, "writer": "w", "number": 5})
    assert warnings(up.browser, f"{at}/typed") == ["LAST_TEXT_NOT_KEPT"]  # that one failed too
    answers["query.draft"] = {"kept": True, "draft": True, "edit": 2, "typed_at": None}
    assert up.browser.post(f"{at}/draft", {"sql": TYPED, "writer": "w", "number": 6}).status == 200
    assert warnings(up.browser, f"{at}/typed") == []
