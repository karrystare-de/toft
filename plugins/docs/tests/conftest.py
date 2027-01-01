"""The docs plugin's fixtures: an inline session in tenant t (`s`), one in personal beside it
(`personal`), the CLI on tenant acme (`cli`), and what the tests share to make a document and to
check a result."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from time import time_ns
from typing import Any

import pytest

import toft_docs
from toft.contracts import ExecutionResult, Issue, Status
from toft.core import ids
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.session import Session
from toft.testing import TenantCli, inline_session, tenant_cli
from toft_docs import clock


@dataclass(frozen=True, kw_only=True)
class CallParams(Params):
    op: str = field(metadata={"help": "Operation."})
    args: dict[str, Any] = field(
        default_factory=dict, metadata={"help": "Its params.", "unrecorded": True}
    )


class Call(Handler):
    """Another module's operation, which calls `op`: with params that only a module may give."""

    name, module, params_cls, safety_tier = "maker.call", "maker", CallParams, "S1"

    def on_handle(self, request: Request[CallParams]) -> Outcome:
        done = self.context.dispatch(request.params.op, **request.params.args)
        return Outcome(report=done.report, warnings=done.warnings)


def ids_of_a_process_ahead(monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """From now on ids are those of a process whose clock is an hour ahead; once what this gives is
    called, those of another, with the real time. So the ids that were made first sort last."""
    hour = timedelta(hours=1) // timedelta(milliseconds=1)
    monkeypatch.setattr(ids, "_last", (time_ns() // 1_000_000 + hour) << 80)
    return lambda: monkeypatch.setattr(ids, "_last", 0)


MODULES = (toft_docs.MODULE,)
TEMPLATES_KEPT = (
    "template_versions", "own_fields", "still_right", "question_ticks", "kept_changes",
)  # fmt: skip
MAKER = ModuleSpec("maker", ModuleConfig, (Call,))
MONDAY, FRIDAY = date(2026, 12, 14), date(2026, 12, 11)
TEXT = "## Problem\n\nThe reload takes 3 h 40 min.\n"
QUESTIONS = """## Context

The reload takes 3 h 40 min.

## Open questions

- [ ] Who owns the vault entry?
  Ana, or Bo.
- [x] Which reader?
- [ ] @ana: how long is a watermark kept?
"""


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=MODULES) as session:
        yield session


@pytest.fixture
def personal(s) -> Iterator[Session]:
    """A personal session beside `s` (tenant t, which made personal with it)."""
    with inline_session("personal", modules=MODULES) as session:
        yield session


@pytest.fixture
def cli(capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` on tenant acme, with this plugin (`toft.testing.tenant_cli`)."""
    return tenant_cli(capsys, monkeypatch, *MODULES)


@pytest.fixture
def on(monkeypatch) -> Callable[..., None]:
    """`on(day, at)`: it is that day from now on, and that time (noon), on this computer's clock.
    Monday 14 December 2026 to begin with."""

    def move(day: date, at: time = time(12)) -> None:
        moment = datetime.combine(day, at).astimezone(UTC)
        monkeypatch.setattr(clock, "now", lambda: moment)

    move(MONDAY)
    return move


@pytest.fixture
def maker(s) -> Iterator[Callable[..., ExecutionResult]]:
    """`maker(op, **args)`: the call as another module makes it, in the level of `s`."""
    with inline_session(modules=(*MODULES, MAKER)) as session:
        yield lambda op, **args: session.dispatch("maker.call", op=op, args=args)


def ok(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call that succeeded, with no warning."""
    assert result.status is Status.SUCCESS, result.errors
    assert result.warnings == (), result.warnings
    return dict(result.report)


def not_kept(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call whose text came late, which a warning says, not only the report."""
    assert result.status is Status.SUCCESS, result.errors
    assert [w.code for w in result.warnings] == ["TEXT_NOT_KEPT"] and result.warnings[0].hint
    assert result.report["kept"] is False
    return dict(result.report)


def refused(result: ExecutionResult, code: str) -> Issue:
    """The one error of a call that failed with `code`, which says how to fix it."""
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code], result.errors
    assert result.errors[0].hint, result.errors[0]
    return result.errors[0]


def new(s: Session, title: str = "Extract by SCN", text: str | None = TEXT, **params: Any) -> str:
    """Make a document; its id."""
    return ok(s.dispatch("docs.new", title=title, text=text, **params))["id"]


def daily(s: Session) -> dict[str, Any]:
    """Open today's daily log."""
    return ok(s.dispatch("docs.daily"))


def days(s: Session, day: str = "today", **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("docs.daily_days", day=day, **params))


def show(s: Session, doc: str, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("docs.show", doc=doc, **params))


def titles(result: ExecutionResult) -> list[str]:
    """What a list found, in order."""
    return [row["title"] for row in ok(result)["documents"]]


def index_before(con: sqlite3.Connection) -> None:
    """Give the docs catalog the search index that it had before one found a word without its
    marks (`WITHOUT_MARKS`)."""
    con.execute("DROP TABLE documents_words")
    con.execute("DROP TABLE documents_marks")
    con.execute("DROP VIEW last_words")
    con.execute(
        "CREATE VIRTUAL TABLE documents_search USING fts5(text, content = 'last_texts',"
        " content_rowid = 'num', tokenize = 'unicode61 remove_diacritics 2')"
    )
    con.execute("INSERT INTO documents_search (documents_search) VALUES ('rebuild')")
    con.execute("DROP TABLE places")  # a later migration made it
    for table in TEMPLATES_KEPT:  # and these
        con.execute(f"DROP TABLE {table}")
    con.execute("ALTER TABLE designs DROP COLUMN template_version")
    con.execute("ALTER TABLE design_changes DROP COLUMN came")


def catalog_file(level: str = "t", module: str = "docs") -> Path:
    return toft_home() / "tenants" / level / "catalogs" / f"{module}.sqlite"


def rows(sql: str, *args: Any, level: str = "t", module: str = "docs") -> list[tuple[Any, ...]]:
    """What a plain SQLite tool reads of a level's catalog."""
    with closing(sqlite3.connect(catalog_file(level, module))) as con:
        return con.execute(sql, args).fetchall()


def runs(level: str = "t") -> list[tuple[Any, ...]]:
    """Every run of the level: its operation and its caller, oldest first."""
    return rows("SELECT operation, caller FROM runs ORDER BY rowid", level=level, module="runs")


@pytest.fixture
def design(s) -> str:
    """The id of a design that is agreed on, with two open questions, in one initiative."""
    id_ = new(s, "Orders extract, by SCN", kind="design", text=QUESTIONS)
    for one in ok(s.dispatch("docs.design_show", doc=id_))["checklist"]:
        ok(s.dispatch("docs.design_tick", doc=id_, line=one["line"]))
    moved = s.dispatch("artifacts.set_stage", id=id_, stage="designed")
    assert moved.ok
    billing = s.dispatch("work.initiative_create", name="Billing", goal="Off the old one")
    ok(s.dispatch("work.initiative_link", initiative=ok(billing)["id"], things=[id_]))
    return id_
