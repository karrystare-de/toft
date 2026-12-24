"""The pipeline plugin's fixtures: a DuckDB connection locked in by core's sandbox, as the
pipeline's own steps open one, and OPS put back after every test, so an op a test registers is
never there for the next. For saved pipelines, a session in tenant t (`s`) and one in personal
beside it (`personal`), both with the ops of `fakes.py`. For the runner, `lakes`, a
real session that can start no runtime, and `jobs`, the same lakes in one whose runtime calls run
here, through the whole ticket path, with what its sources read: `local`, `api` and `raw`. Both
open a copy of one home made once for the worker (`lakes_home`). And what the tests share to check
a result."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.contracts import ExecutionResult, Issue, Status, Ticket
from toft.core import sql
from toft.core.config import ModuleConfig
from toft.dispatch import Dispatcher, NullRunStore
from toft.dispatch._inline import InlineExecutor
from toft.runtimes.configs import RuntimesConfig
from toft.session import Session
from toft.tenants import MODULE as TENANTS
from toft.testing import FakeServer, Made, MemorySecrets, add_profile, inline_session
from toft.vault.configs import VaultConfig
from toft_pipeline.ops import register

from .fakes import FAKES, kept_ops
from .operations import document
from .running import DISTANT, PROBE, RUNNABLE, forget_probes, orders


@pytest.fixture(autouse=True)
def ops_put_back() -> Iterator[None]:
    with kept_ops():
        yield


@pytest.fixture
def lists(tmp_path: Path) -> Path:
    """The one folder the sandboxed connection may read: where list variables' Parquet files
    are written, as a run's temp scope will hold them."""
    folder = tmp_path / "lists"
    folder.mkdir()
    return folder


@pytest.fixture
def sandboxed(tmp_path: Path, lists: Path) -> Iterator[Any]:
    """An in-memory DuckDB connection under `toft.core.sql`'s sandbox: files only in `lists`,
    its spill files under `tmp_path`, no extension."""
    import duckdb

    con = sql.sandboxed(duckdb.connect, tmp_path, [lists])
    try:
        yield con
    finally:
        con.close()


@pytest.fixture
def fake_ops() -> None:
    """The test's pipelines have the fake ops."""
    for op in FAKES:
        register(op)


@pytest.fixture
def s(fake_ops: None) -> Iterator[Session]:
    with inline_session() as session:
        yield session


@pytest.fixture
def personal(s: Session) -> Iterator[Session]:
    """A personal session beside `s` (tenant t, which made personal with it)."""
    with inline_session("personal") as session:
        yield session


@pytest.fixture(scope="session")
def made_homes(tmp_path_factory: pytest.TempPathFactory) -> Made:
    return Made(tmp_path_factory.mktemp("made"))


@pytest.fixture
def lakes_home(made_homes: Made) -> Path:
    """TOFT_HOME with tenant t (and personal), the lakes `sales` and `hr` (confidential), and
    `sales.orders` with ids 0 to 5: a copy, which no session has open."""

    def make() -> None:
        with Dispatcher(None, {}, NullRunStore()) as tenants:
            tenants.register(TENANTS)
            ok(tenants.dispatch("tenant.create", name="t"))
        with real_session() as session:
            for scope, level in (("work/sales", "internal"), ("work/hr", "confidential")):
                new = {"scope": scope, "kind": "lake", "classification": level}
                ok(session.dispatch("storage.create", **new))
            ok(session.dispatch("dataset.write", orders(6), table="sales.orders"))

    return made_homes.copy("lakes", make)


@pytest.fixture
def lakes(lakes_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """A real session, as a notebook opens one, whose runtimes make and install nothing: a call
    that needs a runtime fails, so what passes ran in main (ADR 0004). It has the lakes of
    `lakes_home`, the ops of `running.py` and its module `probe`."""
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, PROBE))
    for op in RUNNABLE:
        register(op)
    forget_probes()
    with real_session() as session:
        yield session


@pytest.fixture
def jobs(lakes_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """`lakes`, with the module `distant` too, in a session that runs a runtime's calls inline."""
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, PROBE, DISTANT))
    for op in RUNNABLE:
        register(op)
    forget_probes()
    with inline_session() as session:
        yield session


@pytest.fixture
def app_db(tmp_path: Path) -> Path:
    """An SQLite file outside TOFT_HOME: 5 orders, 3 of them in EU."""
    path = tmp_path / "app.db"
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, region TEXT, amount REAL)")
        rows = [(1, "EU", 10.5), (2, "US", 7.0), (3, "EU", 3.25), (4, "EU", 8.0), (5, "US", 1.0)]
        con.executemany("INSERT INTO orders VALUES (?, ?, ?)", rows)
    con.close()
    return path


@pytest.fixture
def local(jobs, app_db) -> str:
    """Profile `local`: SQLite on `app_db`."""
    add_profile(jobs, "local", "sqlite", settings={"path": str(app_db)})
    return "local"


@pytest.fixture
def api(jobs, monkeypatch) -> FakeServer:
    """What profile `crm` reaches: https://api.test/base."""
    fake = FakeServer()
    monkeypatch.setattr("toft_httpapi.engines.open_transport", lambda: fake)
    add_profile(
        jobs,
        "crm",
        "http",
        secret="tok",
        settings={"base_url": "https://api.test/base", "login": "bearer"},
    )
    return fake


@pytest.fixture
def raw(jobs, tmp_path) -> Callable[[str, str], None]:
    """`raw(path, text)` puts a file in the scope `raw`."""
    ok(jobs.dispatch("storage.create", scope="raw", classification="internal"))
    folder = Path(ok(jobs.dispatch("storage.path", scope="raw"))["path"])

    def put(path: str, text: str) -> None:
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding="utf-8", newline="\n")

    return put


@pytest.fixture
def tickets(monkeypatch: pytest.MonkeyPatch) -> list[Ticket]:
    """Each ticket a session's executor hands to a runtime, as it does."""
    seen: list[Ticket] = []
    run = InlineExecutor.ticket_run

    def ticket_run(self: InlineExecutor, ticket: Ticket, value: Any) -> Any:
        seen.append(ticket)
        return run(self, ticket, value)

    monkeypatch.setattr(InlineExecutor, "ticket_run", ticket_run)
    return seen


def real_session(**more: ModuleConfig) -> Session:
    configs = {
        "vault": VaultConfig(secret_store=MemorySecrets()),  # never the keychain
        "runtimes": RuntimesConfig(auto_create=False, auto_install=False),
        **more,
    }
    return Session("t", configs=configs)


def ok(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call that succeeded, with no warning, as its JSON gives it."""
    assert result.status is Status.SUCCESS, result.errors
    assert result.warnings == (), result.warnings
    return json.loads(json.dumps(dict(result.report)))


def refused(result: ExecutionResult, code: str) -> Issue:
    """The one error of a call that failed with `code`."""
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code], result.errors
    return result.errors[0]


def save(s: Session, name: str = "orders", expr: str = "amount > 1", **fields: Any) -> dict:
    return ok(s.dispatch("pipeline.save", document=document(name, expr, **fields)))
