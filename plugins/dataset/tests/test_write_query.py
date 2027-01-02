"""`dataset.write_query`: the rows of a SELECT over the lakes into a lake table, as one version.

`test_write_query_stopped.py` has what ends it half way, `test_write_query_cli.py` the terminal."""

from __future__ import annotations

import errno
import threading
import weakref
from collections.abc import Callable, Iterator
from typing import Any

import deltalake
import pyarrow as pa
import pyarrow.dataset as pads
import pytest

import toft_dataset
import toft_query
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.testing import ArrowHeld, inline_session, read_all
from toft_dataset.types.delta import tables
from toft_dataset.types.duckdb import engine

from .conftest import (
    MARK,
    NOT_NULL,
    UNIQUE,
    as_json,
    contract,
    error,
    history,
    lake_folder,
    lake_table_artifacts,
    ok,
    orders,
    read,
    shown,
    with_ids,
    write,
)

ALL = "SELECT * FROM sales.orders"


def into(s, table: str, mode: str, sql: str = ALL, **params):
    return s.dispatch("dataset.write_query", sql=sql, table=table, mode=mode, **params)


def ids(s, table: str) -> list[int]:
    return sorted(ok(read(s, table)).value["id"].to_pylist())


def version(s, table: str = "sales.orders") -> int:
    return shown(s, table)["version"]


# -- the three ways ------------------------------------------------------------------------------


def test_new_makes_the_table_of_the_query_s_columns(t):
    sql = "SELECT id, id * 10 AS tenfold FROM sales.orders"
    done = ok(into(t, "sales.tenfold", "new", sql))
    assert ok(read(t, "sales.tenfold")).value.to_pylist() == [
        {"id": 0, "tenfold": 0},
        {"id": 1, "tenfold": 10},
    ]
    said = {k: done.report[k] for k in ("table", "mode", "version", "rows", "created", "dry_run")}
    assert said == {
        "table": "sales.tenfold", "mode": "new", "version": 0, "rows": 2, "created": True,
        "dry_run": False,
    }  # fmt: skip
    assert done.report["table_id"] == shown(t, "sales.tenfold")["table_id"]
    assert "version_before" not in done.report and "restore" not in done.report
    assert done.metrics["rows"] == 2
    assert lake_table_artifacts(t) == ["sales.orders", "sales.tenfold"]


def test_append_adds_the_rows_and_says_how_many_there_were(t):
    ok(write(t, "sales.raw", with_ids(7, 8, 9)))
    done = ok(into(t, "sales.orders", "append", "SELECT * FROM sales.raw"))
    assert ids(t, "sales.orders") == [0, 1, 7, 8, 9]
    said = {k: done.report[k] for k in ("version", "rows", "created", "version_before")}
    assert said == {"version": 1, "rows": 3, "created": False, "version_before": 0}
    assert (done.report["rows_before"], done.report["rows_after"]) == (2, 5)


def test_replace_takes_the_rows_and_the_columns_and_says_the_way_back(t):
    ok(write(t, "sales.raw", with_ids(7, 8, 9)))
    done = ok(into(t, "sales.orders", "replace", "SELECT id FROM sales.raw"))
    assert ok(read(t, "sales.orders")).value.to_pylist() == [{"id": 7}, {"id": 8}, {"id": 9}]
    said = {k: done.report[k] for k in ("version", "rows", "version_before", "rows_before")}
    assert said == {"version": 1, "rows": 3, "version_before": 0, "rows_before": 2}
    way = "toft dataset fetch-all sales.orders@0 --to sales.orders --mode overwrite"
    assert done.report["restore"] == way
    back = {"table": "sales.orders@0", "to": "sales.orders", "mode": "overwrite"}
    ok(t.dispatch("dataset.fetch_all", **back))  # what `restore` says
    assert ok(read(t, "sales.orders")).value.sort_by("id") == orders(2)


def test_it_is_one_version_by_one_run_however_many_batches(t):
    sql = "SELECT range AS id FROM range(50000)"
    done = ok(into(t, "sales.many", "new", sql))
    assert done.metrics["batches"] > 1
    versions = ok(t.dispatch("dataset.history", table="sales.many")).report["versions"]
    assert [(v["version"], v["rows"]) for v in versions] == [(0, 50_000)]


# -- what is refused before a row is read --------------------------------------------------------

# a query that fails as soon as one of its rows is asked for: what is refused with another error
# read none
FAILS = "SELECT CAST(note AS INTEGER) AS id FROM sales.orders"


def test_the_query_that_fails_by_a_row_fails_by_it(t):
    assert error(into(t, "sales.x", "new", FAILS)).code == "SQL_ERROR"
    assert lake_table_artifacts(t) == ["sales.orders"] and not (lake_folder(t) / "x").exists()


def test_new_refuses_a_table_that_is_there(t):
    e = error(into(t, "sales.orders", "new", FAILS))
    assert (e.code, e.category) == ("TABLE_EXISTS", ErrorCategory.CONFLICT)
    assert "sales.orders" in e.message and "replace" in e.hint and "append" in e.hint
    assert version(t) == 0


@pytest.mark.parametrize("mode", ["replace", "append"])
def test_a_table_that_is_not_there_is_named_with_the_close_one(t, mode):
    e = error(into(t, "sales.order", mode, FAILS))
    assert e.code == "TABLE_NOT_FOUND"
    assert "`sales.orders`" in e.hint and "mode new" in e.hint
    assert lake_table_artifacts(t) == ["sales.orders"]


def test_a_lake_that_is_not_there_is_named_with_the_close_one(t):
    e = error(into(t, "sale.orders", "new", FAILS))
    assert e.code == "LAKE_NOT_FOUND" and "`sales`" in e.hint


@pytest.mark.parametrize("mode", ["new", "replace", "append"])
def test_a_name_that_differs_only_in_case_is_no_other_table(t, mode):
    """On Windows it would be the same folder."""
    e = error(into(t, "sales.Orders", mode, FAILS))
    assert e.code == "INVALID_NAME" and "`sales.orders`" in e.hint
    assert version(t) == 0 and lake_table_artifacts(t) == ["sales.orders"]


def test_an_older_version_is_no_table_to_write(t):
    e = error(into(t, "sales.orders@0", "replace", FAILS))
    assert e.code == "TABLE_VERSION_INVALID"


@pytest.mark.parametrize("mode", ["new", "replace", "append"])
def test_personal_s_lakes_are_read_only_from_a_tenant(t, mode):
    e = error(into(t, "personal:own.orders", mode, FAILS))
    assert (e.code, e.category) == ("PERSONAL_NOT_COPIED", ErrorCategory.PERMISSION)


def test_the_way_has_to_be_said(t):
    e = error(t.dispatch("dataset.write_query", sql=ALL, table="sales.orders"))
    assert e.code == "INVALID_PARAMS" and "mode" in e.message
    e = error(into(t, "sales.orders", "overwrite"))
    assert e.code == "INVALID_PARAMS" and "replace" in e.message + e.hint


@pytest.mark.parametrize(
    "given", [{}, {"sql": ALL, "saved_query": "of-orders"}, {"sql": "  "}, {"rev": 1, "sql": ALL}]
)
def test_it_takes_one_query(t, given):
    e = error(t.dispatch("dataset.write_query", table="sales.x", mode="new", **given))
    assert e.code == "INVALID_PARAMS" and e.hint


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        ("DELETE FROM sales.orders", "READ_ONLY_SQL"),
        ("SELECT 1 AS a; SELECT 2 AS a", "READ_ONLY_SQL"),
        ("SELEC 1", "SQL_NOT_READ"),
        ("SELECT * FROM sales.ordres", "NO_SUCH_TABLE"),
        ("SELECT * FROM read_csv('C:/x.csv')", "SQL_SANDBOX_REFUSED"),
        ("SELECT $a AS a", "BIND_MISMATCH"),
    ],
)
def test_a_query_that_cannot_run_writes_nothing(t, sql, code):
    for params in ({}, {"dry_run": True}):
        assert error(into(t, "sales.x", "new", sql, **params)).code == code
    assert not (lake_folder(t) / "x").exists()


def test_two_columns_of_one_name_are_refused(t):
    """Delta tells none apart by case, and DuckDB gives both."""
    for sql in (
        "SELECT a.id, b.id FROM sales.orders a JOIN sales.orders b USING (note)",
        "SELECT id, id + 1 AS ID FROM sales.orders",
    ):
        for dry_run in (True, False):
            e = error(into(t, "sales.x", "new", sql, dry_run=dry_run))
            assert e.code == "DUPLICATE_COLUMNS" and "id" in e.message and "AS" in e.hint


@pytest.mark.parametrize(
    "column", ["INTERVAL 1 DAY", "TIME '10:00'", "union_value(a := 1)", "[TIME '10:00']"]
)
def test_a_type_that_a_lake_cannot_keep_is_refused_by_its_column(t, column):
    sql = f"SELECT id, {column} AS odd FROM sales.orders"
    for dry_run in (True, False):
        e = error(into(t, "sales.x", "new", sql, dry_run=dry_run))
        assert e.code == "TYPE_NOT_IN_DELTA" and "odd" in e.message and "CAST" in e.hint.upper()
    assert not (lake_folder(t) / "x").exists()


@pytest.mark.parametrize(
    ("columns", "said"),
    [
        ("id, amt, ts", "note"),
        ("*, 1 AS more", "more"),
        ("* REPLACE (CAST(id AS VARCHAR) AS id)", "id"),
    ],
)
def test_an_append_of_other_columns_is_refused_before_a_row_is_read(t, columns, said):
    fails = "WHERE CAST(note AS INTEGER) = 1"
    for dry_run in (True, False):
        sql = f"SELECT {columns} FROM sales.orders {fails}"
        e = error(into(t, "sales.orders", "append", sql, dry_run=dry_run))
        assert e.code == "SCHEMA_MISMATCH" and said in e.message
        assert "replace" in e.hint and "overwrite" not in e.hint
    assert version(t) == 0


@pytest.mark.parametrize("end", ["; -- the end", " ;;\n/* of\n it; */ ;\n", " -- no ;"])
def test_what_stands_after_the_end_of_the_query_is_no_part_of_it(t, end):
    """As for a fetch. What stands before it stays: a `;` in a text, or in a comment."""
    sql = f"SELECT id, ';' AS a /* ; */ FROM sales.orders{end}"
    assert [c["name"] for c in dry(t, "sales.x", "new", sql).report["columns"]] == ["id", "a"]
    ok(into(t, "sales.x", "new", sql))
    assert ok(read(t, "sales.x")).value.to_pylist() == [{"id": 0, "a": ";"}, {"id": 1, "a": ";"}]


def test_a_mistake_in_a_query_that_ends_so_is_told_by_its_place(t):
    e = error(into(t, "sales.x", "new", "SELECT id,\n nope FROM sales.orders; -- the end"))
    f = error(
        t.dispatch("dataset.fetch_all", sql="SELECT id,\n nope FROM sales.orders; -- the end")
    )
    assert (e.code, e.message, e.hint) == (f.code, f.message, f.hint) and "line 2" in e.message


def test_a_value_that_the_column_cannot_hold_is_told_with_the_modes_there_are(t):
    sql = "SELECT * REPLACE (9223372036854775813::UBIGINT AS id) FROM sales.orders"
    e = error(into(t, "sales.orders", "append", sql))
    assert e.code == "VALUE_DOES_NOT_FIT" and version(t) == 0
    assert "overwrite" not in e.hint and "mode replace" in e.hint and "CAST" in e.hint


# -- a query that gives no rows ------------------------------------------------------------------

NONE = "SELECT * FROM sales.orders WHERE id > 100"


def test_no_rows_make_a_table_that_has_the_columns(t):
    done = ok(into(t, "sales.none", "new", NONE))
    assert done.report["rows"] == 0
    (said,) = done.warnings
    assert said.code == "NO_ROWS" and "sales.none" in said.message
    assert ok(read(t, "sales.none")).value.schema.names == ["id", "amt", "ts", "note"]


def test_no_rows_in_place_of_some_are_said_with_the_way_back(t):
    done = ok(into(t, "sales.orders", "replace", NONE))
    assert ids(t, "sales.orders") == [] and done.report["rows_before"] == 2
    (said,) = done.warnings
    assert said.code == "NO_ROWS" and "empty" in said.message and "@0" in said.hint


def test_no_rows_appended_change_nothing_but_the_version(t):
    done = ok(into(t, "sales.orders", "append", NONE))
    assert ids(t, "sales.orders") == [0, 1]
    assert [w.code for w in done.warnings] == ["NO_ROWS"]


# -- the table that it writes, in the query too --------------------------------------------------


def twice(s: Any) -> None:
    """sales.orders with each of its rows a second time."""
    ok(write(s, "sales.orders", orders(2)))


def test_a_table_is_read_and_replaced_in_one(t):
    twice(t)
    done = ok(into(t, "sales.orders", "replace", "SELECT DISTINCT * FROM sales.orders"))
    assert ids(t, "sales.orders") == [0, 1]
    assert done.report["versions"] == {"sales.orders": 1}  # the one from before
    assert (done.report["version_before"], done.report["version"]) == (1, 2)
    assert ids(t, "sales.orders@1") == [0, 0, 1, 1]


def test_rows_of_the_table_itself_are_added_once(t):
    ok(into(t, "sales.orders", "append", "SELECT * REPLACE (id + 10 AS id) FROM sales.orders"))
    assert ids(t, "sales.orders") == [0, 1, 10, 11]


def test_an_older_version_is_put_back_by_a_query(t):
    ok(write(t, "sales.orders", with_ids(5), mode="overwrite"))
    ok(into(t, "sales.orders", "replace", 'SELECT * FROM sales."orders@0"'))
    assert ids(t, "sales.orders") == [0, 1]


# -- a table that another writer changes meanwhile -----------------------------------------------


def meanwhile(
    monkeypatch: pytest.MonkeyPatch, act: Callable[[], Any], *, first: bool = False
) -> list[Any]:
    """Run `act` once as the query's rows are made, after the first ones, or before them (`first`):
    what another process does. It is on a thread of its own, as deltalake nests no write in
    another's rows."""
    done: list[Any] = []
    real = engine.Query.batches

    def batches(self: Any) -> Iterator[pa.RecordBatch]:
        for batch in real(self):
            if not first:
                yield batch
            if not done:
                done.append(None)
                other = threading.Thread(target=lambda: done.append(act()))
                other.start()
                other.join()
            if first:
                yield batch

    monkeypatch.setattr(engine.Query, "batches", batches)
    return done


def appends(s: Any) -> Callable[[], Any]:
    return lambda: write(s, "sales.orders", with_ids(99))


READS_IT = "SELECT * FROM sales.orders"
READS_ANOTHER = "SELECT range AS id, NULL::DECIMAL(18, 2) AS amt, NULL::TIMESTAMPTZ AS ts, \
'n' AS note FROM range(3)"


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize(
    ("mode", "sql"), [("replace", READS_IT), ("replace", READS_ANOTHER), ("append", READS_IT)]
)
def test_rows_made_of_a_version_go_to_no_later_one(t, monkeypatch, mode, sql, ruled):
    """A replaced table would lose what the other one added, and nobody would be told."""
    if ruled:
        ok(contract(t, "sales.orders", rules=[{"type": "not_null", "column": "id"}]))
    done = meanwhile(monkeypatch, appends(t))
    e = error(into(t, "sales.orders", mode, sql))
    assert (e.code, e.category) == ("TABLE_CHANGED", ErrorCategory.CONFLICT)
    assert ok(done[1]).report["version"] == 1
    assert ids(t, "sales.orders") == [0, 1, 99] and version(t) == 1


def test_an_append_of_another_table_s_rows_goes_after_the_other_write(t, monkeypatch):
    meanwhile(monkeypatch, appends(t))
    done = ok(into(t, "sales.orders", "append", READS_ANOTHER))
    assert ids(t, "sales.orders") == [0, 0, 1, 1, 2, 99]
    assert (done.report["version"], done.report["rows_before"]) == (2, 3)
    assert done.report["version_before"] == 1  # with the other one's row
    assert "sales.orders@1 " in done.report["restore"]


def test_new_is_not_added_to_a_table_that_was_made_meanwhile(t, monkeypatch):
    meanwhile(monkeypatch, lambda: write(t, "sales.fresh", with_ids(99)))
    e = error(into(t, "sales.fresh", "new", READS_ANOTHER))
    assert e.code == "TABLE_CHANGED"
    assert ids(t, "sales.fresh") == [99]


def test_a_table_dropped_meanwhile_is_not_made_again(t, monkeypatch):
    """An append would make it, without its contract."""

    def drop() -> Any:
        return t.dispatch("dataset.drop", table="sales.orders")

    for mode in ("replace", "append"):
        with monkeypatch.context() as patch:
            dropped = meanwhile(patch, drop, first=True)
            e = error(into(t, "sales.orders", mode, READS_ANOTHER))
        assert e.code == "TABLE_GONE" and not (lake_folder(t) / "orders").exists()
        ok(t.dispatch("dataset.restore", trash_id=ok(dropped[1]).report["trash_id"]))
        assert ids(t, "sales.orders") == [0, 1] and version(t) == 0


# -- what fails on the way -----------------------------------------------------------------------

# its last row can't be made: 200,000 others can, which are in the table's folder by then
LAST_FAILS = (
    "SELECT range AS id, NULL::DECIMAL(18, 2) AS amt, NULL::TIMESTAMPTZ AS ts, "
    "CASE WHEN range < 200000 THEN 'n' ELSE CAST(CAST('PLANTED' AS INTEGER) AS VARCHAR) END "
    "AS note FROM range(200001)"
)


def files(s: Any, table: str) -> set[str]:
    return {p.name for p in (lake_folder(s) / table).rglob("*.parquet")}


@pytest.mark.parametrize(
    ("table", "mode", "ruled"),
    [
        ("orders", "replace", False),
        ("orders", "replace", True),
        ("orders", "append", False),
        ("orders", "append", True),
        ("fresh", "new", False),
    ],
)
def test_a_query_that_fails_at_its_last_rows_leaves_the_table_as_it_was(t, table, mode, ruled):
    if ruled:
        ok(contract(t, f"sales.{table}", rules=[{"type": "not_null", "column": "id"}]))
    before = files(t, table)
    res = into(t, f"sales.{table}", mode, LAST_FAILS)
    e = error(res)
    assert e.code == "SQL_ERROR" and "conversion" in e.message.lower()
    assert "child run" not in e.hint  # the query's own error, not the write's
    assert MARK not in as_json(res)
    assert files(t, table) == before  # nor half of its files
    if table == "orders":
        assert version(t) == 0 and ids(t, "sales.orders") == [0, 1]
    assert lake_table_artifacts(t) == ["sales.orders"]
    ok(into(t, f"sales.{table}", mode, READS_ANOTHER))  # and nothing is in the way of the next


@pytest.mark.parametrize(
    ("table", "mode"), [("orders", "replace"), ("orders", "append"), ("fresh", "new")]
)
def test_a_disk_that_is_full_leaves_the_table_as_it_was(t, monkeypatch, table, mode):
    """deltalake has read every row when the last of its files finds no place."""
    real = deltalake.write_deltalake

    def full(target: Any, data: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(target, str) and "probe-" in target:  # the columns tried out
            return real(target, data, *args, **kwargs)
        for _ in data:
            pass
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(deltalake, "write_deltalake", full)
    e = error(into(t, f"sales.{table}", mode, READS_ANOTHER))
    assert e.code == "TABLE_NOT_WRITTEN" and "full disk" in e.hint
    assert ids(t, "sales.orders") == [0, 1] and lake_table_artifacts(t) == ["sales.orders"]


# -- the contract --------------------------------------------------------------------------------


def test_a_contract_that_refuses_the_last_row_refuses_them_all(t):
    ok(contract(t, "sales.orders", rules=UNIQUE))
    sql = f"SELECT * FROM ({READS_ANOTHER}) UNION ALL BY NAME SELECT 2 AS id, 'again' AS note"
    for mode in ("replace", "append"):
        res = into(t, "sales.orders", mode, sql)
        e = error(res)
        assert e.code == "CONTRACT_FAILED"
        (verdict,) = res.report["verdicts"]
        assert verdict["violations"] and res.report["version"] == 0
        assert "restore" not in res.report and res.report["mode"] == mode
    assert version(t) == 0 and ids(t, "sales.orders") == [0, 1]


def test_a_contract_that_holds_is_said(t):
    set_ = ok(contract(t, "sales.orders", rules=UNIQUE)).report
    done = ok(into(t, "sales.orders", "replace", READS_ANOTHER))
    assert done.report["contract_id"] and done.report["verdicts"][0]["violations"] == 0
    assert shown(t)["contract"]["tested"] is True, set_


# -- the classification --------------------------------------------------------------------------


@pytest.fixture
def levels(t):
    """`t`, with the lakes secret (restricted) and open (public), each with the table `own`."""
    for alias, level in (("secret", "restricted"), ("open", "public")):
        ok(t.dispatch("storage.create", scope=f"work/{alias}", kind="lake", classification=level))
        ok(write(t, f"{alias}.own", with_ids(1), allow_classification="internal"))
    return t


def test_the_rows_are_as_strict_as_the_strictest_lake_that_is_read(levels):
    """Not as the strictest one there is, which the query may not even name."""
    done = ok(into(levels, "sales.a", "new", "SELECT * FROM open.own"))
    assert (done.classification, done.report["level"]) == ("public", "public")
    done = ok(
        into(levels, "sales.b", "new", "SELECT id FROM open.own JOIN sales.orders USING (id)")
    )
    assert (done.report["level"], done.report["strictest_lake"]) == ("internal", "sales")
    done = ok(into(levels, "sales.c", "new", "SELECT 1 AS one"))  # of no lake at all
    assert done.report["level"] == "internal" and "strictest_lake" not in done.report
    assert error(into(levels, "open.c", "new", "SELECT 1 AS one")).code == "CLASSIFICATION_BLOCKED"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM secret.own",
        'SELECT * FROM secret."own@0"',
        "SELECT id FROM sales.orders WHERE id IN (SELECT id FROM SECRET.Own)",
        "WITH x AS (SELECT * FROM secret.own) SELECT * FROM x",
        "SELECT * FROM query_table('secret.own')",  # its text may name any
    ],
)
def test_rows_of_a_stricter_lake_are_refused_before_a_row_is_read(levels, sql):
    for dry_run in (True, False):
        e = error(into(levels, "sales.x", "new", sql, dry_run=dry_run))
        assert (e.code, e.category) == ("CLASSIFICATION_BLOCKED", ErrorCategory.PERMISSION)
        assert "lake secret" in e.hint
    assert not (lake_folder(levels) / "x").exists()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sale.own",  # a lake that is not there
        "SELECT * FROM secret.own, sale.own",
        "SELECT * FROM orders",
        "SELECT * FROM read_csv('C:/orders.csv')",
        "SELECT * FROM read_cvs('C:/orders.csv')",
        "SELECT * FROM query_table('sale.own')",
    ],
)
def test_a_wrong_query_is_told_as_one_and_not_as_too_strict(levels, sql):
    """Nobody is to let stricter rows in for a letter that is missing."""
    fetched = error(levels.dispatch("dataset.fetch_all", sql=sql))
    for dry_run in (True, False):
        e = error(into(levels, "sales.x", "new", sql, dry_run=dry_run))
        assert (e.code, e.message, e.hint) == (fetched.code, fetched.message, fetched.hint)
        assert "allow-classification" not in e.hint and "allow_classification" not in e.hint


def test_a_query_that_may_read_any_lake_says_so(levels):
    e = error(into(levels, "sales.x", "new", "SELECT * FROM query_table('sales.orders')"))
    assert e.code == "CLASSIFICATION_BLOCKED" and "lake secret, which the query may read" in e.hint


def test_a_stricter_one_is_let_in_once_and_the_report_says_so(levels):
    sql = "SELECT * FROM secret.own"
    done = ok(into(levels, "sales.x", "new", sql, allow_classification="restricted"))
    assert done.report["level"] == "restricted" == done.classification
    assert done.report["classification_override"]["allowed"] == "restricted"
    assert error(into(levels, "sales.x", "append", sql)).code == "CLASSIFICATION_BLOCKED"


# -- what it says it read ------------------------------------------------------------------------


def test_the_run_has_the_tables_and_versions_that_it_read(t):
    ok(write(t, "sales.raw", with_ids(7)))
    ok(write(t, "sales.raw", with_ids(8)))
    ok(write(t, "sales.unread", with_ids(1)))
    sql = 'SELECT * FROM sales.raw UNION ALL SELECT * FROM sales."raw@0"'
    done = ok(into(t, "sales.x", "new", sql))
    ids_ = {name: shown(t, name)["version_id"] for name in ("sales.raw", "sales.raw@0")}
    assert done.report["versions"] == {"sales.raw": 1, "sales.raw@0": 0}
    assert done.report["version_ids"] == ids_
    run = ok(t.dispatch("runs.show", run_id=done.run_id)).report
    assert run["result"]["report"]["read"] == "sales.raw@1 (the newest then), sales.raw@0"
    (made,) = ok(t.dispatch("dataset.history", table="sales.x")).report["versions"]
    wrote = ok(t.dispatch("runs.show", run_id=made["run_id"])).report
    assert wrote["parent_run_id"] == done.run_id  # from the table's version to what it was made of


def kept(t: Any, run_id: str) -> dict[str, Any]:
    return dict(ok(t.dispatch("runs.show", run_id=run_id)).report["result"]["report"])


def test_the_run_keeps_every_table_that_was_read_however_many(t):
    """`read` is cut after 200 letters, for a list of runs."""
    names = [f"sales.the_orders_of_a_day_in_one_of_the_shops_of_the_region_{n}" for n in range(14)]
    for name in names:
        ok(write(t, name, with_ids(1)))
    done = ok(into(t, "sales.x", "new", " UNION ALL ".join(f"SELECT * FROM {n}" for n in names)))
    told = kept(t, done.run_id)
    assert "more" in told["read"]
    assert told["versions"] == dict.fromkeys(sorted(names), 0) == done.report["versions"]
    assert told["version_ids"] == {name: shown(t, name)["version_id"] for name in names}


def test_the_run_keeps_what_a_query_could_read_that_does_not_name_it(t):
    ok(write(t, "sales.raw", with_ids(7)))
    done = ok(into(t, "sales.x", "new", "SELECT * FROM query_table('sales.raw')"))
    assert kept(t, done.run_id)["versions"] == {"sales.orders": 0, "sales.raw": 0}


def test_a_bound_value_is_no_table_s_name(t):
    """A name that holds a value of the call is the table's all the same."""
    done = ok(into(t, "sales.x", "new", f"{ALL} WHERE note <> $a", binds={"a": "orders"}))
    assert kept(t, done.run_id)["versions"] == {"sales.orders": 0}


def test_bound_values_are_in_no_result_run_or_log(t, capfd):
    bound = {"note": "bound-7c1e-Value", "least": 0}
    sql = "SELECT *, $note AS said FROM sales.orders WHERE id >= $least AND note <> $note"
    for mode, more in (("new", {"dry_run": True}), ("new", {}), ("replace", {})):
        res = into(t, "sales.x", mode, sql, binds=bound, **more)
        ok(res)
        assert bound["note"] not in as_json(res)
    fails = error(into(t, "sales.x", "append", f"SELECT CAST($note AS INTEGER) AS id, {sql[7:]}",
                       binds=bound))  # fmt: skip
    assert bound["note"] not in str(fails)
    assert bound["note"] not in history(t)
    kept = read_all(toft_home())  # but in the table, which was asked to keep it
    assert [p for p, held in kept.items() if bound["note"].encode() in held] == [
        p for p in kept if p.parent.name == "x" or ("x" in p.parts and "_delta_log" in p.parts)
    ]
    assert bound["note"] not in "".join(capfd.readouterr())


def test_a_password_in_the_text_is_hidden_in_history(t):
    sql = "SELECT * FROM sales.orders WHERE note <> 'postgresql://ann:hunter22@db/x'"
    ok(into(t, "sales.x", "new", sql))
    assert "SELECT * FROM sales.orders" in history(t) and "hunter22" not in history(t)


def test_a_date_word_is_its_day_and_the_report_says_which(t):
    sql = "SELECT id, CAST($day AS DATE) AS day FROM sales.orders"
    done = ok(into(t, "sales.x", "new", sql, binds={"day": "@last-month"}, today="2026-12-29"))
    assert done.report["dates"] == [{"name": "day", "word": "@last-month", "day": "2026-11-01"}]
    assert str(ok(read(t, "sales.x")).value["day"][0]) == "2026-11-01"


# -- a dry run -----------------------------------------------------------------------------------


def dry(s: Any, table: str, mode: str, sql: str = ALL, **params: Any) -> Any:
    return ok(into(s, table, mode, sql, dry_run=True, **params))


def test_a_dry_run_says_the_columns_and_what_becomes_of_the_table(t):
    sql = "SELECT id, sum(amt) AS total, count(*) AS n FROM sales.orders GROUP BY id"
    done = dry(t, "sales.orders", "replace", sql)
    assert done.report["columns"] == [
        {"name": "id", "type": "int64"},
        {"name": "total", "type": "decimal128(38, 2)"},
        {"name": "n", "type": "int64"},
    ]
    assert (done.report["version_before"], done.report["version"]) == (0, 1)
    assert (done.report["level"], done.report["strictest_lake"]) == ("internal", "sales")
    assert done.report["versions"] == {"sales.orders": 0} and done.report["dry_run"] is True
    assert done.report["would"] == (
        "put the query's rows and its 3 columns in sales.orders, in place of its 2 rows, which "
        "stay readable as sales.orders@0"
    )
    assert "rows" not in done.report and "restore" not in done.report
    done = dry(t, "sales.orders", "append")
    assert done.report["would"] == "add the query's rows to sales.orders, which keeps its 2 rows"
    done = dry(t, "sales.fresh", "new")
    assert done.report["would"] == "make sales.fresh with the query's rows and its 4 columns"
    assert "version_before" not in done.report and done.report["version"] == 0
    assert version(t) == 0 and not (lake_folder(t) / "fresh").exists()
    assert lake_table_artifacts(t) == ["sales.orders"]


def test_a_dry_run_makes_no_row(t):
    """One would fail, and the first of the other takes minutes."""
    dry(t, "sales.x", "new", FAILS)
    slow = "SELECT count(DISTINCT md5(i::VARCHAR)) AS n FROM range(3000000000) t(i)"
    dry(t, "sales.x", "new", slow)
    for path in (lake_folder(t) / "orders").glob("*.parquet"):
        path.write_bytes(b"x" * path.stat().st_size)  # no row of it can be read
    dry(t, "sales.x", "new")


def test_a_dry_run_says_that_the_contract_waits_for_the_rows(t):
    ok(contract(t, "sales.orders", rules=UNIQUE))
    (said,) = dry(t, "sales.orders", "append").warnings
    assert said.code == "CONTRACT_NOT_TESTED" and "sales.orders" in said.message


def test_a_contract_that_cannot_run_on_the_query_s_columns_refuses_it_before_a_row(t):
    ok(write(t, "sales.raw", with_ids(0, 1)))
    ok(contract(t, "sales.orders", rules=[NOT_NULL]))
    other = "SELECT CAST(note AS INTEGER) AS other FROM sales.orders"  # fails by its first row
    for dry_run in (True, False):
        e = error(into(t, "sales.orders", "replace", other, dry_run=dry_run))
        assert e.code == "INVALID_RULES" and "rule 1 (not_null)" in e.message
    warns = [{**NOT_NULL, "level": "warn"}]
    ok(contract(t, "sales.orders", rules=warns))
    dry(t, "sales.orders", "replace", other)  # a rule of level warn stops no write


def test_a_dry_run_reads_no_row_of_a_table_that_a_rule_names(t):
    ok(write(t, "sales.raw", with_ids(0, 1)))
    within = {"type": "relationship", "column": "id", "to": "sales.raw", "to_column": "id"}
    ok(contract(t, "sales.orders", rules=[within]))
    for path in (lake_folder(t) / "raw").glob("*.parquet"):
        path.write_bytes(b"x" * path.stat().st_size)
    assert dry(t, "sales.orders", "replace").warnings[0].code == "CONTRACT_NOT_TESTED"


# -- a saved query -------------------------------------------------------------------------------


@pytest.fixture
def q() -> Iterator[Any]:
    with inline_session(modules=(toft_dataset.MODULE, toft_query.MODULE)) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(write(session, "sales.orders", with_ids(1, 2, 3)))
        for sql in ("SELECT 1 AS old", "SELECT id FROM sales.orders WHERE id > $least"):
            ok(session.dispatch("query.save", name="of-orders", sql=sql, engine="lakes"))
        ok(session.dispatch("query.save", name="of-erp", sql="select 1 from dual", engine="oracle"))
        yield session


def named(s: Any, query: str, mode: str = "new", **params: Any) -> Any:
    return s.dispatch(
        "dataset.write_query", saved_query=query, table="sales.x", mode=mode, **params
    )


def test_a_saved_query_is_written_by_its_name(q):
    done = ok(named(q, "of-orders", binds={"least": 1}))
    assert ids(q, "sales.x") == [2, 3]
    assert (done.report["query"], done.report["rev"]) == ("of-orders", 2)
    assert done.report["query_id"] == ok(q.dispatch("query.show", name="of-orders")).report["id"]
    ok(named(q, "of-orders", "replace", rev=1))
    assert ok(read(q, "sales.x")).value.to_pylist() == [{"old": 1}]


def test_a_saved_query_that_is_not_there_or_not_of_the_lakes_is_refused(q):
    e = error(named(q, "of-order"))
    assert e.code == "QUERY_NOT_FOUND" and "of-orders" in e.hint
    e = error(named(q, "of-erp"))
    assert e.code == "ENGINE_MISMATCH" and "toft query fetch-all of-erp" in e.hint
    assert error(named(q, "of-orders")).code == "BIND_MISMATCH"
    assert error(named(q, "personal:of-orders")).code == "PERSONAL_NOT_COPIED"


# -- many rows -------------------------------------------------------------------------------------

WIDE = ", ".join(f"hash(range, {n}) % 1000 AS n{n}" for n in range(60))  # 480 bytes a row


def test_the_rows_go_through_in_batches_and_are_never_all_held(s, monkeypatch):
    """300 MB of them here. Of 5 million rows, 60 columns wide, a process holds at most 0.9 GB, and
    2.2 GB when they come from a lake table: the PR of ticket 159 has the numbers."""
    real, made, most = engine.Query.batches, [], []

    def batches(self: Any) -> Iterator[pa.RecordBatch]:
        for batch in real(self):
            made.append(weakref.ref(batch))
            most.append(sum(one() is not None for one in made))  # those that somebody still has
            yield batch

    monkeypatch.setattr(engine.Query, "batches", batches)
    with ArrowHeld() as held:
        done = ok(into(s, "sales.wide", "new", f"SELECT {WIDE} FROM range(600000)"))
    assert done.report["rows"] == 600_000 and len(made) > 20
    assert max(most) < 10  # of DuckDB's, and what the write makes of them:
    assert held.most < 120 * 2**20


@pytest.fixture
def scans(monkeypatch) -> list[int]:
    """The rows of the biggest batch of each scan that DuckDB makes of a table, as they are made."""
    seen: list[int] = []
    real = pads.FileSystemDataset.scanner

    class Seen(pads.FileSystemDataset):
        def scanner(self, **how: Any) -> Any:
            seen.append(max(batch.num_rows for batch in real(self, **how).to_reader()))
            return real(self, **how)

    tables._ahead_by_weight.cache_clear()
    monkeypatch.setattr(pads, "FileSystemDataset", Seen)
    yield seen
    tables._ahead_by_weight.cache_clear()


ROWS = 100_000


@pytest.fixture
def wide(s):
    ok(into(s, "sales.wide", "new", f"SELECT {WIDE}, 'a' AS word FROM range({ROWS})"))
    return s


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sales.wide",
        "SELECT * REPLACE (n0 + 1 AS n0) FROM sales.wide WHERE n1 >= 0 LIMIT 10; -- the first",
        "SELECT * FROM sales.wide WHERE n0 <> $no UNION ALL BY NAME SELECT 1 AS n0",
        "SELECT w.* FROM sales.wide w JOIN (SELECT 1 AS n0) USING (n0)",
    ],
)
def test_few_wide_rows_are_read_ahead_of_who_takes_them(wide, scans, sql):
    """Arrow's own way holds 2 GiB of a table of many columns before anyone has taken a row."""
    binds = {"no": -1} if "$no" in sql else {}
    ok(wide.dispatch("dataset.fetch_all", sql=sql, binds=binds))
    assert scans == [tables.SCANNED // (60 * 8 + tables.TEXT_BYTES)]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT n0, word FROM sales.wide",  # few columns
        f"SELECT {', '.join(f'sum(n{n})' for n in range(60))} FROM sales.wide",
        "SELECT * FROM sales.wide ORDER BY n0 LIMIT 10",
        "SELECT DISTINCT * FROM sales.wide",
        # the join holds all of the table's rows first, as those of `range` are more
        "SELECT w.* FROM range(1000000) r(n0) JOIN sales.wide w USING (n0)",
    ],
)
def test_rows_that_are_taken_as_fast_as_they_come_are_read_as_arrow_does(wide, scans, sql):
    """A sum and a sort hold none back, and would only take longer."""
    ok(wide.dispatch("dataset.fetch_all", sql=sql))
    assert scans == [ROWS]


def test_a_value_weighs_what_its_type_says():
    text = tables.TEXT_BYTES
    types = {
        pa.int64(): 8, pa.int8(): 1, pa.bool_(): 1 / 8, pa.date32(): 4, pa.decimal128(38, 2): 16,
        pa.string(): text, pa.large_string(): text, pa.string_view(): text, pa.binary(): text,
        pa.binary(16): 16, pa.list_(pa.int64()): 8, pa.list_(pa.string()): text,
        pa.struct([("a", pa.int32()), ("b", pa.string())]): 4 + text,
        pa.map_(pa.string(), pa.int64()): text + 8, pa.struct([]): text,
    }  # fmt: skip
    assert {type_: tables._weight(type_) for type_ in types} == types
