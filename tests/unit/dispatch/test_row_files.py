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
