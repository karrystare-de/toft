"""The day plugin's fixtures: an inline session in tenant t (`s`), one in personal beside it
(`personal`), its CLI (`cli`), a clock that stands still (`clock`, Monday 21 December 2026, 9 in the
morning), and what the tests share to check a result."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import toft.modules
import toft_day
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft.runs import cleaning
from toft.session import Session
from toft.testing import TenantCli, inline_session, tenant_cli
from toft_work.catalog import WorkCatalog

MODULES = (toft_day.MODULE,)


class Clock:
    """The computer's clock, where a test puts it, for every module that asks for the day."""

    def __init__(self) -> None:
        self.at = datetime(2026, 12, 21, 9, 0).astimezone()

    def __call__(self) -> datetime:
        return self.at.astimezone(UTC)

    def later(self, **by: float) -> None:
        self.at += timedelta(**by)

    def ago(self, **by: float) -> str:
        return stamp(self.at.astimezone(UTC) - timedelta(**by))


@pytest.fixture(autouse=True)
def clock(monkeypatch) -> Clock:
    clock = Clock()
    for module in ("toft_day", "toft_docs", "toft_inbox", "toft_schedule"):
        monkeypatch.setattr(f"{module}.clock.now", clock)
    monkeypatch.setattr("toft_work.clock.now", lambda: clock.at)
    return clock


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
def without(monkeypatch) -> Callable[[str], Session]:
    """`without("work")`: a session of tenant t in a toft that has no such module."""
    opened: list[Any] = []

    def without(module: str) -> Session:
        left = tuple(one for one in toft.modules.MODULES if one.name != module)
        monkeypatch.setattr(toft.modules, "MODULES", left)
        held = inline_session(modules=MODULES)
        opened.append(held)
        return held.__enter__()

    yield without
    for held in opened:
        held.__exit__(None, None, None)


@pytest.fixture
def cli(capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` on tenant acme, with this plugin (`toft.testing.tenant_cli`)."""
    return tenant_cli(capsys, monkeypatch, *MODULES)


@pytest.fixture
def breaks(monkeypatch) -> Callable[..., None]:
    """`breaks("toft_work.listing.List")`: every call of that handler fails. One of toft's own is
    given itself: a session has other names there."""

    def breaks(
        handler: str | type, code: str = "BROKEN", message: str = "it can't be read"
    ) -> None:
        def broken(self: Any, request: Any) -> Any:
            raise HandlerError(ErrorCategory.CONFLICT, code, message, "Mend it: toft doctor")

        if isinstance(handler, str):
            monkeypatch.setattr(f"{handler}.on_handle", broken)
        else:
            monkeypatch.setattr(handler, "on_handle", broken)

    return breaks


def after_a_look(monkeypatch, do: Callable[[], object]) -> None:
    """`do()` right after the first read of the tasks' rows, as another window does it."""
    query, did = WorkCatalog.query, []

    def reads(self, sql, *args, **given):
        found = query(self, sql, *args, **given)
        if "FROM tasks t" in sql and not did:
            did.append(True)
            do()
        return found

    monkeypatch.setattr(WorkCatalog, "query", reads)


def ok(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call that succeeded, with no warning."""
    assert result.status is Status.SUCCESS, result.errors
    assert result.warnings == (), result.warnings
    return dict(result.report)


def refused(result: ExecutionResult, code: str) -> Issue:
    """The one error of a call that failed with `code`, which says how to fix it."""
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code], result.errors
    assert result.errors[0].hint, result.errors[0]
    return result.errors[0]


def show(s: Session, *parts: str, **params: Any) -> dict[str, Any]:
    """The day, or those parts of it."""
    return ok(s.dispatch("day.show", **({"parts": list(parts)} if parts else {}), **params))


def new(s: Session, title: str, **given: Any) -> str:
    return ok(s.dispatch("work.create", title=title, **given))["id"]


def time_block(s: Session, *about: str, day: str, at: str = "10:00", **given: Any) -> str:
    """An hour of the schedule kept for these tasks."""
    given = {"title": "Keep it free", "length": "1 h", "kind": "time_block"} | given
    return ok(s.dispatch("schedule.create", day=day, at=at, about=list(about), **given))["id"]


def save_log(s: Session, text: str) -> str:
    """Have `text` as today's log."""
    id_ = ok(s.dispatch("docs.daily"))["id"]
    ok(s.dispatch("docs.save", doc=id_, text=text))
    return id_


def rows(module: str, sql: str, *args: Any, level: str = "t") -> list[tuple[Any, ...]]:
    """What a plain SQLite tool reads of a level's catalog, or changes in it."""
    file: Path = toft_home() / "tenants" / level / "catalogs" / f"{module}.sqlite"
    with closing(sqlite3.connect(file)) as con, con:
        return con.execute(sql, args).fetchall()


def damage(module: str, level: str = "t") -> None:
    """Have a level's catalog be no catalog any more."""
    gone(module, level).write_bytes(b"not a catalog at all" * 200)


def gone(module: str, level: str = "t") -> Path:
    """Have a level's catalog be nowhere: the file that it was."""
    file = toft_home() / "tenants" / level / "catalogs" / f"{module}.sqlite"
    for one in file.parent.glob(f"{file.name}*"):
        one.unlink()
    return file


def runs(level: str = "t") -> list[tuple[Any, ...]]:
    return rows("runs", "SELECT operation, caller FROM runs ORDER BY rowid", level=level)


def ran(s: Session, clock: Clock, status: str = "failed", **ago: float) -> str:
    """A run of tenant t that ended that way, that long ago."""
    run_id = s.dispatch("docs.archive", doc="no such document").run_id
    ended = clock.ago(**ago)
    rows(
        "runs",
        "UPDATE runs SET status = ?, started_at = ?, finished_at = ? WHERE id = ?",
        status, ended, ended, run_id,
    )  # fmt: skip
    return run_id


def clean_up(s: Session, clock: Clock, monkeypatch: pytest.MonkeyPatch, older_than: str) -> int:
    """How many runs of tenant t went: `runs.gc`, by the test's clock."""
    monkeypatch.setattr(cleaning, "utc_now", clock)
    # what `ran` made has its children now
    when = "(SELECT p.finished_at FROM runs p WHERE p.id = runs.parent_run_id)"
    children = f"UPDATE runs SET started_at = {when}, finished_at = {when}"
    rows("runs", f"{children} WHERE parent_run_id IS NOT NULL")
    return int(ok(s.dispatch("runs.gc", older_than=older_than))["removed"])
