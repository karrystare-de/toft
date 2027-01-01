"""What the storage tests share: the tenant acme (and personal, and beta), made as the owner
makes them, and a Dispatcher on acme with storage and two stand-in modules registered:

- `notes` keeps a scope of its own (`owns_scope=True`); `notes.call` child-dispatches any
  operation (`op`, `args`), so its caller is `notes`, and `notes.write` writes `text` to
  `relative` in a scope through the path storage gives it;
- `dataset` writes lakes, as the real dataset module does; `dataset.call` and
  `dataset.write` do the same as notes'.

`ok(result)` gives a success's report; `err(result, code)` a failure's first error, which
must have a hint.

`made` keeps homes made once for the worker (`Made.copy`): making a project runs git and
writes the template's files, about three seconds on Windows, where a copy takes a tenth of
that."""

from __future__ import annotations

import errno
import os
import shutil
import stat
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult, Status
from toft.core import paths
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import (
    Dispatcher,
    Handler,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
    RunLog,
    RunStart,
)
from toft.dispatch import outside_programs as the_computers
from toft.storage import MODULE as STORAGE
from toft.storage import projects
from toft.testing import FakePrograms, FakeRun, Made

on_windows = pytest.mark.skipif(
    sys.platform != "win32", reason="only Windows refuses to move an open file"
)


@dataclass(frozen=True, kw_only=True)
class CallParams(Params):
    op: str = field(metadata={"help": "The operation."})
    args: dict[str, Any] = field(default_factory=dict, metadata={"help": "Its params."})


@dataclass(frozen=True, kw_only=True)
class WriteParams(Params):
    scope: str = field(metadata={"help": "The scope."})
    relative: str = field(metadata={"help": "The path in it."})
    text: str = field(default="written", metadata={"help": "What to write."})


def stand_in(name: str, *, owns_scope: bool) -> ModuleSpec:
    """A module `name` whose `call` and `write` act through storage, so `caller` is real."""

    class Call(Handler):
        module = name
        params_cls = CallParams
        safety_tier = "S1"

        def on_handle(self, request: Request) -> Outcome:
            p = request.params
            result = self.context.dispatch(p.op, **p.args)
            return Outcome(
                status=result.status, report=result.report, errors=result.errors, value=result.value
            )

    class Write(Handler):
        module = name
        params_cls = WriteParams
        safety_tier = "S1"

        def on_handle(self, request: Request) -> Outcome:
            p = request.params
            path = self.context.dispatch(
                "storage.path", scope=p.scope, relative=p.relative, write=True
            ).value
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(p.text)
            return Outcome(report={"wrote": str(path)})

    Call.name, Write.name = f"{name}.call", f"{name}.write"
    return ModuleSpec(name, ModuleConfig, (Call, Write), owns_scope=owns_scope)


NOTES = stand_in("notes", owns_scope=True)
DATASET = stand_in("dataset", owns_scope=False)


@pytest.fixture
def home(create) -> Path:
    """TOFT_HOME with the tenants acme and beta (and personal)."""
    return create("acme", "beta")


@pytest.fixture
def files(home) -> Path:
    """acme's files folder."""
    return home / "tenants/acme/files"


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    """A Dispatcher on acme with storage, artifacts (which storage registers its scopes
    with), notes and dataset."""
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        for spec in (STORAGE, ARTIFACTS, NOTES, DATASET):
            d.register(spec)
        yield d


def ok(result: ExecutionResult) -> dict[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return dict(result.report)


def err(result: ExecutionResult, code: str):
    assert result.status is Status.FAILED, result.report
    assert result.errors[0].code == code, result.errors
    assert result.errors[0].hint
    return result.errors[0]


def as_(d: Dispatcher, module: str, op: str, **args: Any) -> ExecutionResult:
    """Run storage operation `op` as module `module` (a child call), and give its result:
    the stand-in's own result carries the child's report and value, or its error."""
    return d.dispatch(f"{module}.call", op=op, args=args)


@pytest.fixture
def default_home(monkeypatch, tmp_path) -> Path:
    """TOFT_HOME left unset: toft's home is `.toft` in the user's folder, here a new one."""
    user = tmp_path / "user"
    user.mkdir()
    monkeypatch.delenv("TOFT_HOME")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(user))
    assert Path.home() == user
    return user / ".toft"


def remove_git(folder: Path) -> None:
    """Delete `folder`'s `.git` as a person would by hand: git writes its objects read-only,
    which Windows deletes only once they are made writable."""

    def writable(func: Any, path: str, exc: BaseException) -> None:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE | stat.S_IEXEC)
        func(path)

    shutil.rmtree(folder / ".git", onexc=writable)


@pytest.fixture(scope="session")
def made(tmp_path_factory) -> Made:
    return Made(tmp_path_factory.mktemp("made"))


@pytest.fixture
def programs() -> Iterator[FakePrograms]:
    """uv, git and VS Code as storage finds and runs them: this computer's, but for what the test
    says of them."""
    fake = FakePrograms(the_computers.current())
    real = the_computers.use(fake)
    yield fake
    the_computers.use(real)


@pytest.fixture
def uv(programs, tmp_path) -> Path:
    """The uv toft uses: a stand-in in a folder of its own, never run (`programs.runs` is what it
    would do)."""
    folder = tmp_path / "uv-bin"
    folder.mkdir()
    exe = folder / ("uv.exe" if os.name == "nt" else "uv")
    exe.write_bytes(b"")
    programs.found["uv"] = str(exe)
    return exe


class InSpawnsPlace:
    """A fake uv whose `runs` is for `programs.runs`. The tests of other folders put it in the
    place of `projects.spawn`: toft reads what it prints there as anywhere else."""

    runs: Callable[[FakeRun], int | list[str]]

    def __call__(self, argv, *, hide=(), tail=None, show=None, **how) -> int:
        fake = FakePrograms()
        fake.runs = self.runs
        return fake.run(argv, read=projects.reader(hide, tail, show), **how)


@dataclass
class Store:
    """A run store that keeps what it is told: each run's start, result and log (a log only
    with `max_log_bytes` set)."""

    max_log_bytes: int = 0
    started_runs: list[RunStart] = field(default_factory=list)
    results: list[ExecutionResult] = field(default_factory=list)
    logs: list[RunLog | None] = field(default_factory=list)

    def started(self, run: RunStart) -> None:
        self.started_runs.append(run)

    def finished(self, result: ExecutionResult, *, log: RunLog | None = None) -> None:
        self.results.append(result)
        self.logs.append(log)

    def cancelled(self, run_id: str, reason: str, *, log: RunLog | None = None) -> None:
        raise AssertionError("nothing is cancelled here")


@pytest.fixture
def locked(monkeypatch):
    """`locked(folder)`: the system lets nobody list that folder, or fails with `error`."""
    real = os.scandir

    def lock(folder: Path, error: type[OSError] = PermissionError, code: int = 13) -> None:
        def scandir(path):
            if paths.same_path(path, folder):  # in Windows' long form too
                raise error(code, "Access is denied: C:/elsewhere/private", str(path))
            return real(path)

        monkeypatch.setattr(os, "scandir", scandir)

    return lock


@pytest.fixture
def short_paths(monkeypatch):
    """Windows as it is by default, whatever this one's setting is: a plain path past its limit
    is not found, however the system is asked for it, and the long form is. A listing's limit
    comes sooner, as Python lists `x` by asking for `x\\*.*`. Elsewhere it changes nothing."""
    if sys.platform != "win32":
        return
    import _winapi

    monkeypatch.setattr(paths, "_takes_long_paths", lambda: False)

    def limited(module: Any, name: str, limit: int) -> None:
        real = getattr(module, name)

        def ask(path, *rest, **kw):
            if len(os.fspath(path)) >= limit and not os.fspath(path).startswith("\\\\?\\"):
                raise FileNotFoundError(errno.ENOENT, "path not found", os.fspath(path), 3)
            return real(path, *rest, **kw)

        monkeypatch.setattr(module, name, ask)

    for name in ("lstat", "stat", "unlink", "remove", "rmdir", "mkdir", "open", "chmod"):
        limited(os, name, 260)
    limited(_winapi, "CreateFile", 260)
    for name in ("listdir", "scandir"):
        limited(os, name, 257)


class LookedAt(set[tuple[str, str]]):
    """What `scanner` refused once: each deed and its path. It refuses nothing once it is `gone`."""

    gone = False


@pytest.fixture
def scanner(monkeypatch, no_time):
    """Windows, while a scanner looks at each file once: the first time that a file or folder is
    moved, replaced or deleted it is refused, and the next time it goes. Gives what it refused."""
    looked_at = LookedAt()

    def once_refused(name: str) -> None:
        real = getattr(os, name)

        def act(path, *rest, **kw):
            key = (name, os.fspath(path))
            if not looked_at.gone and key not in looked_at and os.path.lexists(path):
                looked_at.add(key)
                exc = PermissionError(errno.EACCES, "in use", os.fspath(path))
                exc.winerror = 32
                raise exc
            return real(path, *rest, **kw)

        monkeypatch.setattr(os, name, act)

    for name in ("rename", "replace", "unlink", "remove", "rmdir"):
        once_refused(name)
    return looked_at
