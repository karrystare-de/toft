"""What the storage tests share: the tenant acme (and personal, and beta), made as the owner
makes them, and a Dispatcher on acme with storage and two stand-in modules registered:

- `notes` keeps a scope of its own (`owns_scope=True`); `notes.call` child-dispatches any
  operation (`op`, `args`), so its caller is `notes`, and `notes.write` writes `text` to
  `relative` in a scope through the path storage gives it;
- `dataset` writes lakes, as the real dataset module does; `dataset.call` and
  `dataset.write` do the same as notes'.

`ok(result)` gives a success's report; `err(result, code)` a failure's first error, which
must have a hint."""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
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
            return Outcome(report=result.report, value=result.value)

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
