"""What the runs module's tests share: a `probe` module registered beside toft's own, a session
in the tenant acme, and readers of the runs catalog as SQLite holds it.

`probe.ok` writes `say` to stderr `times` times, logs `logs` as `probe`, and reports its
text (a history key), lines (not one) and the artifact A1; `probe.partial` finishes partly;
`probe.fail` fails quoting its secret; `probe.boom` raises a bug quoting it; `probe.parent`
runs `probe.ok` and `probe.nest`, which runs `probe.ok`; `probe.secret` reports its secret,
naming no history key (as `vault.secret`); `probe.stop` is stopped by Ctrl-C."""

from __future__ import annotations

import logging
import sqlite3
import sys
import threading
import traceback
import warnings
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import pytest

from toft import modules
from toft.contracts import ErrorCategory, Issue, Status
from toft.core.config import Config, ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.session import Session
from toft.sessions.catalog import JobRecord

MARKER = "hunter2-marker-secret"  # a secret: it must reach no byte of the runs catalog
# secrets no param names, found only by their shape or marked by what resolved them: each
# holds LEAK, so a test greps for that
LEAK = "LEAKMARK"
VAULT_SECRET = f"{LEAK}-vault-resolved"
CONNECTIONS = (
    f"host=db.internal port=5432 user=scott password={LEAK}-pg dbname=prod",
    f"oracle scott/{LEAK}-ora@db:1521/svc",
    f"postgres://app:{LEAK}@x/y@db.internal/prod",
    f"DB_PASSWORD={LEAK}-db client_secret={LEAK}-cs PGPASSWORD={LEAK}-pgpw",
    f"https://acct.blob.core.windows.net/c?sv=1&sig={LEAK}-sas",
    f"Authorization: Bearer {LEAK}-bearer-0123456789",
)


@dataclass(frozen=True, kw_only=True)
class Login(Config):
    user: str = "app"
    password: str = ""


@dataclass(frozen=True, kw_only=True)
class OkParams(Params):
    text: str = field(default="hi", metadata={"help": "What to report.", "positional": True})
    token: str | None = field(default=None, metadata={"help": "A secret.", "secret": True})
    binds: dict[str, Any] = field(default_factory=dict, metadata={"help": "Bound values."})
    login: Login | dict[str, Any] | None = field(
        default=None, metadata={"help": "A nested config, or its fields."}
    )
    say: str | None = field(default=None, metadata={"help": "What to write to stderr."})
    times: int = field(default=1, metadata={"help": "How often to write it."})
    logs: str | None = field(default=None, metadata={"help": "What to log as `probe`."})
    dry_run: bool = field(default=False, metadata={"help": "Said, and nothing more."})


class _Probe(Handler):
    module = "probe"
    safety_tier = "S0"
    params_cls = OkParams


class Ok(_Probe):
    """Succeed, writing to stderr when asked."""

    name = "probe.ok"
    reads_only = True
    history_keys = ("text", "n", "flag")

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        if p.say is not None:
            for _ in range(p.times):
                print(p.say, file=sys.stderr)
        if p.logs is not None:
            logging.getLogger("probe").warning(p.logs)
        report = {"text": p.text, "lines": [p.token, p.binds], "n": 3, "flag": True}
        return Outcome(report=report, artifacts=("A1",))


class Partial(_Probe):
    """Finish only partly."""

    name = "probe.partial"

    def on_handle(self, request: Request) -> Outcome:
        warning = Issue("SOME_SKIPPED", "skipped 2", "Run it again for them.")
        return Outcome(status=Status.PARTIAL, warnings=(warning,))


class Fail(_Probe):
    """Fail, quoting its secret in the message (a careless handler)."""

    name = "probe.fail"

    def on_handle(self, request: Request) -> Outcome:
        print(f"failing with {request.params.token}", file=sys.stderr)
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "PROBE_BAD",
            f"bad token {request.params.token}",
            f"fix {request.params.token}",
        )


class Boom(_Probe):
    """Raise a bug whose message holds the secret."""

    name = "probe.boom"

    def on_handle(self, request: Request) -> Outcome:
        raise ValueError(f"cannot use {request.params.token}")


class Parent(_Probe):
    """Run two children, one of them nested."""

    name = "probe.parent"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        print("parent says", file=sys.stderr)
        self.context.dispatch("probe.ok", text="child", say="child says")
        self.context.dispatch("probe.nest")
        return Outcome()


class Nest(_Probe):
    """A child with its own child."""

    name = "probe.nest"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("probe.ok", text="grandchild")
        return Outcome()


class Secret(_Probe):
    """Report a secret, as `vault.secret` does; it names no history key."""

    name = "probe.secret"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"value": request.params.token})


class Stop(_Probe):
    """Stopped by Ctrl-C half way."""

    name = "probe.stop"
    stopped: ClassVar[list[str]] = []  # the runs it was stopped in

    def on_handle(self, request: Request) -> Outcome:
        print("stopping", file=sys.stderr)
        self.stopped.append(request.run_id)
        raise KeyboardInterrupt


class Vault(_Probe):
    """A fake `vault.secret`: resolves a secret no param holds and marks it secret."""

    name = "probe.vault"
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        self.context.mark_secret(VAULT_SECRET)
        return Outcome(report={"value": VAULT_SECRET})


class Leak(_Probe):
    """Every other way a careless operation could write a secret down: by logging, a
    warning, a printed traceback, connection strings in an error, a child's secret printed
    by its parent, and the vault's secret printed and raised."""

    name = "probe.leak"

    def on_handle(self, request: Request) -> Outcome:
        token = request.params.token
        logging.getLogger("probe.leak").error("logged %s", token)  # logging's last resort
        warnings.warn(f"warned {token}", stacklevel=1)
        try:
            raise RuntimeError(f"inner {token}")
        except RuntimeError:
            traceback.print_exc()
        self.context.dispatch("probe.ok", token=f"{token}-child")
        print(f"the child's is {token}-child", file=sys.stderr)
        for text in CONNECTIONS:
            print(f"cannot reach {text}", file=sys.stderr)
        resolved = self.context.dispatch("probe.vault").report["value"]
        print(f"connecting with {resolved}", file=sys.stderr)
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "PROBE_DOWN",
            f"login {resolved} refused; " + "; ".join(CONNECTIONS),
            f"check {resolved}",
        )


class Threaded(_Probe):
    """Run `probe.ok` as a child from a thread of its own."""

    name = "probe.threaded"

    def on_handle(self, request: Request) -> Outcome:
        worker = threading.Thread(
            target=self.context.dispatch, args=("probe.ok",), kwargs={"say": "from a thread"}
        )
        worker.start()
        worker.join()
        return Outcome()


PROBE = ModuleSpec(
    "probe",
    ModuleConfig,
    (Ok, Partial, Fail, Boom, Parent, Nest, Secret, Stop, Vault, Leak, Threaded),
)


@pytest.fixture
def specs() -> tuple[ModuleSpec, ...]:
    """The modules of each session and command here: toft's own and the probe. A file that needs
    another module has a `specs` of its own."""
    return (*modules.MANAGING, PROBE)


@pytest.fixture
def home(create) -> Path:
    """TOFT_HOME with the tenant acme (and personal)."""
    return create("acme")


@pytest.fixture
def s(home, specs) -> Iterator[Session]:
    """A session in acme, with a token."""
    with Session("acme", specs=specs) as session:
        yield session


@pytest.fixture
def running_job(s, start_job) -> JobRecord:
    """A job of `s`'s that runs (its worker waits to be told to stop), its run `running`."""
    return start_job(s)


def catalog_bytes(home: Path, tenant: str = "acme") -> bytes:
    """Every byte of the tenant's runs catalog, its WAL files too."""
    folder = home / "tenants" / tenant / "catalogs"
    return b"".join(p.read_bytes() for p in sorted(folder.glob("runs.sqlite*")))


def rows(home: Path, sql: str = "SELECT * FROM runs ORDER BY id", tenant: str = "acme") -> list:
    """The tenant's runs catalog, read with sqlite3 itself."""
    path = home / "tenants" / tenant / "catalogs" / "runs.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(sql)]


def ok(result) -> dict[str, Any]:
    assert result.ok, result.errors
    return dict(result.report)


def runs(s, **kw) -> list[dict[str, Any]]:
    return ok(s.dispatch("runs.list", **kw))["runs"]


def show(s, run_id: str) -> dict[str, Any]:
    return ok(s.dispatch("runs.show", run_id=run_id))


def err(result) -> Issue:
    assert not result.ok
    (error,) = result.errors
    assert error.hint  # every refusal says how to fix it
    return error
