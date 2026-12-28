"""What a page is given of a cursor's rows: every value as text, exact to its last digit, a null
as none, and a long text cut, with the whole of it kept beside."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft.console.rows import CELL_MAX, CELL_MIN, TEXT_MAX, page_of


def texts(values, type_=None) -> list[str | None]:
    """A column of `values`, as the page gets it."""
    return [row[0] for row in page_of(pa.table({"a": pa.array(values, type=type_)})).rows]


CELLS = Path(__file__).parents[3] / "console" / "tests" / "cells.json"
NS = 1_000_000_000
AT = datetime(2025, 12, 18, 16, 31, 0, 123456)


@pytest.mark.parametrize(
    ("type_", "given", "shown"),
    [
        (pa.int64(), 9007199254740993, "9007199254740993"),  # 2**53 + 1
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
        (pa.duration("s"), -timedelta(days=2, hours=3), "-2 days -03:00:00"),
        (pa.duration("ns"), 86_400 * NS + 1, "1 day 00:00:00.000000001"),
        (pa.month_day_nano_interval(), (0, 2, 3 * 3600 * NS), "2 days 03:00:00"),
        (pa.month_day_nano_interval(), (1, 2, 0), "1 month 2 days"),
        (pa.list_(pa.month_day_nano_interval()), [(1, 2, 0), None], '["1 month 2 days", null]'),
        (pa.struct([("a", pa.duration("s"))]), {"a": timedelta(days=1)}, '{"a": "1 day"}'),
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


def test_a_day_no_calendar_holds_is_its_number_too():
    """An `infinity` in one row failed the whole batch."""
    days = pa.array([-719163, 2932897, None], pa.int32()).cast(pa.date32())
    ms = pa.array([253402300800000], pa.int64()).cast(pa.date64())
    said = [page_of(pa.table({"a": column})).rows for column in (days, ms)]
    after = ["2932897 days from 1970-01-01"]
    assert said == [[["-719163 days from 1970-01-01"], after, [None]], [after]]


# -- what the page reads of these texts ------------------------------------------------------------

# Every type: its values from the smallest on, and what Excel has of each when they are copied. The
# page sorts and copies by the texts that `page_of` makes, which it reads with patterns of its own
# (`gridsort.ts`, `gridcopy.ts`): `console/tests/cells.test.ts` does both with what is written here.
NUMBERS, WORDS = "number", "text"
INF, NAN = float("inf"), float("nan")


def moments(type_: pa.TimestampType) -> tuple[pa.DataType, list[int], list[str]]:
    """From 1811 on: Excel's own begin with 1900, have no zone and keep a thousandth."""
    a = {"s": 1, "ms": 10**3, "us": 10**6, "ns": 10**9}[type_.unit]
    seconds = [-5_000_000_000, -2_208_988_801, -2_208_988_800, -1, 0, 1_766_075_460]
    values = sorted({*(n * a for n in seconds), -1, 1, 1_766_075_460 * a + 1})
    has = [
        WORDS if type_.tz or n < -2_208_988_800 * a or n * 1000 % a else "moment" for n in values
    ]
    return type_, values, has


ZONES = (None, "UTC", "+05:30", "Asia/Kolkata", "America/New_York")  # two whose first had seconds
EVERY: list[tuple[pa.DataType, list[Any], str | list[str]]] = [
    (pa.int8(), [-128, -1, 0, 127], NUMBERS),
    (pa.uint8(), [0, 255], NUMBERS),
    (pa.int32(), [-(2**31), -1, 0, 2**31 - 1], NUMBERS),
    (pa.uint64(), [0, 2**53, 2**53 + 1, 2**64 - 1], WORDS),  # of more than 15 digits
    (pa.int64(), [-(2**63), -(2**53) - 1, -(2**53), 0, 2**53, 2**53 + 1, 2**63 - 1], WORDS),
    (pa.int64(), [-999_999_999_999_999, 123_456_789_012, 10**17], NUMBERS),
    (pa.float16(), [-INF, -0.5, 0.0, 1.5, INF, NAN],
     [WORDS, NUMBERS, NUMBERS, NUMBERS, WORDS, WORDS]),
    (pa.float32(), [-3.4e38, -0.1, -0.0, 1e-45, 0.1, 16777216.0], NUMBERS),
    (pa.float64(), [-INF, -1.7976931348623157e308, -1e16, -1.5, -5e-324, -0.0, 5e-324, 1e-7, 0.1,
                    0.30000000000000004, 1.0, 1e15, 1e16, 1e300, INF, NAN],
     [WORDS, *[NUMBERS] * 13, WORDS, WORDS]),
    (pa.decimal128(38, 0), [Decimal("-" + "9" * 38), Decimal(-1), Decimal("9" * 37 + "8"),
                            Decimal("9" * 38)], WORDS),
    (pa.decimal128(38, 38), [Decimal("-0." + "0" * 37 + "1"), Decimal(0),
                             Decimal("0." + "0" * 37 + "1"), Decimal("0." + "9" * 38)], WORDS),
    (pa.decimal128(12, 2), [Decimal("-0.01"), Decimal(0), Decimal("0.10"), Decimal("9.99"),
                            Decimal("10")], NUMBERS),
    (pa.decimal256(76, 10), [Decimal("-" + "1" * 60), Decimal("1" * 60)], WORDS),
    # from here on the number that Arrow keeps: Python's calendar does not hold each of them
    (pa.date32(), [-800_000, -719_162, -25_568, -25_567, -1, 0, 20_440, 2_932_896, 2_932_897,
                   2**31 - 1], [WORDS, WORDS, WORDS, *["day"] * 5, WORDS, WORDS]),
    (pa.date64(), [-86_400_000, 0, 253_402_300_800_000], ["day", "day", WORDS]),
    *(moments(pa.timestamp(unit, zone)) for unit in ("s", "ms", "us", "ns") for zone in ZONES),
    (pa.timestamp("us"), [-(2**62), 0, 253_402_300_799_000_000, 2**62],
     [WORDS, "moment", "moment", WORDS]),
    (pa.time32("s"), [0, 32_707, 86_399], WORDS),
    (pa.time64("ns"), [0, 1, 32_707_500_000_000, 86_399_999_999_999], WORDS),
    *((pa.duration(unit), [-864_000_001, -864_000_000, -1, 0, 1, 90_000, 864_000_001], WORDS)
      for unit in ("s", "ms", "us", "ns")),
    (pa.month_day_nano_interval(),
     [pa.MonthDayNano(n) for n in ((-10, 0, 0), (-2, 0, 0), (0, 0, 1), (0, 2, 0), (0, 10, 0),
                                   (1, 0, 0), (1, 2, 3 * NS), (2, 0, 0), (10, 0, 0))], WORDS),
    (pa.bool_(), [False, True], WORDS),
    (pa.string(), ["", "=1+1", "007", "đá", "Zebra"], WORDS),
    (pa.binary(), [b"", b"\x00", b"\x00\xff", b"\x0a"], WORDS),
    (pa.binary_view(), [b"\x00", b"\xff"], WORDS),
    (pa.list_(pa.int64()), [[1, 9007199254740993], [2], [None]], WORDS),
    (pa.struct([("a", pa.decimal128(38, 18))]),
     [{"a": Decimal("0." + "1" * 18)}, {"a": Decimal("1")}], WORDS),
    (pa.dictionary(pa.int32(), pa.string()), ["a", "b"], WORDS),
]  # fmt: skip


def column_of(type_: pa.DataType, values: list[Any]) -> pa.Array:
    if not pa.types.is_temporal(type_) or pa.types.is_interval(type_):
        return pa.array([*values, None], type_)
    small = pa.types.is_date32(type_) or pa.types.is_time32(type_)
    return pa.array([*values, None], pa.int32() if small else pa.int64()).cast(type_)


def test_the_page_reads_the_texts_of_every_type_as_they_are_made_here():
    said = []
    for type_, values, has in EVERY:
        page = page_of(pa.table({"a": column_of(type_, values)}))
        cells = [row[0] for row in page.rows]
        assert cells[-1] is None and len({*cells}) == len(cells), type_
        each = [has] * len(values) if isinstance(has, str) else has
        said.append({**page.columns[0], "cells": cells, "excel": [*each, None]})
    text = "[\n" + ",\n".join(json.dumps(one, ensure_ascii=False) for one in said) + "\n]\n"
    if os.environ.get("TOFT_WRITE_ANSWERS"):
        CELLS.write_text(text, encoding="utf-8", newline="\n")
    assert CELLS.read_text(encoding="utf-8") == text, (
        "TOFT_WRITE_ANSWERS=1 uv run pytest tests/unit/console/test_rows.py writes it"
    )


def test_a_value_python_has_no_type_for_is_shown_too():
    no_text = pa.Array.from_buffers(pa.string(), 1, pa.array([b"\xff ab"]).buffers())
    lost = pa.array([0], pa.timestamp("s", "Mars/Olympus"))
    listed = pa.array([[1_700_000_000_000_000_001]], pa.list_(pa.timestamp("ns")))
    page = page_of(pa.table({"text": no_text, "at": lost, "list": listed}))
    said = ["\\xff ab", "1970-01-01 00:00:00+00:00", '["2023-11-14 22:13:20.000000001"]']
    assert page.rows == [said]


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
