"""What a page is given of a cursor's rows: every value as text, exact to its last digit, a null
as none, and a long text cut, with the whole of it kept beside."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pyarrow as pa
import pytest

from toft.console.rows import CELL_MAX, CELL_MIN, TEXT_MAX, page_of


def texts(values, type_=None) -> list[str | None]:
    """A column of `values`, as the page gets it."""
    return [row[0] for row in page_of(pa.table({"a": pa.array(values, type=type_)})).rows]


NS = 1_000_000_000
AT = datetime(2025, 12, 18, 16, 31, 0, 123456)


@pytest.mark.parametrize(
    ("type_", "given", "shown"),
    [
        (pa.int64(), 9007199254740993, "9007199254740993"),  # 2**53 + 1: a browser's number loses it
        (pa.uint64(), 2**64 - 1, "18446744073709551615"),
        (pa.int64(), -1, "-1"),
        (pa.decimal128(38, 10), Decimal("1234567890123456789012345678.0123456789"),
         "1234567890123456789012345678.0123456789"),
        (pa.decimal128(38, 10), Decimal("0E-10"), "0.0000000000"),
        (pa.decimal128(38, 10), Decimal("-0.0000000001"), "-0.0000000001"),
        (pa.decimal256(76, 0), Decimal("9" * 76), "9" * 76),
        (pa.float64(), 0.1, "0.1"),
        (pa.float64(), 1e300, "1e+300"),
        (pa.float32(), 0.1, "0.1"),  # not 0.10000000149011612
        (pa.float64(), float("nan"), "NaN"),
        (pa.float64(), float("-inf"), "-Infinity"),
        (pa.bool_(), True, "true"),
        (pa.string(), "", ""),
        (pa.string(), "  two  spaces ", "  two  spaces "),
        (pa.string(), "مرحبا بالعالم", "مرحبا بالعالم"),
        (pa.string(), "one\r\ntwo", "one\r\ntwo"),
        (pa.string(), "007", "007"),
        (pa.large_string(), "x", "x"),
        (pa.binary(), b"\x00\xffA", "0x00ff41"),
        (pa.binary(), b"", "0x"),
        (pa.date32(), date(2025, 2, 28), "2025-02-28"),
        (pa.timestamp("us"), AT, "2025-12-18 16:31:00.123456"),
        (pa.timestamp("s"), datetime(1, 1, 1), "0001-01-01 00:00:00"),
        (pa.timestamp("ns"), 1_766_075_460 * NS + 1, "2025-12-18 16:31:00.000000001"),
        (pa.timestamp("us", tz="UTC"), AT.replace(tzinfo=UTC), "2025-12-18 16:31:00.123456+00:00"),
        (pa.timestamp("us", tz="Asia/Ho_Chi_Minh"), AT.replace(tzinfo=UTC),
         "2025-12-18 23:31:00.123456+07:00"),
        (pa.timestamp("us", tz="+05:30"), AT.replace(tzinfo=UTC),
         "2025-12-18 22:01:00.123456+05:30"),
        (pa.time64("us"), time(9, 5, 7, 500000), "09:05:07.5"),
        (pa.duration("us"), timedelta(days=1, hours=2, seconds=3), "1 day 02:00:03"),
        (pa.duration("us"), -timedelta(seconds=1), "-00:00:01"),
        (pa.list_(pa.int64()), [1, 9007199254740993], "[1, 9007199254740993]"),
        (pa.struct([("a", pa.decimal128(5, 2)), ("b", pa.binary())]),
         {"a": Decimal("1.50"), "b": b"\x01"}, '{"a": "1.50", "b": "0x01"}'),
    ],
)  # fmt: skip
def test_a_value_is_shown_as_it_is(type_, given, shown):
    assert texts([given, None], type_) == [shown, None]


def test_a_moment_no_calendar_holds_is_its_number():
    """A server's `infinity`, say: Python's calendar ends with year 9999."""
    column = pa.array([2**62], type=pa.int64()).cast(pa.timestamp("us"))
    assert [r[0] for r in page_of(pa.table({"a": column})).rows] == [
        "4611686018427387904 us from 1970-01-01"
    ]


def test_a_column_says_its_name_its_type_and_how_it_reads():
    table = pa.table({
        "n": pa.array([1], pa.decimal128(38, 10)), "t": ["x"], "at": pa.array([AT]),
        "b": [b"x"], "f": [True], "l": [[1]], "none": pa.nulls(1),
    })  # fmt: skip
    assert page_of(table).columns == [
        {"name": "n", "type": "decimal128(38, 10)", "kind": "number"},
        {"name": "t", "type": "string", "kind": "text"},
        {"name": "at", "type": "timestamp[us]", "kind": "time"},
        {"name": "b", "type": "binary", "kind": "binary"},
        {"name": "f", "type": "bool", "kind": "yes_no"},
        {"name": "l", "type": "list<item: int64>", "kind": "nested"},
        {"name": "none", "type": "null", "kind": "text"},
    ]


def test_two_columns_of_one_name_keep_their_own_values():
    table = pa.Table.from_arrays([pa.array([1]), pa.array(["b"])], names=["id", "id"])
    page = page_of(table)
    assert page.rows == [["1", "b"]] and [c["name"] for c in page.columns] == ["id", "id"]


def test_a_dictionary_column_gives_its_values():
    assert texts(["a", "b", "a"], pa.dictionary(pa.int32(), pa.string())) == ["a", "b", "a"]


def test_a_long_text_is_cut_and_its_whole_kept_beside():
    long = "é" * (CELL_MAX + 1)
    page = page_of(pa.table({"a": ["short", long], "b": ["x", "y"]}))
    assert page.rows == [
        ["short", "x"],
        [{"cut": "é" * CELL_MAX, "size": CELL_MAX + 1}, "y"],
    ]
    assert page.whole == {(1, 0): long}


def test_a_number_and_a_moment_are_never_cut():
    row = {f"n{i}": pa.array([Decimal("9" * 70)], pa.decimal256(76, 0)) for i in range(5)}
    assert page_of(pa.table(row), text_max=10).rows == [["9" * 70] * 5]


def test_a_wide_batch_is_cut_shorter_so_the_answer_stays_small():
    """500 rows of 300 texts of a page each: the browser gets a part of each, not 45 MB."""
    table = pa.table({f"c{i}": ["x" * 1000] * 500 for i in range(300)})
    page = page_of(table)
    assert page.rows[0][0] == {"cut": "x" * CELL_MIN, "size": 1000}
    assert len(json.dumps(page.rows)) < 3 * TEXT_MAX


def test_no_rows_still_have_their_columns():
    page = page_of(pa.table({"a": pa.array([], pa.int64())}))
    assert page.rows == [] and [c["name"] for c in page.columns] == ["a"]
