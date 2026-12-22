"""End to end: the dataset plugin in main and in a real runtime, with no fake anywhere.

`runtimes download dataset echo` fills the package store (toft, the dataset plugin and its
`run` extra, and the internal echo plugin, whose source reads in a runtime); it is the only
step that may use the network. Then, offline, a table is written from main and reads back
with no runtime made (ADR 0004), and echo's `fetch_all(to=)` runs in a real runtime: the
first runtime call makes the `default` runtime and installs both features, and the worker
runs the `dataset.write` child there, which writes the second table and has main register it
once the job is done. The second table then gets a contract, which the next such write breaks in
the runtime, and the doctor opens every table there. Last, another process sets that contract
while such a job starts, or writes: never both go through."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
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


WAIT_S = 120  # for a job to begin to write: far more than any takes
# a second process of the user's: it runs each operation it reads, and prints what came of it
OTHER = """
import json, sys
from toft.session import Session
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig

with Session("acme", configs={"vault": VaultConfig(secret_store=MemorySecrets())}) as s:
    print("ready", flush=True)
    for line in iter(sys.stdin.readline, ""):
        operation, params = json.loads(line)
        res = s.dispatch(operation, **params)
        print(json.dumps([[e.code, e.message] for e in res.errors]), flush=True)
"""


class Other:
    """A process that runs OTHER, ended with its block."""

    def __enter__(self) -> Other:
        self.proc = subprocess.Popen(
            [sys.executable, "-c", OTHER],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            encoding="utf-8",
        )
        assert self.proc.stdout is not None and self.proc.stdout.readline() == "ready\n"
        return self

    def __exit__(self, *_: object) -> None:
        self.proc.kill()
        self.proc.communicate()

    def runs(self, operation: str, **params: Any) -> list[list[str]]:
        """Run `operation` there: the code and message of each error."""
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps([operation, params]) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())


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
    refused: ExecutionResult
    kept: ExecutionResult
    doctor: ExecutionResult
    contested: list[Contested]
    held: Contested
    freed: list[list[str]]


@dataclass
class Contested:
    """A job's result, what another process's contract got meanwhile, and the table's version
    before and after both."""

    job: ExecutionResult
    contract: list[list[str]]
    versions: tuple[int, int]


def contest(s: Session, other: Other, rules: Any, *, writing: bool) -> Contested:
    """A job that writes sales.copy, while `other` sets the contract: as the job starts, or
    once it holds the table (`writing`; such a job is far too long to end first, and is then
    cancelled there, as the refusal's hint says)."""
    ok(s.dispatch("dataset.contract", table="sales.copy", clear=True))
    lake = Path(ok(s.dispatch("storage.path", scope="work/sales")).report["path"])
    before = ok(s.dispatch("dataset.show", table="sales.copy")).report["version"]
    size = {"n": 50_000_000, "batch": 1} if writing else {"n": 5}
    done: list[ExecutionResult] = []
    job = threading.Thread(
        target=lambda: done.append(s.dispatch("echo.fetch_all", to="sales.copy", **size))
    )
    job.start()
    until = time.monotonic() + WAIT_S
    while writing and not [*(lake / "toft.locks" / "copy").glob("use-*.lock")]:
        assert job.is_alive() and time.monotonic() < until, done
        time.sleep(0.05)
    refused = other.runs("dataset.contract", table="sales.copy", rules=rules)
    if writing:
        (run,) = ok(s.dispatch("runs.list", operation="echo.fetch_all", limit=1)).report["runs"]
        assert other.runs("runs.cancel", run_id=run["run_id"]) == []
    job.join()
    after = ok(s.dispatch("dataset.show", table="sales.copy")).report["version"]
    return Contested(done[0], refused, (before, after))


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
            rules = [{"type": "unique", "columns": [copy.value.column_names[0]]}]
            ok(s.dispatch("dataset.contract", table="sales.copy", rules=rules))
            refused = s.dispatch("echo.fetch_all", n=5, to="sales.copy")  # the same 5 rows
            kept = s.dispatch("dataset.fetch_all", table="sales.copy")
            doctor = s.dispatch("dataset.doctor", deep=True)
            with Other() as other:
                contested = [contest(s, other, rules, writing=False) for _ in range(3)]
                held = contest(s, other, rules, writing=True)
                freed = other.runs("dataset.contract", table="sales.copy", rules=rules)
            yield World(
                dict(downloaded.report),
                written,
                back,
                after_main,
                copied,
                copy,
                tables,
                copied_run,
                refused,
                kept,
                doctor,
                contested,
                held,
                freed,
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


def test_a_contract_is_checked_inside_a_real_runtime(world: World) -> None:
    refused = world.refused
    assert refused.status is Status.FAILED
    assert [e.code for e in refused.errors] == ["CONTRACT_FAILED"]
    assert "rule 1 (unique): 5 violations" in refused.errors[0].message
    assert refused.report["runtime"] == "default"  # DuckDB ran there, not in main
    assert ok(world.kept).value.num_rows == 5  # nothing was written


def test_the_deep_doctor_opens_every_table_in_a_real_runtime(world: World) -> None:
    doctor = ok(world.doctor)
    assert doctor.warnings == ()
    assert doctor.report["lakes"] == [
        {"lake": "sales", "scope": "work/sales", "tables": 2, "opened": 2, "issues": 0}
    ]
    assert doctor.report["not_opened"] == 0


def test_no_job_commits_under_another_contract_than_the_live_one(world: World) -> None:
    """Another process sets a contract the job's rows break, as the job starts: whichever is
    first, the contract is refused or the write is, and never do both go through."""
    for one in world.contested:
        before, after = one.versions
        codes = [e.code for e in one.job.errors]
        if one.contract:  # the job held the table first
            assert [code for code, _ in one.contract] == ["TABLE_BUSY"]
            assert (codes, after) == ([], before + 1)
        else:
            assert codes in (["CONTRACT_CHANGED"], ["CONTRACT_FAILED"]) and after == before


def test_a_contract_is_refused_while_a_job_writes_and_set_once_it_is_cancelled(
    world: World,
) -> None:
    ((code, message),) = world.held.contract
    assert code == "TABLE_BUSY"
    assert f"written by run {world.held.job.run_id}," in message  # the job, to look up or cancel
    assert world.held.job.status is not Status.SUCCESS
    before, after = world.held.versions
    assert after == before and world.freed == []
