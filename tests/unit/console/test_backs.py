"""What the console takes back itself, for want of an undo in the module that made it: each kind
of change, by the thing it was of and as it was left, or nothing at all (ticket 118)."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, get_args, get_type_hints

import pyarrow as pa
import pytest

from toft import modules, testing
from toft.console import backs, changing
from toft.console.backs import BACKS, Backs, row_of
from toft.console.screens import ROUTES
from toft.console.screens.base import Action, Report, Route
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.tenant import toft_home
from toft.session import Session, TenantCommands, operations
from toft.testing import clock_at, inline_session, ok

from .conftest import Browser, over_own_sessions, until

ACME = "/api/levels/acme/"
UNIQUE = [{"type": "unique", "columns": ["id"], "level": "error"}]
NOT_NULL = [{"type": "not_null", "column": "id", "level": "error"}]
TABLE = "sales.orders"
# the same for each row, as its column is in quotes: no new contract may have it
CONSTANT = {"type": "expect", "expr": "\"id\" != 'x'", "level": "error"}
ITS = "ITS"  # stands for the id of what the change is of, as the pages give it
WHO = "Plän"  # a name with an accent, whose letters may come in two ways

Hand = Session  # another door than the console's pages: a terminal, a notebook


@pytest.fixture
def page(monkeypatch: pytest.MonkeyPatch) -> Iterator[Browser]:
    """A browser in a console, in acme, whose jobs run inline."""

    def opened(*args: Any, **fields: Any) -> Session:
        # the console's are opened in threads of its own, the test's hand in this one
        mine = threading.current_thread() is threading.main_thread()
        fields["opened_by"] = None if mine else "console"
        return Session(*args, **fields)

    monkeypatch.setattr(testing, "Session", opened)

    def session(level: str, environment: str | None = None) -> Any:
        return inline_session(level, environment=environment)

    routes = (*ROUTES, Route("POST", "make/{operation}", make, takes=("params",)))
    with session("acme"):
        pass
    with over_own_sessions(session, open_in=session, routes=routes) as browser:
        yield browser


def make(asked: Action) -> Report:
    """As a screen does it: what may wait long is started, and followed."""
    operation, params = asked.path["operation"], asked.given["params"]
    if BACKS[row_of(operation, params)].waits:
        given = {k: json.dumps(v) if k == "rules" else v for k, v in params.items()}
        return {"started": asked.start(operation, given, new_id()).id}
    return asked.do(operation, from_cli=False, **params)


@pytest.fixture
def hand(page: Browser) -> Iterator[Hand]:
    with inline_session("acme") as s:
        yield s


def change(page: Browser, call: str, /, **params: Any) -> str:
    """Make a change; the run that a page is told of, which can be taken back."""
    reply = page.post(f"{ACME}make/{call}", {"params": params})
    assert reply.status == 200, reply.text
    said = reply.json()
    if "started" in said:
        said = ended(page, said["started"])
        assert said["status"] == "success", said
    (made,) = said["runs_made"]
    assert (made["operation"], made["undoable"]) == (call, True)
    return made["run_id"]


def ended(page: Browser, started: str) -> dict[str, Any]:
    at = f"{ACME}started/{started}"
    return until(lambda: said if (said := page.get(at).json())["ended"] else None)


def undo(page: Browser, run_id: str, *more: str, of: str = ACME) -> dict[str, Any] | None:
    """Take it back; the error, when that is refused."""
    said = page.post(f"{of}changes/{run_id}/undo", {"with": list(more)} if more else {}).json()
    if "started" in said:
        said = ended(page, said["started"])
        said["error"] = next(iter(said["errors"]), None)
    assert not said.get("runs_made")  # an undo is no change
    return said.get("error")


def listed(page: Browser) -> list[tuple[str, bool]]:
    said = page.get(ACME + "changes").json()
    return [(one["operation"], one["undoable"]) for one in said["changes"]]


@dataclass(frozen=True)
class Kind:
    """A kind of change. `before`: makes what it is of. `make`: the change, an operation and its
    params. `state`: all there is to see of it. `since`: what another hand changes of it.
    `another`: puts another thing at its name. `first`: a change of the same, before it."""

    make: tuple[str, dict[str, Any]]
    state: Callable[[Hand], Any]
    before: Callable[[Hand], Any] = lambda s: None  # its id, for a param that is ITS
    since: Callable[[Hand], Any] | None = None
    another: Callable[[Hand], Any] | None = None
    first: tuple[str, dict[str, Any]] | None = None


def do(s: Hand, call: str, *first: dict[str, Any], **params: Any) -> dict[str, Any]:
    """The report of the last of some calls of one operation."""
    for one in first:
        ok(s.dispatch(call, **one))
    return dict(ok(s.dispatch(call, **params)).report)


def documents(s: Hand, *of: str) -> list[Any]:
    found = []
    for status in of or ("active", "archived", "trashed"):
        for one in s.read("docs.list", status=status).report["documents"]:
            shown = s.read("docs.show", doc=one["id"]).report
            kept = ("id", "title", "kind", "status", "text", "fields", "tags")
            found.append([shown[key] for key in kept])
    return sorted(found, key=str)


def there(s: Hand) -> list[Any]:
    """The documents that are not in the trash: one that was made goes there."""
    return documents(s, "active", "archived")


def own(s: Hand) -> list[Any]:
    """The tenant's own that are in lists: a copy that was made is archived."""
    return [row for row in documents(s, "active") if not row[0].startswith("personal:")]


def files(s: Hand) -> list[Any]:
    found = []
    for status in ("active", "archived", "trashed"):
        for one in s.read("docs.library_list", status=status).report["files"]:
            found.append([one[key] for key in ("id", "title", "status", "source", "tags")])
    return sorted(found, key=str)


def queries(s: Hand) -> list[Any]:
    names = [one["name"] for one in s.read("query.list").report["queries"]]
    shown = [s.read("query.show", name=name).report for name in names]
    return sorted([one["id"], one["name"], one["latest"], one["sql"]] for one in shown)


def views(s: Hand) -> Any:
    return s.read("artifacts.saved").report["views"]


def pins(s: Hand) -> list[Any]:
    shown = s.read("artifacts.pages").report["pins"]
    return [[one[key] for key in ("id", "page", "name", "own_name", "place")] for one in shown]


def opened(s: Hand) -> list[Any]:
    shown = s.read("artifacts.pages", by_day=True).report["recent"]
    return [[one[key] for key in ("page", "name", "at", "day")] for one in shown]


FAILED = "runs?status=failed"


def pinned(s: Hand, *pages: str) -> None:
    for page in pages:
        do(s, "artifacts.views", action="pin", page=page, title=page.title())


def presets(s: Hand) -> list[Any]:
    names = [one["name"] for one in s.read("runs.presets").report["presets"]]
    shown = [s.read("runs.preset_show", name=name).report for name in names]
    return sorted([[one[k] for k in ("id", "name", "operation", "params", "description")]
                   for one in shown], key=str)  # fmt: skip


def table(s: Hand) -> Any:
    shown = s.read("dataset.show", table=TABLE).report
    return shown["artifact_id"], shown["note"], (shown["contract"] or {}).get("rules")


def note(s: Hand, title: str = WHO, text: str = "one", **more: Any) -> str:
    return do(s, "docs.new", title=title, text=text, **more)["id"]


def query(s: Hand, *texts: str, name: str = "q") -> None:
    for at, sql in enumerate(texts):
        ok(s.dispatch("query.save", name=name, sql=sql, engine="sqlite", after=at or None))


def in_library(s: Hand, name: str = "a.txt", text: str = "one") -> str:
    path = toft_home().parent / name
    path.write_text(text, encoding="utf-8")
    return do(s, "docs.library_add", file=str(path))["id"]


def lake(s: Hand, note: str | None = None, rules: Any = None) -> None:
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake", alias="sales"))
    fresh_table(s)
    if note:
        do(s, "dataset.annotate", table=TABLE, note=note)
    if rules:
        do(s, "dataset.contract", table=TABLE, rules=rules, put_back=True)


def fresh_table(s: Hand) -> None:
    ok(s.dispatch("dataset.write", pa.table({"id": [1, 2]}), table=TABLE))


def renamed_away(operation: str, param: str, now: str, make: Callable[[Hand], Any]):
    """Another thing takes the name `now`, once the one of the change is called otherwise."""

    def another(s: Hand) -> None:
        do(s, operation, **{param: now, "to": "elsewhere"})
        make(s)

    return another


def another_table(s: Hand) -> None:
    do(s, "dataset.drop", table=TABLE)
    fresh_table(s)


SAVED = {"name": "q", "engine": "sqlite"}
P = {"name": "p", "operation": "docs.list"}


def preset(s: Hand, limit: int = 5, **more: Any) -> None:
    do(s, "runs.preset_save", **P, params={"limit": limit}, **more)


def preset_again(s: Hand) -> None:
    do(s, "artifacts.set_status", id="p", status="archived")
    preset(s, 9)


def pipelines(s: Hand) -> list[Any]:
    names = [one["name"] for one in s.read("pipeline.list").report["pipelines"]]
    shown = [s.read("pipeline.show", name=name).report for name in names]
    return sorted([one["id"], one["name"], one["latest"]] for one in shown)


def pipeline(s: Hand, table: str = "raw.orders") -> None:
    steps = [{"op": "lake", "args": {"table": table}}]
    do(s, "pipeline.save", document={"schema_version": 1, "name": "daily", "steps": steps})


DECISION = {"template": "decision"}


def templates(s: Hand) -> list[Any]:
    shown = s.read("docs.template_show", **DECISION).report
    return [shown["own"], shown["version"], shown["text"]]


def personals(make: Callable[[Hand], Any]) -> Callable[[Hand], None]:
    """What `make` makes is personal's, for a copy to be taken of it."""

    def before(_: Hand) -> None:
        with inline_session("personal") as personal:
            make(personal)

    return before


OVER = {"if_exists": "overwrite"}
KINDS: dict[str, Kind] = {
    "a copy of personal's query": Kind(
        ("tenant.use_here", {"name": "personal:q"}), queries,
        before=personals(lambda s: query(s, "select 1")),
        since=lambda s: query(s, "select 1", "select 2"),
        another=renamed_away("query.rename", "name", "q", lambda s: query(s, "select 1")),
    ),
    "a copy of personal's preset": Kind(
        ("tenant.use_here", {"name": "personal:p"}), presets,
        before=personals(preset),
        since=lambda s: preset(s, 9, **OVER),
        another=preset_again,
    ),
    "a copy of personal's document": Kind(
        ("tenant.use_here", {"name": f"personal:{WHO}"}), own,
        before=personals(note),
        since=lambda s: do(s, "docs.save", doc=WHO, text="Written in"),
        another=renamed_away("docs.rename", "doc", WHO, note),
    ),
    "a copy of personal's pipeline": Kind(
        ("tenant.use_here", {"name": "personal:daily"}), pipelines,
        before=personals(pipeline),
        since=lambda s: pipeline(s, "raw.items"),
    ),
    "a copy of personal's template": Kind(
        ("tenant.use_here", {"name": "personal:decision template"}), templates,
        before=personals(lambda s: do(s, "docs.template_save", **DECISION, text="## Why\n")),
        since=lambda s: do(s, "docs.template_save", **DECISION, text="## Mine\n"),
    ),
    "a query renamed": Kind(
        ("query.rename", {"name": "q", "to": "q2"}), queries,
        before=lambda s: query(s, "select 1"),
        since=lambda s: do(s, "query.rename", name="q2", to="third"),
        another=renamed_away("query.rename", "name", "q2", lambda s: query(s, "x", name="q2")),
        first=("query.rename", {"name": "o", "to": "q"}),
    ),
    "a new query": Kind(
        ("query.save", {**SAVED, "sql": "select 1", "after": 0}), queries,
        before=lambda s: query(s, "select 9", name="other"),
        since=lambda s: do(s, "query.save", **SAVED, sql="select 2", after=1),
        another=renamed_away("query.rename", "name", "q", lambda s: query(s, "select 1")),
    ),
    "a new text of a query": Kind(
        ("query.save", {**SAVED, "sql": "select 2"}), queries,
        before=lambda s: query(s, "select 1"),
        since=lambda s: do(s, "query.save", **SAVED, sql="select 3", after=2),
        another=renamed_away("query.rename", "name", "q", lambda s: query(s, "select 2")),
        first=("query.save", {**SAVED, "sql": "select 0"}),
    ),
    "an earlier text of a query": Kind(
        ("query.save", {**SAVED, "sql": "select 1", "after": 2}), queries,
        before=lambda s: query(s, "select 1", "select 2"),
        since=lambda s: do(s, "query.save", **SAVED, sql="select 3", after=1),
        another=renamed_away("query.rename", "name", "q", lambda s: query(s, "select 9")),
    ),
    "a new view": Kind(
        ("artifacts.views", {"action": "save", "name": WHO, "filter": {"type": "query"}}), views,
        since=lambda s: do(s, "artifacts.views", action="pin", name=WHO),
        another=lambda s: do(
            s, "artifacts.views", {"action": "delete", "name": WHO}, action="save", name=WHO,
            filter={"type": "scope"},
        ),
    ),
    "a view saved again": Kind(
        ("artifacts.views", {"action": "save", "name": WHO, "filter": {"type": "query"}}), views,
        before=lambda s: do(s, "artifacts.views", action="save", name=WHO, sort="name"),
        since=lambda s: do(s, "artifacts.views", action="save", name=WHO, filter={"tags": ["x"]}),
        another=lambda s: do(
            s, "artifacts.views", {"action": "delete", "name": WHO}, action="save", name=WHO,
            filter={"type": "scope"},
        ),
        first=("artifacts.views", {"action": "save", "name": WHO, "filter": {"tags": ["y"]}}),
    ),
    "a view deleted": Kind(
        ("artifacts.views", {"action": "delete", "name": WHO}), views,
        before=lambda s: do(
            s, "artifacts.views", {"action": "save", "name": WHO, "sort": "name"},
            action="pin", name=WHO,
        ),
        another=lambda s: do(s, "artifacts.views", action="save", name=WHO),
        first=("artifacts.views", {"action": "unpin", "name": WHO}),
    ),
    "a view pinned": Kind(
        ("artifacts.views", {"action": "pin", "name": WHO}), views,
        before=lambda s: do(s, "artifacts.views", action="save", name=WHO),
        since=lambda s: do(s, "artifacts.views", action="unpin", name=WHO),
        first=("artifacts.views", {"action": "save", "name": WHO, "filter": {"tags": ["y"]}}),
    ),
    "an artifact pinned": Kind(
        ("artifacts.views", {"action": "pin", "id": "x"}), pins,
        before=lambda s: ok(s.dispatch("storage.create", scope="x")),
        since=lambda s: do(s, "artifacts.views", action="unpin", id="x"),
        first=("artifacts.views", {"action": "pin", "page": "runs"}),
    ),
    "a page pinned": Kind(
        ("artifacts.views", {"action": "pin", "page": FAILED, "title": "Runs: Failed"}), pins,
        before=lambda s: pinned(s, "runs", "tasks"),
        since=lambda s: do(s, "artifacts.views", action="rename", page=FAILED, name="Broken"),
        first=("artifacts.views", {"action": "unpin", "page": "runs"}),
    ),
    "a pin taken off": Kind(
        ("artifacts.views", {"action": "unpin", "page": FAILED}), pins,
        before=lambda s: [
            pinned(s, "runs", FAILED, "tasks"),
            do(s, "artifacts.views", action="rename", page=FAILED, name="Broken"),
        ],
        since=lambda s: pinned(s, FAILED),
        first=("artifacts.views", {"action": "rename", "page": FAILED, "name": "Mine"}),
    ),
    "a thing's pin taken off by the address of its page": Kind(
        ("artifacts.views", {"action": "unpin", "page": "storage/scopes/x"}), pins,
        before=lambda s: [
            ok(s.dispatch("storage.create", scope="x")),
            do(s, "artifacts.views", action="pin", id="x"),
        ],
        since=lambda s: do(s, "artifacts.views", action="pin", id="x"),
        first=("artifacts.views", {"action": "pin", "page": "runs"}),
    ),
    "a pin with a name of its own": Kind(
        ("artifacts.views", {"action": "rename", "page": FAILED, "name": "Broken"}), pins,
        before=lambda s: pinned(s, FAILED),
        since=lambda s: do(s, "artifacts.views", action="rename", page=FAILED, name="Mine"),
        first=("artifacts.views", {"action": "pin", "page": "tasks"}),
    ),
    "a pin moved": Kind(
        ("artifacts.views", {"action": "move", "page": "tasks", "place": 1}), pins,
        before=lambda s: pinned(s, "runs", "lakes", "tasks"),
        since=lambda s: do(s, "artifacts.views", action="move", page="tasks", place=2),
        first=("artifacts.views", {"action": "move", "page": "tasks", "place": 2}),
    ),
    "Recent forgotten": Kind(
        ("artifacts.views", {"action": "forget"}), opened,
        before=lambda s: [
            do(s, "artifacts.visit", page=page, title=page.title()) for page in ("runs", FAILED)
        ],
    ),
    "a note": Kind(
        ("dataset.annotate", {"table": TABLE, "note": "Mine"}), table,
        before=lambda s: lake(s, note="Old"),
        since=lambda s: do(s, "dataset.annotate", table=TABLE, note="Theirs"),
        another=another_table,
        first=("dataset.annotate", {"table": TABLE, "note": "Older"}),
    ),
    "a contract": Kind(
        ("dataset.contract", {"table": TABLE, "rules": UNIQUE}), table,
        before=lambda s: lake(s, rules=NOT_NULL),
        since=lambda s: do(s, "dataset.contract", table=TABLE, clear=True),
        another=another_table,
        first=("dataset.contract", {"table": TABLE, "clear": True}),
    ),
    "a contract cleared": Kind(
        ("dataset.contract", {"table": TABLE, "clear": True}), table,
        before=lambda s: lake(s, rules=[*NOT_NULL, CONSTANT]),
        since=lambda s: do(s, "dataset.contract", table=TABLE, rules=UNIQUE),
        first=("dataset.contract", {"table": TABLE, "rules": UNIQUE}),
    ),
    "a new preset": Kind(
        ("runs.preset_save", {**P, "params": {"limit": 5}}), presets,
        since=lambda s: preset(s, 9, **OVER),
        another=preset_again,
    ),
    "a preset replaced": Kind(
        ("runs.preset_save", {**P, "params": {"limit": 5}, **OVER}), presets,
        before=lambda s: preset(s, 3, description="Three"),
        since=lambda s: preset(s, 9, **OVER),
        another=preset_again,
        first=("runs.preset_save", {**P, "params": {"limit": 4}, **OVER, "description": "Four"}),
    ),
    "a new document": Kind(
        ("docs.new", {"title": WHO, "text": "one"}), there,
        since=lambda s: do(s, "docs.draft", id=there(s)[0][0], text="two", base=1),
        another=renamed_away("docs.rename", "doc", WHO, note),
    ),
    "a document renamed": Kind(
        ("docs.rename", {"doc": "Old", "to": WHO}), documents,
        before=lambda s: note(s, "Old"),
        since=lambda s: do(s, "docs.rename", doc=WHO, to="Third"),
        another=renamed_away("docs.rename", "doc", WHO, note),
        first=("docs.set_kind", {"doc": "Old", "kind": "decision"}),
    ),
    "a document's kind": Kind(
        ("docs.set_kind", {"doc": WHO, "kind": "note"}), documents,
        before=lambda s: do(
            s, "docs.set_fields", doc=note(s, kind="decision"), fields={"status": "accepted"}
        ),
        since=lambda s: do(s, "docs.set_kind", doc=WHO, kind="idea"),
        another=renamed_away("docs.rename", "doc", WHO, note),
        first=("docs.set_fields", {"doc": WHO, "fields": {"status": "rejected"}}),
    ),
    "a document's field": Kind(
        ("docs.set_fields", {"doc": WHO, "fields": {"status": "accepted"}}), documents,
        before=lambda s: note(s, kind="decision"),
        since=lambda s: do(s, "docs.set_fields", doc=WHO, fields={"status": "rejected"}),
        another=renamed_away("docs.rename", "doc", WHO, lambda s: note(s, kind="decision")),
        first=("docs.set_fields", {"doc": WHO, "fields": {"status": "superseded"}}),
    ),
    "a document archived": Kind(
        ("docs.archive", {"doc": WHO}), documents, before=note,
        since=lambda s: do(s, "docs.unarchive", doc=WHO),
        first=("docs.rename", {"doc": "Old", "to": WHO}),
    ),
    "a document in lists again": Kind(
        ("docs.unarchive", {"doc": WHO}), documents,
        before=lambda s: do(s, "docs.archive", doc=note(s)),
        since=lambda s: do(s, "docs.archive", doc=WHO),
        first=("docs.archive", {"doc": WHO}),
    ),
    "a document in the trash": Kind(
        ("docs.delete", {"doc": WHO}), documents, before=note,
        since=lambda s: do(s, "docs.restore", doc=documents(s, "trashed")[0][0]),
        first=("docs.rename", {"doc": "Old", "to": WHO}),
    ),
    "a document restored": Kind(
        ("docs.restore", {"doc": ITS}), documents,
        before=lambda s: do(s, "docs.delete", doc=note(s))["id"],
        since=lambda s: do(s, "docs.save", doc=WHO, text="Written in since"),
        another=renamed_away("docs.rename", "doc", WHO, note),
        first=("docs.delete", {"doc": WHO}),
    ),
    "a version restored": Kind(
        ("docs.save", {"doc": WHO, "from_version": 1}), documents,
        before=lambda s: do(
            s, "docs.save", {"doc": note(s), "text": "two"}, doc=WHO, text="three"
        ),
        since=lambda s: do(s, "docs.save", doc=WHO, text="four"),
        another=renamed_away("docs.rename", "doc", WHO, note),
        first=("docs.save", {"doc": WHO, "from_version": 2}),
    ),
    "sections added": Kind(
        ("docs.add_sections", {"doc": WHO}), documents,
        before=lambda s: do(s, "docs.draft", id=note(s), text="Typed, not kept", base=1),
        since=lambda s: do(s, "docs.save", doc=WHO, text="four"),
        another=renamed_away("docs.rename", "doc", WHO, note),
        first=("docs.save", {"doc": WHO, "from_version": 1}),
    ),
    "a log of a day": Kind(
        ("docs.daily", {}), there,
        since=lambda s: do(s, "docs.save", doc=there(s)[0][0], text="- [ ] Later"),
    ),
    "the notes of a meeting": Kind(
        ("schedule.notes", {"entry": "Call"}), there,
        before=lambda s: do(s, "schedule.create", title="Call", day="2027-01-04", at="9:00"),
        since=lambda s: do(s, "docs.save", doc=there(s)[0][0], text="What we said"),
    ),
    "a file renamed": Kind(
        ("docs.library_rename", {"file": "a.txt", "to": WHO}), files, before=in_library,
        since=lambda s: do(s, "docs.library_rename", file=WHO, to="third"),
        first=("docs.library_set_source", {"file": "a.txt", "source": "x"}),
    ),
    "a file's source": Kind(
        ("docs.library_set_source", {"file": "a.txt", "source": "x"}), files, before=in_library,
        since=lambda s: do(s, "docs.library_set_source", file="a.txt", source="y"),
        first=("docs.library_set_source", {"file": "a.txt", "source": "z"}),
    ),
    "a file in the trash": Kind(
        ("docs.library_delete", {"file": "a.txt"}), files, before=in_library,
        since=lambda s: do(s, "docs.library_restore", file="a.txt"),
        first=("docs.library_rename", {"file": "b.txt", "to": "a.txt"}),
    ),
    "a file restored": Kind(
        ("docs.library_restore", {"file": ITS}), files,
        before=lambda s: do(s, "docs.library_delete", file=in_library(s))["id"],
        since=lambda s: note(s, text="See ![[a.txt]]"),
        first=("docs.library_delete", {"file": "a.txt"}),
    ),
}  # fmt: skip


def made(page: Browser, s: Hand, kind: Kind, spell: str = "NFC") -> str:
    """Make what it is of, then the change; its run. `spell`: how the letters of a name come, as
    macOS gives one with each accent apart (NFD)."""
    its = kind.before(s)
    return change(page, kind.make[0], **given(kind.make[1], its, spell))


def given(params: dict[str, Any], its: Any, spell: str = "NFC") -> dict[str, Any]:
    texts = {key: value for key, value in params.items() if isinstance(value, str)}
    named = {key: its if text == ITS else unicodedata.normalize(spell, text)
             for key, text in texts.items()}  # fmt: skip
    return params | named


@pytest.mark.parametrize("kind", KINDS)
def test_a_change_is_taken_back_once_and_the_undo_is_no_change(page, hand, kind):
    one = KINDS[kind]
    one.before(hand)
    was = one.state(hand)
    run = change(page, one.make[0], **given(one.make[1], _of(hand, one), "NFD"))
    assert one.state(hand) != was and listed(page) == [(one.make[0], True)]
    assert undo(page, run) is None
    assert one.state(hand) == was and listed(page) == []
    is_undone_before(page, run)


def is_undone_before(page: Browser, *runs: str, of: str = ACME) -> None:
    """The console says that it was, and does nothing: the page that asks may not know, as the
    answer to its first undo got lost."""
    one, *others = runs
    reply = page.post(f"{of}changes/{one}/undo", {"with": others} if others else {})
    assert (reply.status, reply.json()) == (200, {"undone_before": True, "warnings": []})


def _of(s: Hand, kind: Kind) -> str:
    """The id of the one thing there is."""
    return kind.state(s)[0][0] if ITS in kind.make[1].values() else ""


@pytest.mark.parametrize("kind", [name for name, one in KINDS.items() if one.since])
def test_what_was_changed_since_stays(page, hand, kind):
    one = KINDS[kind]
    run = made(page, hand, one)
    assert one.since is not None
    one.since(hand)
    refused_and_left(page, hand, one, run)


def again(operation: str, back: str, param: str, its: Callable[[Hand], str]) -> Any:
    """Another hand takes the change back, and makes it anew."""

    def since(s: Hand) -> None:
        id_ = its(s)
        for one in (back, operation):
            do(s, one, **{param: id_})

    return since


IN_TRASH = {
    "docs.delete": again(
        "docs.delete", "docs.restore", "doc", lambda s: documents(s, "trashed")[0][0]
    ),
    "docs.library_delete": again(
        "docs.library_delete", "docs.library_restore", "file", lambda s: files(s)[0][0]
    ),
}


@pytest.mark.parametrize("later", [0, 3600, -3600])  # as the clock has it
@pytest.mark.parametrize("archived", [False, True])  # on purpose, before it was deleted
@pytest.mark.parametrize("kind", ["a document in the trash", "a file in the trash"])
def test_what_another_hand_put_in_the_trash_again_stays_there(page, hand, kind, archived, later):
    """That is another deletion, in the same moment too. The one that the page made can be taken
    back for as long as it is the last."""
    one = KINDS[kind]
    operation, given_ = one.make
    with clock_at(datetime(2026, 12, 1, 9, tzinfo=UTC)) as clock:
        its = one.before(hand)
        if archived:
            put = "docs.archive" if operation == "docs.delete" else "artifacts.set_status"
            how = {"doc": its} if operation == "docs.delete" else {"id": its, "status": "archived"}
            do(hand, put, **how)
        was = one.state(hand)
        assert undo(page, change(page, operation, **given_)) is None and one.state(hand) == was
        run = change(page, operation, **given_)
        clock.move(seconds=later)
        if later:
            IN_TRASH[operation](hand)
            clock.move(seconds=-later)
        IN_TRASH[operation](hand)
        refused_and_left(page, hand, one, run)


BY_ID = ("a document's kind", "a document's field", "a version restored", "sections added")


@pytest.mark.parametrize("kind", [name for name, one in KINDS.items() if one.another])
def test_another_thing_of_its_name_is_not_touched(page, hand, kind):
    """A document is found by its id, so one that has another title since can be put right all the
    same, when that is not what was changed."""
    one = KINDS[kind]
    run = made(page, hand, one)
    assert one.another is not None
    ids = {row[0] for row in one.state(hand)} if kind in BY_ID else set()
    one.another(hand)
    if kind not in BY_ID:
        refused_and_left(page, hand, one, run)
        return
    others = [row for row in one.state(hand) if row[0] not in ids]
    now = [row for row in one.state(hand) if row[0] in ids]
    assert undo(page, run) is None
    assert [row for row in one.state(hand) if row[0] not in ids] == others != []
    assert [row for row in one.state(hand) if row[0] in ids] != now


def refused_and_left(page: Browser, s: Hand, kind: Kind, run: str) -> None:
    now = kind.state(s)
    error = undo(page, run)
    assert error is not None and error["code"] == "CHANGED_SINCE", error
    assert kind.state(s) == now


@pytest.mark.parametrize("kind", [name for name, one in KINDS.items() if one.first])
def test_two_changes_of_one_thing_are_taken_back_one_after_the_other(page, hand, kind):
    """An undo puts back what lets the one before it go on."""
    one = KINDS[kind]
    assert one.first is not None
    its = one.before(hand)
    if one.first[1].get("name") == "o":  # it had another name before
        do(hand, "query.rename", name="q", to="o")
    elif one.first[0] == "docs.rename" and one.first[1]["doc"] == "Old":
        do(hand, "docs.rename", doc=WHO, to="Old")
    elif one.first[1].get("file") == "b.txt":
        do(hand, "docs.library_rename", file="a.txt", to="b.txt")
    elif kind in ("a document in lists again", "a document restored", "a file restored"):
        do(hand, one.make[0], **given(one.make[1], its))  # so that it can be put away first
    was = one.state(hand)
    first = change(page, one.first[0], **given(one.first[1], its))
    between = one.state(hand)
    last = change(page, one.make[0], **given(one.make[1], its))
    assert undo(page, last) is None
    assert one.state(hand) == between
    assert undo(page, first) is None
    assert one.state(hand) == was and listed(page) == []


# -- what is not of one kind ----------------------------------------------------------------------


@pytest.fixture
def own_field(hand) -> str:
    """A decision whose field `outcome` its template has no more; its id."""
    save = {"template": "decision"}
    do(hand, "docs.template_save", **save, fields={"outcome": "kept|dropped"})
    id_ = note(hand, kind="decision")
    do(hand, "docs.set_fields", doc=WHO, fields={"status": "accepted"})
    do(hand, "docs.template_save", **save, drop=["outcome"])
    return id_


def fields(s: Hand) -> tuple[Any, ...]:
    (one,) = s.read("docs.list").report["documents"]
    now = s.read("docs.show", doc=one["id"]).report
    return now["kind"], dict(now["fields"]), dict(now["own_fields"])


def test_a_kind_is_taken_back_with_a_field_that_its_template_lost(page, hand, own_field):
    was = fields(hand)
    assert was == ("decision", {"status": "accepted"}, {"outcome": "kept"})
    run = change(page, "docs.set_kind", doc=own_field, kind="note")
    assert fields(hand) == ("note", {}, {})
    assert undo(page, run) is None
    assert fields(hand) == was


def test_a_kind_is_taken_back_with_the_text_it_had_and_not_its_template_as_it_is_now(page, hand):
    """An untouched document's text was made anew with its kind."""
    save = {"template": "note"}
    do(hand, "docs.template_save", **save, text="## One\n")
    id_ = do(hand, "docs.new", title=WHO)["id"]
    run = change(page, "docs.set_kind", doc=id_, kind="idea")
    do(hand, "docs.template_save", **save, text="## Two\n")
    assert undo(page, run) is None
    now = hand.read("docs.show", doc=id_).report
    assert (now["kind"], now["text"], now["version"]) == ("note", "## One\n", 3)


def test_a_field_that_was_cleared_comes_back_though_its_template_lost_it(page, hand, own_field):
    was = fields(hand)
    run = change(page, "docs.set_fields", doc=own_field, fields={"outcome": ""})
    assert fields(hand) == ("decision", {"status": "accepted"}, {})
    assert undo(page, run) is None
    assert fields(hand) == was


def test_every_kind_names_operations_and_params_there_are():
    infos = {info.name: info for info in operations()}
    for row, back in BACKS.items():
        operation, _, action = row.partition(" ")
        takes = get_type_hints(infos[operation].params_cls)
        assert {one for one in (back.given, back.only) if isinstance(one, str)} <= set(takes), row
        assert not action or action in get_args(takes["action"]), row


def test_what_changed_nothing_is_no_change(page, hand):
    note(hand)
    for operation, params in (
        ("docs.unarchive", {"doc": WHO}),
        ("docs.set_kind", {"doc": WHO, "kind": "note"}),
        ("docs.rename", {"doc": WHO, "to": WHO}),
    ):
        reply = page.post(f"{ACME}make/{operation}", {"params": params})
        assert "runs_made" not in reply.json(), reply.text
    assert listed(page) == []


def takes_dry_run(kind: Kind) -> bool:
    handler = changing.handler_of(kind.make[0], modules.MODULES)
    assert handler is not None
    return "dry_run" in {field.name for field in dataclasses.fields(handler.params_cls)}


@pytest.mark.parametrize("kind", [name for name, one in KINDS.items() if takes_dry_run(one)])
def test_a_dry_run_is_no_change(page, hand, kind):
    one = KINDS[kind]
    one.before(hand)
    params = given(one.make[1], _of(hand, one)) | {"dry_run": True}
    said = page.post(f"{ACME}make/{one.make[0]}", {"params": params}).json()
    if "started" in said:
        said = ended(page, said["started"])
        assert said["status"] == "success", said
    assert not said.get("runs_made") and "error" not in said, said
    assert listed(page) == []


def test_several_runs_of_one_act_go_back_together_or_none_does(page, hand):
    texts = [change(page, "docs.new", title=title, text="x") for title in ("A", "B", "C")]
    do(hand, "docs.save", doc="A", text="Written in")
    error = undo(page, texts[2], *texts[:2])  # the one that can't go is the last to be looked at
    assert error is not None and error["code"] == "CHANGED_SINCE"
    assert len(there(hand)) == 3
    assert undo(page, texts[2], texts[1]) is None
    assert [row[1] for row in there(hand)] == ["A"]
    assert listed(page) == [("docs.new", True)]  # nothing says yet that it can't
    is_undone_before(page, texts[2], texts[1])


def test_the_runs_of_one_act_that_were_not_taken_back_yet_go_without_the_others(page, hand):
    """The answer that said which of them went back may be lost."""
    texts = [change(page, "docs.new", title=title, text="x") for title in ("A", "B", "C")]
    assert undo(page, texts[2]) is None
    assert undo(page, texts[2], texts[1]) is None
    assert [row[1] for row in there(hand)] == ["A"]


def typed(s: Hand, of: str) -> tuple[Any, ...]:
    """The edit of a query that waits to be saved, and the revision it began from."""
    now = s.read("query.typed", of=of).report
    return now["sql"], now["after"]


def own_queries(s: Hand) -> list[Any]:
    return [row for row in queries(s) if not row[0].startswith("personal:")]


def its_id(s: Hand, name: str = "q") -> str:
    return s.read("query.show", name=name).report["id"]


@pytest.mark.parametrize("new", ["select 2", "select 1"], ids=["a new text", "an earlier text"])
@pytest.mark.parametrize("typed_by", ["the page that saved", "another tab"])
def test_an_edit_of_a_query_that_waits_stays_when_a_save_is_taken_back(page, hand, new, typed_by):
    """The save took the draft it was typed as. What was typed since is another one, which no undo
    takes, saves or throws away."""
    query(hand, "select 1", *(["select 3"] if new == "select 1" else []))
    [[of, _, before, _]] = queries(hand)
    page_of = {"writer": "page one", "number": 1}
    do(hand, "query.draft", of=of, sql=new, after=before, **page_of)
    run = change(page, "query.save", **SAVED, sql=new, after=before, of=of,
                 **page_of | {"number": 2})  # fmt: skip
    [[_, _, after, _]] = queries(hand)
    assert after != before
    assert typed(hand, of)[0] is None
    who = {"writer": "page one", "number": 3} if typed_by == "the page that saved" else {
        "writer": "page two", "number": 1}  # fmt: skip
    do(hand, "query.draft", of=of, sql="select 'typed", after=after, **who)
    assert undo(page, run) is None
    assert [row[2] for row in queries(hand)] == [before]
    assert typed(hand, of) == ("select 'typed", after)
    # and it goes on: the next text of its page is kept, and can be saved over the latest there is
    do(hand, "query.draft", of=of, sql="select 4", after=after, **who | {"number": 9})
    assert typed(hand, of)[0] == "select 4"
    do(hand, "query.save", **SAVED, sql="select 4", after=before, of=of, **who | {"number": 10})
    assert typed(hand, of)[0] is None


@pytest.mark.parametrize("made", ["saved", "copied from personal"])
def test_a_new_query_with_an_edit_that_waits_is_not_archived(page, hand, made):
    """Its page would go from under who types in it, in whichever tab that is."""
    if made == "saved":
        run = change(page, "query.save", **SAVED, sql="select 1", after=0)
    else:
        personals(lambda s: query(s, "select 1"))(hand)
        run = change(page, "tenant.use_here", name="personal:q")
    of = its_id(hand)
    do(hand, "query.draft", of=of, sql="select 2")
    error = undo(page, run)
    assert error is not None and error["code"] == "CHANGED_SINCE", error
    assert "an edit of it was typed since" in error["message"]
    assert [len(own_queries(hand)), typed(hand, of)[0]] == [1, "select 2"]
    do(hand, "query.draft", of=of, discard=True, base=1)
    assert undo(page, run) is None
    assert own_queries(hand) == []


def test_a_title_that_was_taken_over_and_a_file_that_was_moved_have_no_undo(page, hand):
    in_library(hand)
    in_library(hand, "b.txt", "two")
    note(hand, text="See ![[b.txt]]")
    do(hand, "docs.library_delete", file="b.txt")
    params = {"file": "a.txt", "to": "b.txt", "take_over": True}
    said = page.post(f"{ACME}make/docs.library_rename", {"params": params}).json()
    assert [one["undoable"] for one in said["runs_made"]] == [False], said
    path = toft_home().parent / "c.txt"
    path.write_text("three", encoding="utf-8")
    params = {"file": str(path), "mode": "move"}
    said = page.post(f"{ACME}make/docs.library_add", {"params": params}).json()
    assert [one["undoable"] for one in said["runs_made"]] == [False], said
    assert listed(page) == [("docs.library_add", False), ("docs.library_rename", False)]


def test_a_file_that_was_added_goes_back_unless_a_document_shows_it(page, hand):
    path = toft_home().parent / "c.txt"
    path.write_text("three", encoding="utf-8")
    run = change(page, "docs.library_add", file=str(path))
    doc = note(hand, text="See ![[c.txt]]")
    error = undo(page, run)
    assert error is not None and "a document shows it" in error["message"]
    do(hand, "docs.delete", doc=doc)
    assert undo(page, run) is None
    assert [row[2] for row in files(hand)] == ["trashed"]


TENANTS = "/api/tenants/"


@pytest.mark.parametrize("act", ["archive", "unarchive"])
def test_a_tenant_goes_back_by_the_one_it_was_and_as_it_was(page, act):
    def tenant(name: str = "beta") -> Any:
        with TenantCommands() as commands:
            shown = commands.read("tenant.show", name=name)
        return shown.report.get("status")

    def made(which: str) -> str:
        (made,) = page.post(f"{TENANTS}beta/{which}", {}).json()["runs_made"]
        assert made["undoable"], made
        return made["run_id"]

    with TenantCommands() as commands:
        ok(commands.dispatch("tenant.create", name="beta"))
    if act == "unarchive":
        made("archive")
    was = tenant()
    run = made(act)
    assert tenant() != was and undo(page, run, of=TENANTS) is None and tenant() == was
    is_undone_before(page, run, of=TENANTS)
    run = made(act)
    opposite = "unarchive" if act == "archive" else "archive"
    time.sleep(1.1)  # when it was archived is kept to the second
    with TenantCommands() as commands:
        for one in (opposite, act):  # another hand took it back, and made it anew
            ok(commands.dispatch(f"tenant.{one}", name="beta"))
    now = tenant()
    error = undo(page, run, of=TENANTS)
    if act == "archive":  # at another time
        assert error is not None and error["code"] == "CHANGED_SINCE"
        assert tenant() == now
    error = undo(page, new_id(), of=TENANTS)
    assert error is not None and error["code"] == "CHANGE_NOT_FOUND"


@pytest.mark.parametrize("later", [0, 3600, -3600])  # as the clock has it
def test_a_tenant_that_another_hand_archived_again_stays_archived(page, later):
    """In the same moment too, and however the clock was put meanwhile."""
    with clock_at(datetime(2026, 12, 1, 9, tzinfo=UTC)) as clock, TenantCommands() as commands:
        ok(commands.dispatch("tenant.create", name="beta"))
        (made,) = page.post(f"{TENANTS}beta/archive", {}).json()["runs_made"]
        for seconds in (later, -later) if later else (0,):
            clock.move(seconds=seconds)
            ok(commands.dispatch("tenant.unarchive", name="beta"))
            ok(commands.dispatch("tenant.archive", name="beta"))
        error = undo(page, made["run_id"], of=TENANTS)
        assert error is not None and error["code"] == "CHANGED_SINCE"
        assert commands.read("tenant.show", name="beta").report["status"] == "archived"


def test_a_swap_of_two_colours_goes_back_until_another_tenant_takes_part(page):
    """One change, whichever of the two it was asked of, with one undo. Another tenant that got
    either colour since keeps it: an undo changes no more than its change did."""
    names = ("beta", "cobalt", "dune")
    with TenantCommands() as commands:
        for name in names:
            ok(commands.dispatch("tenant.create", name=name))

    def colours() -> dict[str, str]:
        with TenantCommands() as commands:
            listed = commands.read("tenant.list").report["tenants"]
        return {t["name"]: t["colour"] for t in listed if not t["personal"]}

    def pick(name: str, colour: str) -> str:
        said = page.post(f"{TENANTS}{name}/colour", {"colour": colour}).json()
        (made,) = said["runs_made"]
        assert made["undoable"] and made["level"] is None, made
        return made["run_id"]

    def refused(run: str, why: str) -> None:
        now = colours()
        error = undo(page, run, of=TENANTS)
        assert error is not None and error["code"] == "CHANGED_SINCE" and colours() == now, error
        assert why in error["message"] and "who has" not in error["message"], error

    was = colours()
    assert was == {"acme": "blue", "beta": "brown", "cobalt": "teal", "dune": "pink"}
    first = pick("acme", "brown")
    assert colours() == was | {"acme": "brown", "beta": "blue"}
    assert undo(page, first, of=TENANTS) is None and colours() == was
    first, second = pick("acme", "brown"), pick("beta", "teal")  # it was blue by then
    assert colours() == {"acme": "brown", "beta": "teal", "cobalt": "blue", "dune": "pink"}
    refused(first, "another tenant got blue since")  # cobalt took part
    assert undo(page, second, of=TENANTS) is None  # and once that is undone, it can be again
    assert undo(page, first, of=TENANTS) is None and colours() == was

    left = pick("acme", "brown")
    with TenantCommands() as commands:  # it moved on itself, and brown is nobody's now
        ok(commands.dispatch("tenant.set_colour", name="acme", colour="slate"))
    refused(left, "its colour was changed since")
    with TenantCommands() as commands:
        ok(commands.dispatch("tenant.set_colour", name="acme", colour="brown"))
        ok(commands.dispatch("tenant.set_colour", name="beta", colour="wine"))
    refused(left, "a tenant that had blue got another colour since")
    with TenantCommands() as commands:
        ok(commands.dispatch("tenant.set_colour", name="beta", colour="blue"))
    assert undo(page, left, of=TENANTS) is None and colours() == was

    free = pick("acme", "olive")  # which nobody had, so blue is free
    with TenantCommands() as commands:
        made = commands.dispatch("tenant.create", name="ember")
        assert made.report["colour"] == "blue"
    refused(free, "another tenant got blue since")
    same = page.post(f"{TENANTS}acme/colour", {"colour": "olive"}).json()
    assert same["changed"] is False and "runs_made" not in same


def test_a_swap_goes_back_with_the_same_tenant_when_several_have_the_colour(page):
    """There are more tenants than colours. Without the name of the other one, the undo would
    swap with the first that has it. That name stands in no history but the other one's own."""
    more = [f"maker-{at}" for at in range(8)]  # maker-7 is blue, as acme is
    with TenantCommands() as commands:
        for name in more:
            ok(commands.dispatch("tenant.create", name=name))

    def colours() -> list[tuple[str, str]]:
        with TenantCommands() as commands:
            listed = commands.read("tenant.list").report["tenants"]
        return [(t["name"], t["colour"]) for t in listed]

    was = colours()
    assert [name for name, colour in was if colour == "blue"] == ["acme", "maker-7"]
    said = page.post(f"{TENANTS}maker-7/colour", {"colour": "wine"}).json()
    # acme is the first that is blue now
    assert said["swapped_with"] == "maker-4" and colours() != was
    assert undo(page, said["runs_made"][0]["run_id"], of=TENANTS) is None and colours() == was
    held = [p for p in (toft_home() / "tenants/maker-7").rglob("*") if p.is_file()]
    assert [p for p in held if b"tenant.set_colour" in p.read_bytes()]
    others = [name.encode() for name, _ in was if name.startswith("maker-") and name != "maker-7"]
    assert not [p.name for p in held if any(name in p.read_bytes() for name in others)]


# -- what this toft can't put back ----------------------------------------------------------------


def later(catalog: str, sql: str, *values: Any) -> None:
    """Write in a catalog of acme's what only a later toft would write there."""
    at = "tenants.sqlite" if catalog == "tenants" else f"tenants/acme/catalogs/{catalog}.sqlite"
    with closing(sqlite3.connect(toft_home() / at)) as con, con:
        assert con.execute(sql, values).rowcount == 1


def later_view(s: Hand, column: str, value: str) -> None:
    do(s, "artifacts.views", action="save", name=WHO, sort="name")
    later("artifacts", f"UPDATE views SET {column} = ?", value)


def later_preset(s: Hand, column: str, value: str) -> None:
    preset(s, 3)
    later("runs", f"UPDATE presets SET {column} = ?", value)


def later_contract(s: Hand) -> None:
    lake(s, rules=NOT_NULL)
    later("dataset", "UPDATE entries SET rules_json = replace(rules_json, 'not_null', 'later')")


def later_document(s: Hand, column: str, value: str) -> str:
    its = note(s, kind="decision")
    later("artifacts", f"UPDATE artifacts SET {column} = ? WHERE type = 'document'", value)
    return its


SAVE_VIEW = ("artifacts.views", {"action": "save", "name": WHO, "filter": {"type": "query"}})
SAVE_PRESET = ("runs.preset_save", {**P, "params": {"limit": 5}, **OVER})
OF_A_LATER_TOFT: dict[str, tuple[Callable[[Hand], Any], tuple[str, dict[str, Any]]]] = {
    "a view's filter": (lambda s: later_view(s, "filter", '{"later": 1}'), SAVE_VIEW),
    "a view's columns": (lambda s: later_view(s, "columns", '["later"]'), SAVE_VIEW),
    "a view's sort": (
        lambda s: later_view(s, "sort", "later"),
        ("artifacts.views", {"action": "delete", "name": WHO}),
    ),
    "a preset's operation": (
        lambda s: later_preset(s, "operation", "docs.later"), SAVE_PRESET,
    ),
    "a preset's param": (lambda s: later_preset(s, "params_json", '{"later": 1}'), SAVE_PRESET),
    "a preset's value": (
        lambda s: later_preset(s, "params_json", '{"status": "later"}'), SAVE_PRESET,
    ),
    "a contract": (later_contract, ("dataset.contract", {"table": TABLE, "rules": UNIQUE})),
    "a contract cleared": (later_contract, ("dataset.contract", {"table": TABLE, "clear": True})),
    "a document's kind": (
        lambda s: later_document(s, "kind", "later"),
        ("docs.set_kind", {"doc": ITS, "kind": "idea"}),
    ),
    "a document's title": (
        lambda s: later_document(s, "name", "long " * 50),
        ("docs.rename", {"doc": ITS, "to": "Short"}),
    ),
}  # fmt: skip


@pytest.mark.parametrize("what", OF_A_LATER_TOFT)
def test_what_only_a_later_toft_knows_is_not_said_to_come_back(page, hand, what):
    """The undo would be refused, or put something else there and call it undone."""
    before, (call, params) = OF_A_LATER_TOFT[what]
    its = before(hand)
    said = page.post(f"{ACME}make/{call}", {"params": given(params, its)}).json()
    if "started" in said:
        said = ended(page, said["started"])
    (made,) = said["runs_made"]
    assert (made["operation"], made["undoable"]) == (call, False)
    assert listed(page) == [(call, False)]
    assert not page.get(f"{ACME}runs/{made['run_id']}").json()["undo"]
    error = undo(page, made["run_id"])
    assert error is not None and error["code"] == "CHANGE_NOT_FOUND"


def test_a_colour_that_only_a_later_toft_has_is_not_said_to_come_back(page):
    with TenantCommands() as commands:
        ok(commands.dispatch("tenant.create", name="beta"))
    later("tenants", "UPDATE tenants SET colour = 'gold' WHERE name = 'acme'")
    (made,) = page.post(f"{TENANTS}acme/colour", {"colour": "brown"}).json()["runs_made"]
    assert not made["undoable"]
    # they swapped, so beta has it now
    (made,) = page.post(f"{TENANTS}beta/colour", {"colour": "teal"}).json()["runs_made"]
    assert not made["undoable"]
    (made,) = page.post(f"{TENANTS}beta/colour", {"colour": "pink"}).json()["runs_made"]
    assert made["undoable"] and undo(page, made["run_id"], of=TENANTS) is None


def test_a_view_with_a_filter_of_a_later_toft_is_pinned_and_unpinned_again(page, hand):
    """That says nothing of its filter, which stays as it is."""
    later_view(hand, "filter", '{"later": 1}')
    was = views(hand)
    run = change(page, "artifacts.views", action="pin", name=WHO)
    assert views(hand) != was
    assert undo(page, run) is None and views(hand) == was


def test_a_change_is_not_taken_back_in_another_level_than_its_own(page, hand):
    with TenantCommands() as commands:
        ok(commands.dispatch("tenant.create", name="beta"))
    run = change(page, "artifacts.views", action="save", name=WHO)
    with inline_session("beta") as beta:  # which has one that looks the same
        do(beta, "artifacts.views", action="save", name=WHO)
        error = undo(page, run, of="/api/levels/beta/")
        assert error is not None and error["code"] == "CHANGE_NOT_FOUND"
        assert len(views(beta)) == 1
    assert len(views(hand)) == 1 and undo(page, run) is None and views(hand) == []


@pytest.mark.parametrize("kind", [name for name in KINDS if name.startswith("a copy of")])
def test_a_copy_that_was_archived_since_is_left_so(page, hand, kind):
    run = made(page, hand, KINDS[kind])
    (copy,) = page.get(f"{ACME}runs/{run}").json()["artifacts"]
    do(hand, "artifacts.set_status", id=copy["id"], status="archived")
    refused_and_left(page, hand, KINDS[kind], run)


def test_a_backup_that_was_just_made_is_deleted_again(page, hand):
    secret = {"passphrase": "marker-of-a-passphrase"}
    began = page.post(f"{ACME}make/backup.create", {"params": {**secret, "dry_run": True}}).json()
    said = ended(page, began["started"])
    assert (said["status"], said.get("runs_made") or []) == ("success", []) and listed(page) == []
    run = change(page, "backup.create", **secret)
    assert len(hand.read("backup.list").report["backups"]) == 1
    assert undo(page, run) is None
    assert hand.read("backup.list").report["backups"] == [] and listed(page) == []
    is_undone_before(page, run)


def test_an_undo_that_takes_long_and_is_asked_for_twice_is_one(page, hand, monkeypatch):
    """The answer that said it was started got lost, and the reader pressed again."""
    run = change(page, "backup.create", passphrase="marker-of-a-passphrase")
    go, made = threading.Event(), page.console.backs.call

    def slow(level: str | None, operation: str, *more: Any) -> Any:
        assert go.wait(20)
        return made(level, operation, *more)

    monkeypatch.setattr(page.console.backs, "call", slow)
    asked = [page.post(f"{ACME}changes/{run}/undo", {}).json()["started"] for _ in range(2)]
    go.set()
    assert asked[0] == asked[1] and ended(page, asked[0])["status"] == "success"
    assert hand.read("backup.list").report["backups"] == []


def test_an_undo_of_one_pin_says_nothing_of_another(page, hand):
    """Each is there or not: that must not make two of them one."""
    one = change(page, "artifacts.views", action="pin", page="runs")
    other = change(page, "artifacts.views", action="pin", page="tasks")
    assert undo(page, other) is None
    do(hand, "artifacts.views", action="unpin", page="runs")
    assert pins(hand) == []
    error = undo(page, one)
    assert error is not None and error["code"] == "CHANGED_SINCE"
    assert "the pins were changed since" in error["message"]


def test_a_pin_goes_back_whatever_was_pinned_since(page, hand):
    run = change(page, "artifacts.views", action="pin", page="runs")
    pinned(hand, "tasks", "lakes")
    assert undo(page, run) is None
    assert [one[1] for one in pins(hand)] == ["tasks", "lakes"]


def test_a_pin_is_told_by_what_its_address_is_of(page, hand):
    """The address of a thing's page, and the thing: pinned by one it is pinned by the other."""
    doc = note(hand)
    change(page, "artifacts.views", action="pin", id=doc)
    said = page.post(f"{ACME}pages/pin", {"page": f"documents/{doc}"})
    assert said.status == 200 and "runs_made" not in said.json()
    run = change(page, "artifacts.views", action="unpin", page=f"documents/{doc}")
    assert pins(hand) == [] and undo(page, run) is None
    assert [one[0] for one in pins(hand)] == [doc]


def test_the_pin_of_what_is_gone_for_good_is_not_taken_back(page, hand):
    doc = note(hand)
    do(hand, "artifacts.views", action="pin", id=doc)
    later("artifacts", "DELETE FROM artifacts WHERE id = ?", doc)
    asked = {"params": {"action": "unpin", "id": doc}}
    (made,) = page.post(f"{ACME}make/artifacts.views", asked).json()["runs_made"]
    assert pins(hand) == [] and not made["undoable"]


def test_what_was_forgotten_comes_back_whatever_was_seen_since(page, hand):
    """One opens pages all the time: what was opened since stays in front, and keeps nothing from
    coming back. Neither does a second forget, which has an undo of its own."""
    with clock_at(datetime(2027, 1, 4, 9).astimezone()) as clock:
        for at in ("runs", "tasks"):
            do(hand, "artifacts.visit", page=at)
        (was_tasks, was_runs), run = opened(hand), ""
        for _ in range(2):
            clock.move(minutes=1)
            before, run = run, change(page, "artifacts.views", action="forget")
            assert opened(hand) == []
            do(hand, "artifacts.visit", page="tasks")
        now = opened(hand)
        assert undo(page, run) is None
        assert undo(page, before) is None
        assert opened(hand) == [*now, was_runs] and was_tasks not in now
    assert listed(page) == []


def test_a_forget_of_nothing_is_no_change(page, hand):
    said = page.post(f"{ACME}make/artifacts.views", {"params": {"action": "forget"}}).json()
    assert not said.get("runs_made") and listed(page) == []


def test_what_is_kept_is_dropped_after_its_hour_by_the_next_request(page, hand, monkeypatch):
    """Of what was forgotten nothing is left in the console either, though nobody changes more."""
    do(hand, "artifacts.visit", page="runs")
    run = change(page, "artifacts.views", action="forget")
    backs_of = page.console.backs
    began = backs_of._now()
    monkeypatch.setattr(backs_of, "_now", lambda: began + backs.KEPT_S + 1)
    assert run in backs_of._kept
    page.get(f"{ACME}pages")
    assert run not in backs_of._kept
    assert (undo(page, run) or {})["code"] == "CHANGE_NOT_FOUND" and opened(hand) == []


@pytest.mark.parametrize("name", ["the pins", "the place of x", "Recent"])
def test_a_view_may_have_any_name(page, hand, name):
    run = change(page, "artifacts.views", action="save", name=name, sort="name")
    assert undo(page, run) is None and views(hand) == []


def test_it_is_kept_for_an_hour_in_one_console_and_never_more_than_so_many(monkeypatch):
    now = [0.0]
    kept = Backs(modules.MODULES, lambda: now[0])
    things = {"doc": "one"}

    class Fake:
        run_id = "R1"
        status = backs.ENDED_WELL[0]
        report = {"name": "v"}

    def read(operation: str, **params: Any) -> Any:
        shows = {"filter": things["doc"], "columns": [], "sort": None}
        views = [{"name": "v", "pinned": False, "valid": True, **shows}]
        return {"views": views}

    def make() -> Any:
        things["doc"] += "+"
        return Fake

    kept.call("acme", "artifacts.views", {"action": "save", "name": "v"}, read, make)
    assert kept.can("R1") and not kept.can("R2")
    now[0] = backs.KEPT_S - 1
    assert kept.can("R1")
    now[0] = backs.KEPT_S + 1
    assert not kept.can("R1")
    now[0] = 0.0
    monkeypatch.setattr(backs, "KEPT_MOST", 3)
    for at in range(5):
        Fake.run_id = f"R{at}"
        kept.call("acme", "artifacts.views", {"action": "save", "name": "v"}, read, make)
    assert [kept.can(f"R{at}") for at in range(5)] == [False, False, True, True, True]


def test_a_console_that_starts_anew_says_that_it_can_not_undo_what_no_module_keeps(page, hand):
    run = change(page, "docs.new", title=WHO, text="one")
    page.console.backs._kept.clear()
    assert listed(page) == [("docs.new", False)]
    error = undo(page, run)
    assert error is not None and error["code"] == "CHANGE_NOT_FOUND"
    assert "while the console runs" in error["message"] and len(there(hand)) == 1


def test_a_thing_that_can_not_be_read_is_said_and_nothing_is_changed(page, hand, monkeypatch):
    run = change(page, "docs.new", title=WHO, text="one")

    def busy(*_: Any, **__: Any) -> Any:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "locked", "Close it.")

    monkeypatch.setitem(BACKS, "docs.new", dataclasses.replace(BACKS["docs.new"], find=busy))
    error = undo(page, run)
    assert error is not None and error["code"] == "CATALOG_BUSY" and len(there(hand)) == 1


def test_a_file_goes_back_once_its_link_is_out_of_the_text_kept_as_a_version_or_not(page, hand):
    """As files that were dropped into a text do, whose page takes the links out first."""
    doc = note(hand, text="x")
    path = toft_home().parent / "c.txt"
    path.write_text("three", encoding="utf-8")
    run = change(page, "docs.library_add", file=str(path))
    edit = hand.read("docs.show", doc=doc).report["edit"]
    do(hand, "docs.draft", id=doc, text="x ![[c.txt]]", base=edit)
    do(hand, "docs.save", doc=doc)
    error = undo(page, run)
    assert error is not None and "a document shows it" in error["message"]
    now = hand.read("docs.show", doc=doc).report["edit"]
    do(hand, "docs.draft", id=doc, text="x", base=now)
    assert undo(page, run) is None
