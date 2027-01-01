"""What the CLI's tests share: `run` (the CLI in-process, its exit code and what it printed),
`tty` and `no_tty`, the tenant `acme`, and a `demo` module registered beside toft's own whose
operations take every kind of field the CLI reads.

`demo.say` echoes its text, color and count; `demo.rows` gives a table; `demo.fail` fails each
way an operation can; `demo.login` takes a secret; `demo.count` an int; `demo.fetch_many` a
dashed name; `demo.install` a positional list and a repeated flag; `demo.set` a mapping;
`demo.add` optional fields marked `ask`; `demo.seal` a file then a passphrase marked `confirm`;
`demo.tables` lists the names a `table` field completes; `demo.visit` takes a tenant's name,
which a command that needs no tenant lists; `demo.import` is a Python keyword;
`demo.peek` is hidden and `demo.helper` child-only."""

from __future__ import annotations

import signal
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import pytest

from toft import modules
from toft.contracts import Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, NameSource, Outcome, Request, Shortcut
from toft.session import Session
from toft.testing import run_cli

MARKER = "hunter2-marker-secret"  # a secret: it must appear nowhere the CLI writes


@dataclass(frozen=True, kw_only=True)
class SayParams(Params):
    text: str = field(metadata={"help": "Text to echo.", "positional": True})
    color: Literal["red", "blue"] = field(metadata={"help": "Ink color."})
    times: int = field(default=1, metadata={"help": "How often."})
    mode: Literal["loud", "soft"] = field(default="soft", metadata={"help": "Voice."})
    token: str | None = field(default=None, metadata={"help": "API token.", "secret": True})
    display_name: str | None = field(default=None, metadata={"help": "Shown name."})
    table: str | None = field(default=None, metadata={"help": "A table.", "complete": "table"})


@dataclass(frozen=True, kw_only=True)
class FailParams(Params):
    kind: Literal["not_found", "permission", "partial", "conflict", "invalid"] = field(
        metadata={"help": "How to fail.", "positional": True}
    )


@dataclass(frozen=True, kw_only=True)
class LoginParams(Params):
    password: str = field(metadata={"help": "Password.", "secret": True})
    code: str | None = field(default=None, metadata={"help": "A one-time code.", "secret": True})


@dataclass(frozen=True, kw_only=True)
class CountParams(Params):
    n: int = field(metadata={"help": "A number."})


@dataclass(frozen=True, kw_only=True)
class InstallParams(Params):
    name: str = field(metadata={"help": "Where to install.", "positional": True})
    features: tuple[str, ...] = field(
        default=(), metadata={"help": "Features to install.", "positional": True}
    )
    kit: tuple[str, ...] = field(default=(), metadata={"help": "Kits to add."})
    package: tuple[str, ...] = field(default=(), metadata={"help": "Packages to add."})
    dry_run: bool = field(default=False, metadata={"help": "Say what would change."})


@dataclass(frozen=True, kw_only=True)
class SetParams(Params):
    settings: Mapping[str, str | int | float | bool] = field(
        default_factory=dict, metadata={"help": "Settings."}
    )


@dataclass(frozen=True, kw_only=True)
class VaryParams(Params):
    vars: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={"help": "A value for a variable.", "flag": "var", "complete": "variable"},
    )


@dataclass(frozen=True, kw_only=True)
class AddParams(Params):
    name: str = field(metadata={"help": "A name.", "positional": True})
    secret: str | None = field(
        default=None, metadata={"help": "Its secret.", "secret": True, "ask": True}
    )
    note: str | None = field(default=None, metadata={"help": "A note.", "ask": True})


@dataclass(frozen=True, kw_only=True)
class SealParams(Params):
    path: str | None = field(default=None, metadata={"help": "A file.", "ask": True})
    passphrase: str = field(metadata={"help": "Its passphrase.", "secret": True, "confirm": True})


class _Demo(Handler):
    module = "demo"
    safety_tier = "S0"


class Say(_Demo):
    """Echo text back."""

    name = "demo.say"
    params_cls = SayParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        loud = (Issue("DEMO_WARN", "just a warning", "ignore it"),) if p.mode == "loud" else ()
        report = {
            "text": p.text,
            "color": p.color,
            "times": p.times,
            "tenant": self.context.tenant.name,
            "environment": self.context.tenant.environment,
            "table": p.table,
        }
        return Outcome(report=report, warnings=loud)


class RowsOp(_Demo):
    """Give some rows."""

    name = "demo.rows"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"rows": [{"id": i, "name": f"<n{i}>"} for i in range(3)]})


_CATEGORIES = {
    "not_found": ErrorCategory.NOT_FOUND,
    "permission": ErrorCategory.PERMISSION,
    "conflict": ErrorCategory.CONFLICT,
    "invalid": ErrorCategory.INVALID_INPUT,
}


class Fail(_Demo):
    """Fail on purpose."""

    name = "demo.fail"
    params_cls = FailParams

    def on_handle(self, request: Request) -> Outcome:
        kind = request.params.kind
        if kind == "partial":
            return Outcome(
                Status.PARTIAL,
                report={"done": 1},
                warnings=(Issue("DEMO_SKIPPED", "1 item skipped", "retry it"),),
            )
        raise HandlerError(_CATEGORIES[kind], "DEMO_" + kind.upper(), f"failed: {kind}", "again")


class Login(_Demo):
    """Take a secret."""

    name = "demo.login"
    params_cls = LoginParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"length": len(request.params.password)})


class Count(_Demo):
    """Take a number."""

    name = "demo.count"
    params_cls = CountParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"n": request.params.n})


class FetchMany(_Demo):
    """Fetch in batches."""

    name = "demo.fetch_many"
    params_cls = CountParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"n": request.params.n})


class Install(_Demo):
    """Install features, kits and packages."""

    name = "demo.install"
    params_cls = InstallParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        return Outcome(report={"features": p.features, "kit": p.kit, "package": p.package})


class Set(_Demo):
    """Report the settings."""

    name = "demo.set"
    params_cls = SetParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"settings": dict(request.params.settings)})


class Vary(_Demo):
    """Report the variables, whose flag is `--var`."""

    name = "demo.vary"
    params_cls = VaryParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"vars": dict(request.params.vars)})


class Add(_Demo):
    """Report what was given, never the secret."""

    name = "demo.add"
    params_cls = AddParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        length = None if p.secret is None else len(p.secret)
        return Outcome(report={"name": p.name, "length": length, "note": p.note})


class Seal(_Demo):
    """Report what was given, never the passphrase."""

    name = "demo.seal"
    params_cls = SealParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        return Outcome(report={"path": p.path, "length": len(p.passphrase)})


class Tables(_Demo):
    """List the tables (the names a `table` field completes)."""

    name = "demo.tables"

    def on_handle(self, request: Request) -> Outcome:
        tables = [{"name": "orders", "kept": True}, {"name": "customers", "kept": True}]
        return Outcome(report={"tables": [*tables, {"name": "old", "kept": False}]})


@dataclass(frozen=True, kw_only=True)
class VisitParams(Params):
    to: str = field(metadata={"help": "Another tenant.", "complete": "tenant", "positional": True})


class Visit(_Demo):
    """Name another tenant (its names come from a command that needs none)."""

    name = "demo.visit"
    params_cls = VisitParams

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"to": request.params.to})


class Import(_Demo):
    """Bring something in."""

    name = "demo.import"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"imported": True})


class Peek(_Demo):
    """Peek (hidden)."""

    name = "demo.peek"
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class Helper(_Demo):
    """Help another operation (child-only)."""

    name = "demo.helper"
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


DEMO = ModuleSpec(
    "demo",
    ModuleConfig,
    (Say, RowsOp, Fail, Login, Count, FetchMany, Install, Set, Add, Seal, Tables, Visit)
    + (Vary, Import, Peek, Helper),
    names={
        "table": NameSource("demo.tables", key="tables", where={"kept": True}),
        "variable": NameSource("demo.tables", key="tables", suffix="="),
    },
)


def keeper(word: str, shortcut: Shortcut) -> ModuleSpec:
    """A module that fills shortcut `word` (as artifacts will `@last`)."""
    return ModuleSpec("keeper", ModuleConfig, (), shortcuts={word: shortcut})


type Run = Callable[..., tuple[int, str, str]]


# toft's managing modules but runs and artifacts: these tests keep no run history (a test that
# needs one registers a fake store) and fill the shortcut words with modules of their own, so
# a change to either module never changes them. Notebook's doctor sees the fake machine every
# unit test has (tests/unit/conftest.py).
MANAGING = tuple(m for m in modules.MANAGING if m.name not in ("runs", "artifacts"))


@pytest.fixture
def specs() -> tuple[ModuleSpec, ...]:
    """toft's modules and the demo module: what every command that `run` runs has. A file that
    tests another module has a `specs` of its own."""
    return (*MANAGING, DEMO)


@pytest.fixture
def terminal() -> dict[str, bool | None]:
    """Whether stdin and stdout are a terminal for the commands `run` runs: None leaves them
    as they are (pytest's capture is none); `tty` and `no_tty` set it."""
    return {"tty": None}


@pytest.fixture
def run(capsys, monkeypatch, terminal, specs) -> Run:
    """`run(*argv)`: the CLI's exit code, stdout and stderr, with the modules `specs` (another list
    for one call: `run(*argv, specs=...)`). stdin and stdout are made a terminal or not at each
    call, as pytest swaps its own stdout in after the fixtures."""
    usual = specs

    def call(*argv: str, specs: Sequence[ModuleSpec] = usual) -> tuple[int, str, str]:
        return run_cli(argv, capsys, monkeypatch, tty=terminal["tty"], specs=specs)

    return call


@pytest.fixture
def acme(run) -> None:
    """The tenant acme (and personal), made with `toft tenant create acme`."""
    assert run("tenant", "create", "acme")[0] == 0


@pytest.fixture
def tty(terminal) -> None:
    """stdin and stdout are a terminal."""
    terminal["tty"] = True


@pytest.fixture
def no_tty(terminal) -> None:
    """stdin is no terminal (a pipe, say)."""
    terminal["tty"] = False


@pytest.fixture
def pressed_as_it_closes(monkeypatch) -> Iterator[Callable[[int], list[int]]]:
    """Sends a signal as the command's session closes, its answer printed by then: what it sent.
    The session is closed after the test, as the command's process would end here."""
    real, stopped = Session.close, []

    def sends(signum: int) -> list[int]:
        sent = []

        def close(self) -> None:
            if not sent:
                sent.append(signum)
                stopped.append(self)
                signal.raise_signal(signum)
            real(self)

        monkeypatch.setattr(Session, "close", close)
        return sent

    yield sends
    for session in stopped:
        real(session)
