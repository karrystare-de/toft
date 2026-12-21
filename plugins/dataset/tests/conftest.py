"""The dataset plugin's fixture, an inline session with one lake, `sales` (work/sales), and
what its tests share: a table of orders, checks on a result, and the calls they make."""

from __future__ import annotations

import datetime as dt
import decimal
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import toft_dataset
from toft.contracts import Issue, Status
from toft.dispatch import Dispatcher, NullRunStore
from toft.runtimes.configs import RuntimesConfig
from toft.session import Session
from toft.tenants import MODULE as TENANTS
from toft.testing import MemorySecrets, inline_session
from toft.vault.configs import VaultConfig


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_dataset.MODULE,)) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        yield session


@pytest.fixture
def main() -> Iterator[Session]:
    """A real session on a fresh home, with lake `sales`, as a notebook opens one: its
    runtimes are the real ones, set to make and install nothing, so a call that needs a
    runtime fails (RUNTIME_NOT_FOUND) instead of starting one. A call that passes ran in
    main (ADR 0004)."""
    with Dispatcher(None, {}, NullRunStore()) as tenants:
        tenants.register(TENANTS)
        ok(tenants.dispatch("tenant.create", name="t"))
    configs = {
        "vault": VaultConfig(secret_store=MemorySecrets()),  # never the keychain
        "runtimes": RuntimesConfig(auto_create=False, auto_install=False),
    }
    with Session("t", configs=configs) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        yield session


def orders(n: int = 2, note: str = "x") -> pa.Table:
    return pa.table(
        {
            "id": pa.array(range(n), pa.int64()),
            "amt": pa.array(
                [decimal.Decimal("1.50"), None][:n] + [None] * max(0, n - 2), pa.decimal128(18, 2)
            ),
            "ts": pa.array(
                [dt.datetime(2026, 12, 6, tzinfo=dt.UTC)] * n, pa.timestamp("us", "UTC")
            ),
            "note": pa.array([note] * n, pa.string()),
        }
    )


def ok(res: Any) -> Any:
    assert res.status is Status.SUCCESS, res.errors
    return res


def error(res: Any) -> Issue:
    assert res.status is Status.FAILED, res.report
    (e,) = res.errors
    assert e.hint, e.code
    return e


def write(s: Session, table: str, value: Any, **params: Any) -> Any:
    return s.dispatch("dataset.write", value, table=table, **params)


def read(s: Session, table: str, **params: Any) -> Any:
    return s.dispatch("dataset.fetch_all", table=table, **params)


def own(report: Any) -> dict[str, Any]:
    """A write's own report: main adds the deferred writes it applied as `effects`."""
    return {k: v for k, v in report.items() if k != "effects"}


def lake_table_artifacts(s: Session) -> list[str]:
    found = s.dispatch("artifacts.find", type="lake_table").raise_for_error()
    return sorted(a["name"] for a in found.report["artifacts"])


def lake_folder(s: Session, scope: str = "work/sales") -> Path:
    return Path(s.dispatch("storage.path", scope=scope).raise_for_error().report["path"])


def tables(s: Session, **params: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in ok(s.dispatch("dataset.tables", **params)).report["tables"]]


def artifact_ids(s: Session, status: str = "active") -> dict[str, str]:
    found = s.dispatch("artifacts.find", type="lake_table", status=status).raise_for_error()
    return {a["name"]: a["id"] for a in found.report["artifacts"]}


def as_json(res: Any) -> str:
    """The whole result as JSON text, as it is kept and shown: what no value may be in."""
    return json.dumps(res.to_dict(), default=str)
