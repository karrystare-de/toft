"""Screen 33's backups, as its page asks for them (ticket 79): the list is no run; making,
restoring and pruning are the operations' own forms; and a restore, which must have the level to
itself, is made in the level's own session, so the console never stands in its own way.

And a level's documents meanwhile (ticket 111): the page of one that is open sees the restored
text, and what was typed last is never given up for a backup or a restore that takes its time."""

from __future__ import annotations

import functools
import json
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pyarrow as pa
import pytest

from toft.console import leaving
from toft.console.server import Limits
from toft.core.errors import ErrorCategory
from toft.core.ids import new_id
from toft.core.level_swap import being_restored
from toft.core.sizes import Progress
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import MemorySecrets, inline_session, ok
from toft.vault import portable
from toft.vault.configs import VaultConfig

from .conftest import START_S, Browser, failed, over_own_sessions, result
from .test_commands import until
from .test_leaving import AT, KEPT, LEFT, SAVED, TYPED, D
from .test_storage_screen import counted, got, make, write

ACME = "/api/levels/acme/"
PASSPHRASE = "pass-PHRASE-marker-31af"
SECRET = "S3CRET-CONSOLE-MARKER-90d2"
BUSY = failed("docs.draft", "CATALOG_BUSY", ErrorCategory.RESOURCE, "locked", "Close it.")


@pytest.fixture(autouse=True)
def _fast_exports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(portable, "LOG2_N", min(portable.LOG2_N_ACCEPTED))


@pytest.fixture
def secrets() -> MemorySecrets:
    return MemorySecrets()


@pytest.fixture
def real(acme_and_beta: None, secrets: MemorySecrets) -> Iterator[Browser]:
    """A console over toft's own sessions, whose secrets are in memory."""
    open_session = functools.partial(
        Session, configs={"vault": VaultConfig(secret_store=secrets)}, opened_by="console"
    )
    with over_own_sessions(open_session) as browser:
        yield browser


def begin(
    browser: Browser,
    operation: str,
    params: dict[str, Any],
    level: str = "acme",
    confirmed: Any = None,
) -> dict[str, Any]:
    body = {"params": params, "once": new_id(), "confirmed": confirmed}
    return browser.post(f"/api/levels/{level}/commands/{operation}/start", body).json()


def ended(browser: Browser, started: str, level: str = "acme") -> dict[str, Any]:
    """The answer of a started call, once it has ended."""
    return until(lambda: s if (s := got(browser, f"started/{started}", level))["ended"] else None)


def call(browser: Browser, operation: str, level: str = "acme", **params: Any) -> dict[str, Any]:
    """How a call made in its form ended, confirmed where it asks."""
    first = begin(browser, operation, params, level=level)
    if first["asks"]:
        first = begin(browser, operation, params, level=level, confirmed=first["asks"])
    assert first["started"], first
    return ended(browser, first["started"], level=level)


def back_up(browser: Browser, level: str = "acme") -> str:
    made = call(browser, "backup.create", level, passphrase=PASSPHRASE)
    assert made["status"] == "success", made
    return made["report"]["name"]


def raw(name: str = "raw", level: str = "acme") -> Path:
    return toft_home() / "tenants" / level / "files" / name


# -- the list --------------------------------------------------------------------------------------


def test_the_backups_are_listed_newest_first_and_looking_is_no_run(real):
    assert got(real, "storage/backups")["backups"] == []
    names = [back_up(real), back_up(real)]
    before = got(real, "runs")["runs"]
    said = got(real, "storage/backups")
    assert [b["name"] for b in said["backups"]] == names[::-1] and said["keep_last"] == 10
    assert said["dir"] and got(real, "storage/backups", "beta")["backups"] == []
    assert got(real, "runs")["runs"] == before


# -- a restore from the console --------------------------------------------------------------------


def test_a_level_is_made_backed_up_and_restored_though_its_pages_are_open(real, secrets):
    make(raw="folder")
    write("raw", "a.csv", b"before")
    counted(real)
    name = back_up(real)
    write("raw", "a.csv", b"after")
    dry = call(real, "backup.restore", name=name, dry_run=True)
    assert dry["status"] == "success" and dry["warnings"] == []  # it is in nobody's way
    assert (raw() / "a.csv").read_bytes() == b"after"
    done = call(real, "backup.restore", name=name, passphrase=PASSPHRASE)
    assert done["status"] == "success", done
    assert (raw() / "a.csv").read_bytes() == b"before"
    row = got(real, f"runs/{done['run_id']}")
    assert (row["operation"], row["status"]) == ("backup.restore", "success")
    assert counted(real)["raw"]["bytes"] == len(b"before")  # what was known was the other's
    assert [b["replaced"] for b in got(real, "storage/backups")["backups"]] == [True, False]


def test_a_wrong_passphrase_restores_nothing_and_none_is_kept_anywhere(real, secrets):
    made = call(real, "vault.add", name="erp", platform="postgres", secret=SECRET)
    assert made["status"] == "success", made
    make(raw="folder")
    write("raw", "a.csv", b"before")
    name = back_up(real)
    write("raw", "a.csv", b"after")
    wrong = call(real, "backup.restore", name=name, passphrase="not-the-one-7c1e")
    assert wrong["errors"][0]["code"] == "EXPORT_NOT_DECRYPTED"
    assert (raw() / "a.csv").read_bytes() == b"after"
    assert call(real, "backup.restore", name=name, passphrase=PASSPHRASE)["report"]["secrets"] == 1
    runs = got(real, "runs")["runs"]
    said = json.dumps([wrong, runs, *(got(real, f"runs/{r['run_id']}") for r in runs)])
    kept = [p.read_bytes() for p in toft_home().rglob("*") if p.is_file() and p.suffix != ".lock"]
    for marker in (PASSPHRASE, SECRET, "not-the-one-7c1e"):
        assert marker not in said and not any(marker.encode() in one for one in kept)


def test_personal_is_restored_though_a_tenants_page_has_read_it(real):
    make("personal", notes="folder")
    write("notes", "a.md", b"before", "personal")
    name = back_up(real, "personal")
    assert [s["name"] for s in got(real, "storage/scopes")["personal"]] == ["notes"]
    write("notes", "a.md", b"after", "personal")
    done = call(real, "backup.restore", "personal", name=name, passphrase=PASSPHRASE)
    assert done["status"] == "success", done
    assert (raw("notes", "personal") / "a.md").read_bytes() == b"before"
    assert [s["name"] for s in got(real, "storage/scopes")["personal"]] == ["notes"]


# -- a call that has its level to itself -----------------------------------------------------------


def test_while_a_level_is_restored_its_pages_hear_so_soon_and_other_levels_answer(start):
    began, go = threading.Event(), threading.Event()

    def restoring(session: Any, **params: Any) -> Any:
        Progress(300).add(100)
        began.set()
        assert go.wait(START_S)
        return result("backup.restore", {"name": params["name"]})

    up = start({"backup.restore": restoring}, limits=Limits(alone_s=0.1))
    params = {"name": "acme-1", "passphrase": PASSPHRASE}
    try:
        asks = begin(up.browser, "backup.restore", params)["asks"]
        started = begin(up.browser, "backup.restore", params, confirmed=asks)["started"]
        assert began.wait(START_S)
        since = time.monotonic()
        busy = up.browser.get(f"{ACME}runs")
        assert (busy.status, busy.error["code"]) == (503, "LEVEL_BUSY")
        assert "backup.restore" in busy.error["message"]
        going = got(up.browser, f"started/{started}")
        assert (going["ended"], going["run_id"]) == (False, None)
        assert going["progress"] == {"done": 100, "total": 300}
        assert got(up.browser, "runs", "beta")["runs"] == []
        assert time.monotonic() - since < 10  # none of them waited for its turn
    finally:
        go.set()
    done = ended(up.browser, started)
    assert done["report"] == {"name": "acme-1"} and done["run_id"] and not done["progress"]
    assert [s.level for s in up.opened].count("acme") == 1  # in the level's own session


def test_a_size_that_is_being_counted_gives_way_to_a_restore(start):
    counting, go = threading.Event(), threading.Event()

    def show(session: Any, **params: Any) -> Any:
        counting.set()
        assert go.wait(START_S)
        return {"bytes": 1}

    scopes = {"scopes": [{"id": "S1", "name": "big"}]}
    readers: list[Any] = []
    up = start({"storage.list": scopes, "storage.show": show, "backup.restore": {}})
    try:
        got(up.browser, "storage/scopes")
        assert counting.wait(START_S)
        readers = [s for s in up.opened if s.level == "acme"][1:]
        params = {"name": "acme-1", "passphrase": PASSPHRASE}
        asks = begin(up.browser, "backup.restore", params)["asks"]
        started = begin(up.browser, "backup.restore", params, confirmed=asks)["started"]
        ended(up.browser, started)
        assert len(readers) == 1 and readers[0].closed
    finally:
        go.set()


def test_a_restore_that_is_run_again_has_the_level_to_itself_too(real):
    name = back_up(real)
    first = call(real, "backup.restore", name=name, passphrase=PASSPHRASE)
    body: dict[str, Any] = {"params": {"passphrase": PASSPHRASE}, "once": "again-1"}
    at = f"{ACME}runs/{first['run_id']}/rerun"
    asks = real.post(at, body).json()["asks"]
    begun = real.post(at, {**body, "confirmed": asks}).json()
    assert begun["started"], begun
    assert ended(real, begun["started"])["status"] == "success"


# -- its documents meanwhile -----------------------------------------------------------------------


@pytest.fixture
def soon(monkeypatch: pytest.MonkeyPatch) -> None:
    """What a page left is tried again at once."""
    monkeypatch.setattr(leaving, "PAUSES", (0.05,))


@pytest.fixture
def paused(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[threading.Event, threading.Event]]:
    """Every copy waits in the middle: `began` once one does, until `go`."""
    began, go = threading.Event(), threading.Event()
    adds: Callable[[Progress, int], None] = Progress.add

    def add(self: Progress, count: int) -> None:
        began.set()
        assert go.wait(START_S)
        adds(self, count)

    with monkeypatch.context() as patch:
        patch.setattr(Progress, "add", add)
        yield began, go
        go.set()


def new(browser: Browser, text: str) -> tuple[str, int]:
    """A document of acme's: its id, and its edit."""
    made = browser.post(f"{ACME}documents/new", {"title": "Plan", "text": text}).json()
    return made["id"], shown(browser, made["id"])["edit"]


def shown(browser: Browser, doc: str) -> dict[str, Any]:
    reply = browser.get(f"{ACME}documents/{doc}")
    assert reply.status == 200, reply.text
    return reply.json()


def typed(browser: Browser, doc: str, text: str, base: int, what: str = "draft") -> Any:
    writing = {"text": text, "base": base, "writer": "w", "number": base}
    return browser.post(f"{ACME}documents/{doc}/{what}", writing)


def texts(browser: Browser, doc: str) -> list[str]:
    """What each version of it holds, the newest first."""
    rows = browser.get(f"{ACME}documents/{doc}/versions").json()["versions"]
    at = f"{ACME}documents/{doc}?from_version="
    return [browser.get(f"{at}{row['version']}").json()["text"] for row in rows]


def test_a_document_s_open_page_sees_the_restored_text_and_puts_none_in_its_place(real):
    doc, edit = new(real, "first")
    assert typed(real, doc, "then", edit).status == 200  # by the page that stays open
    name = back_up(real)
    assert typed(real, doc, "now", edit + 1).status == 200
    late = shown(real, doc)
    assert late["text"] == "now"
    done = call(real, "backup.restore", name=name, passphrase=PASSPHRASE)
    assert done["status"] == "success", done
    assert shown(real, doc)["text"] == "then"
    # the page still has what was typed since: it is refused as the text, and kept aside
    refused = typed(real, doc, "now, and more", late["edit"])
    assert refused.error["code"] == "DRAFT_STALE"
    assert real.post(f"{ACME}documents/{doc}/aside", {"text": "now, and more"}).status == 200
    assert shown(real, doc)["text"] == "then" and "now, and more" in texts(real, doc)


def test_what_is_typed_while_the_level_is_backed_up_is_kept_at_once(real, paused):
    began, go = paused
    doc, edit = new(real, "then")
    started = begin(real, "backup.create", {"passphrase": PASSPHRASE})["started"]
    assert began.wait(START_S)
    assert typed(real, doc, "typed meanwhile", edit).json()["kept"] is True
    assert typed(real, doc, "typed last", edit + 1, "left").json()["kept"] == "latest"
    go.set()
    assert ended(real, started)["status"] == "success"
    assert shown(real, doc)["text"] == "typed last"


def test_what_a_page_leaves_while_its_level_is_restored_is_kept_after_it(real, paused, soon):
    began, go = paused
    doc, edit = new(real, "then")
    go.set()
    name = back_up(real)
    assert typed(real, doc, "now", edit).status == 200
    go.clear(), began.clear()
    params = {"name": name, "passphrase": PASSPHRASE}
    asks = begin(real, "backup.restore", params)["asks"]
    started = begin(real, "backup.restore", params, confirmed=asks)["started"]
    assert began.wait(START_S)
    assert typed(real, doc, "typed last", edit + 1, "left").json()["kept"] == "later"
    threading.Event().wait(0.5)  # ten tries' time: a session of its own would stop the restore
    go.set()
    done = ended(real, started)
    assert done["status"] == "success", done
    until(lambda: "typed last" in texts(real, doc) or None)
    assert shown(real, doc)["text"] == "then"


def test_a_restore_waits_until_what_a_closed_page_left_is_kept(start, soon):
    order: list[str] = []
    may = threading.Event()

    def draft(session: Any, **writing: Any) -> Any:
        if not may.is_set():
            return BUSY
        order.append("kept")
        return KEPT

    def restoring(session: Any, **params: Any) -> Any:
        order.append("restored")
        return result("backup.restore", {"name": params["name"]})

    up = start({"docs.draft": draft, "docs.save": SAVED, "backup.restore": restoring})
    assert up.browser.post(f"{AT}/left", LEFT).json()["kept"] == "later"
    params = {"name": "acme-1", "passphrase": PASSPHRASE}
    asks = begin(up.browser, "backup.restore", params)["asks"]
    started = begin(up.browser, "backup.restore", params, confirmed=asks)["started"]
    threading.Event().wait(0.3)
    assert order == []
    may.set()
    assert ended(up.browser, started)["errors"] == [] and order == ["kept", "restored"]


def test_a_restore_has_a_text_tried_again_at_once_that_rests_long_by_now(start, monkeypatch):
    monkeypatch.setattr(leaving, "PAUSES", (0.01, 60.0))
    answers: dict[str, Any] = {"docs.draft": BUSY, "docs.save": SAVED, "backup.restore": {}}
    up = start(answers)
    assert up.browser.post(f"{AT}/left", LEFT).json()["kept"] == "later"
    until(lambda: len([c for c in up.calls if c[1] == "docs.draft"]) > 1 or None)
    answers["docs.draft"] = KEPT
    params = {"name": "acme-1", "passphrase": PASSPHRASE}
    asks = begin(up.browser, "backup.restore", params)["asks"]
    started = begin(up.browser, "backup.restore", params, confirmed=asks)["started"]
    assert ended(up.browser, started)["errors"] == []


def test_a_restore_that_would_give_up_a_text_is_not_made(start, soon, monkeypatch):
    monkeypatch.setattr(leaving, "HOLD_S", 0.2)
    up = start({"docs.draft": BUSY, "docs.save": SAVED, "backup.restore": {}})
    assert up.browser.post(f"{AT}/left", LEFT).json()["kept"] == "later"
    params = {"name": "acme-1", "passphrase": PASSPHRASE}
    asks = begin(up.browser, "backup.restore", params)["asks"]
    started = begin(up.browser, "backup.restore", params, confirmed=asks)["started"]
    (error,) = ended(up.browser, started)["errors"]
    assert error["code"] == "LAST_TEXT_WAITS" and "CATALOG_BUSY" in error["message"]
    assert TYPED not in str(error) and D in error["message"]
    assert "backup.restore" not in [operation for _, operation, *_ in up.calls]


def test_a_level_that_is_being_restored_is_no_reason_to_give_a_text_up():
    assert being_restored().category in leaving.FOR_NOW  # by a terminal, or another console


def test_a_restore_waits_for_the_docs_gc_that_the_console_starts_with(start):
    order: list[str] = []
    tidies, go = threading.Event(), threading.Event()

    def gc(session: Any, **params: Any) -> Any:
        if session.level == "beta":
            tidies.set()
            assert go.wait(START_S)
            order.append("tidied")
        return {"deleted": []}

    def restoring(session: Any, **params: Any) -> Any:
        order.append("restored")
        return result("backup.restore", {"name": params["name"]})

    up = start({"docs.gc": gc, "backup.restore": restoring}, tidies=True)
    try:
        assert tidies.wait(START_S)
        params = {"name": "acme-1", "passphrase": PASSPHRASE}
        asks = begin(up.browser, "backup.restore", params)["asks"]
        started = begin(up.browser, "backup.restore", params, confirmed=asks)["started"]
        threading.Event().wait(0.3)
        assert order == []
    finally:
        go.set()
    assert ended(up.browser, started)["errors"] == [] and order == ["tidied", "restored"]


# -- its lakes meanwhile ---------------------------------------------------------------------------

FACTS = f"{ACME}lakes/facts"
ORDERS = {"tables": ["sales.orders"], "marks": [""]}


def test_a_look_at_the_lakes_gives_way_to_a_restore_and_none_begins_meanwhile(start):
    """Such a look has a session of its own, beside the level's."""
    reading, read, began, go = (threading.Event() for _ in range(4))
    order: list[str] = []

    def facts(session: Any, **params: Any) -> Any:
        reading.set()
        assert read.wait(START_S)
        order.append("read")
        return {"tables": [], "left": []}

    def restoring(session: Any, **params: Any) -> Any:
        order.append("restored")
        began.set()
        assert go.wait(START_S)
        return result("backup.restore", {"name": params["name"]})

    answers = {"dataset.facts": facts, "backup.restore": restoring}
    up = start(answers, limits=Limits(alone_s=0.1))
    said: list[Any] = []
    look = threading.Thread(target=lambda: said.append(up.browser.post(FACTS, ORDERS)))
    look.start()
    try:
        assert reading.wait(START_S)
        params = {"name": "acme-1", "passphrase": PASSPHRASE}
        asks = begin(up.browser, "backup.restore", params)["asks"]
        started = begin(up.browser, "backup.restore", params, confirmed=asks)["started"]
        assert not began.wait(0.3) and order == []
        opened = len(up.opened)
        late = up.browser.post(FACTS, ORDERS)  # while the restore waits
        assert (late.status, late.error["code"]) == (503, "LEVEL_BUSY")
        read.set()
        assert began.wait(START_S)
        busy = up.browser.post(FACTS, ORDERS)  # and while it runs
        assert (busy.status, busy.error["code"]) == (503, "LEVEL_BUSY")
        assert "backup.restore" in busy.error["message"] and len(up.opened) == opened
    finally:
        read.set()
        go.set()
        look.join(START_S)
    ended(up.browser, started)
    assert order == ["read", "restored"] and said[0].json()["left"] == []
    assert up.browser.post(FACTS, ORDERS).status == 200


def test_a_table_is_as_it_was_after_a_restore_with_its_contract_and_its_note(real):
    table, name = f"{ACME}lakes/table/sales.orders", "sales.orders"
    rules = [{"type": "not_null", "column": "id", "level": "error"}]
    with inline_session("acme") as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake", alias="sales"))
        ok(s.dispatch("dataset.write", pa.table({"id": [1, 2]}), table=name))
        ok(s.dispatch("dataset.contract", table=name, rules=rules))
        ok(s.dispatch("dataset.annotate", table=name, note="before"))
    was = real.get(table).json()
    backup = back_up(real)
    with inline_session("acme") as s:
        ok(s.dispatch("dataset.write", pa.table({"id": [3]}), table=name))
        ok(s.dispatch("dataset.contract", table=name, clear=True))
        ok(s.dispatch("dataset.annotate", table=name, note="after"))
    changed = real.get(table).json()
    assert (changed["version"], changed["note"]) == (was["version"] + 1, "after")
    done = call(real, "backup.restore", name=backup, passphrase=PASSPHRASE)
    assert done["status"] == "success", done
    back = real.get(f"{table}?mark={quote(changed['mark'])}").json()  # as an open page asks
    assert "same" not in back
    for told in ("version", "note", "contract", "rows"):
        assert back[told] == was[told], told
