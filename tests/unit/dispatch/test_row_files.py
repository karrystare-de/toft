"""Record batches as files (`toft.dispatch.row_files`): Parquet, CSV, JSON, JSON Lines and
XML, a column a format can't hold refused before a row is read, and errors that name a column
and never its value."""

from __future__ import annotations

import datetime as dt
import io
import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any
from xml.etree import ElementTree

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from toft.contracts import ErrorCategory
from toft.core.config import Config
from toft.core.errors import HandlerError
from toft.dispatch.files import CsvOptions, JsonOptions, XmlOptions
from toft.dispatch.row_files import row_format

ORDERS = pa.table({"id": [1, 2], "name": ["é<1>", None]})
TEXT_FORMATS = ("csv", "json", "jsonl", "xml")
FORMATS = ("parquet", *TEXT_FORMATS)
CEST = dt.timezone(dt.timedelta(hours=2))


def written(fmt: str, table: pa.Table, options: Config | None = None) -> bytes:
    sink = io.BytesIO()
    writer = row_format(fmt, options)
    assert writer.write(iter(table.to_batches()), sink, schema=table.schema) == table.num_rows
    return sink.getvalue()


def text(fmt: str, table: pa.Table, options: Config | None = None) -> str:
    return written(fmt, table, options).decode("utf-8")


def refused(call: Any) -> HandlerError:
    with pytest.raises(HandlerError) as raised:
        call()
    assert raised.value.hint, f"{raised.value.code} has no hint"
    return raised.value


def cell(fmt: str, column: pa.Array) -> str:
    """How `fmt` writes the one value of `column`."""
    table = pa.table({"c": column})
    if fmt == "jsonl":
        return text(fmt, table).strip().removeprefix('{"c": ').removesuffix("}")
    if fmt == "xml":
        return text(fmt, table).split("<c>")[1].split("</c>")[0]
    raise AssertionError(fmt)


AMOUNTS = ["10.5", "0", "0.0000012", "-0.0000000001", None, "12345678901234567.0000000001"]
DIGITS = [
    "10.5000000000", "0.0000000000", "0.0000012000", "-0.0000000001", None,
    "12345678901234567.0000000001",
]  # fmt: skip


@pytest.mark.parametrize("kind", ["decimal", "dictionary"])
def test_a_decimal_is_written_with_its_digits(kind):
    """An Oracle NUMBER is one of ten places here. Each 0 in it was `0E-10`: no decimal in XML, a
    text in a CSV read again, and hard to read anywhere."""
    values = [None if v is None else Decimal(v) for v in AMOUNTS]
    amount = pa.array(values, pa.decimal128(38, 10))
    if kind == "dictionary":
        amount = amount.dictionary_encode()
    said = pa.array(['a "b"', "ü\nö", None, "", "c,d", "e"])
    table = pa.table({"n": range(6), "amount": amount, "said": said})
    rows = text("csv", table).removeprefix('"n","amount","said"\n')
    words = ['"a ""b"""', '"ü\nö"', "", '""', '"c,d"', '"e"']
    assert rows == "".join(
        f"{n},{digits or ''},{word}\n"
        for n, (digits, word) in enumerate(zip(DIGITS, words, strict=True))
    )
    read = [json.loads(line, parse_float=str) for line in text("jsonl", table).splitlines()]
    assert [row["amount"] for row in read] == DIGITS
    amounts = ElementTree.fromstring(text("xml", table).replace("\n", "")).iter("amount")
    assert [one.text for one in amounts] == DIGITS


def test_a_decimal_of_a_large_scale_or_one_before_the_point_has_its_digits_too():
    one = [Decimal("0E-37"), Decimal("1E-37")]
    table = pa.table({"small": pa.array(one, pa.decimal128(38, 37))})
    assert text("csv", table) == f'"small"\n0.{"0" * 37}\n0.{"0" * 36}1\n'
    hundreds = (
        pa.array([0, 7], pa.int64())
        .cast(pa.decimal128(38, 0))
        .cast(pa.decimal128(5, -2), safe=False)
    )
    assert text("csv", pa.table({"h": hundreds})) in ('"h"\n0\n0\n', '"h"\n000\n000\n')


@pytest.mark.parametrize(
    "type_",
    [pa.decimal32(9, 8), pa.decimal64(18, 10), pa.decimal256(76, 10), pa.decimal256(71, 7)],
    ids=str,
)
def test_a_decimal_of_another_width_is_written_with_its_digits_too(type_):
    """pyarrow makes one of 256 bits of a product, and a PostgreSQL column of 72 digits is one."""
    ones = [Decimal(0), Decimal("1.5"), Decimal(-1).scaleb(-type_.scale), None]
    table = pa.table({"a": pa.array(ones, type_), "n": range(4)})
    digits = [None if one is None else f"{one:.{type_.scale}f}" for one in ones]
    lines = [f"{one or ''},{n}\n" for n, one in enumerate(digits)]
    assert text("csv", table) == '"a","n"\n' + "".join(lines)
    read = [json.loads(line, parse_float=str) for line in text("jsonl", table).splitlines()]
    assert [row["a"] for row in read] == digits
    found = ElementTree.fromstring(text("xml", table).replace("\n", "")).iter("a")
    assert [one.text for one in found] == digits


def test_rows_with_such_a_decimal_are_written_as_all_others_are():
    """Toft writes their lines itself, and pyarrow all others: not a letter may differ."""
    moment = dt.datetime(2026, 12, 29, 7, 5, 1, 230000)
    columns = {
        "i": pa.array([1, None, -3], pa.int16()),
        "f": pa.array([0.1, float("nan"), 1e300]),
        "b": pa.array([True, False, None]),
        "s": pa.array(["", None, 'x"y\r\nz,']),
        "view": pa.array(["a", None, "b"], pa.string_view()),
        "words": pa.array(["a", None, "b"]).dictionary_encode(),
        "day": pa.array([moment.date(), None, dt.date(1, 1, 1)]),
        "at": pa.array([moment, None, moment], pa.timestamp("ns")),
        "there": pa.array([moment, None, moment], pa.timestamp("us", "Europe/Berlin")),
        "clock": pa.array([moment.time(), None, dt.time()]),
        "none": pa.nulls(3),
        "whole": pa.array([Decimal(7), None, Decimal(0)], pa.decimal128(38, 0)),
    }
    options = CsvOptions(delimiter=";", null_values=["N/A"])
    plain = text("csv", pa.table(columns), options).splitlines(keepends=True)
    zeros = pa.array([Decimal(0)] * 3, pa.decimal128(38, 10))
    mixed = text("csv", pa.table({**columns, "z": zeros}), options).splitlines(keepends=True)
    assert "".join(mixed) == "".join(plain).replace("\n", ";0.0000000000\n").replace(
        "\r;0.0000000000\n", "\r\n"
    ).replace('"whole";0.0000000000', '"whole";"z"')


def test_its_lines_stand_between_those_of_other_batches_and_in_the_file_s_encoding():
    def batch(name: str, amount: str) -> pa.RecordBatch:
        amounts = pa.array([Decimal(amount)], pa.decimal128(38, 10))
        return pa.record_batch({"name": pa.array([name]), "amount": amounts})

    batches = [batch("ä", "1"), batch("ö", "0"), batch("ü", "2"), batch("ß", "0")]
    sink = io.BytesIO()
    row_format("csv", CsvOptions(encoding="cp1252", header=False)).write(
        iter(batches), sink, schema=batches[0].schema
    )
    assert sink.getvalue().decode("cp1252") == (
        '"ä",1.0000000000\n"ö",0.0000000000\n"ü",2.0000000000\n"ß",0.0000000000\n'
    )


def test_a_csv_of_one_column_keeps_the_rows_without_a_value():
    """A blank line is no row to a reader, toft's own among them: five rows came back as three."""
    five = pa.table({"code": ["a", None, "", "b", None]})
    assert text("csv", five) == '"code"\n"a"\n""\n""\n"b"\n""\n'
    assert text("csv", pa.table({"n": [1, None]})) == '"n"\n1\n""\n'
    na = CsvOptions(null_values=["NA"])
    assert text("csv", five, na) == '"code"\n"a"\nNA\n""\n"b"\nNA\n'
    assert text("csv", five.append_column("n", [range(5)])).splitlines()[2] == ",1"


def test_batches_are_written_as_they_come():
    """One batch at a time: the next is asked for once the one before it is written."""
    sinks = {fmt: io.BytesIO() for fmt in ("csv", "jsonl", "xml")}
    for fmt, sink in sinks.items():
        sizes: list[int] = []

        def batches(sink: io.BytesIO = sink, sizes: list[int] = sizes) -> Iterator[pa.RecordBatch]:
            for i in range(3):
                sizes.append(len(sink.getvalue()))
                yield pa.record_batch({"id": [i] * 5_000})

        assert row_format(fmt).write(batches(), sink) == 15_000
        assert sizes[1] < sizes[2], fmt


def test_json_is_a_list_of_records_and_json_lines_one_a_line():
    assert text("jsonl", ORDERS) == '{"id": 1, "name": "é<1>"}\n{"id": 2, "name": null}\n'
    document = text("json", ORDERS)
    assert document == '[\n{"id": 1, "name": "é<1>"},\n{"id": 2, "name": null}\n]\n'
    assert json.loads(document) == ORDERS.to_pylist()
    empty = ORDERS.slice(0, 0).to_batches() or [pa.RecordBatch.from_pylist([], ORDERS.schema)]
    for fmt, content in (("json", []), ("jsonl", None)):
        sink = io.BytesIO()
        assert row_format(fmt).write(iter(empty), sink) == 0
        assert (json.loads(sink.getvalue()) if fmt == "json" else (sink.getvalue() or None)) == (
            content
        )


def test_json_records_go_where_the_option_says():
    document = json.loads(text("json", ORDERS, JsonOptions(records="data.items")))
    assert document == {"data": {"items": ORDERS.to_pylist()}}


@pytest.mark.parametrize(
    ("column", "as_json", "as_xml"),
    [
        (pa.array([2**63 - 1]), "9223372036854775807", None),
        (pa.array([0.1 + 0.2]), "0.30000000000000004", None),
        (pa.array([2.0]), "2.0", "2"),  # a JSON number that stays a decimal one
        (pa.array([0.1], pa.float32()), "0.1", None),
        (pa.array([1e300]), "1e+300", None),
        (pa.array([Decimal("1.50")], pa.decimal128(38, 2)), "1.50", None),
        (pa.array([True]), "true", None),
        (pa.array([dt.date(2026, 1, 2)]), '"2026-01-02"', "2026-01-02"),
        (pa.array([dt.time(1, 2, 3, 4)]), '"01:02:03.000004"', "01:02:03.000004"),
        (pa.array([dt.datetime(2026, 1, 2, 3, 4)], pa.timestamp("s")), '"2026-01-02T03:04:00"',
         "2026-01-02T03:04:00"),
        (pa.array([1], pa.timestamp("ns")), '"1970-01-01T00:00:00.000000001"',
         "1970-01-01T00:00:00.000000001"),
        (pa.array([dt.datetime(2026, 1, 2, tzinfo=dt.UTC)], pa.timestamp("s", "UTC")),
         '"2026-01-02T00:00:00Z"', "2026-01-02T00:00:00Z"),
        (pa.array([dt.datetime(2026, 1, 2, tzinfo=CEST)], pa.timestamp("s", "+02:00")),
         '"2026-01-02T00:00:00+02:00"', "2026-01-02T00:00:00+02:00"),
        (pa.array(["a"], pa.string_view()), '"a"', "a"),
        (pa.array(["a"]).dictionary_encode(), '"a"', "a"),
    ],
)  # fmt: skip
def test_a_value_is_written_exactly_and_dates_as_iso_8601(column, as_json, as_xml):
    assert cell("jsonl", column) == as_json
    assert cell("xml", column) == (as_xml or as_json)


def test_json_text_is_escaped():
    assert cell("jsonl", pa.array(['a"\\\n\x01'])) == '"a\\"\\\\\\n\\u0001"'


def test_json_nests_lists_and_structs():
    table = pa.table(
        {
            "tags": pa.array([["a", None], None, []], pa.list_(pa.string())),
            "at": [{"x": 1, "when": [dt.date(2026, 1, 2)]}, None, {"x": None, "when": None}],
            "pair": pa.array([[1, 2], None, [5, 6]], pa.list_(pa.int64(), 2)),
        }
    )
    expected = [
        {"tags": ["a", None], "at": {"x": 1, "when": ["2026-01-02"]}, "pair": [1, 2]},
        {"tags": None, "at": None, "pair": None},
        {"tags": [], "at": {"x": None, "when": None}, "pair": [5, 6]},
    ]
    assert json.loads(text("json", table)) == expected
    assert json.loads(text("json", table.slice(1))) == expected[1:]  # a slice's own values


def test_xml_is_an_element_a_record_and_an_element_a_column():
    table = pa.table({"id": [1, 2, 3], "note": ["a<b> & c\r\n", None, ""]})
    document = text("xml", table, XmlOptions(records="orders/order"))
    assert document.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<orders>\n')
    assert "<order><id>1</id><note>a&lt;b&gt; &amp; c&#13;\n</note></order>\n" in document
    assert "<order><id>2</id><note/></order>\n" in document  # XML has no null
    root = ElementTree.fromstring(document)
    assert root.tag == "orders" and [r.tag for r in root] == ["order"] * 3
    assert root[0].findtext("note") == "a<b> & c\r\n"
    assert text("xml", table).startswith('<?xml version="1.0" encoding="UTF-8"?>\n<rows>\n<row>')
    deep = text("xml", table, XmlOptions(records="a/b/c"))
    assert [e.tag for e in ElementTree.fromstring(deep).findall("b/c")] == ["c"] * 3
    assert deep.endswith("</b></a>\n")


def test_xml_writes_floats_as_xml_schema_spells_them():
    column = pa.array([float("nan"), float("inf"), float("-inf")])
    root = ElementTree.fromstring(text("xml", pa.table({"c": column})))
    assert [r.findtext("c") for r in root] == ["NaN", "INF", "-INF"]


def test_a_csv_writes_the_null_text_and_a_bom():
    options = CsvOptions(delimiter=";", null_values=("NA", ""), encoding="utf-8-sig")
    assert written("csv", ORDERS, options) == '\ufeff"id";"name"\n1;"é<1>"\n2;NA\n'.encode()
    table = pa.table({"a": pa.array(["x"], pa.string_view())})  # a polars DataFrame's text
    assert text("csv", table) == '"a"\n"x"\n'


@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig", "iso2022_jp"])
def test_a_csv_in_another_encoding_is_one_text_however_it_was_written(encoding):
    """One byte order mark, not one a write, and the shift an encoding ends with."""
    sink = io.BytesIO()
    batches = iter([pa.record_batch({"a": ["日本"] * 50_000})] * 2)
    assert row_format("csv", CsvOptions(encoding=encoding)).write(batches, sink) == 100_000
    assert sink.getvalue().decode(encoding) == '"a"\n' + '"日本"\n' * 100_000


@pytest.mark.parametrize("options", [CsvOptions(), CsvOptions(null_values=("NA",))])
def test_a_null_alone_on_its_line_is_still_a_row(options):
    table = pa.table({"a": pa.array([1, None, 3])})
    content = written("csv", table, options)
    convert = pacsv.ConvertOptions(null_values=["", "NA"])
    parse = pacsv.ParseOptions(ignore_empty_lines=False)
    back = pacsv.read_csv(io.BytesIO(content), convert_options=convert, parse_options=parse)
    assert back.column("a").to_pylist() == [1, None, 3]


# -- what a format can't hold ----------------------------------------------------------------------

UNION = pa.UnionArray.from_dense(
    pa.array([0], pa.int8()), pa.array([0], pa.int32()), [pa.array([1])]
)
INTERVAL = pa.array([(1, 2, 3)], pa.month_day_nano_interval())
DICT_OF_LISTS = pa.DictionaryArray.from_arrays(pa.array([0]), pa.array([["a"]]))
RUNS = pa.RunEndEncodedArray.from_arrays([2], ["a"])


@pytest.mark.parametrize(
    ("fmt", "bad"),
    [
        ("csv", pa.array([["a"]])),
        ("csv", pa.array([{"x": 1}])),
        ("csv", pa.array([[("k", 1)]], pa.map_(pa.string(), pa.int64()))),
        ("csv", INTERVAL),
        ("csv", pa.array([dt.timedelta(1)])),
        ("csv", pa.array([dt.timedelta(1)]).dictionary_encode()),
        ("parquet", UNION),
        ("parquet", pa.nulls(1, pa.decimal128(5, -2))),
        ("parquet", pa.nulls(1, pa.decimal128(2, 5))),
        ("parquet", pa.nulls(1, pa.binary(0))),
        ("parquet", pa.nulls(1, pa.list_(pa.int64(), 0))),  # written, it can't be read back
        ("parquet", DICT_OF_LISTS),
        ("json", UNION),
        ("json", RUNS),
        ("json", pa.ListArray.from_arrays([0, 1], RUNS)),
        ("json", pa.array([[("k", 1)]], pa.map_(pa.string(), pa.int64()))),
        ("jsonl", pa.array([dt.timedelta(1)])),  # a number of what? JSON can't say
        ("json", pa.array([[(1, 2, 3)]], pa.list_(pa.month_day_nano_interval()))),
        ("xml", pa.array([["a"]])),
        ("xml", pa.array([{"x": 1}])),
        ("xml", pa.array([dt.timedelta(1)])),
    ],
)
def test_columns_a_format_cannot_hold_are_named_before_a_row_is_read(fmt, bad):
    schema = pa.schema([("id", pa.int64()), ("bad", bad.type), ("worse", bad.type)])
    e = refused(lambda: row_format(fmt).refuse_columns(schema))
    assert e.code == "TYPE_NOT_WRITABLE" and e.category is ErrorCategory.INVALID_INPUT
    assert "`bad`" in e.message and "`worse`" in e.message and "`id`" not in e.message
    # writing refuses them too, with nothing in the sink
    sink = io.BytesIO()
    e = refused(lambda: row_format(fmt).write(iter([pa.record_batch({"bad": bad})]), sink))
    assert e.code == "TYPE_NOT_WRITABLE" and sink.getvalue() == b""


def test_a_wide_table_of_bad_columns_names_the_first_ones():
    schema = pa.schema([(f"c{i}", pa.list_(pa.int64())) for i in range(2_000)])
    e = refused(lambda: row_format("csv").refuse_columns(schema))
    assert "`c0`" in e.message and "`c9`" in e.message and "and 1990 more" in e.message


@pytest.mark.parametrize("fmt", TEXT_FORMATS)
@pytest.mark.parametrize(
    "type_", [pa.binary(), pa.large_binary(), pa.binary(2), pa.binary_view(), pa.uuid()]
)
def test_bytes_are_not_text(fmt, type_):
    """Refused by their type, whatever bytes there are: some are text, and the next are not."""
    schema = pa.schema([("id", pa.int64()), ("b", type_)])
    e = refused(lambda: row_format(fmt).refuse_columns(schema))
    assert e.code == "TYPE_NOT_WRITABLE" and f"`b` ({type_})" in e.message
    assert "`id`" not in e.message and "Parquet" in e.hint


@pytest.mark.parametrize("fmt", TEXT_FORMATS)
@pytest.mark.parametrize("unit", ["s", "ms", "us", "ns"])
def test_a_duration_is_refused_with_what_to_make_of_it(fmt, unit):
    """A CSV had 5400000000 for an hour and a half, or 5400, as its unit was."""
    schema = pa.schema([("id", pa.int64()), ("took", pa.duration(unit))])
    e = refused(lambda: row_format(fmt).refuse_columns(schema))
    assert e.code == "TYPE_NOT_WRITABLE" and f"`took` (duration[{unit}])" in e.message
    assert "seconds" in e.hint and "Parquet" in e.hint and "`id`" not in e.message
    both = schema.append(pa.field("raw", pa.binary()))
    e = refused(lambda: row_format(fmt).refuse_columns(both))
    assert "`took`" in e.message and "`raw`" in e.message


def test_bytes_inside_a_json_list_are_refused_too():
    schema = pa.schema([("b", pa.list_(pa.struct([("x", pa.binary())])))])
    assert refused(lambda: row_format("json").refuse_columns(schema)).code == "TYPE_NOT_WRITABLE"


@pytest.mark.parametrize("fmt", ["json", "jsonl", "xml", "parquet"])
def test_two_columns_of_one_name_are_refused(fmt):
    """What reads the file back keeps one of them, or can't tell which is meant."""
    schema = pa.schema([("id", pa.int64()), ("id", pa.string()), ("x", pa.int64())])
    e = refused(lambda: row_format(fmt).refuse_columns(schema))
    assert e.code == "DUPLICATE_COLUMNS" and "`id`" in e.message and "`x`" not in e.message


@pytest.mark.parametrize(
    "name",
    ["Order ID", "1st", "a:b", "", "a<b", "a/b", "@id", "\u0132", "m\u00b2", "a\x00", "-a"],
)
def test_a_column_xml_has_no_element_name_for_is_refused(name):
    schema = pa.schema([("id", pa.int64()), (name, pa.string())])
    e = refused(lambda: row_format("xml").refuse_columns(schema))
    assert e.code == "COLUMN_NAME_NOT_WRITABLE" and "column 2" in e.message
    assert "rename_columns" in e.hint
    row_format("json").refuse_columns(schema)  # a JSON key is any text


def test_a_column_name_a_german_export_has_is_an_element_name():
    table = pa.table({"Größe_1.a-b": [1]})
    assert "<Größe_1.a-b>1</Größe_1.a-b>" in text("xml", table)


# -- a value that can't be written -----------------------------------------------------------------

BAD_UTF8 = pa.Array.from_buffers(
    pa.string(), 1, [None, pa.py_buffer(b"\0\0\0\0\x09\0\0\0"), pa.py_buffer(b"hunter2\xff\xfe")]
)


@pytest.mark.parametrize(
    ("fmt", "bad"),
    [
        ("json", pa.array([1.0, float("nan")])),
        ("jsonl", pa.array([float("inf")])),
        ("json", pa.array([[float("-inf")]])),
        ("xml", pa.array(["hunter2\x01"])),
        ("xml", pa.array(["hunter2\uffff"])),
        *((fmt, BAD_UTF8) for fmt in FORMATS),
        ("parquet", pa.DictionaryArray.from_arrays(pa.array([0]), BAD_UTF8)),
        ("parquet", pa.StructArray.from_arrays([BAD_UTF8], ["x"])),
        ("json", pa.ListArray.from_arrays([0, 1], BAD_UTF8)),
        *((fmt, pa.array([-1], pa.time64("us"))) for fmt in FORMATS),  # no time of day
    ],
)
def test_a_value_a_format_lacks_names_its_column_only(fmt, bad):
    table = pa.table({"id": [1] * len(bad), "bad": bad})
    e = refused(lambda: written(fmt, table))
    assert e.code == "VALUE_NOT_WRITABLE" and e.category is ErrorCategory.INVALID_INPUT
    assert "a value in `bad`" in e.message and "nothing was written" in e.message
    assert "hunter2" not in e.message + e.hint


@pytest.mark.parametrize("fmt", TEXT_FORMATS)
@pytest.mark.parametrize("type_", [pa.timestamp("s"), pa.timestamp("s", "UTC"), pa.date64()])
def test_a_year_arrow_has_no_text_for_is_refused(fmt, type_):
    """Arrow writes `<value out of range: N>` for a year past 32767: no date, and the value."""
    far = pa.array([0, 86_400 * (10**11 if type_ == pa.date64() else 2 * 10**7)], type_)
    for column in (far, far.dictionary_encode()):
        e = refused(lambda column=column: written(fmt, pa.table({"bad": column})))
        assert e.code == "VALUE_NOT_WRITABLE" and "`bad`" in e.message and "year" in e.message
        assert "out of range" not in e.message


@pytest.mark.parametrize("fmt", FORMATS)
def test_text_that_is_not_utf_8_is_said_to_be(fmt):
    e = refused(lambda: written(fmt, pa.table({"bad": BAD_UTF8})))
    assert "(text that is not UTF-8)" in e.message


def test_a_field_that_may_not_be_null_is_no_reason_to_refuse_its_type():
    inner = pa.struct([pa.field("x", pa.int64(), nullable=False)])
    schema = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("s", inner, False)])
    row_format("parquet").refuse_columns(schema)
    row_format("json").refuse_columns(schema)


@pytest.mark.parametrize(
    ("fails", "subject"), [("always", "a value in `id`"), ("once", "the value")]
)
def test_a_batch_pyarrow_refuses_is_named_without_its_text(monkeypatch, fails, subject):
    """pyarrow refuses a batch, its text quoting a value: the first column refused alone is
    named, or "the value" when each column alone writes (`once`); never pyarrow's text."""
    calls: list[int] = []
    real = pq.ParquetWriter.write_batch

    def refuse(self, batch, *args, **kw):
        if batch.num_rows == ORDERS.num_rows:  # the rows, not the type's trial
            calls.append(1)
        if calls and (fails == "always" or len(calls) == 1):
            raise pa.ArrowInvalid("hunter2 is not a valid value")
        return real(self, batch, *args, **kw)

    monkeypatch.setattr(pq.ParquetWriter, "write_batch", refuse)
    e = refused(lambda: written("parquet", ORDERS))
    assert e.code == "VALUE_NOT_WRITABLE"
    assert e.message == f"{subject} can't be written as parquet; nothing was written"
    assert e.hint == "Cast the column to a type Parquet holds first."


def test_a_failing_source_keeps_its_own_error():
    """What the batches raise passes by: the caller knows its source."""

    def batches():
        yield pa.record_batch({"id": [1]})
        raise RuntimeError("the source")

    for fmt in FORMATS:
        with pytest.raises(RuntimeError, match="the source"):
            row_format(fmt).write(batches(), io.BytesIO())


def test_a_schema_given_writes_a_source_with_no_batch():
    for fmt in FORMATS:
        sink = io.BytesIO()
        assert row_format(fmt).write(iter([]), sink, schema=ORDERS.schema) == 0
    assert sink.getvalue().decode().split("\n", 1)[1] == "<rows>\n</rows>\n"
