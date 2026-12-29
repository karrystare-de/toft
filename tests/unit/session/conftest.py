"""What the session's tests share: tenants made as the owner makes them (the unit tests'
`create`), and a `probe` module registered beside toft's own, whose operations say what they
can see.

`probe.look` (S0) reports its tenant, environment and config, and every file and catalog in
its tenant's folder; `probe.change` (S1) and `probe.drop` (S2) write a file there;
`probe.reach` (S0) tries every child call a handler can make; `probe.wait` (S0) runs until
the test sets `RELEASE`; `probe.note` (S0, as a careless handler might be) writes a row in a
catalog it opens itself."""

from __future__ import annotations

import contextlib
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.contracts import ExecutionResult
from toft.core.catalog import Catalog
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request

SHUT_DOWN: list[str] = []  # each probe handler's name, as it shuts down
STARTED = threading.Event()  # set when probe.wait has started
RELEASE = threading.Event()  # probe.wait runs until it is set


@dataclass(frozen=True, kw_only=True)
class ProbeConfig(ModuleConfig):
    greeting: str = "hello"


@dataclass(frozen=True, kw_only=True)
class NoteParams(Params):
    text: str = field(default="note", metadata={"help": "What to write."})


class _Probe(Handler):
    module = "probe"
    safety_tier = "S0"

    def on_shutdown(self) -> None:
        SHUT_DOWN.append(self.name)


def _everything(root: Path) -> list[str]:
    """Every file and folder under `root`, from it: what a handler can find there."""
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


class Look(_Probe):
    """Report what this handler sees of its tenant."""

    name = "probe.look"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        tenant = self.context.tenant
        return Outcome(
            report={
                "tenant": tenant.name,
                "environment": tenant.environment,
                "read_only": tenant.read_only,
                "greeting": self.context.config.greeting,
                "found": _everything(tenant.root),
            }
        )


class Change(_Probe):
    """Write a file in the tenant."""

    name = "probe.change"
    params_cls = NoteParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        (self.context.tenant.files_root / "changed.txt").write_text(
            request.params.text, encoding="utf-8"
        )
        return Outcome(report={"wrote": "changed.txt"})


@dataclass(frozen=True, kw_only=True)
class NoteRowParams(NoteParams):
    how: str = field(default="catalog_path", metadata={"help": "catalog_path or root."})


class NotesCatalog(Catalog):
    NAME = "probe"
    MIGRATIONS = ("CREATE TABLE notes (text TEXT NOT NULL)",)


class Note(_Probe):
    """Write a row in a catalog it opens itself, without for_tenant: S0, as a careless
    handler might declare it."""

    name = "probe.note"
    params_cls = NoteRowParams

    def on_handle(self, request: Request) -> Outcome:
        tenant = self.context.tenant
        if request.params.how == "root":
            path = tenant.root / "catalogs" / "probe.sqlite"
        else:
            path = tenant.catalog_path("probe")
        with NotesCatalog(path) as catalog:
            catalog.execute("INSERT INTO notes (text) VALUES (?)", (request.params.text,))
        return Outcome(report={"noted": request.params.text})


class Drop(Change):
    """Write a file in the tenant, for good."""

    name = "probe.drop"
    safety_tier = "S2"


class Reach(_Probe):
    """Make every child call a handler can make, and say what each gave."""

    name = "probe.reach"

    def on_handle(self, request: Request) -> Outcome:
        calls = {
            "look": self.context.dispatch("probe.look", check=False),
            "change": self.context.dispatch("probe.change", check=False),
            "sessions": self.context.dispatch("sessions.list", check=False),
            "tenants": self.context.dispatch("tenant.list", check=False),
        }
        return Outcome(report={name: _said(result) for name, result in calls.items()})


class Wait(_Probe):
    """Run until the test lets it go."""

    name = "probe.wait"

    def on_handle(self, request: Request) -> Outcome:
        STARTED.set()
        assert RELEASE.wait(timeout=10)
        return Outcome(report={"shut_down_meanwhile": list(SHUT_DOWN)})


def _said(result: ExecutionResult) -> Any:
    return dict(result.report) if result.ok else result.errors[0].code


PROBE = ModuleSpec("probe", ProbeConfig, (Look, Change, Drop, Reach, Wait, Note))


# toft's managing modules but runs and artifacts: these tests keep no run history (a test
# that needs one registers a fake store) and fill the shortcut words with modules of their
# own, so a change to either module never changes them
MANAGING = tuple(m for m in modules.MANAGING if m.name not in ("runs", "artifacts"))


@pytest.fixture(autouse=True)
def probe(monkeypatch) -> ModuleSpec:
    """toft's modules and the probe: what every session in these tests registers."""
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, PROBE), raising=False)
    SHUT_DOWN.clear()
    STARTED.clear()
    RELEASE.clear()
    return PROBE


@pytest.fixture
def home(create) -> Iterator[Path]:
    """TOFT_HOME with the tenant acme (and personal)."""
    yield create("acme")


on_windows = pytest.mark.skipif(
    sys.platform != "win32", reason="elsewhere an open file stops no deletion"
)


@pytest.fixture
def opened(home) -> Iterator[Callable[[str], Callable[[], None]]]:
    """`opened(scope)`: another program has a file of that temp scope open. Gives what lets go."""
    folder = home / "tenants/acme/temp/scopes"
    with contextlib.ExitStack() as stack:
        yield lambda scope: stack.enter_context((folder / scope / "part-0.arrow").open("rb")).close
