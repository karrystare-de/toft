"""Ctrl-C while DuckDB works for dataset: an SQL fetch, and a write's contract. DuckDB's own
answer to it comes between two of its tasks, which for these queries is minutes away. And
while deltalake merges, which answers it when it is done. A page's Cancel, which comes from
another thread (`Session.interrupt`), ends a query as Ctrl-C does."""

from __future__ import annotations

import itertools
import signal
import sys
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any

import deltalake
import duckdb
import pyarrow as pa
import pytest

from toft.core.interrupts import committed
from toft.dispatch import ended_run
from toft.runs.catalog import RunHistory
from toft.session import Session
from toft.testing import ctrl_c, ctrl_c_at
from toft_dataset.types.delta import commits, tables

from .conftest import contract, lake_folder, ok, orders, read, shown, table_locks, with_ids, write

FOREVER = "SELECT count(DISTINCT md5(i::VARCHAR)) AS n FROM range(3000000000) t(i)"
A_WHILE = 1.0  # seconds: any moment will do, and by then the query runs


def at_work() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "toft-duckdb" and t.is_alive()]


def in_a_query() -> bool:
    """A query runs, and has for `A_WHILE`."""
    return bool(at_work()) and not threading.Event().wait(A_WHILE)


@pytest.mark.parametrize("presses", [1, 3])
def test_ctrl_c_stops_an_sql_fetch(t, presses):
    with ctrl_c(in_a_query, presses) as stopped:
        t.dispatch("dataset.fetch_all", sql=FOREVER)
    assert stopped.after < 15 and not at_work()  # seconds, on a loaded machine
    (run, *_) = ok(t.dispatch("runs.list", limit=1)).report["runs"]
    assert (run["operation"], run["status"]) == ("dataset.fetch_all", "cancelled")
    assert ok(t.dispatch("dataset.fetch_all", sql="SELECT 1 AS n")).value.num_rows == 1


def told_to_stop(s: Session, call: Callable[[], object], when: Callable[[], bool]) -> float:
    """Make `call` on a thread of its own, as a page's cursor does, and tell `s` to stop once
    `when` is so: how many seconds it took to end, in KeyboardInterrupt."""
    ended: list[BaseException | None] = []

    def work() -> None:
        try:
            call()
        except BaseException as exc:
            ended.append(exc)
        else:
            ended.append(None)

    asks = threading.Thread(target=work, daemon=True)
    asks.start()
    until = time.monotonic() + 60
    while not when():
        assert not ended and time.monotonic() < until, ended
        time.sleep(0.01)
    s.interrupt()
    told = time.monotonic()
    asks.join(30)
    assert [type(exc) for exc in ended] == [KeyboardInterrupt]
    return time.monotonic() - told


def last_run(s: Session) -> tuple[str, str]:
    (run, *_) = ok(s.dispatch("runs.list", limit=1)).report["runs"]
    return run["operation"], run["status"]


@pytest.mark.parametrize(
    "query",
    [
        "select sum(hash(i) % 7) from range(20000000000) t(i)",
        'select count(*) from sales."orders@0", range(20000000000) t(i) where hash(i) = id',
    ],
)
def test_a_session_told_to_stop_ends_the_query_that_runs(t, query):
    def fetches() -> object:
        return t.dispatch("dataset.fetch_many", sql=query, size=10)

    assert told_to_stop(t, fetches, in_a_query) < 15 and not at_work()
    assert last_run(t) == ("dataset.fetch_many", "cancelled")


def test_a_session_told_to_stop_ends_a_later_batch(t):
    """The first rows are there at once, and the next only after minutes."""
    query = "select i from range(20000000000) t(i) where i < 3000000 or hash(i) = 7"
    opened = ok(t.dispatch("dataset.fetch_many", sql=query, size=100_000))
    assert opened.value.num_rows and not opened.report["done"]
    given: list[int] = []

    def reads_on() -> object:
        while True:
            given.append(ok(t.next_batch(opened.run_id)).value.num_rows)

    last: list[tuple[int, float]] = [(0, time.monotonic())]

    def waits() -> bool:  # no batch has come for a second
        if len(given) != last[0][0]:
            last[0] = (len(given), time.monotonic())
        return time.monotonic() - last[0][1] > A_WHILE

    assert told_to_stop(t, reads_on, waits) < 15 and not at_work()
    assert last_run(t) == ("dataset.fetch_many", "cancelled")


def test_a_session_told_to_stop_opens_no_more_tables(t, monkeypatch):
    """A level can have thousands of them, and each takes a moment."""
    ok(write(t, "sales.lines", orders(1)))
    ok(write(t, "sales.payments", orders(1)))
    opened: list[str] = []
    real = tables.open_whole

    def slowly(found: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append(found.ref.table)
        time.sleep(0.5)
        return real(found, *args, **kwargs)

    monkeypatch.setattr(tables, "open_whole", slowly)

    def fetches() -> object:
        return t.dispatch("dataset.fetch_all", sql="show tables")

    told_to_stop(t, fetches, lambda: bool(opened))
    assert opened == ["lines"] and last_run(t) == ("dataset.fetch_all", "cancelled")


@pytest.mark.parametrize("presses", [1, 3])
def test_ctrl_c_stops_a_write_s_contract_and_nothing_is_written(t, presses):
    rule = {"type": "sql", "name": "slow", "sql": f"SELECT * FROM ({FOREVER}) WHERE n = 7"}
    ok(contract(t, rules=[rule]))
    with ctrl_c(in_a_query, presses) as stopped:
        write(t, "sales.orders", orders(3))
    assert stopped.after < 15 and not at_work()
    (run, *_) = ok(t.dispatch("runs.list", limit=1)).report["runs"]
    assert (run["operation"], run["status"]) == ("dataset.write", "cancelled")
    ok(contract(t, clear=True))
    assert ok(read(t, "sales.orders")).value.num_rows == 2


def test_ctrl_c_in_deltalake_s_first_import_breaks_no_later_call(t, monkeypatch):
    """Python drops the package then, but keeps the parts it had: imported again, the package
    has no `exceptions`."""
    monkeypatch.delitem(sys.modules, "deltalake")
    got = ok(t.dispatch("dataset.fetch_all", sql="SELECT count(*) AS n FROM sales.orders"))
    assert got.value.to_pylist() == [{"n": 2}]


class Seen:
    """A DuckDB object, and the threads it is used on."""

    def __init__(self, own: Any, used: dict[str, set[str]]) -> None:
        self._own, self._used = own, used

    def __getattr__(self, name: str) -> Any:
        self._used.setdefault(threading.current_thread().name, set()).add(name)
        got = getattr(self._own, name)
        if not callable(got):
            return got

        def call(*args: Any, **kwargs: Any) -> Any:
            made = got(*args, **kwargs)
            return Seen(made, self._used) if type(made).__module__.endswith("duckdb") else made

        return call


def test_nothing_of_duckdb_s_runs_on_the_main_thread(t, monkeypatch):
    """It runs Python there and drops what is raised in it: a Ctrl-C would be lost."""
    used: dict[str, set[str]] = {}
    real = duckdb.connect

    def connect(*args: Any, **kwargs: Any) -> Any:
        used.setdefault(threading.current_thread().name, set()).add("connect")
        return Seen(real(*args, **kwargs), used)

    monkeypatch.setattr(duckdb, "connect", connect)
    rules = [
        {"type": "unique", "columns": ["id"]},
        {"type": "sql", "sql": "SELECT * FROM data WHERE id < 0"},
        {"type": "relationship", "column": "id", "to": "sales.orders", "to_column": "id"},
    ]
    ok(contract(t, rules=rules))
    ok(write(t, "sales.orders", with_ids(2), mode="merge", keys=["id"]))
    ok(t.dispatch("dataset.check", table="sales.orders"))
    ok(t.dispatch("dataset.stats", table="sales.orders"))
    ok(t.dispatch("dataset.reconcile", left="sales.orders", right="sales.orders", keys=["id"]))
    ok(t.dispatch("dataset.fetch_all", sql="SELECT count(*) AS n FROM sales.orders"))
    assert {"connect", "execute", "register", "fetchall", "sql", "close"} <= used["toft-duckdb"]
    assert set(used) == {"toft-duckdb"}, used


def as_deltalake_commits(monkeypatch: Any, stop: type[BaseException], *, done: bool) -> None:
    """Ctrl-C is raised as deltalake returns from the table, `done` or before it begins."""

    def stopped(real: Any) -> Any:
        def call(target: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(target, str) and "probe-" in target:  # the columns tried out
                return real(target, *args, **kwargs)
            if done:
                real(target, *args, **kwargs)
            raise stop

        return call

    for owner, name in (
        (deltalake, "write_deltalake"),
        (deltalake.table.TableMerger, "execute"),
    ):
        monkeypatch.setattr(owner, name, stopped(getattr(owner, name)))


HOW = {"append": {}, "overwrite": {"mode": "overwrite"}, "merge": {"mode": "merge", "keys": ["id"]}}


@pytest.mark.parametrize("mode", HOW)
@pytest.mark.parametrize(
    ("table", "ruled"), [("sales.orders", True), ("sales.orders", False), ("sales.new", False)]
)
def test_a_write_that_ctrl_c_comes_too_late_for_ended_well_and_says_so(
    t, monkeypatch, capfd, table, mode, ruled
):
    """A run that was `cancelled` would be run again, and that adds an append's rows twice."""
    if ruled:
        ok(contract(t, table, rules=[{"type": "not_null", "column": "id"}]))
    as_deltalake_commits(monkeypatch, KeyboardInterrupt, done=True)
    with pytest.raises(KeyboardInterrupt) as stop:
        write(t, table, with_ids(5), **HOW[mode])
    version = 1 if table == "sales.orders" else 0
    done = ended_run(stop.value, "dataset.write")  # for what called it
    assert done.ok and (done.report["table"], done.report["version"]) == (table, version)
    assert shown(t, table)["version"] == version
    said = f"had ended (success) before it was stopped: version {version} of {table} stands"
    assert said in capfd.readouterr().err
    (run, *_) = ok(t.dispatch("runs.list", operation="dataset.write", limit=1)).report["runs"]
    assert (run["run_id"], run["status"]) == (done.run_id, "success")
    assert done.artifacts and shown(t, table)["table_id"]  # it is registered, as any other is


@pytest.mark.parametrize("mode", HOW)
def test_what_else_stops_a_write_says_which_version_it_had_committed(t, monkeypatch, capfd, mode):
    """What no press raised ends the call at once: its run is `cancelled`, and says it."""
    as_deltalake_commits(monkeypatch, Stopped, done=True)
    with pytest.raises(Stopped) as stop:
        write(t, "sales.orders", with_ids(5), **HOW[mode])
    assert committed(stop.value) == {"table": "sales.orders", "version": 1}
    said = "version 1 of sales.orders was committed before it was stopped"
    assert said in capfd.readouterr().err
    (run, *_) = ok(t.dispatch("runs.list", operation="dataset.write", limit=1)).report["runs"]
    assert run["status"] == "cancelled"
    assert said in ok(t.dispatch("runs.log", run_id=run["run_id"])).report["log"]
    kept = ok(t.dispatch("runs.show", run_id=run["run_id"])).report["result"]
    assert [w["code"] for w in kept["warnings"]] == ["COMMITTED_BEFORE_STOP"]


def test_one_pressed_as_it_lets_its_table_go_ended_well_too(t, capfd):
    committed_as = lake_folder(t) / "orders" / "_delta_log" / f"{1:020}.json"

    def lets_go() -> bool:
        return committed_as.exists() and "writing" in functions()

    once = itertools.count()
    with ctrl_c_at(lambda: lets_go() and next(once) == 0) as got:
        write(t, "sales.orders", with_ids(5))
    assert got.pressed and got.stopped
    assert "version 1 of sales.orders stands" in capfd.readouterr().err
    (run, *_) = ok(t.dispatch("runs.list", operation="dataset.write", limit=1)).report["runs"]
    assert run["status"] == "success"


DOWNLOAD = {
    "to_scope": "raw",
    "to_name": "orders.parquet",
    "allow_classification": "restricted",
}


@pytest.mark.parametrize(
    ("operation", "given", "said"),
    [
        ("dataset.write", {"mode": "append", "dry_run": True}, None),
        ("dataset.show", {}, None),
        ("dataset.download", DOWNLOAD, "what it did"),
    ],
)
def test_no_version_is_said_to_stand_that_the_call_did_not_make(
    t, monkeypatch, capfd, operation, given, said
):
    ok(t.dispatch("storage.create", scope="raw", kind="folder"))
    rows, real = [with_ids(5)] if operation == "dataset.write" else [], RunHistory.finished

    def finished(self, result, *args, **kwargs) -> None:
        real(self, result, *args, **kwargs)
        if result.operation == operation:
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(RunHistory, "finished", finished)
    capfd.readouterr()
    with pytest.raises(KeyboardInterrupt):
        t.dispatch(operation, *rows, table="sales.orders", **given)
    told = capfd.readouterr().err
    assert (f"toft: {operation} had ended (success)" in told) == (said is not None)
    assert "version" not in told and (said is None or f"{said} stands" in told)


def functions() -> set[str]:
    """The names of the functions that run now, down to the test."""
    return {frame.f_code.co_name for frame, _ in traceback.walk_stack(sys._getframe())}


class Stopped(BaseException):
    """What is no press."""


@pytest.mark.parametrize("by", [KeyboardInterrupt, Stopped])
@pytest.mark.parametrize("mode", HOW)
def test_a_stopped_write_that_had_committed_nothing_says_nothing(t, monkeypatch, capfd, mode, by):
    """Also when others did meanwhile, and when it is stopped by something else."""
    as_deltalake_commits(monkeypatch, by, done=False)
    with pytest.raises(by) as stop:
        write(t, "sales.orders", with_ids(5), **HOW[mode])
    assert committed(stop.value) is None
    assert "committed" not in capfd.readouterr().err and shown(t)["version"] == 0
    (run, *_) = ok(t.dispatch("runs.list", operation="dataset.write", limit=1)).report["runs"]
    assert run["status"] == "cancelled"


def test_a_look_that_fails_hides_no_ctrl_c(t, monkeypatch, capfd):
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError("the lake's disk is gone")

    as_deltalake_commits(monkeypatch, KeyboardInterrupt, done=True)
    monkeypatch.setattr(commits, "made_by", broken)
    with pytest.raises(KeyboardInterrupt):
        write(t, "sales.orders", with_ids(5))
    assert "committed" not in capfd.readouterr().err


@pytest.mark.parametrize("presses", [1, 3])
def test_ctrl_c_in_a_merge_leaves_a_whole_table_that_the_same_merge_completes(
    t, monkeypatch, presses
):
    """The run is as its merge ended: deltalake looks for no Ctrl-C while it merges, so it may have
    gone through. It gets no row before Ctrl-C is pressed, so that it can't be done by then."""
    real = deltalake.DeltaTable.merge
    begun, pressed = threading.Event(), threading.Event()

    def merging(self: Any, source: Any, *args: Any, **kwargs: Any) -> Any:
        def rows() -> Any:
            for batch in source:
                begun.set()
                assert pressed.wait(30)
                yield batch

        given = pa.RecordBatchReader.from_batches(source.schema, rows())
        return real(self, given, *args, **kwargs)

    def merges() -> bool:
        if begun.is_set():
            pressed.set()
        return begun.is_set()

    monkeypatch.setattr(deltalake.DeltaTable, "merge", merging)
    how = {"mode": "merge", "keys": ["id"]}
    with ctrl_c(merges, presses):
        write(t, "sales.orders", with_ids(*range(1, 20_000)), **how)
    (run, *_) = ok(t.dispatch("runs.list", limit=1)).report["runs"]
    assert not (table_locks(t) / "write.lock").exists()
    merged = {"cancelled": (0, 2), "success": (1, 20_000)}[run["status"]]
    assert run["operation"] == "dataset.write"
    assert (shown(t)["version"], shown(t)["rows"]) == merged
    ok(write(t, "sales.orders", with_ids(*range(1, 20_000)), **how))
    ids = ok(read(t, "sales.orders")).value.column("id").to_pylist()
    assert sorted(ids) == list(range(20_000))
