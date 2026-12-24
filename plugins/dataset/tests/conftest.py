"""The dataset plugin's fixture, an inline session with one lake, `sales` (work/sales), and
what its tests share: a table of orders, checks on a result, and the calls they make."""

from __future__ import annotations

import datetime as dt
import decimal
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import deltalake
import pyarrow as pa
import pytest

import toft_dataset
from toft.contracts import Issue, Status
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.runtimes.configs import RuntimesConfig
from toft.session import Session
from toft.tenants import MODULE as TENANTS
from toft.testing import LINK_KINDS as LINK_KINDS
from toft.testing import MemorySecrets, inline_session, ok
from toft.vault.configs import VaultConfig
from toft_dataset.catalog import DatasetCatalog

MARK = "PLANTED"  # in the rows of `rows`, and in the names of the folders `one_file` has
BIG = 4_300_000  # numbers that weigh more than one scan reads (32 MiB), so each file has its own


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_dataset.MODULE,)) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        yield session


@pytest.fixture
def t(s: Session) -> Session:
    """`s` with sales.orders written: ids 0 and 1."""
    ok(write(s, "sales.orders", orders(2)))
    return s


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


def with_ids(*ids: int, note: str = "x") -> pa.Table:
    """Orders with these ids, the other columns as `orders` makes them."""
    return orders(len(ids), note=note).set_column(0, "id", pa.array(ids, pa.int64()))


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
    """A write's own report: main adds the deferred writes it applied as `effects`. Without the
    table's id, which `test_write_read.py` looks at."""
    return {k: v for k, v in report.items() if k not in ("effects", "table_id")}


def lake_table_artifacts(s: Session) -> list[str]:
    found = s.dispatch("artifacts.find", type="lake_table").raise_for_error()
    return sorted(a["name"] for a in found.report["artifacts"])


def lake_folder(s: Session, scope: str = "work/sales") -> Path:
    return Path(s.dispatch("storage.path", scope=scope).raise_for_error().report["path"])


def lake_id(s: Any, scope: str = "work/sales") -> str:
    """What a table's `table_id` begins with, whatever the lake's alias is."""
    return str(ok(s.dispatch("storage.show", scope=scope)).report["id"])


def table_locks(s: Session, table: str = "orders") -> Path:
    """The folder of the table's locks, beside it in the lake."""
    return lake_folder(s) / "toft.locks" / table


def tables(s: Session, **params: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in ok(s.dispatch("dataset.tables", **params)).report["tables"]]


def artifact_ids(s: Session, status: str = "active") -> dict[str, str]:
    found = s.dispatch("artifacts.find", type="lake_table", status=status).raise_for_error()
    return {a["name"]: a["id"] for a in found.report["artifacts"]}


UNIQUE = [{"type": "unique", "columns": ["id"]}]
NOT_NULL = {"type": "not_null", "column": "id"}


def annotate(s: Session, table: str = "sales.orders", note: str = "The web shop's orders.") -> Any:
    return s.dispatch("dataset.annotate", table=table, note=note)


def contract(s: Session, table: str = "sales.orders", **params: Any) -> Any:
    return s.dispatch("dataset.contract", table=table, **params)


def drop(s: Session, table: str = "sales.orders") -> str:
    """Drop the table: its trash id."""
    return str(ok(s.dispatch("dataset.drop", table=table)).report["trash_id"])


def contract_rules(s: Session, table: str = "sales.orders") -> list[dict[str, Any]]:
    """The rules of the table's contract, as show says them."""
    return list(shown(s, table)["contract"]["rules"])


def dataset_catalog() -> DatasetCatalog:
    """Tenant t's dataset catalog, open, for what no operation does: damaging a row."""
    return DatasetCatalog.for_tenant(TenantContext.at(toft_home(), "t"))


def shown(s: Session, table: str = "sales.orders") -> dict[str, Any]:
    return dict(ok(s.dispatch("dataset.show", table=table)).report)


def history(s: Session) -> str:
    """Every run the tenant keeps, whole, as JSON text: what no value may be in."""
    found = ok(s.dispatch("runs.recent", limit=1000)).report["runs"]
    return json.dumps(
        [dict(ok(s.dispatch("runs.show", run_id=r["run_id"])).report) for r in found], default=str
    )


def as_json(res: Any) -> str:
    """The whole result as JSON text, as it is kept and shown: what no value may be in."""
    return json.dumps(res.to_dict(), default=str)


def rows(n: int, first: int = 0) -> pa.Table:
    """Rows in partition `p`, with the mark in every text."""
    ids = range(first, first + n)
    return pa.table(
        {
            "id": pa.array(ids, pa.int64()),
            "note": [f"{MARK} {i % 7}" for i in ids],
            "u": [f"{MARK} {i * 7919}" for i in ids],
            "p": [MARK] * n,
        }
    )


@pytest.fixture
def one_file(s: Session, capfd: pytest.CaptureFixture[str]) -> Iterator[Session]:
    """`s` with sales.good, and sales.t at version 0, in one file, in a folder named by a value.
    Whatever is done with them, the mark is then in nothing toft kept or printed."""
    ok(write(s, "sales.good", rows(1000)))
    folder = lake_folder(s)
    deltalake.write_deltalake(str(folder / "t"), rows(1000), partition_by=["p"])
    yield s
    out, err = capfd.readouterr()
    assert MARK not in out + err
    outside = [p for p in toft_home().rglob("*") if not p.is_relative_to(folder) and p.is_file()]
    kept = [p for p in outside if p.stat().st_size]  # not the session's lock, which is empty
    assert kept and [p for p in kept if MARK.encode() in p.read_bytes()] == []


@pytest.fixture
def big(s: Session) -> Session:
    """`s` with sales.t in six files, too big for a read to have opened them all at its start,
    and small on disk."""
    numbers = pa.table({"id": pa.nulls(BIG, pa.int64()).fill_null(0)})
    plain = deltalake.WriterProperties(
        compression="ZSTD",
        max_row_group_size=BIG,
        default_column_properties=deltalake.ColumnProperties(dictionary_enabled=False),
    )
    for _ in range(6):
        deltalake.write_deltalake(
            str(lake_folder(s) / "t"), numbers, mode="append", writer_properties=plain
        )
    return s
