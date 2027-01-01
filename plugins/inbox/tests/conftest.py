"""The inbox plugin's fixtures: an inline session in tenant t (`s`), one in personal beside it
(`personal`), its CLI (`cli`), a clock that the test moves (`clock`, Monday 21 December 2026,
9 in the morning), and what the tests share to check a result."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

import toft_inbox
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import TenantCli, TickingClock, clock_at, inline_session, tenant_cli

MODULES = (toft_inbox.MODULE,)


class Clock(TickingClock):
    """toft's clock, where a test puts it."""

    def __init__(self) -> None:
        super().__init__(datetime(2026, 12, 21, 9, 0).astimezone())

    later = TickingClock.move


@pytest.fixture(autouse=True)
def clock() -> Iterator[Clock]:
    with clock_at(Clock()) as clock:
        yield clock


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


def ok(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call that succeeded, with no warning."""
    assert result.status is Status.SUCCESS, result.errors
    assert result.warnings == (), result.warnings
    return dict(result.report)


def warned(result: ExecutionResult, code: str) -> dict[str, Any]:
    """The report of a call that succeeded with that one warning, which says what to do."""
    assert result.status is Status.SUCCESS, result.errors
    assert [w.code for w in result.warnings] == [code] and result.warnings[0].hint
    return dict(result.report)


def refused(result: ExecutionResult, code: str) -> Issue:
    """The one error of a call that failed with `code`, which says how to fix it."""
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code], result.errors
    assert result.errors[0].hint, result.errors[0]
    return result.errors[0]


def capture(s: Session, text: str | None = None, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("inbox.capture", text=text, **params))


def waiting(s: Session) -> list[str]:
    """The names of what waits, the last captured first."""
    return [one["name"] for one in ok(s.dispatch("inbox.list"))["captures"]]


def show(s: Session, id_: str) -> dict[str, Any]:
    return ok(s.dispatch("docs.show", doc=id_))


def undo(s: Session, report: dict[str, Any]) -> dict[str, Any]:
    return ok(s.dispatch("inbox.undo", run_id=report["undo"]))


def rows(module: str, sql: str, level: str = "t") -> list[tuple[Any, ...]]:
    """What a plain SQLite tool reads of a level's catalog."""
    file: Path = toft_home() / "tenants" / level / "catalogs" / f"{module}.sqlite"
    with closing(sqlite3.connect(file)) as con:
        return con.execute(sql).fetchall()
