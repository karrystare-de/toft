"""Ctrl-C while DuckDB works for dataset: an SQL fetch, and a write's contract. DuckDB's own
answer to it comes between two of its tasks, which for these queries is minutes away."""

from __future__ import annotations

import threading

import pytest

from toft.testing import ctrl_c

from .conftest import contract, ok, orders, read, write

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
