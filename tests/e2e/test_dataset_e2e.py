"""End to end: the dataset plugin in main and in a real runtime, with no fake anywhere.

`runtimes download dataset echo` fills the package store (toft, the dataset plugin and its
`run` extra, and the internal echo plugin, whose source reads in a runtime); it is the only
step that may use the network. Then, offline, a table is written from main and reads back
with no runtime made (ADR 0004), and echo's `fetch_all(to=)` runs in a real runtime: the
first runtime call makes the `default` runtime and installs both features, and the worker
runs the `dataset.write` child there, which writes the second table and has main register it
once the job is done."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pytest

import toft_echo
from toft.contracts import ExecutionResult, Status
from toft.dispatch import Dispatcher, NullRunStore
from toft.modules import MODULES
from toft.session import Session
from toft.tenants import MODULE as TENANTS
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig

pytestmark = pytest.mark.e2e

ROWS = pa.table({"id": pa.array([1, 2, 3], pa.int64()), "name": ["a", "b", "c"]})
DEAD = "http://127.0.0.1:9"  # the discard port: nothing listens, so a download fails at once
PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")


def offline(mp: pytest.MonkeyPatch) -> None:
    """No network from here on: uv is told to stay offline, and every proxy is a dead one."""
    mp.setenv("UV_OFFLINE", "1")
    for name in PROXIES:
        for spelled in (name, name.lower()):  # uv reads both on Linux
            mp.setenv(spelled, DEAD)
    for spelled in ("NO_PROXY", "no_proxy"):
        mp.delenv(spelled, raising=False)


def ok(res: ExecutionResult) -> ExecutionResult:
    assert res.status is Status.SUCCESS, (res.operation, res.errors)
    return res


@dataclass
class World:
    downloaded: dict[str, Any]
    written: ExecutionResult
    back: ExecutionResult
    runtimes_after_main: list[dict[str, Any]]
    copied: ExecutionResult
    copy: ExecutionResult
    tables: list[dict[str, Any]]
    copied_run: dict[str, Any]


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    home = tmp_path_factory.mktemp("e2e-dataset") / "toft_home"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TOFT_HOME", str(home))
        mp.delenv("TOFT_TENANT", raising=False)
        with Dispatcher(None, {}, NullRunStore()) as tenants:
            tenants.register(TENANTS)
            ok(tenants.dispatch("tenant.create", name="acme"))
        vault = {"vault": VaultConfig(secret_store=MemorySecrets())}  # never the keychain
        with Session("acme", configs=vault, specs=(*MODULES, toft_echo.MODULE)) as s:
            downloaded = ok(s.dispatch("runtimes.download", features=["dataset", "echo"]))
            offline(mp)
            ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
            written = s.dispatch("dataset.write", ROWS, table="sales.orders")
            back = s.dispatch("dataset.fetch_all", table="sales.orders")
            after_main = [dict(r) for r in ok(s.dispatch("runtimes.list")).report["runtimes"]]
            copied = s.dispatch("echo.fetch_all", n=5, to="sales.copy")
            copy = s.dispatch("dataset.fetch_all", table="sales.copy")
            tables = [dict(t) for t in ok(s.dispatch("dataset.tables")).report["tables"]]
            copied_run = dict(s.dispatch("runs.show", run_id=copied.run_id).report)
            yield World(
                dict(downloaded.report),
                written,
                back,
                after_main,
                copied,
                copy,
                tables,
                copied_run,
            )


def test_a_table_written_from_main_reads_back_with_no_runtime(world: World) -> None:
    report = ok(world.written).report
    assert (report["table"], report["rows"], report["created"]) == ("sales.orders", 3, True)
    assert "runtime" not in report  # it ran in main
    back = ok(world.back)
    assert back.value.sort_by("id").equals(ROWS)
    assert back.classification == "internal"  # the lake's level
    assert world.runtimes_after_main == []  # no runtime was made for either


def test_a_runtime_source_writes_a_second_table_inside_a_real_runtime(world: World) -> None:
    copied = ok(world.copied)
    assert copied.report["runtime"] == "default"
    installed = {f.strip() for f in copied.report["installed"].split(",")}
    assert installed == {"dataset", "echo"}  # first use
    assert copied.value is None
    written = copied.report["written"]
    assert (written["table"], written["rows"], written["created"]) == ("sales.copy", 5, True)
    (effect,) = copied.report["effects"]  # main registered the new table after the job
    assert (effect["type"], effect["name"]) == ("lake_table", "sales.copy")
    children = [c["operation"].strip() for c in world.copied_run["children"]]
    assert "dataset.write" in children  # the write ran in the runtime, as a child
    assert ok(world.copy).value.num_rows == 5
    assert [(t["table"], t["registered"]) for t in world.tables] == [
        ("sales.copy", True),
        ("sales.orders", True),
    ]
