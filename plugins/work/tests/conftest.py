"""The work plugin's fixtures: an inline session in tenant t (`s`), one in personal beside it
(`personal`), its CLI (`cli`), a clock that the test moves (`clock`, Monday 21 December 2026, 9 in
the morning in Oslo), and what the tests share to check a result."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

import toft_work
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.session import Session
from toft.testing import (
    TenantCli,
    TickingClock,
    clock_at,
    inline_commands,
    inline_session,
    run_cli,
    tenant_cli,
)

OSLO = timezone(timedelta(hours=1))


@dataclass(frozen=True, kw_only=True)
class CallParams(Params):
    op: str = field(metadata={"help": "Operation."})
    args: dict[str, Any] = field(
        default_factory=dict, metadata={"help": "Its params.", "unrecorded": True}
    )


class Call(Handler):
    """Another module's operation, which calls `op`: so what only a module calls has its caller."""

    name, module, params_cls, safety_tier = "maker.call", "maker", CallParams, "S1"

    def on_handle(self, request: Request[CallParams]) -> Outcome:
        done = self.context.dispatch(request.params.op, **request.params.args)
        return Outcome(report=done.report, warnings=done.warnings)


MAKER = ModuleSpec("maker", ModuleConfig, (Call,), artifact_types=("made",))


class Clock(TickingClock):
    """toft's clock, where a test puts it, and the zone that the computer is in then."""

    def __init__(self) -> None:
        super().__init__(datetime(2026, 12, 21, 9, 0, tzinfo=OSLO))

    def set(self, *at: int, tz: timezone = OSLO) -> None:
        self.at = datetime(*at, tzinfo=tz)

    def on(self, day: str) -> None:
        self.at = datetime.fromisoformat(f"{day}T09:00:00+01:00")


@pytest.fixture(autouse=True)
def clock(monkeypatch) -> Iterator[Clock]:
    with clock_at(Clock()) as clock:
        monkeypatch.setattr("toft_work.clock.here", lambda at: at.astimezone(clock.at.tzinfo))
        yield clock


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_work.MODULE,)) as session:
        yield session


@pytest.fixture
def personal(s) -> Iterator[Session]:
    """A personal session beside `s` (tenant t, which made personal with it)."""
    with inline_session("personal", modules=(toft_work.MODULE,)) as session:
        yield session


@pytest.fixture
def cli(capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` runs a command in tenant acme."""
    return tenant_cli(capsys, monkeypatch, toft_work.MODULE)


@pytest.fixture
def typed(capsys, monkeypatch) -> Callable[..., None]:
    """`typed(*argv)`: a command as a person types it after `toft`, which succeeds."""
    inline_commands(monkeypatch, toft_work.MODULE)

    def type_(*argv: str) -> None:
        code, out, err = run_cli(argv, capsys, monkeypatch)
        assert code == 0, out + err

    return type_


def ok(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call that passed."""
    assert result.status is Status.SUCCESS, result.errors
    return result.report


def refused(result: ExecutionResult, code: str) -> Issue:
    """The one error of a call that failed with `code`, which says how to fix it."""
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code], result.errors
    assert result.errors[0].hint, result.errors[0]
    return result.errors[0]


def new(s: Session, title: str, **given: Any) -> str:
    """The id of a new task."""
    return ok(s.dispatch("work.create", title=title, **given))["id"]


GOAL = "Every invoice comes from the new system"


def start(s: Session, name: str, **given: Any) -> str:
    """The id of a new initiative."""
    return ok(s.dispatch("work.initiative_create", name=name, **{"goal": GOAL, **given}))["id"]


def initiative(s: Session, ref: str) -> dict[str, Any]:
    return ok(s.dispatch("work.initiative_show", initiative=ref))


def initiatives(s: Session, **params: Any) -> list[dict[str, Any]]:
    return ok(s.dispatch("work.initiatives", **params))["initiatives"]


def link(s: Session, ref: str, *things: str, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("work.initiative_link", initiative=ref, things=list(things), **params))


def unlink(s: Session, ref: str, *things: str, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("work.initiative_unlink", initiative=ref, things=list(things), **params))


def set_status(s: Session, ref: str, status: str) -> Any:
    return s.dispatch("work.initiative_set_status", status=status, initiative=ref)


def artifact(s: Session, operation: str, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch(f"artifacts.{operation}", **params))


def show(s: Session, task: str) -> dict[str, Any]:
    return ok(s.dispatch("work.show", task=task))


def undoable(s: Session) -> list[dict[str, Any]]:
    """The changes that Undo is offered for, the newest first."""
    return ok(s.dispatch("work.undoable"))["changes"]


def listed(s: Session, **params: Any) -> list[dict[str, Any]]:
    return ok(s.dispatch("work.list", **params))["tasks"]


def titles(s: Session, **params: Any) -> list[str]:
    return [one["title"] for one in listed(s, **params)]


def done(s: Session, *tasks: str) -> dict[str, Any]:
    return ok(s.dispatch("work.set_status", status="done", tasks=list(tasks)))


def killed_adding(operation: str, **params: Any) -> None:
    """Run `operation` in a process of its own, killed as it writes the first new task's row."""
    _killed("add", operation, params)


def killed_linking(operation: str, **params: Any) -> None:
    """Run `operation` in a process of its own, killed once its links are changed."""
    _killed("changing", operation, params)


def _killed(at: str, operation: str, params: dict[str, Any]) -> None:
    script = """
import json, os, sys
import toft_work
from toft.testing import inline_session
from toft_work.catalog import WorkCatalog
setattr(WorkCatalog, sys.argv[3], lambda *_, **__: os._exit(9))
with inline_session(modules=(toft_work.MODULE,)) as s:
    s.dispatch(sys.argv[1], **json.loads(sys.argv[2]))
"""
    argv = [sys.executable, "-c", script, operation, json.dumps(params), at]
    assert subprocess.run(argv, timeout=120).returncode == 9


def catalog_file(level: str = "t", module: str = "work") -> Path:
    return toft_home() / "tenants" / level / "catalogs" / f"{module}.sqlite"


def rows(sql: str, *args: Any, level: str = "t", module: str = "work") -> list[tuple[Any, ...]]:
    """What a plain SQLite tool reads of a level's catalog, or changes in it."""
    with closing(sqlite3.connect(catalog_file(level, module))) as con, con:
        return con.execute(sql, args).fetchall()


def many_more(count: int, status: str = "'open'") -> list[str]:
    """The ids of `count` new tasks beside the one there is, each with the `status` that this SQL
    says of number `i`. They are made in SQL, as one by one it takes minutes."""
    ids = f"WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < {count})"
    of = "'01ARZ3NDEKTSV4RRFFQ' || printf('%07d', i)"
    rows(
        f"""INSERT INTO tasks (id, status, closed_at) {ids} SELECT {of}, {status},
        iif({status} IN ('done', 'dropped'), '2026-12-20T08:00:00.000+00:00', NULL) FROM n"""
    )
    columns = [c for _, c, *_ in rows("PRAGMA table_info(artifacts)", module="artifacts")]
    taken = {"id": of, "name": "'Task ' || i", "name_key": "'task ' || i"}
    rows(
        f"""INSERT INTO artifacts ({", ".join(columns)}) {ids}
        SELECT {", ".join(taken.get(c, f"a.{c}") for c in columns)} FROM n, artifacts a
        WHERE a.type = 'task'""",
        module="artifacts",
    )
    return [f"01ARZ3NDEKTSV4RRFFQ{n:07}" for n in range(1, count + 1)]


def runs(level: str = "t") -> list[tuple[Any, ...]]:
    """Every run of the level: its operation and its caller, oldest first."""
    return rows("SELECT operation, caller FROM runs ORDER BY rowid", level=level, module="runs")
