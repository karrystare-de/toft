"""The pipeline plugin's fixtures: a DuckDB connection locked in by core's sandbox, as the
pipeline's own steps will open one, and OPS put back after every test, so an op a test
registers is never there for the next. For saved pipelines, a session in tenant t (`s`) and
one in personal beside it (`personal`), both with the operations of `operations.py`, and what
the tests share to check a result."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.sql import sandbox_statements
from toft.session import Session, TenantCommands
from toft.testing import inline_session
from toft_pipeline.ops import register

from .fakes import FAKES, kept_ops
from .operations import specs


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

    con = duckdb.connect()
    try:
        for statement in sandbox_statements([lists], tmp_path):
            con.execute(statement)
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


def tenant_command(operation: str, **params: Any) -> None:
    """A tenant command (`tenant.archive`), as `toft tenant ...` runs it."""
    with TenantCommands() as tenants:
        ok(tenants.dispatch(operation, **params))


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


def document(name: str = "orders", expr: str = "amount > 1", **fields: Any) -> dict[str, Any]:
    """A pipeline as a caller gives it to be saved: read a table, keep some rows."""
    steps = [
        {"id": "read", "op": "fake_read", "args": {"table": "raw.orders"}},
        {"id": "big", "op": "fake_keep", "inputs": ["read"], "args": {"expr": expr}},
    ]
    return {"schema_version": 1, "name": name, "steps": steps, **fields}


def save(s: Session, name: str = "orders", expr: str = "amount > 1", **fields: Any) -> dict:
    return ok(s.dispatch("pipeline.save", document=document(name, expr, **fields)))
