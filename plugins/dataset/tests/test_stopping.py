"""Ctrl-C while DuckDB works for dataset: an SQL fetch, and a write's contract. DuckDB's own
answer to it comes between two of its tasks, which for these queries is minutes away. And
while deltalake merges, which answers it when it is done."""

from __future__ import annotations

import threading
from typing import Any

import deltalake
import pyarrow as pa
import pytest

from toft.testing import ctrl_c

from .conftest import contract, ok, orders, read, shown, table_locks, with_ids, write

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


@pytest.mark.parametrize("presses", [1, 3])
def test_ctrl_c_in_a_merge_leaves_a_whole_table_that_the_same_merge_completes(
    t, monkeypatch, presses
):
    """The run is recorded as cancelled, though the merge may have gone through: deltalake looks
    for no Ctrl-C while it merges. It gets no row before Ctrl-C is pressed, so that it can't be
    done by then."""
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
    assert (run["operation"], run["status"]) == ("dataset.write", "cancelled")
    assert not (table_locks(t) / "write.lock").exists()
    assert (shown(t)["version"], shown(t)["rows"]) in ((0, 2), (1, 20_000))
    ok(write(t, "sales.orders", with_ids(*range(1, 20_000)), **how))
    ids = ok(read(t, "sales.orders")).value.column("id").to_pylist()
    assert sorted(ids) == list(range(20_000))
