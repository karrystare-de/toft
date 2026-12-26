"""The schedule plugin's fixtures: an inline session in tenant t (`s`), one in personal beside it
(`personal`), its CLI (`cli`), a clock that stands still in Oslo (`clock`, Monday 21 December 2026,
9 in the morning), and what the tests share to check a result."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

import toft_schedule
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import TenantCli, inline_session, tenant_cli

from .files import CUSTOM, OSLO, calendar, saved

MODULES = (toft_schedule.MODULE,)


class Clock:
    """The computer's clock and its time zone, where a test puts them."""

    def __init__(self) -> None:
        self.zone = ZoneInfo("Europe/Oslo")
        self.at = datetime(2026, 12, 21, 9, 0, tzinfo=self.zone)

    def __call__(self) -> datetime:
        return self.at.astimezone(UTC)

    def on(self, day: str, at: str = "09:00") -> None:
        self.at = datetime.fromisoformat(f"{day}T{at}").replace(tzinfo=self.zone)

    def later(self, **by: float) -> None:
        self.at = self.at.astimezone(UTC) + timedelta(**by)

    def travel(self, zone: str) -> None:
        """The computer is in another zone from now on."""
        self.zone = ZoneInfo(zone)


@pytest.fixture(autouse=True)
def clock(monkeypatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr("toft_schedule.clock.now", clock)
    monkeypatch.setattr("toft_schedule.clock.zone", lambda: clock.zone)
    return clock


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=MODULES) as session:
        yield session


@pytest.fixture
def full(monkeypatch, clock) -> Iterator[Session]:
    """A tenant's session that has tasks and documents too."""
    import toft_docs
    import toft_work

    for module in ("toft_work", "toft_docs"):
        monkeypatch.setattr(f"{module}.clock.now", clock)
    monkeypatch.setattr("toft_work.clock.today", lambda: clock.at.date())
    with inline_session(modules=(*MODULES, toft_work.MODULE, toft_docs.MODULE)) as session:
        yield session


@pytest.fixture
def personal(s) -> Iterator[Session]:
    """A personal session beside `s` (tenant t, which made personal with it)."""
    with inline_session("personal", modules=MODULES) as session:
        yield session


@pytest.fixture
def cli(capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` runs a command in tenant acme."""
    return tenant_cli(capsys, monkeypatch, *MODULES)


@pytest.fixture
def bring(s, tmp_path):
    """Import a file of these events; its report."""

    def bring(*events: str, head: str = "", **given: Any) -> dict[str, Any]:
        file = saved(tmp_path, calendar(OSLO, CUSTOM, *events, head=head))
        result = s.dispatch("schedule.import", file=file, **given)
        assert result.ok, result.errors
        return dict(result.report)

    return bring


def ok(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call that passed, with no warning."""
    assert result.status is Status.SUCCESS, result.errors
    assert result.warnings == (), result.warnings
    return dict(result.report)


def warned(result: ExecutionResult, code: str) -> dict[str, Any]:
    """The report of a call that passed with that one warning, which says what to do."""
    assert result.status is Status.SUCCESS, result.errors
    assert [w.code for w in result.warnings] == [code] and result.warnings[0].hint
    return dict(result.report)


def refused(result: ExecutionResult, code: str) -> Issue:
    """The one error of a call that failed with `code`, which says how to fix it."""
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code], result.errors
    assert result.errors[0].hint, result.errors[0]
    return result.errors[0]


def findings(s: Session) -> list[dict[str, Any]]:
    """What the doctor finds; each is a warning of its report too."""
    return s.dispatch("schedule.doctor").report["findings"]


def new(s: Session, title: str = "Grants review", day: str = "24 Dec", **given: Any) -> str:
    """The id of a new entry: a meeting at 14:30 for 45 minutes, unless `given` says otherwise."""
    if not given.get("all_day") and given.get("kind") != "deadline":
        given = {"at": "14:30", "length": "45 min", **given}
    return ok(s.dispatch("schedule.create", title=title, day=day, **given))["id"]


def update(s: Session, entry: str, **given: Any) -> dict[str, Any]:
    return ok(s.dispatch("schedule.update", entry=entry, **given))


def remove(s: Session, entry: str, **given: Any) -> dict[str, Any]:
    return ok(s.dispatch("schedule.remove", entry=entry, **given))


def undo(s: Session, report: dict[str, Any]) -> dict[str, Any]:
    return ok(s.dispatch("schedule.undo", run_id=report["undo"]))


def runs(where: str = "") -> int:
    """How many runs the tenant has."""
    return rows(f"SELECT count(*) FROM runs {where}", module="runs")[0][0]


def show(s: Session, entry: str, **given: Any) -> dict[str, Any]:
    return ok(s.dispatch("schedule.show", entry=entry, **given))


def listed(s: Session, when: str = "week", **params: Any) -> list[dict[str, Any]]:
    return ok(s.dispatch("schedule.list", when=when, **params))["entries"]


def seen(s: Session, when: str = "week", **params: Any) -> list[str]:
    """What a list shows, a line each: `2026-12-24 14:30-15:15 Grants review`."""
    lines = []
    for one in listed(s, when, **params):
        time = "all day" if one["all_day"] else one["at"]
        until = f"-{one['until']}" if one["until"] else ""
        lines.append(f"{one['day']} {time}{until} {one['title']}")
    return lines


def rows(sql: str, *args: Any, level: str = "t", module: str = "schedule") -> list[tuple[Any, ...]]:
    """What a plain SQLite tool reads of a level's catalog, or changes in it."""
    file = toft_home() / "tenants" / level / "catalogs" / f"{module}.sqlite"
    with closing(sqlite3.connect(file)) as con, con:
        return con.execute(sql, args).fetchall()


def everything(level: str = "t") -> dict[str, list[tuple[Any, ...]]]:
    """All the schedule keeps, and all that artifacts keeps of its entries: what an undo has to
    give back."""
    return {
        "entries": rows("SELECT * FROM entries ORDER BY id", level=level),
        "days": rows("SELECT * FROM days ORDER BY entry, day", level=level),
        "begun": rows("SELECT * FROM begun", level=level),
        "artifacts": rows(
            "SELECT id, name, status, updated_at FROM artifacts WHERE type = 'schedule_entry' "
            "ORDER BY id", level=level, module="artifacts",
        ),
        "links": rows("SELECT source_id, type, target FROM links ORDER BY source_id, target",
                      level=level, module="artifacts"),
    }  # fmt: skip
