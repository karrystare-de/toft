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

import json
import os
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import TenantContext, toft_home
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
from toft.storage import MODULE as STORAGE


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


# -- homes made once per worker ------------------------------------------------------------


@dataclass
class Made:
    """The homes made once for the worker, by name: each test that asks for one gets a copy
    of it as its own TOFT_HOME, so no test sees another's changes."""

    root: Path
    homes: dict[str, Path] = field(default_factory=dict)
    # the files of each home that name it (VS Code's buttons): a copy names itself instead
    naming: dict[str, list[Path]] = field(default_factory=dict)

    def copy(self, name: str, make: Callable[[], object]) -> Path:
        """This test's TOFT_HOME, a copy of home `name`; `make()` makes it the first time,
        run with TOFT_HOME set to a folder of its own."""
        if name not in self.homes:  # in a new folder each time: a failed try leaves its own
            made = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=self.root)) / "toft_home"
            try:
                with pytest.MonkeyPatch.context() as mp:
                    mp.setenv("TOFT_HOME", str(made))
                    make()
            finally:
                leave_no_session()  # as a test leaves none for the next (root conftest.py)
            self.homes[name] = made
            self.naming[name] = files_naming(made)
        made, home = self.homes[name], toft_home()
        shutil.copytree(made, home, symlinks=True)
        for relative in self.naming[name]:
            text = (home / relative).read_bytes()
            for spelled, respelled in zip(spellings(made), spellings(home), strict=True):
                text = text.replace(spelled, respelled)
            (home / relative).write_bytes(text)
        return home


def spellings(home: Path) -> list[bytes]:
    """How a file names `home`: as it is, and inside a JSON string (backslashes doubled)."""
    plain = str(home)
    return [plain.encode(), json.dumps(plain, ensure_ascii=False)[1:-1].encode()]


def files_naming(home: Path) -> list[Path]:
    """The files under `home` that name it, from it. Only text: a catalog that named its
    home could not be copied by rewriting its bytes."""
    naming = [
        path.relative_to(home)
        for path in home.rglob("*")
        if path.is_file() and any(s in path.read_bytes() for s in spellings(home))
    ]
    assert not [p for p in naming if p.suffix == ".sqlite"], naming
    return naming


def leave_no_session() -> None:
    session = sys.modules.get("toft.session")  # never imported: no session was opened
    if session is not None:
        session.reset_process()


@pytest.fixture(scope="session")
def made(tmp_path_factory) -> Made:
    return Made(tmp_path_factory.mktemp("made"))


@pytest.fixture
def uv(monkeypatch, tmp_path) -> Path:
    """The uv toft uses: a stand-in in a folder of its own, never run (a test's fake spawn
    stands in for what it would do)."""
    from toft.storage import projects

    folder = tmp_path / "uv-bin"
    folder.mkdir()
    exe = folder / ("uv.exe" if os.name == "nt" else "uv")
    exe.write_bytes(b"")
    monkeypatch.setattr(projects, "find_uv", lambda: str(exe))
    return exe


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
