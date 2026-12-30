"""An Arrow type rewritten part by part, for what keeps fewer types than Arrow has, and a Parquet
file read a few rows at a time."""

from __future__ import annotations

import datetime as dt
import decimal
import io

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.core import arrow
from toft.core.arrow import (
    decimal_texts,
    has_exponent,
    holds,
    inner_types,
    is_list,
    is_list_view,
    length_text,
    lengths_said,
    no_file_holds,
    parquet_reader,
    retyped,
    structs,
    values,
)


def wide(type_: pa.DataType) -> pa.DataType:
    return pa.int64() if pa.types.is_int32(type_) else type_


@pytest.mark.parametrize(
    ("given", "made"),
    [
        (pa.int32(), pa.int64()),
        (pa.string(), pa.string()),
        (pa.dictionary(pa.int8(), pa.int32()), pa.int64()),
        (pa.list_(pa.int32()), pa.list_(pa.int64())),
        (pa.large_list(pa.int32()), pa.list_(pa.int64())),
        (pa.list_(pa.int32(), 2), pa.list_(pa.int64())),
        (pa.list_view(pa.int32()), pa.list_(pa.int64())),
        (pa.map_(pa.int32(), pa.int32()), pa.map_(pa.int64(), pa.int64())),
        (
            pa.map_(pa.int32(), pa.int32(), keys_sorted=True),
            pa.map_(pa.int64(), pa.int64(), keys_sorted=True),
        ),
        (
            pa.struct([pa.field("a", pa.int32(), nullable=False), ("b", pa.list_(pa.int32()))]),
            pa.struct([pa.field("a", pa.int64(), nullable=False), ("b", pa.list_(pa.int64()))]),
        ),
    ],
)
def test_each_plain_type_in_a_type_is_rewritten(given, made):
    assert retyped(given, wide) == made


def test_what_a_type_holds():
    deep = pa.struct([("a", pa.map_(pa.string(), pa.list_(pa.float16())))])
    assert holds(deep, pa.types.is_float16) and not holds(deep, pa.types.is_int32)
    assert inner_types(pa.map_(pa.string(), pa.int8())) == [pa.string(), pa.int8()]
    assert inner_types(pa.int8()) == []
    assert is_list(pa.large_list_view(pa.int8())) and is_list_view(pa.large_list_view(pa.int8()))
    assert is_list(pa.list_(pa.int8(), 3)) and not is_list_view(pa.list_(pa.int8()))


def test_the_first_structs_in_a_type():
    inner = pa.struct([("a", pa.struct([("b", pa.int8())]))])
    assert list(structs(inner)) == [inner]
    assert list(structs(pa.map_(inner, pa.list_(inner)))) == [inner, inner]
    assert list(structs(pa.list_(pa.int8()))) == []


@pytest.mark.parametrize(
    "type_",
    [
        pa.decimal128(10, -2),
        pa.month_day_nano_interval(),
        pa.dense_union([pa.field("a", pa.int8())]),
        pa.sparse_union([pa.field("a", pa.int8())]),
        pa.run_end_encoded(pa.int32(), pa.string()),
        pa.run_end_encoded(pa.int32(), pa.dictionary(pa.int8(), pa.string())),
        pa.list_(pa.run_end_encoded(pa.int32(), pa.string())),
        pa.struct([]),
    ],
)
def test_a_type_no_parquet_file_holds(type_):
    odd = pa.field("odd", type_)
    assert no_file_holds(pa.schema([("n", pa.int8()), odd])) == odd
    assert no_file_holds(pa.schema([("n", pa.int8()), ("u", pa.uuid()), ("z", pa.null())])) is None


# -- a Parquet file read a few rows at a time ---------------------------------------------------

MIB = 2**20
TEXTS = ["a", None, "", "b" * 40]
EVERY = {
    "int": pa.array([1, None, 3, 4]),
    "text": pa.array(TEXTS),
    "large text": pa.array(TEXTS, pa.large_string()),
    "text view": pa.array(TEXTS, pa.string_view()),
    "binary": pa.array([b"a", None, b"", b"\x00" * 40]),
    "large binary": pa.array([b"a", None, b"", b"b"], pa.large_binary()),
    "dictionary": pa.array(TEXTS).dictionary_encode(),
    "json": pa.array(["1", None, "2", "3"], pa.json_()),
    "decimal": pa.array([decimal.Decimal("1.10"), None, None, None], pa.decimal128(38, 2)),
    "zoned": pa.array([dt.datetime(2026, 1, 1), None, None, None], pa.timestamp("us", "UTC")),
    "list": pa.array([["a", None], [], None, ["b"]]),
    "struct": pa.array([{"x": "a"}, {"x": None}, None, {"x": "b"}]),
}


def file_of(table: pa.Table, **more: object) -> io.BytesIO:
    raw = io.BytesIO()
    pq.write_table(table, raw, **more)
    return raw


def batches_of(table: pa.Table, rows: int = 10_000, **more: object) -> list[pa.RecordBatch]:
    """`table` read back from a file, once its rows are those that went in."""
    with parquet_reader(file_of(table, **more), rows) as reader:
        batches = list(reader)
        assert reader.schema == pq.read_schema(file_of(table, **more))
    assert pa.Table.from_batches(batches, reader.schema).equals(table)
    return batches


@pytest.mark.parametrize("most", [1, 3, 10_000])
def test_a_file_s_rows_come_as_they_went_in(most):
    table = pa.table({**EVERY, "a.b": EVERY["text"], "": EVERY["text"]})
    several = pa.concat_tables([table] * 5)
    batches = batches_of(several, most, row_group_size=7)
    assert max(batch.num_rows for batch in batches) <= most
    assert batches_of(several.slice(0, 0), most) == []


@pytest.mark.parametrize("dictionary", [True, False])
def test_a_batch_of_wide_rows_has_few_of_them(dictionary):
    table = pa.table({"n": range(48), "note": [f"{n:0{MIB}}" for n in range(48)]})
    batches = batches_of(table, use_dictionary=dictionary)
    assert max(batch.nbytes for batch in batches) <= 18 * MIB


@pytest.mark.parametrize("type_", [pa.string(), pa.large_string(), pa.string_view()])
def test_one_wide_value_in_many_rows_is_counted_in_each(type_):
    """The file has it once, so its own numbers say that the rows are a few bytes wide."""
    note = pa.array(["x" * MIB] * 40 + ["y"] * 20_000 + [None, "x" * MIB]).cast(type_)
    table = pa.table({"n": range(20_042), "note": note, "name": ["z"] * 20_042})
    with parquet_reader(file_of(table), 10_000) as reader:
        batches = [(b.num_rows, sum(len(v or "") for v in b["note"].to_pylist())) for b in reader]
        assert reader.schema.field("note").type == type_
    assert max(weight for _, weight in batches) <= 17 * MIB
    assert sum(rows for rows, _ in batches) == 20_042
    assert max(rows for rows, _ in batches) <= 10_000 and len(batches) < 10


def test_a_wide_value_behind_many_nulls_is_found():
    """In a later row group, whose first pages hold no value."""
    nulls = pa.nulls(100_000, pa.string())
    note = pa.chunked_array([nulls, nulls, pa.array(["x" * MIB] * 40)])
    table = pa.table({"n": range(200_040), "note": note, "name": ["z"] * 200_040})
    batches = batches_of(table, row_group_size=100_000)
    assert max(batch.nbytes for batch in batches) <= 18 * MIB
    late = batches_of(table.slice(100_000), data_page_size=1_000, write_batch_size=100)
    assert max(batch.nbytes for batch in late) <= 18 * MIB


def test_short_texts_are_read_as_they_are(monkeypatch):
    """Taking them out of their dictionary, a batch at a time, takes six times as long."""

    def refused(*_: object) -> None:
        raise AssertionError("they came as a dictionary")

    monkeypatch.setattr(arrow, "_spelled_out", refused)
    names = [f"customer {n % 1_000}" * 5 for n in range(50_000)]
    batches_of(
        pa.table({"n": range(50_000), "name": names, "note": [f"n{n}" for n in range(50_000)]})
    )


def test_what_was_read_is_let_go_of():
    wide = [f"{n:0{MIB}}" for n in range(128)]
    raw = file_of(pa.table({"note": wide}), row_group_size=16, compression="none")
    before = pa.total_allocated_bytes()
    with parquet_reader(raw, 10_000) as reader:
        held = 0
        for batch in reader:
            held = max(held, pa.total_allocated_bytes() - before)
            del batch
    assert held < 96 * MIB  # of 128: a row group's dictionary, and a batch as it is made
    assert pa.total_allocated_bytes() - before < MIB


A_DAY, AN_HOUR, A_SECOND = 86_400 * 10**9, 3_600 * 10**9, 10**9


@pytest.mark.parametrize(
    ("parts", "said"),
    [
        ((0, 0, 0), "00:00:00"),
        ((0, 2, 3 * AN_HOUR), "2 days 03:00:00"),
        ((1, 2, 0), "1 month 2 days"),
        ((1, 0, 0), "1 month"),
        ((14, 0, 0), "1 year 2 months"),
        ((24, 1, 1), "2 years 1 day 00:00:00.000000001"),
        ((0, 0, 30 * AN_HOUR), "30:00:00"),  # a day may have 23 hours, so it is no "1 day 06:00:00"
        ((0, 1, 6 * AN_HOUR), "1 day 06:00:00"),
        ((0, 0, 3 * A_SECOND // 2), "00:00:01.5"),
        ((0, 0, -3 * A_SECOND), "-00:00:03"),
        ((-1, 2, 0), "-1 month 2 days"),  # each part has its own sign, as DuckDB writes them
        ((-13, -1, -3 * AN_HOUR), "-1 year -1 month -1 day -03:00:00"),
        ((1, -1, 0), "1 month -1 day"),
        ((-(2**31), 2**31 - 1, -(2**63)),
         "-178956970 years -8 months 2147483647 days -2562047:47:16.854775808"),
    ],
)  # fmt: skip
def test_a_length_of_time_is_said_as_duckdb_writes_an_interval(parts, said):
    assert length_text(*parts) == said


def test_the_lengths_in_a_value_are_said_and_the_rest_stays_as_it_is():
    """As Arrow gives them: an interval is a tuple of three numbers, and a list of them is not."""
    interval, duration = pa.MonthDayNano((1, 2, 0)), dt.timedelta(days=-1, hours=-3)
    assert lengths_said(interval) == "1 month 2 days"
    assert lengths_said(duration) == "-1 day -03:00:00"  # Python says -2 days, 21:00:00
    given = {"a": [interval, None], "b": {"c": duration}, "d": [1, 2, 3], "e": (1, 2, 3)}
    assert lengths_said(given) == {
        "a": ["1 month 2 days", None], "b": {"c": "-1 day -03:00:00"}, "d": [1, 2, 3],
        "e": [1, 2, 3],
    }  # fmt: skip
    plain = object()
    assert lengths_said(plain) is plain


def test_no_parquet_file_is_refused_as_it_is_opened():
    with pytest.raises(pa.ArrowInvalid), parquet_reader(io.BytesIO(b"no parquet"), 10):
        raise AssertionError("it was opened")


# -- cells that Python has no value for ----------------------------------------------------------

NS = 1_700_000_000_000_000_001
NO_UTF8 = pa.Array.from_buffers(pa.string(), 1, pa.array([b"\xff ab"]).buffers())
NO_VALUE = {
    "nanoseconds": (pa.array([NS], pa.timestamp("ns")), "2023-11-14 22:13:20.000000001"),
    "a time of day": (pa.array([1], pa.time64("ns")), "00:00:00.000000001"),
    "a length": (pa.array([90_000_000_001], pa.duration("ns")), "00:01:30.000000001"),
    "a length of seconds": (pa.array([10**15], pa.duration("s")), "11574074074 days 01:46:40"),
    "past the calendar": (
        pa.array([253_402_300_799_000_000], pa.timestamp("us", "+07:00")),
        "9999-12-31 23:59:59.000000Z",
    ),
    "before it": (pa.array([-62_200_000_000], pa.timestamp("s")), "-0002-12-17 14:13:20"),
    "a day": (pa.array([3_000_000], pa.date32()), "10183-09-21"),
    "no such zone": (
        pa.array([0], pa.timestamp("us", "Mars/Olympus")),
        "1970-01-01 00:00:00.000000Z",
    ),
    "no text": (NO_UTF8, "\\xff ab"),
    "a dictionary's": (NO_UTF8.dictionary_encode(), "\\xff ab"),
    "in a run": (
        pa.RunEndEncodedArray.from_arrays([1], pa.array([NS], pa.timestamp("ns"))),
        "2023-11-14 22:13:20.000000001",
    ),
    "in a list": (
        pa.array([[None, NS]], pa.list_(pa.timestamp("ns"))),
        [None, "2023-11-14 22:13:20.000000001"],
    ),
    "in a map": (
        pa.array([[("a", None), ("b", NS)]], pa.map_(pa.string(), pa.timestamp("ns"))),
        [("a", None), ("b", "2023-11-14 22:13:20.000000001")],
    ),
    "in a list's view": (
        pa.array([[NS]], pa.list_view(pa.timestamp("ns"))),
        ["2023-11-14 22:13:20.000000001"],
    ),
    "in a struct": (
        pa.StructArray.from_arrays([pa.array([1]), NO_UTF8], ["n", "text"]),
        {"n": 1, "text": "\\xff ab"},
    ),
}


@pytest.mark.parametrize("which", NO_VALUE)
def test_a_value_python_has_no_type_for_is_a_text(which):
    column, said = NO_VALUE[which]
    assert values(column) == [said]


def test_the_values_beside_it_stay_what_they_are():
    column = pa.chunked_array([pa.array([0, None], pa.timestamp("ns")), NO_VALUE["nanoseconds"][0]])
    assert values(column) == [dt.datetime(1970, 1, 1), None, "2023-11-14 22:13:20.000000001"]


@pytest.mark.parametrize("scale", [-3, 0, 5, 6, 7, 8, 10, 30])
def test_each_decimal_has_its_digits_and_those_arrow_writes_with_an_exponent_are_known(scale):
    """One at a time around the edge, where Arrow begins to write `1E-7`."""
    given = [
        0,
        1,
        -1,
        *(sign * (10**n + more) for n in range(1, 26) for more in (-1, 0) for sign in (1, -1)),
    ]
    column = pa.array([decimal.Decimal(n).scaleb(-scale) for n in given], pa.decimal128(38, scale))
    said = pa.compute.cast(column, pa.string()).to_pylist()
    for n, short in enumerate(said):
        assert has_exponent(column.slice(n, 1)) is ("E" in short), short
    texts = [f"{decimal.Decimal(short):f}" for short in said]
    assert decimal_texts(column).to_pylist() == texts and not any("E" in text for text in texts)
    gaps = pa.array([None, *column.to_pylist(), None], column.type)
    assert decimal_texts(gaps).to_pylist() == [None, *texts, None]


EACH_WIDTH = [
    pa.decimal32(9, 8),
    pa.decimal32(2, 9),  # none of its values has a digit in the first six places
    pa.decimal64(18, 10),
    pa.decimal64(18, 2),
    pa.decimal128(38, 10),
    pa.decimal256(71, 7),
    pa.decimal256(76, 10),
    pa.decimal256(76, 76),
    pa.decimal256(5, -2),
]


@pytest.mark.parametrize("type_", EACH_WIDTH, ids=str)
def test_decimals_of_each_width_have_their_digits(type_):
    """Arrow compares and rounds those of 128 and 256 bits alone, and has no type of 77 digits."""
    ones = [0, 1, -1, 99, *([-(10 ** (type_.scale - 6)), 10 ** (type_.scale - 6) - 1])]
    held = [n for n in ones if isinstance(n, int) and abs(n) < 10**type_.precision]
    with decimal.localcontext(prec=80):
        given = [decimal.Decimal(n).scaleb(-type_.scale) for n in held]
        column = pa.array([*given, None], type_)
        assert decimal_texts(column).to_pylist() == [*(f"{one:f}" for one in given), None]
        for one in given:
            assert has_exponent(pa.array([one], type_)) is ("E" in str(one)), one
    assert not has_exponent(pa.nulls(2, type_)) and not has_exponent(pa.nulls(0, type_))
