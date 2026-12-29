"""Days and moments that no calendar of Python's has: past 9999-12-31, or before the year 1. A
lake table takes none, however the rows come, and one that has some already can be read."""

from __future__ import annotations

import datetime as dt
import shlex
from pathlib import Path
from typing import Any

import deltalake
import pyarrow as pa
import pyarrow.compute as pc
import pytest

from toft.core.errors import ErrorCategory

from .conftest import as_json, error, history, lake_folder, ok, read, write

FIRST, LAST = -719_162, 2_932_896  # 0001-01-01 and 9999-12-31, in days since 1970
A_DAY = 86_400_000_000  # in microseconds
OPEN_END = dt.date(9999, 12, 31)


def days(*numbers: int | None) -> pa.Array:
    return pa.array(numbers, pa.int32()).cast(pa.date32())


def moments(*numbers: int | None, zone: str | None = None, unit: str = "us") -> pa.Array:
    return pa.array(numbers, pa.int64()).cast(pa.timestamp(unit, zone))


def in_list(values: pa.Array) -> pa.Array:
    return pa.ListArray.from_arrays(pa.array(range(len(values) + 1), pa.int32()), values)


def in_struct(values: pa.Array) -> pa.Array:
    return pa.StructArray.from_arrays([values], names=["x"])


def in_map(values: pa.Array) -> pa.Array:
    offsets = pa.array(range(len(values) + 1), pa.int32())
    return pa.MapArray.from_arrays(offsets, pa.array(["k"] * len(values)), values)


def prices(until: pa.Array, first: int = 1) -> pa.Table:
    return pa.table({"id": range(first, first + len(until)), "until": until})


FAR = {
    "the day after the last": days(20_000, LAST + 1),
    "a moment after the last": moments(0, (LAST + 1) * A_DAY),
    "an instant after the last": moments(0, (LAST + 1) * A_DAY, zone="UTC"),
    "of whole seconds": moments(0, (LAST + 1) * 86_400, unit="s"),
    "seconds that microseconds can't hold": moments(0, 2**62, unit="s"),
    "infinity, as DuckDB has it": days(0, 2**31 - 1),
    "in a list": in_list(days(0, LAST + 1)),
    "in a struct": in_struct(days(0, LAST + 1)),
    "in a map": in_map(moments(0, (LAST + 1) * A_DAY)),
    "in a list of structs": in_list(in_struct(days(0, LAST + 1))),
}
EARLY = {
    "the day before the first": days(20_000, FIRST - 1),
    "a moment before the first": moments(0, FIRST * A_DAY - 1),
    "in a list, before the first": in_list(moments(0, FIRST * A_DAY - 1, zone="UTC")),
}
MODES: list[dict[str, Any]] = [
    {"mode": "append"},
    {"mode": "overwrite"},
    {"mode": "merge", "keys": ["id"]},
]


# -- a write ------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", [*FAR, *EARLY])
def test_a_first_write_with_a_day_outside_the_calendar_is_refused(s, how):
    until = (FAR | EARLY)[how]
    for dry_run in (True, False):
        res = write(s, "sales.price", prices(until), dry_run=dry_run)
        e = error(res)
        assert (e.code, e.category) == ("VALUE_DOES_NOT_FIT", ErrorCategory.INVALID_INPUT)
        side = "after 9999-12-31" if how in FAR else "before 0001-01-01"
        assert e.message.startswith("until (") and side in e.message
        assert "nothing was written to sales.price" in e.message
        assert "10000" not in as_json(res) and "0000-12-31" not in as_json(res)
    assert error(read(s, "sales.price")).code == "TABLE_NOT_FOUND"
    assert not (lake_folder(s) / "price").exists()


@pytest.mark.parametrize("how", MODES, ids=lambda how: how["mode"])
@pytest.mark.parametrize("ruled", [True, False])
def test_no_mode_takes_such_a_day_into_a_table_that_is_there(s, how, ruled):
    ok(write(s, "sales.price", prices(days(20_000, LAST))))
    if ruled:
        rules = [{"type": "not_null", "column": "id"}]
        ok(s.dispatch("dataset.contract", table="sales.price", rules=rules))
    later = prices(days(LAST + 1), first=2)
    for rows in (later, later.to_reader()):
        e = error(write(s, "sales.price", rows, **how))
        assert e.code == "VALUE_DOES_NOT_FIT" and "until" in e.message
    whole = ok(read(s, "sales.price"))
    assert whole.report["version"] == 0
    assert whole.value["until"].to_pylist()[1] == OPEN_END
    assert "10000" not in history(s)


def test_the_first_and_the_last_day_are_kept_and_so_is_what_has_none(s):
    rows = pa.table(
        {
            "id": [1, 2, 3],
            "d": days(FIRST, LAST, None),
            "t": moments(FIRST * A_DAY, (LAST + 1) * A_DAY - 1, None),
            "z": moments(FIRST * A_DAY, (LAST + 1) * A_DAY - 1, None, zone="UTC"),
            "l": pa.array([[dt.date(1, 1, 1), None], [], None], pa.list_(pa.date32())),
        }
    )
    ok(write(s, "sales.ends", rows))
    back = ok(read(s, "sales.ends")).value
    assert back.to_pylist() == rows.to_pylist()
    ok(write(s, "sales.none", rows.slice(0, 0)))


def test_stats_of_an_open_end(s):
    """DuckDB's SUMMARIZE averages dates in nanoseconds, which end in 2262."""
    until = days(20_000, 20_002, None, LAST)
    ok(write(s, "sales.price", prices(until).append_column("text", pa.array(["2026-01-01 1"] * 4))))
    _, column, text = ok(s.dispatch("dataset.stats", table="sales.price")).report["columns"]
    kept = {k: column[k] for k in ("column_type", "min", "max", "count", "null_count")}
    first = "2024-10-04"
    assert kept == {
        "column_type": "DATE", "min": first, "max": "9999-12-31", "count": 4, "null_count": 1
    }  # fmt: skip
    assert (column["q25"], text["max"]) == (first, "2026-01-01 1")


def test_a_day_behind_a_null_struct_is_no_day(s):
    """Parquet and Arrow may keep anything there: nobody can read it."""
    until = pa.StructArray.from_arrays(
        [days(0, LAST + 1)], names=["x"], mask=pa.array([False, True])
    )
    ok(write(s, "sales.price", prices(until)))
    assert ok(read(s, "sales.price")).value["until"].to_pylist()[1] is None


@pytest.mark.parametrize(
    ("sql", "last"),
    [
        ("until + 1", "9999-12-31"),
        ("until::timestamp + interval 1 day", "9999-12-31 00:00:00"),
        ("until::timestamptz + interval 1 day", "9999-12-31 00:00:00+00"),
        ("until - 3652059", "0001-01-01"),
    ],
)
def test_the_hint_has_the_sql_that_keeps_the_last_day_and_a_null(s, sql, last):
    ok(write(s, "sales.price", prices(days(LAST, None))))
    made = f"select id, {sql} as until from sales.price"
    e = error(s.dispatch("dataset.fetch_all", sql=made, to="sales.next"))
    assert e.code == "VALUE_DOES_NOT_FIT"
    kept = e.hint.split("`")[1]
    ok(s.dispatch("dataset.fetch_all", sql=f"select {kept} as u from ({made})", to="sales.next"))
    sql = "select u::varchar as u from sales.next"
    assert ok(s.dispatch("dataset.fetch_all", sql=sql)).value["u"].to_pylist() == [last, None]


# -- a table that has one already ---------------------------------------------------------------


def made_elsewhere(s: Any, table: pa.Table, name: str = "old", **how: Any) -> Path:
    """What toft wrote until December 2026, and what another tool may."""
    folder = lake_folder(s) / name
    deltalake.write_deltalake(str(folder), table, **how)
    return folder


@pytest.fixture
def old(s) -> Any:
    """`s` with sales.old: 1,000 good rows and, as version 1, one of a day past the last."""
    made_elsewhere(s, prices(days(*[20_000] * 999, LAST)))
    made_elsewhere(s, prices(days(LAST + 1), first=1001), mode="append")
    return s


def test_a_table_with_such_a_day_can_be_read_in_every_way(old):
    whole = ok(read(old, "sales.old"))
    assert (whole.report["version"], whole.value.num_rows) == (1, 1001)
    assert pc.max(whole.value["until"].cast(pa.int32())).as_py() == LAST + 1
    one = old.dispatch(
        "dataset.fetch_all", sql="select id from sales.old where until > '9999-12-31'"
    )
    assert ok(one).value["id"].to_pylist() == [1001]
    few = old.dispatch("dataset.fetch_all", sql="select max(id) as m from sales.old where id < 5")
    assert ok(few).value["m"].to_pylist() == [4]
    ok(old.dispatch("storage.create", scope="work/out", kind="folder"))
    ok(
        old.dispatch(
            "dataset.download", table="sales.old", to_scope="work/out", to_name="o.parquet"
        )
    )
    ok(old.dispatch("dataset.stats", table="sales.old"))
    rules = [{"type": "range", "column": "until", "max": "9999-12-31"}]
    checked = old.dispatch("dataset.check", table="sales.old", rules=rules)
    assert error(checked).message == "1 rule failed: rule 1 (range): 1 violation"
    before = old.dispatch("dataset.reconcile", left="sales.old", right="sales.old@0", keys=["id"])
    assert error(before).code == "TABLES_DIFFER"


def test_the_one_row_can_be_merged_away(old):
    ok(write(old, "sales.old", prices(days(LAST), first=1001), mode="merge", keys=["id"]))
    back = ok(read(old, "sales.old")).value
    assert (back.num_rows, pc.max(back["until"]).as_py()) == (1001, OPEN_END)
    assert old.dispatch("dataset.doctor", deep=True).warnings == ()


def test_the_doctor_finds_the_column_and_its_way_out_mends_it(old):
    ok(write(old, "sales.good", prices(days(LAST))))
    (found,) = old.dispatch("dataset.doctor", deep=True).warnings
    assert found.code == "DAY_OUT_OF_RANGE"
    assert "sales.old" in found.message and "until" in found.message
    assert "10000" not in found.message + found.hint
    command = found.hint[found.hint.index("toft dataset fetch-all") :]
    *_, sql, to, table, mode, how = shlex.split(command)
    assert [to, table, mode, how] == ["--to", "sales.old", "--mode", "overwrite"]
    ok(old.dispatch("dataset.fetch_all", sql=sql, to="sales.old", mode="overwrite"))
    assert old.dispatch("dataset.doctor", deep=True).warnings == ()
    back = ok(read(old, "sales.old")).value
    assert back.num_rows == 1001 and back["until"].to_pylist()[-1] == OPEN_END


ODD = ["New York", "a/b", "5%", "a:b", None, "x."]


def test_a_partitioned_table_with_such_a_day_is_read_too(s):
    """Another tool's: the partition's values are in the log alone."""
    until = days(*range(len(ODD) - 1), LAST + 1)
    rows = prices(until).append_column("town", pa.array(ODD))
    made_elsewhere(s, rows, partition_by=["town"])
    back = ok(read(s, "sales.old")).value.sort_by("id")
    assert back["town"].to_pylist() == ODD
    assert back["until"].combine_chunks().equals(until)
    sql = "select id from sales.old where town = '5%' or town is null order by id"
    assert ok(s.dispatch("dataset.fetch_all", sql=sql)).value["id"].to_pylist() == [3, 5]


def test_a_partition_that_is_such_a_day_is_read_as_well(s):
    until = days(1, LAST + 1)
    rows = prices(until).append_column("amount", pa.array([1.5, 2.5]))
    made_elsewhere(s, rows, partition_by=["until"])
    back = ok(read(s, "sales.old")).value.sort_by("id")
    assert back["until"].combine_chunks().equals(until)
    sql = "select sum(amount) as a from sales.old where until > date '9999-12-31'"
    assert ok(s.dispatch("dataset.fetch_all", sql=sql)).value["a"].to_pylist() == [2.5]
