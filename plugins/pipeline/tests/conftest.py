"""The pipeline plugin's fixtures: a DuckDB connection locked in by core's sandbox, as the
pipeline's own steps open one, and OPS put back after every test, so an op a test registers is
never there for the next. For saved pipelines, a session in tenant t (`s`) and one in personal
beside it (`personal`), both with the operations of `operations.py`. For the runner, `lakes`, a
real session that can start no runtime. And what the tests share to check a result."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.contracts import ExecutionResult, Issue, Status
from toft.core import sql
from toft.core.config import ModuleConfig
from toft.dispatch import Dispatcher, NullRunStore
from toft.runtimes.configs import RuntimesConfig
from toft.session import Session, TenantCommands
from toft.tenants import MODULE as TENANTS
from toft.testing import MemorySecrets, inline_session
from toft.vault.configs import VaultConfig
from toft_pipeline.ops import register

from .fakes import FAKES, kept_ops
from .operations import document, specs
from .running import PROBE, RUNNABLE, forget_probes, orders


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
def with_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every session of the test has the pipeline operations and the fake ops."""
    monkeypatch.setattr(modules, "MODULES", specs())
    for op in FAKES:
        register(op)


@pytest.fixture
def s(with_operations: None) -> Iterator[Session]:
    with inline_session() as session:
        yield session


@pytest.fixture
def personal(s: Session) -> Iterator[Session]:
    """A personal session beside `s` (tenant t, which made personal with it)."""
    with inline_session("personal") as session:
        yield session


@pytest.fixture
def lakes(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """A real session, as a notebook opens one, whose runtimes make and install nothing: a call
    that needs a runtime fails, so what passes ran in main (ADR 0004). It has the lakes `sales`
    and `hr` (confidential), `sales.orders` with ids 0 to 5, the pipeline operations, the ops
    of `running.py` and its module `probe`."""
    monkeypatch.setattr(modules, "MODULES", (*specs(), PROBE))
    for op in RUNNABLE:
        register(op)
    forget_probes()
    with Dispatcher(None, {}, NullRunStore()) as tenants:
        tenants.register(TENANTS)
        ok(tenants.dispatch("tenant.create", name="t"))
    with real_session() as session:
        for scope, level in (("work/sales", "internal"), ("work/hr", "confidential")):
            ok(session.dispatch("storage.create", scope=scope, kind="lake", classification=level))
        ok(session.dispatch("dataset.write", orders(6), table="sales.orders"))
        yield session


def real_session(**more: ModuleConfig) -> Session:
    configs = {
        "vault": VaultConfig(secret_store=MemorySecrets()),  # never the keychain
        "runtimes": RuntimesConfig(auto_create=False, auto_install=False),
        **more,
    }
    return Session("t", configs=configs)


def tenant_command(operation: str, **params: Any) -> None:
    """A tenant command (`tenant.archive`), as `toft tenant ...` runs it."""
    with TenantCommands() as tenants:
        done = tenants.dispatch(operation, **params)
    assert done.status is Status.SUCCESS, done.errors
    said = ["SECRETS_STAY"] if operation == "tenant.archive" else []
    assert [warning.code for warning in done.warnings] == said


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
