"""Days and moments that no calendar of Python's has: past 9999-12-31, or before the year 1. A
lake table takes none, however the rows come, and one that has some already can be read."""

from __future__ import annotations

import datetime as dt
import json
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
YEAR_0 = FIRST - 366  # its first day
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
    "in a list, before the first": in_list(days(0, FIRST - 1)),
}
LONG_AGO = {
    "a moment before the year 0": moments(0, YEAR_0 * A_DAY - 1),
    "an instant before the year 0": moments(0, YEAR_0 * A_DAY - 1, zone="UTC"),
    "less infinity, as DuckDB has it": moments(0, 1 - 2**63),
    "seconds that microseconds can't hold, long ago": moments(0, -(2**62), unit="s"),
}
SUMMER = 20_605 * A_DAY  # 2026-06-01
WINTER, AUTUMN = SUMMER - 151 * A_DAY, SUMMER + 92 * A_DAY
FAR_MOMENTS = {
    "the day after the last": (LAST + 1) * A_DAY,
    "infinity, as DuckDB has it": 2**63 - 1,
    "before the year 0": YEAR_0 * A_DAY - 1,
}
MODES: list[dict[str, Any]] = [
    {"mode": "append"},
    {"mode": "overwrite"},
    {"mode": "merge", "keys": ["id"]},
]


# -- a write ------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", [*FAR, *EARLY, *LONG_AGO])
def test_a_first_write_with_a_day_outside_the_calendar_is_refused(s, how):
    until = (FAR | EARLY | LONG_AGO)[how]
    for dry_run in (True, False):
        res = write(s, "sales.price", prices(until), dry_run=dry_run)
        e = error(res)
        assert (e.code, e.category) == ("VALUE_DOES_NOT_FIT", ErrorCategory.INVALID_INPUT)
        side = "after 9999-12-31" if how in FAR else "before 0001-01-01"
        side = "before the year 0" if how in LONG_AGO else side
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
        ("until::timestamp + interval 1 day", "9999-12-31 23:59:59.999999"),
        ("until::timestamptz + interval 1 day", "9999-12-31 23:59:59.999999+00"),
        ("until - 3652059", "0001-01-01"),
        ("until::timestamp - interval 10000 year", "0001-01-01 00:00:00"),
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


@pytest.mark.parametrize("zone", [None, "UTC"])
def test_the_hint_s_sql_leaves_the_last_day_s_own_moments_alone(s, zone):
    """23:59:59 is how many a source writes an open end."""
    end = (LAST + 1) * A_DAY
    made = prices(moments(end - A_DAY, end - 1_000_000, end - 1, end, None, zone=zone))
    e = error(write(s, "sales.price", made))
    made_elsewhere(s, made)
    kept = f"select {e.hint.split('`')[1]} as u from sales.old order by id"
    back = ok(s.dispatch("dataset.fetch_all", sql=kept)).value["u"].cast(pa.int64())
    assert back.to_pylist() == [end - A_DAY, end - 1_000_000, end - 1, end - 1, None]


@pytest.mark.parametrize(
    ("until", "why"),
    [
        (days(LAST + 1), "a day after 9999-12-31, which a lake table can't give back"),
        (moments(2**63 - 1), "after 9999-12-31: a filter could then pass over good rows beside it"),
        (in_struct(moments(2**63 - 1)), "after 9999-12-31, which Python has no value for"),
    ],
    ids=["a day", "a moment", "in a struct"],
)
def test_a_refusal_says_the_true_reason(s, until, why):
    assert why in error(write(s, "sales.price", prices(until))).message


# -- moments of the year 0 ----------------------------------------------------------------------

EMPTY = (FIRST * 24 - 1) * A_DAY // 24  # 0001-01-01T00:00:00+01:00: a DateTime of .NET, never set


@pytest.mark.parametrize("zone", [None, "UTC"])
def test_a_moment_just_before_the_year_1_is_kept_as_any_other(s, zone):
    """.NET writes an empty DateTime as 0001-01-01T00:00:00 with the local zone, which in UTC is a
    moment of the year before. The log says it, and every reader takes it from there."""
    rows = prices(moments(EMPTY, SUMMER, None, zone=zone))
    for how in ({}, {"mode": "append"}, {"mode": "merge", "keys": ["id"]}):
        done = write(s, "sales.price", rows, **how)
        assert ok(done).warnings == (), how
    ok(write(s, "sales.price", prices(moments(EMPTY, zone=zone), first=9), mode="append"))
    for where, ids in {
        "until < '2026-01-01'": [1, 1, 9],
        "until > '2026-01-01'": [2, 2],
        "until::date < '0001-01-01'": [1, 1, 9],
        "until is null": [3, 3],
    }.items():
        res = s.dispatch("dataset.fetch_all", sql=f"select id from sales.price where {where}")
        assert sorted(ok(res).value["id"].to_pylist()) == ids, where
    assert ok(read(s, "sales.price")).value["until"].cast(pa.int64()).to_pylist().count(EMPTY) == 3
    ok(s.dispatch("dataset.show", table="sales.price"))
    _, until = ok(s.dispatch("dataset.stats", table="sales.price")).report["columns"]
    assert "0001-12-31 (BC) 23:00:00" in until["min"]
    assert s.dispatch("dataset.doctor", deep=True).warnings == ()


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
    run_as_printed(old, found.hint)
    assert old.dispatch("dataset.doctor", deep=True).warnings == ()
    back = ok(read(old, "sales.old")).value
    assert back.num_rows == 1001 and back["until"].to_pylist()[-1] == OPEN_END


def run_as_printed(s: Any, hint: str) -> None:
    """The doctor's command as the person copies it. The SQL is one word in double quotes, with
    nothing in it that cmd, PowerShell or bash reads in another way."""
    command = hint[hint.index("toft dataset fetch-all") :]
    _, quoted, _ = command.split('"')
    assert not set(quoted) & set("'$`\\%!")
    *_, sql, to, table, mode, how = shlex.split(command)
    assert (sql, to, mode, how) == (quoted, "--to", "--mode", "overwrite")
    ok(s.dispatch("dataset.fetch_all", sql=sql, to=table, mode=how))


@pytest.mark.parametrize("zone", [None, "UTC"])
@pytest.mark.parametrize("how", FAR_MOMENTS)
def test_the_doctor_finds_moments_too_and_its_way_out_mends_them(s, how, zone):
    """Of a file with such a moment the log lacks an end, as it does where another tool left one
    out: so the doctor looks into that column of that file."""
    far = FAR_MOMENTS[how]
    last = (LAST + 1) * A_DAY - 1_000_000  # 23:59:59
    held = moments(SUMMER, last, far, None, zone=zone)
    made_elsewhere(s, prices(held).append_column("Seen", held))
    made_elsewhere(
        s, prices(held.slice(0, 2), first=5).append_column("Seen", held.slice(0, 2)), mode="append"
    )
    (found,) = s.dispatch("dataset.doctor", deep=True).warnings
    assert found.code == "DAY_OUT_OF_RANGE"
    side = "after 9999-12-31" if far > 0 else "before the year 0"
    assert (
        f"sales.old has a moment outside the calendar: until {side} and Seen {side}"
        in found.message
    )
    run_as_printed(s, found.hint)
    assert s.dispatch("dataset.doctor", deep=True).warnings == ()
    back = ok(read(s, "sales.old")).value.sort_by("id")
    assert back.column_names == ["id", "until", "Seen"]
    end = (LAST + 1) * A_DAY - 1 if far > 0 else FIRST * A_DAY
    for name in ("until", "Seen"):
        assert back[name].cast(pa.int64()).to_pylist() == [SUMMER, last, end, None, SUMMER, last]


@pytest.mark.parametrize("zone", [None, "UTC"])
def test_the_doctor_finds_a_partition_that_is_such_a_moment(s, zone):
    made_elsewhere(
        s, prices(moments(SUMMER, (LAST + 1) * A_DAY, zone=zone)), partition_by=["until"]
    )
    (found,) = s.dispatch("dataset.doctor", deep=True).warnings
    assert "until after 9999-12-31" in found.message
    run_as_printed(s, found.hint)
    assert s.dispatch("dataset.doctor", deep=True).warnings == ()


def test_a_column_named_like_a_word_of_sql_is_quoted_for_the_shells_that_can(s):
    """cmd.exe has no way to write a double quote in a word; bash and PowerShell 7 do."""
    rows = pa.table({"id": [1], "order": days(LAST + 1), "end day": days(LAST + 1)})
    made_elsewhere(s, rows)
    (found,) = s.dispatch("dataset.doctor", deep=True).warnings
    *_, sql, _, table, _, how = shlex.split(found.hint[found.hint.index("toft dataset") :])
    ok(s.dispatch("dataset.fetch_all", sql=sql, to=table, mode=how))
    back = ok(read(s, "sales.old")).value
    assert back.column_names == ["id", "order", "end day"]
    assert back["order"].to_pylist() == back["end day"].to_pylist() == [OPEN_END]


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


def test_only_such_a_day_is_read_around(s, monkeypatch):
    """What else Arrow doesn't take of a table is an error, and no silence."""
    made_elsewhere(s, prices(days(1, 2)))

    def refused(*args: Any, **given: Any) -> None:
        raise pa.ArrowInvalid("something else")

    monkeypatch.setattr(deltalake.DeltaTable, "to_pyarrow_dataset", refused)
    error(s.dispatch("dataset.fetch_all", sql="select id from sales.old"))
    made_elsewhere(s, prices(days(LAST + 1)), mode="append")
    assert ok(s.dispatch("dataset.fetch_all", sql="select id from sales.old")).value.num_rows == 3


def test_a_partition_that_is_such_a_day_is_read_as_well(s):
    until = days(1, LAST + 1)
    rows = prices(until).append_column("amount", pa.array([1.5, 2.5]))
    made_elsewhere(s, rows, partition_by=["until"])
    back = ok(read(s, "sales.old")).value.sort_by("id")
    assert back["until"].combine_chunks().equals(until)
    sql = "select sum(amount) as a from sales.old where until > date '9999-12-31'"
    assert ok(s.dispatch("dataset.fetch_all", sql=sql)).value["a"].to_pylist() == [2.5]


@pytest.mark.parametrize("zone", [None, "UTC"])
@pytest.mark.parametrize(
    ("how", "partitioned"),  # deltalake writes no partition of infinity
    [
        *((how, False) for how in FAR_MOMENTS),
        *((how, True) for how in FAR_MOMENTS if "," not in how),
    ],
)
def test_a_filter_keeps_the_rows_beside_a_moment_outside_the_calendar(s, how, zone, partitioned):
    """The log says such a moment in a way that no reader takes, and Arrow then takes it that the
    file has nothing for the filter: the good rows in it were gone, and nothing said so."""
    far = FAR_MOMENTS[how]
    until = moments(WINTER, AUTUMN, far, None, zone=zone)
    made_elsewhere(s, prices(until), partition_by=["until"] if partitioned else None)
    made_elsewhere(s, prices(moments(WINTER, AUTUMN, zone=zone), first=5), mode="append")
    late, early = ([3], []) if far > 0 else ([], [3])
    for where, ids in {
        "until > '2026-06-01'": [2, *late, 6],
        "until >= '2026-06-01'": [2, *late, 6],
        "until < '2026-06-01'": [1, *early, 5],
        "until <> '2026-01-01'": [2, 3, 6],
        "until = '2026-09-01'": [2, 6],
        "until between '2026-01-01' and '2026-12-31'": [1, 2, 5, 6],
        "until is null": [4],
        "until is not null": [1, 2, 3, 5, 6],
        "until > '2026-06-01' and id < 6": [2, *late],
        "true": [1, 2, 3, 4, 5, 6],
    }.items():
        res = s.dispatch("dataset.fetch_all", sql=f"select id from sales.old where {where}")
        assert sorted(ok(res).value["id"].to_pylist()) == ids, where


def test_two_files_that_each_lack_another_end_are_both_looked_into(s):
    """The largest of the one is past the calendar, and the smallest of the other before it."""
    made_elsewhere(s, prices(moments(WINTER, (LAST + 1) * A_DAY)))
    made_elsewhere(s, prices(moments(YEAR_0 * A_DAY - 1, AUTUMN), first=3), mode="append")
    for where, ids in {
        "until > '2026-06-01'": [2, 4],
        "until < '2026-06-01'": [1, 3],
        "until = '2026-01-01'": [1],
        "until = '2026-09-01'": [4],
    }.items():
        assert found_by(s, where) == ids, where
    (found,) = s.dispatch("dataset.doctor", deep=True).warnings
    assert "until after 9999-12-31 and before the year 0" in found.message
    run_as_printed(s, found.hint)
    assert s.dispatch("dataset.doctor", deep=True).warnings == ()


def found_by(s: Any, where: str) -> list[int]:
    res = s.dispatch("dataset.fetch_all", sql=f"select id from sales.old where {where}")
    return sorted(ok(res).value["id"].to_pylist())


@pytest.mark.parametrize("said", [True, False])
def test_the_doctor_finds_a_day_whose_ends_another_tool_left_out(s, said):
    """And names the column once when the log says another file's: with the sides of both."""
    folder = made_elsewhere(s, prices(days(20_000, FIRST - 1)))
    for entry in (folder / "_delta_log").glob("*.json"):
        lines = [json.loads(line) for line in entry.read_text(encoding="utf-8").splitlines()]
        (add,) = (line["add"] for line in lines if "add" in line)
        stats = json.loads(add["stats"])
        del stats["minValues"]["until"], stats["maxValues"]["until"]
        add["stats"] = json.dumps(stats)
        entry.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    made_elsewhere(s, prices(days(20_000, LAST + said), first=3), mode="append")
    (found,) = s.dispatch("dataset.doctor", deep=True).warnings
    assert found.code == "DAY_OUT_OF_RANGE"
    sides = "after 9999-12-31 and before 0001-01-01" if said else "before 0001-01-01"
    assert f"sales.old has a day outside the calendar: until {sides}" in found.message
    run_as_printed(s, found.hint)
    assert s.dispatch("dataset.doctor", deep=True).warnings == ()


def spoil(s: Any, table: pa.Table) -> None:
    """Append `table` to sales.old, as a file that nobody can read."""
    there = set(lake_folder(s).rglob("*.parquet"))
    made_elsewhere(s, table, mode="append")
    (late,) = set(lake_folder(s).rglob("*.parquet")) - there
    late.write_bytes(b"x" * late.stat().st_size)


def test_the_doctor_reads_no_file_that_the_log_says_all_of(s):
    made_elsewhere(s, prices(moments(WINTER, (LAST + 1) * A_DAY)))
    spoil(s, prices(moments(WINTER, AUTUMN), first=3))
    codes = [one.code for one in s.dispatch("dataset.doctor", deep=True).warnings]
    assert "DAY_OUT_OF_RANGE" in codes


def test_a_moment_in_a_struct_hides_no_row_and_opens_no_other_file(s):
    """Of a struct's fields deltalake tells Arrow nothing: no file is passed over by them, and a
    filter by another column passes over files as ever, here one that can't be read."""
    made_elsewhere(s, prices(in_struct(moments(WINTER, (LAST + 1) * A_DAY))))
    assert found_by(s, "until.x > '2026-06-01'") == [2]
    assert found_by(s, "until.x < '2026-06-01'") == [1]
    assert s.dispatch("dataset.doctor", deep=True).errors == ()
    spoil(s, prices(in_struct(moments(WINTER, AUTUMN)), first=101))
    assert found_by(s, "id < 10") == [1, 2]


@pytest.mark.parametrize("how", ["in a list", "in a struct", "in a map", "in a list of structs"])
def test_the_hint_of_a_day_inside_another_value_has_no_sql(s, how):
    """There is no column to put the last day in: `until` is the whole list."""
    ok(write(s, "sales.good", prices(days(LAST))))
    direct = write(s, "sales.price", prices(FAR[how]))
    made = "select id, [until + 1] as until from sales.good"
    for res in (direct, s.dispatch("dataset.fetch_all", sql=made, to="sales.price")):
        assert error(res).hint.startswith(
            "Put 9999-12-31 in its place where the rows are made; or leave it empty (null)."
        )
