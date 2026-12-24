"""`dataset.write` with `mode="merge"`, in main; `test_jobs.py` merges in a job, and
`test_write_lock.py` between processes. A new row takes the place of every row of the table
with its key, or is added when there is none, and the table's contract is tested on exactly
what the merge leaves."""

from __future__ import annotations

import datetime as dt
import decimal
import json
import shutil
import struct
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from typing import Any

import deltalake
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import toft_dataset
from toft.core import locks
from toft.core.errors import ErrorCategory
from toft.testing import inline_session
from toft_dataset import locking
from toft_dataset.configs import DatasetConfig
from toft_dataset.types.delta import tables
from toft_dataset.types.duckdb import engine

from .conftest import (
    UNIQUE,
    as_json,
    contract,
    error,
    history,
    lake_folder,
    lake_id,
    lake_table_artifacts,
    ok,
    orders,
    own,
    read,
    shown,
    table_locks,
    with_ids,
    write,
)

SENTINEL = "KEY-SENTINEL-5f1c"
TABLE = "sales.orders"


def merge(s: Any, value: Any, *keys: str, table: str = TABLE, **params: Any) -> Any:
    return write(s, table, value, mode="merge", keys=keys or ("id",), **params)


def notes(s: Any, table: str = TABLE) -> list[tuple[Any, str]]:
    """Each row's id and note, by id."""
    rows = ok(read(s, table)).value.to_pylist()
    return sorted((r["id"], r["note"]) for r in rows)


def keyed(values: Any, *tags: str) -> pa.Table:
    """Rows of a key column `k` and what tells them apart, `v`."""
    return pa.table({"k": values, "v": pa.array(tags, pa.string())})


def tags(s: Any, table: str = "sales.t") -> list[str]:
    return sorted(ok(read(s, table)).value.column("v").to_pylist())


def folder(s: Any, table: str = "orders") -> str:
    return str(lake_folder(s) / table)


# -- what it writes ------------------------------------------------------------------------


def test_a_merge_updates_the_rows_whose_key_matches_and_adds_the_rest(t):
    res = ok(merge(t, with_ids(1, 2, note="new")))
    assert own(res.report) == {
        "table": "sales.orders",
        "table_id": f"{lake_id(t)}/orders",
        "version": 1,
        "rows": 2,
        "mode": "merge",
        "created": False,
        "dry_run": False,
    }
    assert (res.metrics["rows"], res.metrics["batches"]) == (2, 1)
    assert notes(t) == [(0, "x"), (1, "new"), (2, "new")]
    assert ok(read(t, "sales.orders@0")).value.num_rows == 2  # the old version stays readable
    assert res.artifacts == ok(write(t, TABLE, orders(0))).artifacts  # what @last finds


def test_a_merge_of_the_same_rows_again_changes_nothing(t):
    for version in (1, 2):
        assert ok(merge(t, with_ids(1, 2, note="new"))).report["version"] == version
        assert notes(t) == [(0, "x"), (1, "new"), (2, "new")]


def test_rows_match_by_all_of_the_keys(s):
    ok(write(s, "sales.t", pa.table({"a": [1, 1, 2], "b": ["x", "y", "x"], "v": ["o"] * 3})))
    new = pa.table({"a": [1, 2], "b": ["y", "y"], "v": ["n"] * 2})
    ok(merge(s, new, "a", "b", table="sales.t"))
    rows = {(r["a"], r["b"]): r["v"] for r in ok(read(s, "sales.t")).value.to_pylist()}
    assert rows == {(1, "x"): "o", (1, "y"): "n", (2, "x"): "o", (2, "y"): "n"}


def test_every_row_of_the_table_with_the_key_is_updated(s):
    """Delta's merge: a table that has a key twice still does, both times with the new row."""
    ok(write(s, "sales.t", keyed([1, 1, 2], "a", "b", "c")))
    ok(merge(s, keyed([1], "new"), "k", table="sales.t"))
    assert tags(s) == ["c", "new", "new"]


@pytest.mark.parametrize("dry_run", [True, False])
def test_the_first_merge_makes_the_table(s, dry_run):
    res = ok(merge(s, with_ids(3, 4), dry_run=dry_run))
    assert (res.report["version"], res.report["rows"], res.report["created"]) == (0, 2, True)
    if dry_run:
        assert not (lake_folder(s) / "orders").exists() and lake_table_artifacts(s) == []
        return
    assert lake_table_artifacts(s) == [TABLE]
    assert [i for i, _ in notes(s)] == [3, 4]


def test_a_merge_into_an_empty_table_adds_every_row(s):
    ok(write(s, TABLE, orders(0)))
    assert ok(merge(s, with_ids(3, 4))).report["version"] == 1
    assert [i for i, _ in notes(s)] == [3, 4]


def test_a_merge_of_no_rows_makes_no_version(t):
    """In a dry run too, which says what the merge would."""
    for dry_run in (True, False):
        report = ok(merge(t, orders(0), dry_run=dry_run)).report
        assert (report["version"], report["rows"]) == (0, 0)
    assert shown(t)["version"] == 0


def test_a_reader_is_merged_as_a_table_is(t):
    rows = pa.concat_tables([with_ids(1, note="new"), with_ids(2, note="new")])
    reader = pa.RecordBatchReader.from_batches(rows.schema, rows.to_batches())
    assert ok(merge(t, reader)).report["rows"] == 2
    assert notes(t) == [(0, "x"), (1, "new"), (2, "new")]


def test_fetch_all_to_merges_what_it_reads(t):
    ok(write(t, "sales.changes", with_ids(1, 2, note="new")))
    res = ok(read(t, "sales.changes", to=TABLE, mode="merge", keys=["id"]))
    assert res.report["written"]["mode"] == "merge"
    assert notes(t) == [(0, "x"), (1, "new"), (2, "new")]


def test_a_dry_run_says_what_a_merge_would_and_takes_no_lock(t, monkeypatch):
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 0.1)
    ok(contract(t, rules=UNIQUE))
    held = locks.try_lock(table_locks(t) / "write.lock")
    try:
        report = ok(merge(t, with_ids(1, 2), dry_run=True)).report
        assert error(merge(t, with_ids(1, 2))).code == "TABLE_BUSY"
    finally:
        locks.unlock(held)
    assert (report["version"], report["rows"], report["dry_run"]) == (1, 2, True)
    assert [v["passed"] for v in report["verdicts"]] == [True]
    assert shown(t)["version"] == 0


# -- keys ----------------------------------------------------------------------------------


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_merge_needs_keys(t, dry_run):
    e = error(write(t, TABLE, orders(), mode="merge", dry_run=dry_run))
    assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert "`keys`" in e.message and "`keys`" in e.hint
    assert shown(t)["version"] == 0


def test_keys_are_columns_of_the_rows_and_of_the_table(t):
    e = error(merge(t, orders().drop_columns(["id"])))
    assert e.code == "INVALID_PARAMS" and "`keys`" in e.hint
    assert e.message == "`keys` names what is not among the columns the new rows have: id"
    e = error(merge(t, orders(), "idd"))
    assert e.code == "INVALID_PARAMS" and "Did you mean `id`?" in e.hint
    e = error(merge(t, orders().append_column("code", pa.array([1, 2])), "id", "code"))
    assert (e.code, e.message) == (
        "INVALID_PARAMS",
        "`keys` names what is not among the columns sales.orders has: code",
    )
    assert "`keys`" in e.hint and "id, amt, ts, note" in e.hint
    assert shown(t)["version"] == 0


def test_a_missing_key_is_said_before_a_row_is_read(t):
    def rows() -> Any:
        raise AssertionError("a row was asked for")
        yield

    reader = pa.RecordBatchReader.from_batches(orders().schema, rows())
    assert error(merge(t, reader, "nope")).code == "INVALID_PARAMS"


def test_a_key_is_found_whatever_its_case(t):
    """As Delta takes column names: a table has no two that differ in case only."""
    ok(merge(t, with_ids(1, note="new"), "ID"))
    assert notes(t) == [(0, "x"), (1, "new")]


@pytest.mark.parametrize("keys", [("id", "id"), ("id", "ID")])
def test_a_key_named_twice_is_refused(t, keys):
    e = error(merge(t, orders(), *keys))
    assert e.code == "INVALID_PARAMS" and "`keys`" in e.hint
    assert e.message == "`keys` names a column twice: id"


@pytest.mark.parametrize("value", [[[1], [2]], [{"a": 1}, {"a": 2}]], ids=["a list", "a struct"])
def test_a_key_holds_single_values(s, value):
    rows = pa.table({"tags": value, "v": ["a", "b"]})
    ok(write(s, "sales.t", rows))
    e = error(merge(s, rows, "tags", table="sales.t"))
    assert e.code == "INVALID_PARAMS" and "`keys`" in e.hint
    assert e.message.startswith("`keys` names a column whose values are not single ones: tags (")


@pytest.mark.parametrize(
    "name", ["a.b", 'say "k"', "tick`k", "it's", "the key", "select", "s", "t", "new\nline", "Ü"]
)
def test_a_key_s_name_may_hold_anything(s, name):
    ok(write(s, "sales.t", pa.table({name: [1, 2], "v`w": ["o", "o"]})))
    ok(contract(s, "sales.t", rules=[{"type": "unique", "columns": [name]}]))
    ok(merge(s, pa.table({name: [2, 3], "v`w": ["n", "n"]}), name, table="sales.t"))
    assert Counter(ok(read(s, "sales.t")).value.column("v`w").to_pylist()) == {"o": 1, "n": 2}


# -- the same key twice among the new rows ---------------------------------------------------


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("there", [True, False], ids=["a table", "a new table"])
def test_new_rows_with_the_same_key_are_refused(s, there, dry_run):
    if there:
        ok(write(s, TABLE, orders(2)))
    e = error(merge(s, with_ids(7, 7, 8, 9, 9, 9), dry_run=dry_run))
    assert (e.code, e.category) == ("MERGE_DUPLICATE_KEYS", ErrorCategory.INVALID_INPUT)
    assert e.message == (
        "2 keys are in more than one of the new rows, so sales.orders can't be merged by: id"
    )
    assert "`keys`" in e.hint
    if there:
        assert shown(s)["version"] == 0
    else:
        assert not (lake_folder(s) / "orders").exists() and lake_table_artifacts(s) == []


def test_the_same_key_twice_is_looked_for_as_the_table_would_hold_it(s):
    """Two timestamps a nanosecond apart are one in Delta, which keeps microseconds."""
    ns = pa.array([1_000_000_001, 1_000_000_002], pa.timestamp("ns", "UTC"))
    ok(write(s, "sales.t", keyed(ns.cast(pa.timestamp("us", "UTC"), safe=False), "a", "b")))
    e = error(merge(s, keyed(ns, "c", "d"), "k", table="sales.t"))
    assert e.code == "MERGE_DUPLICATE_KEYS"


def test_no_error_run_or_history_holds_a_key_s_value(t):
    marked = pa.concat_tables([orders(1, note=SENTINEL), orders(1, note=SENTINEL)])
    said = [
        merge(t, marked, "note"),
        merge(t, orders(1, note=SENTINEL), "note"),
        merge(t, orders(1, note=SENTINEL), "note", "nope"),
        merge(t, orders(1, note=SENTINEL).append_column("more", pa.array([1])), "note"),
        merge(t, orders(1, note=SENTINEL), "note", dry_run=True),
        t.dispatch("dataset.history", table=TABLE),
        t.dispatch("dataset.show", table=TABLE),
    ]
    assert [r.errors[0].code if r.errors else "-" for r in said] == [
        "MERGE_DUPLICATE_KEYS", "-", "INVALID_PARAMS", "SCHEMA_MISMATCH", "-", "-", "-",
    ]  # fmt: skip
    assert SENTINEL not in "".join(map(as_json, said)) + history(t)


def test_the_history_says_a_merge_s_rows_and_run_and_not_how_rows_matched(t):
    """The table's log does: deltalake writes the smallest and the largest new key there."""
    res = ok(merge(t, orders(1, note=SENTINEL), "note"))
    (entry,) = (lake_folder(t) / "orders" / "_delta_log").glob("*1.json")
    lines = map(json.loads, entry.read_text(encoding="utf-8").splitlines())
    (info,) = [line["commitInfo"] for line in lines if "commitInfo" in line]
    assert SENTINEL in info["operationParameters"]["predicate"]
    listed = ok(t.dispatch("dataset.history", table=TABLE))
    assert SENTINEL not in as_json(listed) and "predicate" not in as_json(listed)
    new, old = listed.report["versions"]
    assert (new["version"], new["operation"], new["rows"]) == (1, "MERGE", 1)
    assert (old["version"], old["operation"], old["rows"]) == (0, "WRITE", 2)
    assert new["run_id"] == res.run_id
    assert set(new) == {"version", "at", "operation", "rows", "run_id"}


# -- which keys are the same ---------------------------------------------------------------


def nan(bits: int) -> float:
    return struct.unpack("<d", struct.pack("<Q", bits))[0]


def f64(*values: float) -> pa.Array:
    """Python hands Arrow a NaN's bits as they are, and so does this."""
    return pa.Array.from_buffers(
        pa.float64(), len(values), [None, pa.py_buffer(struct.pack(f"<{len(values)}d", *values))]
    )


NOON = dt.datetime(2026, 3, 1, 12, tzinfo=dt.UTC)
US = dt.timedelta(microseconds=1)
D = decimal.Decimal
# a key column of the table, one of the new rows, and which of the table's rows it updates
SAME = {
    "null is null": (pa.array([None, 1]), pa.array([None, 2]), 1),
    "null is not zero": (pa.array([None, 1]), pa.array([0, 2]), 0),
    "NaN is NaN": (f64(nan(0x7FF8 << 48), 1.0), f64(nan(0xFFF8 << 48), 2.0), 1),
    "-0.0 is 0.0": (f64(-0.0, 1.0), f64(0.0, 2.0), 1),
    "text by its case": (pa.array(["a", "b"]), pa.array(["A", "b"]), 1),
    "text by its spaces": (pa.array(["a", "b"]), pa.array(["a ", "b"]), 1),
    "an empty text is not null": (pa.array(["", "b"]), pa.array([None, "b"]), 1),
    "text by its code points": (pa.array(["\u00e9"]), pa.array(["e\u0301"]), 0),
    "a long text's end": (pa.array(["x" * 5000 + "1"]), pa.array(["x" * 5000 + "2"]), 0),
    "a decimal of fewer digits": (
        pa.array([D("1.50"), D("2.00")], pa.decimal128(18, 2)),
        pa.array([D("1.5"), D("3.0")], pa.decimal128(5, 1)),
        1,
    ),
    "a decimal of many digits": (
        pa.array([D("12345678901234567890.12"), D("12345678901234567890.13")]),
        pa.array([D("12345678901234567890.13"), D("12345678901234567890.14")]),
        1,
    ),
    "the same moment in another zone": (
        pa.array([NOON, NOON + US], pa.timestamp("us", "UTC")),
        pa.array([NOON, NOON + 2 * US], pa.timestamp("us", "Asia/Tokyo")),
        1,
    ),
    "nanoseconds": (
        pa.array([1_000_000, 1_000_001], pa.timestamp("us")),
        pa.array([1_000_000_999, 5], pa.timestamp("ns")),
        1,
    ),
    "a narrower integer": (pa.array([1, 2]), pa.array([2, 3], pa.int16()), 1),
    "an integer no float holds": (pa.array([2**53]), pa.array([2**53 + 1]), 0),
    "bytes": (pa.array([b"a\0", b""]), pa.array([b"a", b""]), 1),
    "a date": (pa.array([dt.date(1, 1, 1)]), pa.array([dt.date(1, 1, 1)]), 1),
    "true": (pa.array([True, None]), pa.array([True, False]), 1),
}


def keeps_all(level: str = "warn") -> list[dict[str, Any]]:
    """A contract whose verdict samples every row it is shown."""
    return [{"type": "sql", "sql": "SELECT * FROM data", "level": level}]


@pytest.fixture
def all_shown():
    """A session whose verdicts sample up to 1,000 rows, with lake `sales`."""
    config = DatasetConfig(sample_rows=1000)
    with inline_session(modules=(toft_dataset.MODULE,), dataset=config) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        yield session


@pytest.mark.parametrize("name", SAME)
def test_the_merge_and_the_contract_take_the_same_keys_as_one(all_shown, name):
    """What the contract is shown is what the table holds afterwards."""
    s, (table, new, updated) = all_shown, SAME[name]
    ok(write(s, "sales.t", keyed(table, *["old"] * len(table))))
    ok(contract(s, "sales.t", rules=keeps_all()))
    res = ok(merge(s, keyed(new, *["new"] * len(new)), "k", table="sales.t"))
    (verdict,) = res.report["verdicts"]
    after = ["new"] * len(new) + ["old"] * (len(table) - updated)
    assert tags(s) == after
    assert sorted(r["v"] for r in verdict["sample"]) == after
    ok(merge(s, keyed(new, *["new"] * len(new)), "k", table="sales.t"))
    assert tags(s) == after  # whatever the key holds, it is found again


def test_the_contract_is_shown_a_key_the_table_has_twice_as_often_as_the_merge_leaves_it(s):
    ok(write(s, "sales.t", keyed([1, 1, 2], "a", "b", "c")))
    ok(contract(s, "sales.t", rules=[{"type": "unique", "columns": ["v"]}]))
    res = merge(s, keyed([1], "new"), "k", table="sales.t")
    assert error(res).code == "CONTRACT_FAILED"  # two rows of `new`: each of 1's is updated
    assert res.report["verdicts"][0]["sample"] == [{"v": "new", "duplicates": 2}]
    assert tags(s) == ["a", "b", "c"]


# -- many files, and another tool's table ----------------------------------------------------


@pytest.mark.parametrize("key", ["n", "f", "text", "at", "day", "exact"])
def test_a_match_is_found_in_whatever_file_it_is(s, key):
    """Each of the table's rows is in a file of its own, some next to a null or a NaN, whose
    range the file does not say: a merge that passed over one would add its row again."""

    def rows(ids: list[int | None], tag: str) -> pa.Table:
        day = dt.date(2026, 1, 1)
        columns = {
            "n": pa.array(ids, pa.int64()),
            "f": f64(*(nan(0x7FF8 << 48) if i is None else i / 3 for i in ids)),
            "text": pa.array([None if i is None else "x" * 40 + str(i) for i in ids]),
            "at": pa.array([None if i is None else NOON + i * US for i in ids]),
            "day": pa.array([None if i is None else day + dt.timedelta(i) for i in ids]),
            "exact": pa.array(
                [None if i is None else D(10) ** 20 + D(i) / 100 for i in ids],
                pa.decimal128(38, 2),
            ),
        }
        return pa.table({**columns, "v": [tag] * len(ids)})

    for i in (*range(8), None):
        ok(write(s, "sales.t", rows([i] if i is None else [i, i + 100], "old")))
    for new in ([3, 105, 200], [None, 7]):
        ok(merge(s, rows(new, "new"), key, table="sales.t"))
    assert Counter(tags(s)) == {"old": 13, "new": 5}


@pytest.mark.parametrize("keys", [("day",), ("id",), ("id", "day")])
def test_a_table_another_tool_partitioned_is_merged(s, keys):
    """By the column it is partitioned by, or by another: then a row can change its folder."""
    days = pa.array([dt.date(2026, 1, 1), dt.date(2026, 1, 2), None], pa.date32())
    rows = pa.table({"id": [1, 2, 3], "day": days, "v": ["old"] * 3})
    deltalake.write_deltalake(folder(s, "t"), rows, partition_by=["day"])
    ok(contract(s, "sales.t", rules=[{"type": "unique", "columns": list(keys)}]))
    moved = pa.array([dt.date(2026, 1, 1), dt.date(2026, 1, 9), None], pa.date32())
    ok(
        merge(
            s, pa.table({"id": [1, 2, 3], "day": moved, "v": ["new"] * 3}), *keys, table="sales.t"
        )
    )
    want = {("id",): {"new": 3}}.get(keys, {"new": 3, "old": 1})
    assert Counter(tags(s)) == want
    assert deltalake.DeltaTable(folder(s, "t")).metadata().partition_columns == ["day"]


def advises_no_loss(e: Any) -> bool:
    """A failure the table is the cause of is no reason to throw the table away."""
    return "overwrite" not in e.hint and SENTINEL not in e.message + e.hint


def test_a_table_that_takes_appends_only_refuses_an_update(s):
    config = {"delta.appendOnly": "true"}
    deltalake.write_deltalake(folder(s, "t"), keyed([1], "old"), configuration=config)
    e = error(merge(s, keyed([1], SENTINEL), "k", table="sales.t"))
    assert e.code == "TABLE_NOT_WRITTEN" and tags(s) == ["old"]
    assert "takes appends only" in e.message and "delta.appendOnly" in e.hint
    assert advises_no_loss(e)
    assert ok(merge(s, keyed([2], "new"), "k", table="sales.t")).report["version"] == 1
    e = error(write(s, "sales.t", keyed([3], "new"), mode="overwrite"))
    assert "takes appends only" in e.message and tags(s) == ["new", "old"]


@pytest.mark.parametrize("mode", ["merge", "append", "overwrite"])
def test_rows_that_break_a_rule_of_the_tables_own_are_told_so(s, mode):
    """A CHECK, which another tool set. deltalake's words show the rows."""
    deltalake.write_deltalake(folder(s, "t"), keyed([1], "old"))
    deltalake.DeltaTable(folder(s, "t")).alter.add_constraint(
        {"old_only": "v <> '" + SENTINEL + "'"}
    )
    keys = {"keys": ["k"]} if mode == "merge" else {}
    res = write(s, "sales.t", keyed([1], SENTINEL), mode=mode, **keys)
    e = error(res)
    assert e.code == "TABLE_NOT_WRITTEN" and tags(s) == ["old"]
    assert "a rule of the table's own" in e.message and "CHECK" in e.hint
    assert advises_no_loss(e) and SENTINEL not in as_json(res)


@pytest.mark.parametrize("ruled", [True, False])
@pytest.mark.parametrize("damage", ["cut", "empty", "junk", "a page"])
def test_a_table_with_a_damaged_file_is_not_merged_into(s, damage, ruled):
    ok(write(s, "sales.t", keyed(list(range(2000)), *["old"] * 2000)))
    if ruled:
        ok(contract(s, "sales.t", rules=[{"type": "unique", "columns": ["k"]}]))
    (file,) = (lake_folder(s) / "t").glob("*.parquet")
    data = file.read_bytes()
    left = {
        "cut": data[: len(data) // 2],
        "empty": b"",
        "junk": b"x" * len(data),
        "a page": data[:40] + b"\xff" * 60 + data[100:],
    }
    file.write_bytes(left[damage])
    res = merge(s, keyed([1, 9000], "new", SENTINEL), "k", table="sales.t")
    e = error(res)
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert "a data file of sales.t" in e.message and "backup" in e.hint
    assert "toft dataset history sales.t" in e.hint and advises_no_loss(e)
    assert shown(s, "sales.t")["version"] == 0 and file.name not in as_json(res)


def test_an_overwrite_never_blames_a_damaged_file_it_does_not_read(s):
    ok(write(s, "sales.t", keyed([1], "old")))
    (file,) = (lake_folder(s) / "t").glob("*.parquet")
    file.write_bytes(b"")
    failing = {"type": "sql", "sql": "SELECT * FROM data WHERE error('no') IS NULL"}
    ok(contract(s, "sales.t", rules=[failing]))
    new = keyed([2], "new")
    assert error(write(s, "sales.t", new, mode="overwrite")).code == "SQL_ERROR"
    assert error(merge(s, new, "k", table="sales.t")).code == "TABLE_UNREADABLE"
    ok(contract(s, "sales.t", rules=[{"type": "unique", "columns": ["k"]}]))
    ok(write(s, "sales.t", new, mode="overwrite"))
    assert tags(s) == ["new"]


def test_a_merge_that_fails_for_another_reason_says_the_table_is_as_it_was(t, monkeypatch):
    def failing(self: Any) -> None:
        raise deltalake.exceptions.DeltaError(SENTINEL)

    monkeypatch.setattr(deltalake.table.TableMerger, "execute", failing)
    e = error(merge(t, with_ids(1)))
    assert e.code == "TABLE_NOT_WRITTEN" and "as it was" in e.hint and advises_no_loss(e)


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_table_with_a_file_missing_is_not_merged_into(t, dry_run):
    """Its rows would be lost, or added again. An append reads none, and is still taken."""
    (file,) = (lake_folder(t) / "orders").glob("*.parquet")
    file.unlink()
    assert error(merge(t, with_ids(1), dry_run=dry_run)).code == "TABLE_UNREADABLE"
    assert ok(write(t, TABLE, with_ids(1), dry_run=dry_run)).report["version"] == 1


def test_a_table_that_logs_its_changes_is_merged(s):
    """Delta's change data feed: a merge writes the rows it changed beside the table's."""
    config = {"delta.enableChangeDataFeed": "true"}
    deltalake.write_deltalake(folder(s, "t"), keyed([1, 2], "a", "b"), configuration=config)
    ok(merge(s, keyed([2, 3], "new", "new"), "k", table="sales.t"))
    assert tags(s) == ["a", "new", "new"]


# -- its columns ----------------------------------------------------------------------------


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda r: r.append_column("more", pa.array([1, 2])), "the table has no more"),
        (lambda r: r.drop_columns(["note"]), "the data has no note"),
        (lambda r: r.set_column(0, "id", pa.array(["0", "1"])), "id (string for int64)"),
        (lambda r: r.set_column(0, "id", f64(0.0, 1.5)), "id (double for int64)"),
    ],
    ids=["a new column", "a missing one", "a key of another type", "a key that would be cut"],
)
def test_a_merge_takes_the_table_s_columns(t, change, said, dry_run):
    e = error(merge(t, change(orders(2)), dry_run=dry_run))
    assert e.code == "SCHEMA_MISMATCH" and said in e.message
    assert (shown(t)["version"], shown(t)["rows"]) == (0, 2)


def test_a_merge_says_which_timestamps_it_cut(s):
    ns = pa.array([1_000_000_001], pa.timestamp("ns", "UTC"))
    ok(write(s, "sales.t", keyed(ns.cast(pa.timestamp("us", "UTC"), safe=False), "a")))
    res = ok(merge(s, keyed(ns, "b"), "k", table="sales.t"))
    assert [w.code for w in res.warnings] == ["TIMESTAMP_TRUNCATED"] and tags(s) == ["b"]


# -- the contract ---------------------------------------------------------------------------


def test_the_contract_is_tested_on_the_table_as_the_merge_leaves_it(t):
    """An append of the same rows would break this contract, and so would these rows with the
    ones they replace; a merge into a broken table that mends it goes through."""
    ok(merge(t, with_ids(0, 1, note=""), "id"))
    good = {"type": "sql", "sql": "SELECT * FROM data WHERE note = ''"}
    ok(contract(t, rules=[*UNIQUE, good, {"type": "row_count", "max": 3}]))
    assert error(write(t, TABLE, with_ids(2, note="y"))).code == "CONTRACT_FAILED"  # 0 and 1
    res = ok(merge(t, with_ids(0, 1, note="y")))
    assert [v["passed"] for v in res.report["verdicts"]] == [True] * 3
    assert notes(t) == [(0, "y"), (1, "y")]


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_failed_error_rule_merges_nothing(t, dry_run):
    ok(contract(t, rules=[{"type": "row_count", "max": 3}]))
    res = merge(t, with_ids(1, 2, 3, note="new"), dry_run=dry_run)
    assert error(res).code == "CONTRACT_FAILED"
    assert (res.report["version"], res.report["mode"]) == (0, "merge")
    assert notes(t) == [(0, "x"), (1, "x")] and shown(t)["version"] == 0
    assert not (table_locks(t) / "write.lock").exists()


def test_a_failed_warn_rule_merges_with_a_warning(t):
    ok(contract(t, rules=[{"type": "row_count", "max": 2, "level": "warn"}]))
    res = ok(merge(t, with_ids(1, 2, note="new")))
    assert [w.code for w in res.warnings] == ["CONTRACT_WARNING"]
    assert notes(t) == [(0, "x"), (1, "new"), (2, "new")]


# -- other writes meanwhile -------------------------------------------------------------------


def as_it_merges(monkeypatch: Any, *acts: Callable[[], Any]) -> list[int]:
    """Before each merge deltalake is asked for, the next of `acts`: another tool's doing, as
    toft's own locks are not in its way. Which merges were asked for."""
    real, todo, seen = deltalake.DeltaTable.merge, list(acts), []

    def merging(self: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(self.version())
        if todo:
            todo.pop(0)()
        return real(self, *args, **kwargs)

    monkeypatch.setattr(deltalake.DeltaTable, "merge", merging)
    return seen


def add(s: Any, *ids: int, note: str = "other") -> Callable[[], Any]:
    """An append no lock holds up: another tool's, or toft's to a table with no contract."""
    rows = with_ids(*ids, note=note)
    return lambda: deltalake.write_deltalake(folder(s), rows, mode="append")


def test_a_merge_s_verdicts_are_as_strict_as_the_table_s_lake(s):
    """Their samples hold rows the table had, whatever the new ones are."""
    ok(s.dispatch("storage.create", scope="work/hr", kind="lake", classification="restricted"))
    pay = {"table": "hr.pay", "allow_classification": "restricted"}
    ok(merge(s, with_ids(1), **pay))
    assert ok(merge(s, with_ids(2), **pay)).classification is None  # no verdicts: no rows
    ok(contract(s, "hr.pay", rules=[{"type": "row_count", "max": 3}]))
    assert ok(merge(s, with_ids(3), **pay)).classification == "restricted"
    res = merge(s, with_ids(4), **pay)
    assert error(res).code == "CONTRACT_FAILED" and res.classification == "restricted"


def test_rows_added_while_a_merge_runs_are_merged_too(t, monkeypatch):
    """Not added next to them: the merge begins again with the table as it is now."""
    asked = as_it_merges(monkeypatch, add(t, 1, 5), add(t, 6))
    res = ok(merge(t, with_ids(1, 5, 7, note="new")))
    assert res.report["version"] == 3 and asked == [0, 1, 2]
    assert notes(t) == [(0, "x"), (1, "new"), (1, "new"), (5, "new"), (6, "other"), (7, "new")]


def test_the_contract_is_tested_again_when_the_table_changed(t, monkeypatch):
    ok(contract(t, rules=[{"type": "row_count", "max": 3}]))
    asked = as_it_merges(monkeypatch, add(t, 5))
    res = merge(t, with_ids(1, 2, note="new"))
    assert error(res).code == "CONTRACT_FAILED" and asked == [0]
    assert res.report["version"] == 1  # the version it was tested on
    assert notes(t) == [(0, "x"), (1, "x"), (5, "other")]


def test_a_merge_into_a_table_that_never_rests_gives_up(t, monkeypatch):
    asked = as_it_merges(monkeypatch, *(add(t, i) for i in range(10, 99)))
    e = error(merge(t, with_ids(1, note="new")))
    assert (e.code, e.category) == ("TABLE_BUSY", ErrorCategory.CONFLICT)
    assert len(asked) == 5 and "5 times" in e.message
    assert {note for _, note in notes(t)} == {"x", "other"}


def test_a_table_another_tool_made_meanwhile_is_merged_into(s, monkeypatch):
    """A first merge writes a new table, unless one is there by then."""
    real, made = deltalake.write_deltalake, []

    def writing(target: Any, *args: Any, **kwargs: Any) -> Any:
        if str(target) == folder(s) and not made:
            made.append(real(target, with_ids(1, note="other")))
        return real(target, *args, **kwargs)

    monkeypatch.setattr(deltalake, "write_deltalake", writing)
    assert ok(merge(s, with_ids(1, 2, note="new"))).report["version"] == 1
    assert notes(s) == [(1, "new"), (2, "new")]


def as_its_rows_are_taken(monkeypatch: Any, act: Callable[[], Any]) -> None:
    """`act`, once, after deltalake has looked at the table and before it commits: on its own
    thread, as deltalake nests no write in another's rows."""
    todo = [act]

    def taking(reader: pa.RecordBatchReader) -> pa.RecordBatchReader:
        def rows() -> Iterator[pa.RecordBatch]:
            for batch in reader:
                while todo:
                    other = threading.Thread(target=todo.pop())
                    other.start()
                    other.join()
                yield batch

        return pa.RecordBatchReader.from_batches(reader.schema, rows())

    write_, merge_ = deltalake.write_deltalake, deltalake.DeltaTable.merge

    def writing(target: Any, rows: Any, **kwargs: Any) -> Any:
        toft_s = isinstance(rows, pa.RecordBatchReader)  # not `act`'s, nor the columns tried out
        return write_(target, taking(rows) if toft_s else rows, **kwargs)

    monkeypatch.setattr(deltalake, "write_deltalake", writing)
    monkeypatch.setattr(
        deltalake.DeltaTable,
        "merge",
        lambda self, rows, *a, **k: merge_(self, taking(rows), *a, **k),
    )


def test_a_first_merge_adds_no_key_another_first_write_did(s, monkeypatch):
    """deltalake would commit it as the next version, with each of their keys twice."""
    other = with_ids(1, 5, note="other")
    as_its_rows_are_taken(monkeypatch, lambda: deltalake.write_deltalake(folder(s), other))
    assert ok(merge(s, with_ids(1, 2, note="new"))).report["version"] == 1
    assert notes(s) == [(1, "new"), (2, "new"), (5, "other")]


@pytest.mark.parametrize(
    ("mode", "want"),
    [("append", None), ("merge", [(0, "x"), (1, "x"), (5, "new")]), ("overwrite", [(5, "new")])],
)
def test_no_write_under_a_contract_commits_on_rows_it_was_not_tested_with(
    t, monkeypatch, mode, want
):
    """Another tool's, which take no lock; as deltalake commits an append after an append."""
    ok(contract(t, rules=UNIQUE))
    as_its_rows_are_taken(monkeypatch, add(t, 5))
    keys = {"keys": ["id"]} if mode == "merge" else {}
    res = write(t, TABLE, with_ids(5, note="new"), mode=mode, **keys)
    if want is None:
        assert error(res).code == "CONTRACT_FAILED" and res.report["version"] == 1
        assert notes(t) == [(0, "x"), (1, "x"), (5, "other")]
    else:
        assert ok(res).report["version"] == 2 and notes(t) == want


@pytest.mark.parametrize("ruled", [True, False])
@pytest.mark.parametrize("when", ["before its contract is read", "as deltalake is asked"])
def test_a_merge_never_makes_a_table_that_went_anew(t, monkeypatch, when, ruled):
    """Its folder was removed by hand, which no lock keeps from happening: the new table would
    have the new rows alone, and the old ones would be lost without a word."""
    if ruled:
        ok(contract(t, rules=UNIQUE))
    if when.startswith("as"):
        as_it_merges(monkeypatch, lambda: shutil.rmtree(folder(t)))
    else:
        unchanged, gone = tables.unchanged, []

        def looking(found: Any, seen: Any) -> bool:
            if not gone:
                gone.append(shutil.rmtree(folder(t)))
            return unchanged(found, seen)

        monkeypatch.setattr(tables, "unchanged", looking)
    e = error(merge(t, with_ids(1, 2, note="new")))
    assert (e.code, e.category) == ("TABLE_GONE", ErrorCategory.CONFLICT)
    assert not (lake_folder(t) / "orders" / "_delta_log").exists()


def test_keys_that_come_twice_are_refused_before_a_lock_is_waited_for(t, monkeypatch):
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 0.2)
    ok(merge(t, with_ids(1)))  # which makes the locks' folder
    held = locks.try_lock(table_locks(t) / "write.lock")
    try:
        assert error(merge(t, with_ids(5, 5))).code == "MERGE_DUPLICATE_KEYS"
        assert error(merge(t, with_ids(5))).code == "TABLE_BUSY"
    finally:
        locks.drop(held, table_locks(t) / "write.lock")


@pytest.mark.parametrize("mode", ["merge", "append", "overwrite"])
def test_a_write_that_waits_is_told_which_one_it_waits_for(t, monkeypatch, mode):
    """By the run its owner can look up, the fetch's here, and by what it does."""
    ok(write(t, "sales.changes", with_ids(5)))
    ok(contract(t, rules=UNIQUE))
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 0.1)
    waited: list[Any] = []
    as_its_rows_are_taken(monkeypatch, lambda: waited.append(merge(t, with_ids(7))))
    keys = {"keys": ["id"]} if mode == "merge" else {}
    first = ok(read(t, "sales.changes", to=TABLE, mode=mode, **keys))
    e = error(waited[0])
    assert (e.code, e.category) == ("TABLE_BUSY", ErrorCategory.CONFLICT)
    what = {"merge": "a merge", "append": "an append", "overwrite": "an overwrite"}[mode]
    assert f"{TABLE} is being written by another call: {what}, run {first.run_id}" in e.message
    assert f"toft runs cancel {first.run_id}" in e.hint
    assert not [*table_locks(t).glob("*.lock")]


def test_no_write_can_begin_while_one_looks_whom_it_waited_for(t, monkeypatch):
    """The look takes each use lock for a moment: a write that begins would find its own taken,
    and be told that the table's locks failed. A write begins under the change lock."""
    held: list[bool] = []
    real = locks.LockFolder.uses

    def uses(self: Any) -> list[str]:
        change = self.take("change")
        held.append(change is None)
        if change is not None:
            locks.unlock(change)
        return real(self)

    monkeypatch.setattr(locks.LockFolder, "uses", uses)
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 0.1)
    waited: list[Any] = []
    as_its_rows_are_taken(monkeypatch, lambda: waited.append(merge(t, with_ids(7))))
    ok(merge(t, with_ids(8)))
    assert "a merge, run " in error(waited[0]).message and held == [True]


def test_a_merge_sizes_its_row_groups_by_the_rows_width(t, monkeypatch):
    """deltalake's own are of a million rows: a read holds one, however wide its rows are."""
    monkeypatch.setattr(tables, "FEW_ROWS", 100)
    monkeypatch.setattr(tables, "GROUP_BYTES", 1)
    ok(merge(t, with_ids(*range(1000))))
    (new,) = deltalake.DeltaTable(folder(t)).file_uris()
    groups = pq.ParquetFile(new).metadata
    assert max(groups.row_group(i).num_rows for i in range(groups.num_row_groups)) == 100


def test_a_table_replaced_at_the_same_version_is_looked_at_again(t, monkeypatch):
    """Its contract was tested on another table's rows, and its version says nothing of that."""
    ok(contract(t, rules=[{"type": "row_count", "max": 3}]))
    tested, swapped = engine.contract, []

    def testing(*args: Any, **kwargs: Any) -> Any:
        got = tested(*args, **kwargs)
        if not swapped:
            shutil.rmtree(folder(t))
            swapped.append(deltalake.write_deltalake(folder(t), with_ids(5, 6, 7, note="other")))
        return got

    monkeypatch.setattr(engine, "contract", testing)
    assert error(merge(t, with_ids(1, note="new"))).code == "CONTRACT_FAILED"  # 4 rows, not 2
    assert shown(t)["version"] == 0
    assert notes(t) == [(5, "other"), (6, "other"), (7, "other")]
