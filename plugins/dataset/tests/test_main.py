"""dataset in main, as a notebook calls it (ADR 0004): with a real session whose runtimes
make nothing, every lake read and write passes in main, a cursor included, with no runtime
made, nothing installed and no progress line."""

from __future__ import annotations

import pyarrow as pa

from toft.contracts import Status
from toft.core.tenant import TenantContext, toft_home

from .conftest import ok, orders, read, write


def no_runtime_made(main, capfd) -> None:
    assert ok(main.dispatch("runtimes.list")).report["runtimes"] == []
    runs = ok(main.dispatch("runs.list", limit=1000)).report["runs"]
    assert [r["operation"] for r in runs if r["operation"].startswith("storage.env_")] == []
    assert not (TenantContext.at(toft_home(), "t").files_root / "runtimes").exists()
    assert capfd.readouterr().err == ""  # no progress line


def test_main_writes_and_reads_a_table_with_no_runtime(main, capfd):
    t = orders(3)
    out = ok(write(main, "sales.orders", t))
    assert set(out.report) == {
        "table", "table_id", "version", "rows", "mode", "created", "dry_run",
    }  # fmt: skip
    ok(write(main, "sales.orders", orders(1), mode="overwrite"))
    assert ok(read(main, "sales.orders@0")).value.equals(t)
    assert ok(main.dispatch("dataset.fetch_one", table="sales.orders")).value.num_rows == 1
    for op in ("dataset.show", "dataset.history", "dataset.tables"):
        ok(main.dispatch(op, table="sales.orders") if op != "dataset.tables" else main.dispatch(op))
    assert ok(write(main, "sales.orders", t, dry_run=True)).report["version"] == 2
    no_runtime_made(main, capfd)


def test_a_cursor_from_main_keeps_its_place_in_main(main, capfd):
    """fetch_many from main runs in main: its cursor's batches come from main's memory."""
    ok(write(main, "sales.orders", orders(3)))
    cur = ok(main.dispatch("dataset.fetch_many", table="sales.orders", size=1))
    assert (cur.value.num_rows, cur.report["done"]) == (1, False)
    batch = ok(main.next_batch(cur.run_id, 1))
    assert batch.value.column("id").to_pylist() == [1]
    closed = ok(main.close_cursor(cur.run_id))
    assert (closed.metrics["rows"], closed.metrics["batches"]) == (2, 2)
    assert main.next_batch(cur.run_id).errors[0].code == "CURSOR_NOT_FOUND"
    run = ok(main.dispatch("runs.show", run_id=cur.run_id)).report
    assert run["status"] == Status.SUCCESS.value
    no_runtime_made(main, capfd)


def test_two_cursors_from_main_each_report_their_own_table(main, capfd):
    """Each cursor main holds has its own handler, so its run says the table it read."""
    ok(write(main, "sales.a", orders(3)))
    ok(write(main, "sales.b", orders(2)))
    ok(write(main, "sales.b", orders(2)))  # version 1
    a = ok(main.dispatch("dataset.fetch_many", table="sales.a", size=1))
    b = ok(main.dispatch("dataset.fetch_many", table="sales.b", size=1))
    closed_a, closed_b = ok(main.close_cursor(a.run_id)), ok(main.close_cursor(b.run_id))
    assert (closed_a.report["table"], closed_a.report["version"]) == ("sales.a", 0)
    assert (closed_b.report["table"], closed_b.report["version"]) == ("sales.b", 1)
    no_runtime_made(main, capfd)


def test_a_notebook_s_cursor_on_a_lake_table_pages_in_main(main, capfd):
    ok(write(main, "sales.orders", orders(3)))
    cur = main.dataset.fetch_many(table="sales.orders", size=2)
    assert cur.to_arrow().column("id").to_pylist() == [0, 1]
    assert cur.fetch_many().column("id").to_pylist() == [2]
    assert cur.done
    cur.close()
    no_runtime_made(main, capfd)


def tree() -> list[str]:
    """Every path under TOFT_HOME."""
    home = toft_home()
    return sorted(p.relative_to(home).as_posix() for p in home.rglob("*"))


def test_a_dry_run_leaves_nothing_on_disk(main):
    """Not even the folder its scratch scope was made in: the first dry run of a session,
    an append whose columns are tried on an empty copy of the table, changes no path."""
    ok(write(main, "sales.orders", orders(2)))
    before = tree()
    narrower = orders(1).cast(orders(1).schema.set(0, pa.field("id", pa.int32())))
    for table, rows in (
        ("sales.orders", narrower),
        ("sales.orders", orders(1)),
        ("sales.new", orders(1)),
    ):
        assert ok(write(main, table, rows, dry_run=True)).report["dry_run"] is True
        assert tree() == before


def test_an_sql_fetch_from_main_is_tested_and_read_in_main(main, capfd):
    """The statement test runs where the read runs: a query from main is read in main, and
    a refused one is refused there, so neither starts a runtime."""
    ok(write(main, "sales.orders", orders(3)))
    got = ok(main.dispatch("dataset.fetch_all", sql="SELECT count(*) AS n FROM sales.orders"))
    assert got.value.to_pylist() == [{"n": 3}]
    cur = ok(main.dispatch("dataset.fetch_many", sql="SELECT * FROM range(5) t(i)", size=2))
    assert ok(main.close_cursor(cur.run_id)).metrics["rows"] == 2
    for query in ("SELECT 1; SELECT 2", "DROP VIEW sales.orders", "SELECT * FROM read_text('x')"):
        res = main.dispatch("dataset.fetch_all", sql=query)
        assert res.status is Status.FAILED, query
        assert res.errors[0].code in ("READ_ONLY_SQL", "SQL_SANDBOX_REFUSED"), query
    no_runtime_made(main, capfd)
