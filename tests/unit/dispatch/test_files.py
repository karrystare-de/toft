"""How a file is named (`toft.dispatch.files`): `FileSource` and `FileTarget`, the format
option blocks, names made safe, `{date}`-style templates filled as main planned them, and the
`files` rows of a call's report."""

from __future__ import annotations

import dataclasses
import json
import typing
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ErrorCategory
from toft.core.errors import HandlerError
from toft.core.names import WINDOWS_NAME_RULE
from toft.core.params import Params, describe, parse
from toft.core.scoped_paths import OutsidePath
from toft.dispatch import IF_EXISTS_FIELD, IfExists, Planned, Request, call_of
from toft.dispatch.files import (
    CsvOptions,
    ExcelOptions,
    FileSource,
    FileTarget,
    JsonOptions,
    ParquetOptions,
    XmlOptions,
    arrow_type,
    check_folder,
    check_name_template,
    download_report,
    fill_dir_template,
    fill_name_template,
    format_of,
    options_for_writing,
    planned_dir,
    planned_name,
    planned_path,
    refuse_other_format,
    safe_name,
    split_dir_name,
    staging_file,
    target_name,
    xml_name,
)
from toft.dispatch.row_files import row_format
from toft.dispatch.wire import fields_from_json, fields_to_json

NOW = datetime(2026, 12, 7, 9, 5, 3)


def refused(call) -> HandlerError:
    with pytest.raises(HandlerError) as raised:
        call()
    assert raised.value.hint, f"{raised.value.code} has no hint"
    return raised.value


# -- FileSource ----------------------------------------------------------------------------------


def test_a_file_source_needs_a_scope_and_a_name_or_an_outside_path():
    FileSource(scope="raw", name="a.csv").check()
    FileSource(scope="raw", dir="2026/12", name="orders_*.csv").check()
    FileSource(outside=OutsidePath("C:/data/a.csv")).check()
    for bad in (
        FileSource(),
        FileSource(scope="raw"),
        FileSource(name="a.csv"),
        FileSource(scope="raw", name="a.csv", outside=OutsidePath("/x/a.csv")),
        FileSource(outside=OutsidePath("/x/a.csv"), dir="sub"),
        FileSource(scope="raw", name="2026/a.csv"),  # the folder belongs in dir
        FileSource(scope="raw", name="2026\\a.csv"),
        FileSource(scope="", name="a.csv"),
        FileSource(scope="raw", name=""),
        FileSource(outside=OutsidePath("")),
    ):
        e = refused(bad.check)
        assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT), bad


@pytest.mark.parametrize(
    "path",
    ["C:/data/a.csv", r"..\data\a.csv", "/data/a", "~/a", "a.csv", "raw/orders.csv", "a.XLSX"],
)
def test_a_path_given_as_the_scope_is_told_where_it_goes(path):
    """`toft files fetch_all orders.csv` is what a person types first: the path is no scope."""
    error = refused(FileSource(scope=path).check)
    assert (error.code, error.message) == ("INVALID_PARAMS", "`scope` is the path of a file")
    assert "--outside PATH" in error.hint and "its scope, then its name" in error.hint


@pytest.mark.parametrize("scope", ["raw", "work/hr", "v1.2", "personal:raw"])
def test_a_scope_alone_names_no_file(scope):
    assert refused(FileSource(scope=scope).check).message == "no file is named"


def test_a_file_in_a_folder_is_named_by_dir_and_the_hint_says_so():
    e = refused(FileSource(scope="raw", name="2026/a.csv").check)
    assert "dir=" in e.hint and "DIR/NAME" in e.hint


def test_the_format_comes_from_format_or_the_extension():
    assert FileSource(scope="s", name="a.CSV").source_format() == "csv"
    assert FileSource(scope="s", name="orders_*.xlsx").source_format() == "xlsx"
    assert FileSource(scope="s", name="book.xlsm").source_format() == "xlsx"
    assert FileSource(scope="s", name="a.ndjson").source_format() == "jsonl"
    assert FileSource(outside=OutsidePath(r"C:\in\a.jsonl")).source_format() == "jsonl"
    assert FileSource(scope="s", name="a.txt", format="csv").source_format() == "csv"
    assert FileSource(scope="s", name="a.csv", format="json").source_format() == "json"
    e = refused(FileSource(scope="s", name="a.txt").source_format)
    assert (e.code, e.category) == ("FORMAT_REQUIRED", ErrorCategory.INVALID_INPUT)
    assert "format='csv'" in e.hint


def test_format_of_reads_the_extension_in_any_case():
    assert format_of("orders_*.CSV") == "csv" and format_of("a.parquet") == "parquet"
    assert format_of("a.xml") == "xml" and format_of("a.json") == "json"
    assert format_of("orders_*") is None and format_of("a.txt") is None


@pytest.mark.parametrize(
    ("to_name", "fmt"),
    [
        ("a.csv", "csv"),
        ("A.CSV", "csv"),
        ("a.ndjson", "jsonl"),  # JSON Lines' other name
        ("a_{date}.parquet", "parquet"),
        ("a.csv.gz", "parquet"),  # an ending no format has
        ("a", "parquet"),
        ("{date}", "parquet"),
        ("a.sql", "parquet"),  # no format's, unless the operation says it is one of its own
    ],
)
def test_a_name_in_its_format_or_in_none_is_not_refused(to_name, fmt):
    refuse_other_format(to_name, fmt, writes=("parquet", "csv", "jsonl"))


@pytest.mark.parametrize(
    ("to_name", "fmt", "hint"),
    [
        ("a.csv", "parquet", "Name it a.parquet, or pass format='csv' (--format csv)."),
        ("{date}.b.CSV", "parquet", "Name it {date}.b.parquet, or pass format='csv'"),
        ("a.xml", "csv", "Name it a.csv: the formats to write here are parquet or csv."),
        ("a.sql", "csv", "Name it a.csv: the formats to write here are parquet or csv."),
        # Excel's old kind, which toft neither reads nor writes: Excel goes by the name
        ("a.xls", "csv", "Name it a.csv: the formats to write here are parquet or csv."),
        ("{date}.XLS", "parquet", "Name it {date}.parquet: the formats to write here are"),
    ],
)
def test_a_name_in_another_format_is_invalid_params_and_says_each_way_out(to_name, fmt, hint):
    e = refused(
        lambda: refuse_other_format(to_name, fmt, writes=("parquet", "csv"), others=("sql",))
    )
    assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert fmt in e.message and e.hint.startswith(hint)


@pytest.mark.parametrize(
    ("to_name", "fmt", "right"),
    [
        ("a.csv.parquet", "csv", "a.csv"),  # its ending is there already
        ("a.xlsm.csv", "xlsx", "a.xlsm.xlsx"),  # a workbook with macros is read, never written
        ("a.ndjson.csv", "jsonl", "a.ndjson.jsonl"),
        (".csv.parquet", "csv", ".csv.csv"),  # `.csv` alone is a name with no ending
    ],
)
def test_the_name_it_gives_ends_in_the_format(to_name, fmt, right):
    writes = ("parquet", "csv", "jsonl", "xlsx")
    e = refused(lambda: refuse_other_format(to_name, fmt, writes=writes, cli=False))
    said = to_name.rpartition(".")[2]
    assert e.hint == f"Name it {right}, or pass format={said!r}."  # and no flag without a CLI


def test_a_workbook_is_not_named_as_one_of_the_old_kind():
    writes = ("parquet", "csv", "xlsx")
    e = refused(lambda: refuse_other_format("a.xls", "xlsx", writes=writes, cli=False))
    assert e.code == "INVALID_PARAMS" and "a xls file" in e.message
    assert e.hint.startswith("Name it a.xlsx: ")


def test_an_option_block_for_another_format_is_invalid_params():
    FileSource(scope="s", name="a.csv", csv={"delimiter": ";"}).check()
    FileSource(scope="s", name="a.xlsx", excel=ExcelOptions(sheet="Q1")).check()
    e = refused(FileSource(scope="s", name="a.csv", excel={"sheet": "Q1"}).check)
    assert e.code == "INVALID_PARAMS" and "excel" in e.message and "csv={...}" in e.hint
    e = refused(FileSource(scope="s", name="a.parquet", csv={"header": False}).check)
    assert e.code == "INVALID_PARAMS" and "no options" in e.hint
    e = refused(FileSource(scope="s", name="data", csv={"header": False}).check)
    assert e.code == "INVALID_PARAMS" and "format=" in e.hint  # nothing says which format
    e = refused(FileSource(scope="s", name="a.csv", csv={"delimeter": ";"}).check)
    assert e.code == "INVALID_CONFIG" and "delimiter" in e.hint  # a typo in a block


def test_a_default_block_is_no_block():
    FileSource(scope="s", name="a.xlsx", csv=CsvOptions()).check()
    FileSource(scope="s", name="a.xlsx", csv={}).check()


def test_the_options_of_a_file_are_its_formats_block_or_its_defaults():
    src = FileSource(scope="s", name="a.csv", csv={"delimiter": ";"})
    assert src.options() == CsvOptions(delimiter=";")
    assert FileSource(scope="s", name="a.csv").options() == CsvOptions()
    assert FileSource(scope="s", name="a.parquet").options() is None
    assert FileSource(scope="s", name="b.xlsm", excel={"sheet": 0}).options() == ExcelOptions(
        sheet=0
    )
    pattern = FileSource(scope="s", name="orders_*")  # a pattern's format may come from its files
    assert pattern.options("csv") == CsvOptions() and pattern.options("parquet") is None


def test_json_options_apply_to_json_lines_without_records():
    lines = FileSource(scope="s", name="a.jsonl", json={})
    lines.check()
    assert lines.options() == JsonOptions()
    e = refused(FileSource(scope="s", name="a.jsonl", json={"records": "data.items"}).check)
    assert e.code == "INVALID_PARAMS" and "drop records" in e.hint
    FileSource(scope="s", name="a.json", json={"records": "data.items"}).check()


def test_a_pattern_is_a_name_with_a_wildcard():
    assert FileSource(scope="s", name="orders_*.csv").is_pattern()
    assert FileSource(scope="s", name="a?.csv").is_pattern()
    assert FileSource(scope="s", name="[ab].csv").is_pattern()
    assert not FileSource(scope="s", name="orders.csv").is_pattern()
    assert not FileSource(outside=OutsidePath("/x/*.csv")).is_pattern()


def test_the_scope_completes_as_a_scope_and_both_name_parts_are_positional():
    fields = {f.name: f for f in describe(FileSource)}
    assert fields["scope"].complete == "scope" and fields["scope"].positional
    assert fields["name"].positional and not fields["dir"].positional
    assert [f.name for f in describe(FileSource)] == [
        "scope",
        "dir",
        "name",
        "outside",
        "format",
        "columns",
        "csv",
        "excel",
        "json",
        "xml",
        "add_file_column",
    ]


def test_outside_is_an_outside_path_given_as_text():
    p = parse(FileSource, {"outside": "C:/data/a.csv"})
    assert isinstance(p.outside, OutsidePath) and p.outside.given == "C:/data/a.csv"


# -- the option blocks ---------------------------------------------------------------------------


def test_the_option_blocks_have_the_designs_defaults():
    assert CsvOptions() == CsvOptions(
        delimiter=",", quote='"', header=True, encoding="utf-8", skip_rows=0, null_values=("",)
    )
    excel = ExcelOptions()
    assert (excel.sheet, excel.header_row, excel.range, excel.skip_rows) == (None, 1, None, 0)
    assert JsonOptions().records is None
    assert XmlOptions(records="//row").types == {}
    assert ParquetOptions().compression == "zstd"
    e = refused(lambda: XmlOptions.from_dict({}))  # records is required
    assert e.code == "INVALID_CONFIG" and "records" in e.message


def test_a_parquet_compression_parquet_does_not_know_is_invalid_config():
    e = refused(lambda: ParquetOptions(compression="lzma"))
    assert e.code == "INVALID_CONFIG" and "compression" in e.message and "zstd" in e.hint
    assert ParquetOptions(compression="none").compression == "none"


@pytest.mark.parametrize(
    ("options", "word"),
    [({"skip_rows": 2}, "skip_rows"), ({"quote": "'"}, "quote"),
     ({"types": {"id": "int64"}}, "types")],
)  # fmt: skip
def test_csv_options_that_say_how_a_file_is_read_are_refused_for_writing(options, word):
    e = refused(CsvOptions.from_dict(options).validate_for_writing)
    assert e.code == "INVALID_CONFIG" and word in e.message + e.hint
    CsvOptions(delimiter=";", encoding="cp1252", header=False).validate_for_writing()
    CsvOptions(null_values=("NA", ""), delimiter="\t", encoding="utf-8-sig").validate_for_writing()


@pytest.mark.parametrize(
    "delimiter", ['"', "\n", "\r", "\0", " ", ".", "-", "+", ":", "1", "e", "§"]
)
def test_a_delimiter_that_would_break_a_written_csv_is_refused(delimiter):
    """A number, a date or a time is written without quotes: a delimiter that can be in one
    would split it in two."""
    e = refused(CsvOptions(delimiter=delimiter).validate_for_writing)
    assert e.code == "INVALID_CONFIG" and "delimiter" in e.message and "';'" in e.hint


@pytest.mark.parametrize("null", ['"NA"', "N\nA", "N\rA", "N;A"])
def test_a_null_text_that_would_break_a_written_csv_is_refused(null):
    e = refused(CsvOptions(delimiter=";", null_values=(null,)).validate_for_writing)
    assert e.code == "INVALID_CONFIG" and "null_values" in e.message + e.hint


@dataclass(frozen=True, kw_only=True)
class Blocks(Params):
    """A write's option blocks, as files.write has them."""

    csv: CsvOptions | dict[str, Any] = field(default_factory=dict)
    parquet: ParquetOptions | dict[str, Any] = field(default_factory=dict)
    json: JsonOptions | dict[str, Any] = field(default_factory=dict)
    xml: XmlOptions | dict[str, Any] = field(default_factory=dict)
    excel: ExcelOptions | dict[str, Any] = field(default_factory=dict)


def test_a_written_format_takes_its_own_options():
    got = options_for_writing(Blocks(csv={"delimiter": ";"}), "csv")
    assert got == CsvOptions(delimiter=";")
    assert options_for_writing(Blocks(parquet=ParquetOptions(compression="gzip")), "parquet") == (
        ParquetOptions(compression="gzip")
    )
    assert options_for_writing(Blocks(json={"records": "a.b"}), "json").records == "a.b"
    assert options_for_writing(Blocks(xml={"records": "a/b"}), "xml").records == "a/b"
    assert options_for_writing(Blocks(), "xml") == XmlOptions(records="rows/row")
    assert options_for_writing(Blocks(excel={"sheet": "Q1"}), "xlsx").sheet == "Q1"
    # a block of defaults asks for nothing
    assert options_for_writing(Blocks(csv=CsvOptions(), json={}), "jsonl") == JsonOptions()


def test_a_caller_that_writes_two_formats_has_the_blocks_of_those_two():
    @dataclass(frozen=True, kw_only=True)
    class Two(Params):
        csv: dict[str, Any] = field(default_factory=dict)
        parquet: dict[str, Any] = field(default_factory=dict)

    got = options_for_writing(Two(parquet={"compression": "gzip"}), "parquet")
    assert got == ParquetOptions(compression="gzip")
    e = refused(lambda: options_for_writing(Two(csv={"delimiter": ";"}), "parquet"))
    assert e.code == "INVALID_PARAMS" and "`csv`" in e.message


@pytest.mark.parametrize(
    ("fmt", "given", "words"),
    [
        ("csv", {"parquet": {"compression": "gzip"}}, ("`parquet`", "csv={...}")),
        ("parquet", {"csv": {"delimiter": ";"}}, ("`csv`", "parquet={...}")),
        ("json", {"xml": {"records": "a/b"}}, ("`xml`", "json={...}")),
        ("xml", {"json": {"records": "a"}}, ("`json`", "xml={...}")),
        ("xlsx", {"csv": {"header": False}}, ("`csv`", "excel={...}")),
        ("jsonl", {"json": {"records": "a"}}, ("records", "JSON Lines")),
    ],
)
def test_another_formats_options_are_refused_for_writing(fmt, given, words):
    e = refused(lambda: options_for_writing(Blocks(**given), fmt))
    assert e.code == "INVALID_PARAMS"
    for word in words:
        assert word in e.message + e.hint


@pytest.mark.parametrize(
    ("fmt", "given", "word"),
    [
        ("csv", {"csv": {"skip_rows": 1}}, "skip_rows"),
        ("json", {"json": {"flatten": "struct"}}, "flatten"),
        ("json", {"json": {"sample_rows": 5}}, "sample_rows"),
        ("json", {"json": {"types": {"a": "string"}}}, "types"),
        ("json", {"json": {"records": "a..b"}}, "records"),
        ("xml", {"xml": {"records": "a/b", "types": {"a": "string"}}}, "types"),
        ("xml", {"xml": {"records": "//b"}}, "root"),
        ("xml", {"xml": {"records": "b"}}, "root"),
        ("xlsx", {"excel": {"header_row": 3}}, "header_row"),
        ("xlsx", {"excel": {"range": "A1:B2"}}, "range"),
        ("xlsx", {"excel": {"skip_rows": 3}}, "skip_rows"),
        ("xlsx", {"excel": {"types": {"a": "string"}}}, "types"),
        ("xlsx", {"excel": {"sheet": 1}}, "name"),
        ("xlsx", {"excel": {"sheet": "a/b"}}, "sheet"),
        ("xlsx", {"excel": {"sheet": "'a"}}, "sheet"),
        ("xlsx", {"excel": {"sheet": "a\x01"}}, "sheet"),
        ("xlsx", {"excel": {"sheet": "history"}}, "sheet"),
        ("xlsx", {"excel": {"sheet": "x" * 32}}, "31"),
    ],
)
def test_an_option_only_a_read_has_a_use_for_is_refused_for_writing(fmt, given, word):
    e = refused(lambda: options_for_writing(Blocks(**given), fmt))
    assert e.code == "INVALID_CONFIG" and word in e.message + e.hint


def _batches(*ids: list[int]):
    import pyarrow as pa

    schema = pa.schema([("id", pa.int64()), ("name", pa.large_string())])
    return iter([pa.record_batch([i, [f"é{n}" for n in i]], schema=schema) for i in ids])


def test_batches_are_written_as_they_come_as_parquet_or_csv(tmp_path):
    import pyarrow.csv as pacsv
    import pyarrow.parquet as pq

    with (tmp_path / "a.parquet").open("wb") as sink:
        assert row_format("parquet", ParquetOptions()).write(_batches([1, 2], [3]), sink) == 3
    assert pq.read_table(tmp_path / "a.parquet").column("id").to_pylist() == [1, 2, 3]
    csv = CsvOptions(delimiter=";", encoding="cp1252")
    with (tmp_path / "a.csv").open("wb") as sink:
        assert row_format("csv", csv).write(_batches([1], [2]), sink) == 2
    text = (tmp_path / "a.csv").read_bytes().decode("cp1252")
    assert text.splitlines() == ['"id";"name"', '1;"é1"', '2;"é2"']
    read = pacsv.read_csv(tmp_path / "a.csv", read_options=pacsv.ReadOptions(encoding="cp1252"),
                          parse_options=pacsv.ParseOptions(delimiter=";"))  # fmt: skip
    assert read.num_rows == 2


def test_a_value_the_csv_encoding_lacks_is_encoding_failed_naming_only_the_encoding(tmp_path):
    with (tmp_path / "a.csv").open("wb") as sink:
        ascii_ = row_format("csv", CsvOptions(encoding="ascii"))
        e = refused(lambda: ascii_.write(_batches([1]), sink))
    assert e.code == "ENCODING_FAILED" and "ascii" in e.message and "é" not in e.message


@pytest.mark.parametrize(
    ("options", "word"),
    [
        ({"delimiter": ";;"}, "delimiter"),
        ({"quote": ""}, "quote"),
        ({"skip_rows": -1}, "skip_rows"),
        ({"encoding": "utf-9"}, "encoding"),
    ],
)
def test_a_csv_option_that_cannot_hold_is_invalid_config(options, word):
    e = refused(lambda: CsvOptions.from_dict(options))
    assert e.code == "INVALID_CONFIG" and word in e.message


@pytest.mark.parametrize("codec", ["rot13", "base64", "hex", "zlib", "uu"])
def test_a_csv_encoding_must_be_a_text_encoding(codec):
    """Python's bytes-to-bytes codecs (rot13, base64, ...) decode no text: refused as an
    unknown encoding is, never left to fail inside the reader."""
    e = refused(lambda: CsvOptions(encoding=codec))
    assert e.code == "INVALID_CONFIG" and "text encoding" in e.message and "utf-8" in e.hint


def test_an_unknown_csv_encoding_gets_the_close_name():
    assert "Did you mean `utf-8`?" in refused(lambda: CsvOptions(encoding="utf-9")).hint
    assert "Did you mean `utf-16`?" in refused(lambda: CsvOptions(encoding="utf16x")).hint
    assert CsvOptions(encoding="utf-16").encoding == "utf-16"  # any text encoding holds


def test_excel_sheet_is_a_name_or_a_position_from_zero():
    assert ExcelOptions(sheet=1).sheet == 1 and ExcelOptions(sheet="Q1").sheet == "Q1"
    assert ExcelOptions.from_dict({"sheet": 0}).sheet == 0  # JSON on the CLI
    for bad in ({"sheet": -1}, {"sheet": ""}, {"header_row": 0}, {"skip_rows": -1}):
        e = refused(lambda bad=bad: ExcelOptions.from_dict(bad))
        assert e.code == "INVALID_CONFIG", bad


@pytest.mark.parametrize(
    ("text", "bounds"),
    [
        ("B2:F100", (2, 2, 6, 100)),
        ("b2:f100", (2, 2, 6, 100)),
        ("$A$1:$C$9", (1, 1, 3, 9)),
        ("F100:B2", (2, 2, 6, 100)),  # the same cells, whichever corner comes first
        ("A1:XFD1048576", (1, 1, 16_384, 1_048_576)),
    ],
)
def test_an_excel_range_gives_its_bounds(text, bounds):
    assert ExcelOptions(range=text).bounds() == bounds
    assert ExcelOptions().bounds() is None


@pytest.mark.parametrize("text", ["B2", "A:C", "B0:C3", "A1:XFE2", "A1:B1048577", "x", ""])
def test_an_excel_range_that_names_no_cells_is_refused(text):
    e = refused(lambda: ExcelOptions(range=text))
    assert e.code == "INVALID_CONFIG" and "B2:F100" in e.hint


def test_an_excel_range_and_a_header_row_are_not_both_given():
    e = refused(lambda: ExcelOptions(range="A3:F9", header_row=3))
    assert e.code == "INVALID_CONFIG" and "first row" in e.hint


@pytest.mark.parametrize(
    ("records", "steps"),
    [
        ("orders/order", ((False, "orders"), (False, "order"))),
        ("/orders/order", ((False, "orders"), (False, "order"))),
        ("//order", ((True, "order"),)),
        ("//orders/order", ((True, "orders"), (False, "order"))),
        ("orders//order", ((False, "orders"), (True, "order"))),
        ("o:orders/o:order", ((False, "orders"), (False, "order"))),  # namespaces left out
        (" Bestellungen/Größe ", ((False, "Bestellungen"), (False, "Größe"))),
    ],
)
def test_xml_records_is_a_path_of_element_names(records, steps):
    assert XmlOptions(records=records).steps() == steps


@pytest.mark.parametrize(
    ("records", "why"),
    [
        ("orders/order[1]", "predicate"),
        ("orders/@id", "attribute"),
        ("orders/*", "wildcard"),
        ("orders/../order", "relative"),
        ("orders/text()", "function"),
        ("child::order", "axis"),
        ("orders/", "ends with /"),
        ("", "ends with /"),
    ],
)
def test_xml_records_refuses_what_is_not_a_path_of_names(records, why):
    e = refused(lambda: XmlOptions(records=records))
    assert (e.code, e.category) == ("XML_RECORDS_UNSUPPORTED", ErrorCategory.UNSUPPORTED)
    assert why in e.message and "orders/order" in e.hint
    e = refused(FileSource(scope="s", name="a.xml", xml={"records": records}).check)
    assert e.code == "XML_RECORDS_UNSUPPORTED"  # refused while the call is checked


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("order", "order"),
        ("s:order", "order"),
        ("đơn_hàng-1.a", "đơn_hàng-1.a"),
        ("", None),
        ("1a", None),
        ("a b", None),
        ("a:b:c", None),
        (":a", None),
        ("a\n", None),
        ("@a", None),
    ],
)
def test_an_xml_name_is_the_one_without_its_prefix(text, name):
    assert xml_name(text) == name


def test_xml_types_name_arrow_types():
    assert XmlOptions(records="a/b", types={"id": "int64"}).types == {"id": "int64"}
    e = refused(lambda: XmlOptions(records="a/b", types={"id": "int46"}))
    assert e.code == "INVALID_PARAMS" and "id" in e.message and "int64" in e.hint
    e = refused(lambda: XmlOptions(records="a/b", types={"": "string"}))
    assert e.code == "INVALID_PARAMS" and "empty column" in e.message


@pytest.mark.parametrize("block", [CsvOptions, ExcelOptions, JsonOptions])
def test_every_reader_block_takes_types_naming_arrow_types(block):
    assert block(types={"amount": "decimal128(18, 2)"}).types == {"amount": "decimal128(18, 2)"}
    assert block().types == {}
    e = refused(lambda: block(types={"id": "int46"}))
    assert e.code == "INVALID_PARAMS" and "`id`" in e.message and "int64" in e.hint
    e = refused(lambda: block(types={"": "string"}))
    assert e.code == "INVALID_PARAMS" and "empty column" in e.message


def test_json_flatten_and_sample_rows():
    assert (JsonOptions().flatten, JsonOptions().sample_rows) == ("dotted", 10_000)
    assert JsonOptions(flatten="struct", sample_rows=1).flatten == "struct"
    e = refused(lambda: JsonOptions.from_dict({"flatten": "deep"}))
    assert e.code == "INVALID_CONFIG" and "flatten" in e.message
    for rows in (0, -1):
        e = refused(lambda rows=rows: JsonOptions(sample_rows=rows))
        assert e.code == "INVALID_CONFIG" and "sample_rows" in e.message and "10_000" in e.hint


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("string", "string"),
        ("int64", "int64"),
        ("double", "double"),
        ("bool", "bool"),
        ("date32", "date32[day]"),
        ("decimal128(10, 2)", "decimal128(10, 2)"),
        ("timestamp[ms, tz=UTC]", "timestamp[ms, tz=UTC]"),
        ("timestamp[us, tz=Europe/Paris]", "timestamp[us, tz=Europe/Paris]"),
        ("time64[us]", "time64[us]"),
    ],
)
def test_arrow_type_reads_type_names(text, expected):
    assert str(arrow_type(text)) == expected


@pytest.mark.parametrize(
    ("text", "near"),
    [
        ("int46", "int64"),
        ("strng", "string"),
        ("decimal128(39, 2)", "decimal128(38, 2)"),
        ("timestamp[us, tz=Mars/Base]", "timestamp[us, tz=UTC]"),
        ("", "string"),
    ],
)
def test_arrow_type_refuses_an_unknown_name_with_a_close_one(text, near):
    e = refused(lambda: arrow_type(text))
    assert e.code == "INVALID_PARAMS" and near in e.hint


# -- across the wire -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "options",
    [
        CsvOptions(delimiter=";", null_values=("", "NA")),
        CsvOptions(),
        ExcelOptions(sheet="Q1", range="A1:C9"),
        ExcelOptions(sheet=2, header_row=2, skip_rows=3),
        JsonOptions(records="data.rows"),
        XmlOptions(records="//row"),
        XmlOptions(records="orders/order", types={"id": "int64"}),
        ParquetOptions(compression="snappy"),
    ],
)
def test_every_option_class_survives_the_wire(options):
    cls = type(options)
    wire = json.loads(json.dumps(fields_to_json(options)))
    assert cls(**fields_from_json(cls, wire)) == options
    assert cls.from_dict(wire) == options  # a JSON list where the field is a tuple


@pytest.mark.parametrize(
    "source",
    [
        FileSource(scope="s", name="a.csv", csv=CsvOptions(delimiter=";", null_values=("", "NA"))),
        FileSource(scope="s", name="a.csv", csv={"null_values": ["", "NA"]}),
        FileSource(scope="s", name="a.xlsx", csv=CsvOptions()),
        FileSource(scope="s", name="a.xlsx", excel=ExcelOptions(sheet="Q1")),
        FileSource(scope="s", name="a.json", json=JsonOptions(records="rows")),
        FileSource(scope="s", name="a.xml", xml={"records": "//row"}),
        FileSource(scope="s", name="a.csv", columns=("id", "name")),
    ],
)
def test_a_file_source_survives_a_ticket(source):
    source.check()
    wire = json.loads(json.dumps(fields_to_json(source)))
    back = FileSource(**fields_from_json(FileSource, wire))
    back.check()
    assert back.options() == source.options()
    assert back.columns == source.columns
    # the same call on both sides: a grant planned with it still matches in the runtime
    assert call_of("m", "m.read", back).key() == call_of("m", "m.read", source).key()


def test_a_list_for_a_tuple_comes_back_as_the_same_tuple():
    from_cli = parse(
        FileSource,
        {"scope": "s", "name": "a.csv", "csv": '{"null_values": ["", "NA"]}', "columns": ["a"]},
        from_cli=True,
    )
    assert from_cli.options().null_values == ("", "NA") and from_cli.columns == ("a",)
    wire = json.loads(json.dumps(fields_to_json(from_cli)))
    back = FileSource(**fields_from_json(FileSource, wire))
    assert back.options().null_values == ("", "NA") and back.columns == ("a",)


# -- FileTarget ----------------------------------------------------------------------------------


def test_a_file_target_has_the_designs_fields_and_defaults():
    target = FileTarget(to_scope="raw")
    assert (target.to_dir, target.to_name, target.if_exists, target.dry_run) == (
        "",
        None,
        "fail",
        False,
    )
    assert [f.name for f in dataclasses.fields(FileTarget)] == [
        "to_scope",
        "to_dir",
        "to_name",
        "if_exists",
        "dry_run",
    ]
    e = refused(lambda: parse(FileTarget, {"to_dir": "x"}))
    assert e.code == "INVALID_PARAMS" and "to_scope" in e.message


def test_if_exists_is_the_rule_storage_write_file_has():
    from toft.storage.writing import WriteFileParams

    hints = typing.get_type_hints
    ours, storages = hints(FileTarget)["if_exists"], hints(WriteFileParams)["if_exists"]
    assert ours == storages and typing.get_args(ours) == ("fail", "overwrite", "skip")
    e = refused(lambda: parse(FileTarget, {"to_scope": "raw", "if_exists": "replace"}))
    assert e.code == "INVALID_PARAMS"


# -- names from outside --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("a:b.csv", "a_b.csv"),
        ("C:\\temp\\x.csv", "x.csv"),
        ('a<b>c"d|e?f*g.txt', "a_b_c_d_e_f_g.txt"),
        ("bell\x07.txt", "bell_.txt"),
        ("report.csv. ", "report.csv"),
        ("ok name.csv", "ok name.csv"),
        ("com10.csv", "com10.csv"),
        ("é", "é"),  # no normalization: storage spells it
        ("x" * 255, "x" * 255),
        ("é" * 127, "é" * 127),  # 254 bytes
        ("caf\udce9.csv", "caf_xe9.csv"),  # a byte that is no UTF-8 (surrogateescape)
        ("\ud800.csv", "_.csv"),  # half of a character
    ],
)
def test_a_name_from_outside_keeps_its_last_segment_with_forbidden_characters_replaced(
    raw, expected
):
    assert safe_name(raw) == expected


TURNS_TEXT = "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"


def test_a_name_from_outside_loses_what_turns_its_text_around():
    """`\u202egnp.exe` shows as `exe.png`: a program that looks like a picture."""
    assert safe_name("invoice_\u202egnp.exe") == "invoice_gnp.exe"
    for mark in TURNS_TEXT:
        assert safe_name(f"{mark}a{mark}b.csv{mark}") == "ab.csv"
    # the letters of a language written from the right, and what joins them, stay
    for name in (
        "\u05d7\u05e9\u05d1\u05d5\u05df.pdf",
        "\u0645\u06cc\u200c\u0634\u0648\u062f.csv",
        "a\u200db.csv",
    ):
        assert safe_name(name) == name


def test_what_is_left_without_them_is_held_to_the_same_rules():
    for raw in ("CO\u202eN.txt", TURNS_TEXT, "..\u200f"):
        assert refused(lambda raw=raw: safe_name(raw)).code == "INVALID_NAME"
    assert safe_name("a.csv.\u200e. ") == "a.csv"


@pytest.mark.parametrize(
    "raw",
    [
        "CON.txt",
        "nul",
        "Com1.tar.gz",
        "dir/lpt9.csv",
        "com¹.txt",
        "conout$.log",
        "",
        "..",
        "a/",
        "x" * 256,
        "é" * 128,  # 256 bytes, 128 characters
    ],
)
def test_an_empty_reserved_or_too_long_name_is_invalid_name(raw):
    e = refused(lambda: safe_name(raw))
    assert (e.code, e.category) == ("INVALID_NAME", ErrorCategory.INVALID_INPUT)


def test_a_reserved_names_hint_lists_every_reserved_name():
    e = refused(lambda: safe_name("conout$.txt"))
    for name in ("com0-9", "lpt0-9", "com¹-³", "lpt¹-³", "conin$", "conout$", "clock$"):
        assert name in e.hint


def test_a_too_long_name_counts_utf8_bytes():
    e = refused(lambda: safe_name("é" * 128))
    assert "bytes" in e.message


# -- templates -----------------------------------------------------------------------------------


def test_to_dir_fills_date_time_and_run_id():
    got = fill_dir_template("orders/{date}/{time}/{run_id}", run_id="R1", now=NOW)
    assert got == "orders/2026-12-07/090503/R1"
    assert fill_dir_template("plain", run_id="R1", now=NOW) == "plain"


def test_to_name_also_fills_the_sources_name_stem_and_ext():
    got = fill_name_template("{stem}_{date}{ext}", source_name="orders.csv", run_id="R", now=NOW)
    assert got == "orders_2026-12-07.csv"
    assert fill_name_template("{name}", source_name="a.tar.gz", run_id="R", now=NOW) == "a.tar.gz"
    got = fill_name_template("{run_id}-{time}.csv", source_name=None, run_id="R", now=NOW)
    assert got == "R-090503.csv"


def test_an_unknown_placeholder_is_invalid_params_listing_the_valid_ones():
    e = refused(
        lambda: fill_name_template("{stem}_{when}.csv", source_name="a.csv", run_id="R", now=NOW)
    )
    assert e.code == "INVALID_PARAMS" and "{when}" in e.message
    for valid in ("{date}", "{time}", "{run_id}", "{name}", "{stem}", "{ext}"):
        assert valid in e.hint
    e = refused(lambda: fill_dir_template("x/{name}", run_id="R", now=NOW))
    assert e.code == "INVALID_PARAMS" and "{date}" in e.hint and "{name}" not in e.hint
    e = refused(lambda: fill_name_template("{stem}.csv", source_name=None, run_id="R", now=NOW))
    assert "{run_id}" in e.hint and "{stem}" not in e.hint  # no source: the folder ones only


@pytest.mark.parametrize(
    "to_name", ["a.csv", "{stem}_{date}{ext}", "{name}", "{run_id}-{time}.csv", "é" * 127]
)
def test_a_plain_name_or_template_passes_while_planning(to_name):
    check_name_template(to_name, run_id="R1", now=NOW)


@pytest.mark.parametrize("to_name", ["sub/a.csv", "sub\\a.csv", "../a.csv", "{date}/{name}"])
def test_a_to_name_holding_a_folder_is_invalid_params_and_says_to_dir(to_name):
    e = refused(lambda: check_name_template(to_name, run_id="R1", now=NOW))
    assert (e.code, e.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert "to_dir=" in e.hint and to_name not in f"{e.message} {e.hint}"


@pytest.mark.parametrize(
    "to_name", ["a:b.csv", "CON.csv", "", "a.csv.", "a?.csv", "{stem}:{ext}", "x" * 256]
)
def test_a_to_name_windows_would_refuse_or_change_is_invalid_name(to_name):
    """The caller's own name is refused, never made safe: `safe_name` is for names that come
    from a source."""
    e = refused(lambda: check_name_template(to_name, run_id="R1", now=NOW))
    assert (e.code, e.category) == ("INVALID_NAME", ErrorCategory.INVALID_INPUT)
    assert WINDOWS_NAME_RULE in e.hint and "to_name" in e.message


def test_a_to_name_with_an_unknown_placeholder_is_invalid_params():
    e = refused(lambda: check_name_template("{stem}_{when}.csv", run_id="R1", now=NOW))
    assert e.code == "INVALID_PARAMS" and "{when}" in e.message


def planned_request(params, at: datetime = datetime(2020, 1, 1, 9, 5, 3, tzinfo=UTC)) -> Request:
    # a child's own run id differs from the plan's: the plan's is what main filled in
    return Request("child-run", "dl.get", params, planned=Planned("R0", at))


def test_planned_dir_and_name_fill_as_main_planned_them():
    named = FileTarget(to_scope="pub", to_dir="x/{run_id}/{date}", to_name="{run_id}_{name}")
    request = planned_request(named)
    assert planned_dir(named, request) == "x/R0/2020-01-01"
    assert planned_name(named, request, "a.csv") == "R0_a.csv"


def test_planned_name_defaults_to_the_source_name_made_safe():
    request = planned_request(FileTarget(to_scope="pub"))
    assert planned_name(request.params, request, "dir/a:b.csv") == "a_b.csv"


def test_planned_name_makes_safe_only_what_comes_from_the_source():
    named = FileTarget(to_scope="pub", to_name="{stem}_{run_id}{ext}")
    assert planned_name(named, planned_request(named), "in/a:b.csv") == "a_b_R0.csv"


@pytest.mark.parametrize("to_name", ["../{stem}.csv", "{stem}:{ext}", "CON.csv", "a.csv."])
def test_planned_name_never_rewrites_the_callers_own_name(to_name):
    """The plan refuses such a name (`check_name_template`); one that reaches a runtime
    anyway is refused there too, never written under another name."""
    named = FileTarget(to_scope="pub", to_name=to_name)
    e = refused(lambda: planned_name(named, planned_request(named), "a.csv"))
    assert e.code in ("INVALID_PARAMS", "INVALID_NAME")


def test_planned_path_joins_the_folder_and_the_name_with_one_slash():
    def path(to_dir: str, source: str = "a.csv", **more) -> str:
        params = FileTarget(to_scope="pub", to_dir=to_dir, **more)
        return planned_path(params, planned_request(params), source)

    assert path("") == "a.csv"  # no folder: a relative path, never "/a.csv"
    assert path("in/{date}") == "in/2020-01-01/a.csv"
    assert path("in", "../../x.csv") == "in/x.csv"  # a source's name: its last segment
    assert path("", to_name="{stem}_{run_id}{ext}") == "a_R0.csv"


def test_target_name_is_the_name_a_planned_call_gives_the_file():
    """What a plan compares (two files of one name, one there already) is what the job
    writes: one rule, filled with the plan's run id and time."""
    named = FileTarget(to_scope="pub", to_dir="x", to_name="{run_id}_{stem}{ext}")
    request = planned_request(named)
    at = datetime(2020, 1, 1, 9, 5, 3, tzinfo=UTC)
    for source in ("a.csv", "in/a:b.csv"):
        assert target_name(named, source, run_id="R0", now=at) == planned_name(
            named, request, source
        )
    assert target_name(FileTarget(to_scope="pub"), "d/a:b.csv", run_id="R0", now=at) == "a_b.csv"


def test_a_staging_file_is_a_writable_name_in_the_calls_temp_scope(tmp_path):
    planned = Planned("R0", NOW, str(tmp_path))
    request = Request("R1", "dl.get", FileTarget(to_scope="pub"), planned=planned)
    staged = staging_file(request, "out-0-a:b.csv")
    assert staged.writable and staged.relative == "out-0-a_b.csv"  # a name made safe
    unplanned = Request("R1", "dl.get", FileTarget(to_scope="pub"))
    e = refused(lambda: staging_file(unplanned, "x.csv"))
    assert (e.code, e.category) == ("NOT_PLANNED", ErrorCategory.INTERNAL)


def test_filling_a_name_outside_a_planned_call_is_not_planned():
    request = Request("R1", "dl.get", FileTarget(to_scope="pub", to_dir="in/{date}"))
    for fill in (
        lambda: planned_dir(request.params, request),
        lambda: planned_name(request.params, request, "a.csv"),
        lambda: planned_path(request.params, request, "a.csv"),
    ):
        e = refused(fill)
        assert (e.code, e.category) == ("NOT_PLANNED", ErrorCategory.INTERNAL)
        assert "inline_session" in e.hint


# -- folders a grant can match ------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["..", "a/../b", "/abs", "a\\..", "C:/x", "C:\\x", "../x", "C:x"])
def test_a_folder_no_grant_can_match_is_invalid_params(bad):
    e = refused(lambda: check_folder(bad, "to_dir"))
    assert e.code == "INVALID_PARAMS" and "to_dir" in e.message and "orders/2026" in e.hint


NFD_LONG = unicodedata.normalize("NFD", "\u00e9" * 100)  # 300 bytes, 200 once composed
NFC_TOO_LONG = unicodedata.normalize("NFD", "\u00e9" * 128)  # 256 bytes even composed


@pytest.mark.parametrize(
    "bad", ["con/x", "orders/nul.d", "a<b", "a/b?", "a./b", "x/ ", "ab:c", NFC_TOO_LONG]
)
def test_a_folder_name_safe_name_would_change_is_invalid_name(bad):
    e = refused(lambda: check_folder(bad, "to_dir"))
    assert e.code == "INVALID_NAME" and "folder" in e.message
    assert "to_name" not in e.hint and "to_dir='orders/2026'" in e.hint


@pytest.mark.parametrize(
    "good", ["", "orders", "orders/2026-12-07", "a b/c-d.e", "a\\b", "./a//b/", NFD_LONG]
)
def test_a_plain_folder_passes(good):
    """Read as storage reads a path in a scope (`relative_parts`): `\\` separates names too,
    and each name is composed (NFC) before its length counts."""
    check_folder(good, "to_dir")


def test_a_folder_that_is_not_text_is_invalid_params():
    e = refused(lambda: check_folder(3, "path_under"))
    assert e.code == "INVALID_PARAMS" and "path_under is not text" in e.message


# -- the files of a call's report ---------------------------------------------------------------


def write(
    rel: str,
    *,
    scope="raw",
    action="written",
    staged: str | None = None,
    source_name: str | None = None,
):
    """A storage.write_file effect as main applied it: its params and its report."""
    params = {"scope": scope, "path": rel, "staged": staged, "source_name": source_name}
    report = {
        "path": f"/files/{scope}/{rel}",
        "scope": scope,
        "rel_path": rel,
        "size": 5,
        "sha256": "ab" * 32,
        "action": action,
        "dry_run": False,
    }
    return params, report


def test_download_report_is_one_row_per_file_in_order():
    rows = download_report(
        [
            write(
                "orders/2026-12-07/b_c.csv",
                staged=str(Path("/temp/scopes/t1/b_c.csv")),
                source_name="b:c.csv",
            ),
            write("b.csv", action="overwritten"),
            write("c.csv", action="skipped"),
        ]
    )
    assert rows == [
        {
            "source": "b:c.csv",  # where it came from, not the name it was staged under
            "to_scope": "raw",
            "to_dir": "orders/2026-12-07",
            "to_name": "b_c.csv",
            "size": 5,
            "sha256": "ab" * 32,
            "action": "written",
        },
        {
            "source": None,
            "to_scope": "raw",
            "to_dir": "",
            "to_name": "b.csv",
            "size": 5,
            "sha256": "ab" * 32,
            "action": "overwritten",
        },
        {**rows[1], "to_name": "c.csv", "action": "skipped"},
    ]
    assert download_report([]) == []


def test_a_staged_file_with_no_source_name_has_no_source():
    (row,) = download_report([write("a.csv", staged=str(Path("/temp/scopes/t1/a.csv")))])
    assert row["source"] is None


def test_if_exists_is_one_rule_from_toft_dispatch():
    assert typing.get_args(IfExists) == ("fail", "overwrite", "skip")
    (target,) = [f for f in dataclasses.fields(FileTarget) if f.name == "if_exists"]
    assert dict(target.metadata) == IF_EXISTS_FIELD


def test_a_malformed_write_report_is_a_hinted_error():
    params, report = write("a.csv")
    del report["sha256"], report["action"]
    e = refused(lambda: download_report([(params, report)]))
    assert (e.code, e.category) == ("BAD_EFFECT_REPORT", ErrorCategory.INTERNAL)
    assert "sha256" in e.message and "action" in e.message


# -- DIR/NAME ------------------------------------------------------------------------------------


def test_dir_name_splits_at_the_last_slash():
    assert split_dir_name("2026/12/orders.csv") == ("2026/12", "orders.csv")
    assert split_dir_name("orders.csv") == ("", "orders.csv")
