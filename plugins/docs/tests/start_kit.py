"""What the tests of `docs.start_project` share: the state the owner sees, a step that fails, and
copies of the home as a kill at each step leaves it."""

from __future__ import annotations

import itertools
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import toft_docs
from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.processes import start_or_empty
from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext
from toft.modules import MODULES as EVERY
from toft.session import Session
from toft.testing import inline_session
from toft_docs import clock
from toft_docs.catalog import DocsCatalog

from .conftest import catalog_file, ok

MODULES = (toft_docs.MODULE,)
SECRET = "password=Hunter2-Zx91-marker"


def begin(s: Session, design: str, **params: Any) -> ExecutionResult:
    return s.dispatch("docs.start_project", doc=design, **params)


def stage(s: Session, id_: str) -> str:
    return ok(s.dispatch("artifacts.get", id=id_))["stage"]


def links(s: Session, id_: str) -> set[tuple[str, str, str]]:
    """Its links, but those to what is put away."""
    found = ok(s.dispatch("artifacts.linked", ids=[id_]))["links"]
    away = ("trashed", "missing")
    return {(x["type"], x["direction"], x["name"]) for x in found if x["status"] not in away}


def tasks(s: Session) -> list[str]:
    return [one["title"] for one in ok(s.dispatch("work.list", status="all"))["tasks"]]


def projects(s: Session) -> list[str]:
    return [x["name"] for x in ok(s.dispatch("storage.list"))["scopes"] if x["kind"] == "project"]


def package(s: Session, name: str) -> dict[str, str]:
    top = Path(ok(s.dispatch("storage.show", scope=name))["path"], ".toft/docs")
    return {p.relative_to(top).as_posix(): p.read_text("utf-8") for p in top.rglob("*.md")}


def state(s: Session, design: str) -> tuple[Any, ...]:
    """What the owner sees of it all."""
    return stage(s, design), sorted(links(s, design)), sorted(tasks(s)), projects(s)


NAME = "orders-extract-by-scn"


# -- a step that fails, and a kill ---------------------------------------------------------------


@contextmanager
def broken(
    monkeypatch: pytest.MonkeyPatch, operation: str, *, after: bool, by: BaseException, nth: int = 1
) -> Iterator[None]:
    """The `nth` call of `operation` (but a dry run) fails: before it does anything, or `after` all
    of it."""
    handler = next(h for spec in EVERY for h in spec.handlers if h.name == operation)
    real, calls = handler.on_handle, itertools.count(1)

    def failing(self: Any, request: Any) -> Any:
        if getattr(request.params, "dry_run", False) or next(calls) != nth:
            return real(self, request)
        if after:
            real(self, request)
        raise by

    with monkeypatch.context() as patch:
        patch.setattr(handler, "on_handle", failing)
        yield


LOST = HandlerError(ErrorCategory.RESOURCE, "DISK_FULL", "the disk is full", "Free some room.")


def found_by_doctor(s: Session) -> list[str]:
    return [one["code"] for one in s.dispatch("docs.doctor").report["findings"]]


def later(monkeypatch: pytest.MonkeyPatch, **by: float) -> None:
    """Two minutes later, or `by`."""
    moment = datetime.now(UTC) + timedelta(**(by or {"minutes": 2}))
    monkeypatch.setattr(clock, "now", lambda: moment)
    monkeypatch.setattr("toft_work.clock.now", lambda: moment.astimezone())


def as_it_was_held(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop the clock when the start was last held, however long the tests before this one took."""
    with closing(sqlite3.connect(catalog_file())) as con:
        ((held_at,),) = con.execute("SELECT held_at FROM starts").fetchall()
    monkeypatch.setattr(clock, "now", lambda: datetime.fromisoformat(held_at))


def starts_kept() -> list[tuple[Any, ...]]:
    """The starts that are not at their end."""
    with closing(sqlite3.connect(catalog_file())) as con:
        return con.execute("SELECT state FROM starts WHERE state != 'made'").fetchall()


def elsewhere(*, runs: bool = True) -> None:
    """The start is held by another process than this one, which runs still, or was ended."""
    pid, ended = os.getppid(), None
    if not runs:
        ended = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        pid = ended.pid
    its = (pid, start_or_empty(pid))
    if ended is not None:
        ended.communicate(b"\n")
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("UPDATE starts SET pid = ?, process = ?", its)


class Kills:
    """Copies of the home as a kill leaves it, after each step of a call: what may have changed one
    of the catalogs, or the project's folder."""

    def __init__(self, to: Path) -> None:
        self.to, self.kept, self.seen = to, dict[str, Path](), set[tuple[Any, ...]]()

    def keep(self, step: str) -> None:
        folder = toft_home() / "tenants/t"
        names = [f for f in (folder / "catalogs").iterdir() if not f.name.startswith("runs")]
        held = tuple(f.read_bytes() for f in sorted(names) if not f.name.endswith("-shm"))
        held += tuple(
            sorted(str(p) for p in (folder / "files").rglob("*") if ".git" not in p.parts)
        )
        if held not in self.seen:
            self.seen.add(held)
            name = f"{len(self.kept)} {step}"
            self.kept[name] = self.to / str(len(self.kept))
            shutil.copytree(toft_home(), self.kept[name], ignore=shutil.ignore_patterns("*-shm"))


@contextmanager
def at_each_step(monkeypatch: pytest.MonkeyPatch, act: Callable[[str], None]) -> Iterator[None]:
    transaction, dispatch = DocsCatalog.transaction, HandlerContext.dispatch

    @contextmanager
    def after_it(catalog: DocsCatalog) -> Iterator[None]:
        with transaction(catalog):
            yield
        act("docs")

    def then(self: HandlerContext, op: str, *args: Any, **kwargs: Any) -> Any:
        result = dispatch(self, op, *args, **kwargs)
        act(op)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(DocsCatalog, "transaction", after_it)
        patch.setattr(HandlerContext, "dispatch", then)
        yield


@contextmanager
def session_in(monkeypatch: pytest.MonkeyPatch, home: Path) -> Iterator[Session]:
    monkeypatch.setenv("TOFT_HOME", str(home))
    with inline_session(modules=MODULES) as s:
        yield s


def repaired(s: Session, design: str) -> tuple[Any, ...]:
    """The state once `toft docs doctor --repair` ran, after which no module finds anything. `s` is
    in a copy of the home (`Kills`), which its project's buttons do not call, and that is said."""
    s.dispatch("docs.doctor", repair=True)
    for module in ("artifacts", "docs", "storage", "work"):
        found = s.dispatch(f"{module}.doctor")  # which has a warning for each
        assert found.ok and {w.code for w in found.warnings} <= {"PROJECT_BUTTONS_ELSEWHERE"}, found
    return state(s, design)


def killed(s: Session, design: str, monkeypatch, tmp_path, act: Callable[[], Any]) -> list[Path]:
    kills = Kills(tmp_path / "kills")
    kills.keep("before")
    with at_each_step(monkeypatch, kills.keep):
        act()
    kills.keep("after")
    s.close()
    return kills.kept
