"""files.write to Excel, in main (`types/excel/writer.py`, ADR 0006): what openpyxl, and
toft's own reader, read back; text that looks like a formula stays text; what Excel can't keep
exactly is refused, never rounded."""

from __future__ import annotations

import datetime as dt
import errno
import io
import os
import tempfile
import zipfile
from decimal import Decimal
from pathlib import Path

import openpyxl
import pyarrow as pa
import pytest
from openpyxl.utils.datetime import to_excel

from toft.dispatch.files import ExcelOptions
from toft.testing import refused_imports
from toft_files.types.excel.writer import sheet_format

from .files_helpers import error, fetch, folder, never_shown, ok


@pytest.fixture
def work(s):
    ok(s.dispatch("storage.create", scope="work"))
    return folder(s, "work")


def write(s, table, name="a.xlsx", **params):
    return s.dispatch("files.write", table, to_scope="work", to_name=name, format="xlsx", **params)


def one(column: pa.Array) -> pa.Table:
    return pa.table({"c": column})


def test_a_workbook_reads_back_as_the_table(s, work):
    table = pa.table(
        {
            "id": [1, 2, None],
            "amount": pa.array([0.1 + 0.2, None, 1e300]),
            "paid": [True, None, False],
            "on": pa.array([dt.date(2026, 1, 2), None, dt.date(1900, 1, 1)]),
            "at": pa.array(
                [dt.datetime(2026, 1, 2, 3, 4, 5, 6_000), None, dt.datetime(1900, 2, 28, 12)],
                pa.timestamp("us"),
            ),
            "open": pa.array([dt.time(23, 59, 59), None, dt.time(0)], pa.time64("us")),
            "took": pa.array([dt.timedelta(hours=30), None, dt.timedelta(0)], pa.duration("us")),
            "name": [' é <b> & "c"\n', None, "007"],
        }
    )
    got = ok(write(s, table, excel={"sheet": "Orders & more"})).report
    assert got["format"] == "xlsx" and got["rows"] == 3 and got["action"] == "written"
    book = openpyxl.load_workbook(work / "a.xlsx")
    assert book.sheetnames == ["Orders & more"]
    page = book.active
    assert [c.value for c in page[1]] == table.schema.names
    assert page["D2"].number_format == "yyyy-mm-dd" and page["G2"].number_format == "[h]:mm:ss"
    back = ok(fetch(s, "a.xlsx", scope="work")).value
    assert back.cast(table.schema).equals(table)


def test_the_first_sheet_is_sheet1_by_default(s, work):
    ok(write(s, one(pa.array([1]))))
    assert openpyxl.load_workbook(work / "a.xlsx").sheetnames == ["Sheet1"]


@pytest.mark.parametrize(
    "text",
    ["=1+1", '=HYPERLINK("http://x")', "+1", "-1", "@SUM(A1)", "\t=1", "#N/A", "TRUE", "1", ""],
)
def test_text_that_looks_like_a_formula_stays_text(s, work, text):
    ok(write(s, pa.table({"=2+2": [text]})))
    with zipfile.ZipFile(work / "a.xlsx") as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    assert "<f" not in sheet and sheet.count('t="inlineStr"') == 2
    page = openpyxl.load_workbook(work / "a.xlsx").active
    assert page["A1"].value == "=2+2" and page["A1"].data_type == "s"
    assert page["A2"].data_type == "s" and (page["A2"].value or "") == text
    assert ok(fetch(s, "a.xlsx", scope="work")).value.to_pylist() == [{"=2+2": text}]


def test_text_excel_would_read_as_an_escape_is_escaped(work, s):
    """Excel reads `_x000D_` in a cell as a carriage return: the text itself is written with
    its `_` escaped, as Excel writes it."""
    ok(write(s, one(pa.array(["_x000D_", "a_x1_"]))))
    with zipfile.ZipFile(work / "a.xlsx") as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    assert "_x005F_x000D_" in sheet and "a_x1_" in sheet


def test_text_that_looks_like_an_escape_reads_back_as_it_was(work, s):
    texts = ["_x000D_", "a_x0041_b", "_x005F_x000D_", "_x005F_", "__x0041__", "a_x1_", "a\rb"]
    ok(write(s, pa.table({"_x000D_": texts})))
    assert ok(fetch(s, "a.xlsx", scope="work")).value.to_pydict() == {"_x000D_": texts}


@pytest.mark.parametrize(
    ("value", "kept"),
    [
        (dt.datetime(9999, 12, 31, 23, 59, 59, 999999), 999_000),
        (dt.datetime(2026, 12, 31, 23, 59, 59, 999999), 999_000),
        (dt.datetime(2026, 12, 31, 23, 59, 59, 999500), 999_000),
        (dt.datetime(2026, 1, 1, 12, 0, 0, 600), 0),
        (dt.datetime(1900, 2, 28, 23, 59, 59, 999999), 999_000),  # the day before Excel's 29th
        (dt.datetime(1960, 5, 5, 23, 59, 59, 999999), 999_000),  # before 1970: a count below 0
        (dt.time(23, 59, 59, 999999), 999_000),
        (dt.time(0, 0, 0, 999), 0),
    ],
)
def test_a_time_is_cut_to_the_millisecond_excel_keeps(s, work, value, kept):
    """Never rounded up: 23:59:59.999999 would be the next day, and the last day of 9999 no
    date of Excel's. The run says which columns lost digits, and in how many values."""
    whole = value.replace(microsecond=0)
    res = ok(write(s, pa.table({"id": [1, 2, 3], "at": [value, None, whole]})))
    back = ok(fetch(s, "a.xlsx", scope="work")).value.column("at").to_pylist()
    assert back == [value.replace(microsecond=kept), None, whole]
    (w,) = res.warnings
    assert w.code == "EXCEL_TIMES_CUT" and "Parquet" in w.hint
    assert w.message == (
        "Excel keeps a time to the millisecond, and finer digits were cut in `at` (1 value)"
    )


def test_each_column_that_lost_digits_is_counted(s, work):
    fine = dt.datetime(2026, 1, 1, 0, 0, 0, 1)
    table = pa.table({
        "at": pa.array([fine, fine, None], pa.timestamp("us")),
        "ns": pa.array([1_000_000, 1_000_001, 999_999], pa.timestamp("ns")),
        "took": pa.array([-1_500, 1_500, 2_000], pa.duration("us")),
        "whole": pa.array([1, 2, 3], pa.timestamp("ms")),
    })  # fmt: skip
    (w,) = ok(write(s, table)).warnings
    assert w.message.endswith("cut in `at` (2 values), `ns` (2 values), `took` (2 values)")
    back = ok(fetch(s, "a.xlsx", scope="work")).value.column("took").to_pylist()
    assert back == [dt.timedelta(milliseconds=ms) for ms in (-1, 1, 2)]
    assert not ok(write(s, table.select(["whole"]), "b.xlsx")).warnings


@pytest.mark.parametrize(
    "value",
    [
        pa.array([2**53 - 1]),
        pa.array([Decimal("1234567890.12")], pa.decimal128(38, 2)),
        pa.array([0.1], pa.float32()),
        pa.array(["a"]).dictionary_encode(),
        pa.array(["a"], pa.string_view()),
        pa.array(["x" * 32_767]),
        pa.nulls(1),
    ],
)
def test_values_excel_keeps_are_written(s, work, value):
    assert ok(write(s, one(value))).report["rows"] == 1


@pytest.mark.parametrize(
    ("value", "why"),
    [
        (pa.array([2**60 + 1]), "digits"),
        (pa.array([Decimal("12345678901234567.89")], pa.decimal128(38, 2)), "digits"),
        (pa.array([float("nan")]), "NaN"),
        (pa.array([float("-inf")]), "infinity"),
        (pa.array([dt.date(1899, 12, 31)]), "1900"),
        (pa.array([dt.datetime(1066, 10, 14)], pa.timestamp("s")), "1900"),
        (pa.array(["hunter2" + "x" * 32_767]), "32,767"),
        (pa.array(["hunter2" + "\U0001f600" * 16_384]), "32,767"),  # two of Excel's characters each
        (pa.array(["hunter2\x0b"]), "control character"),
    ],
)
def test_a_value_excel_cannot_keep_is_refused_not_changed(s, work, value, why):
    res = write(s, one(value))
    e = error(res)
    assert e.code == "VALUE_NOT_WRITABLE" and "`c`" in e.message and why in e.message
    never_shown(s, res, "hunter2")
    assert list(work.iterdir()) == []


@pytest.mark.parametrize(
    "type_",
    [
        pa.list_(pa.int64()),
        pa.struct([("x", pa.int64())]),
        pa.timestamp("us", "UTC"),
        pa.month_day_nano_interval(),
        pa.binary(),
    ],
)
def test_a_type_a_cell_cannot_hold_is_named(s, work, type_):
    table = pa.table({"id": [1], "bad": pa.nulls(1, type_)})
    e = error(write(s, table))
    assert e.code == "TYPE_NOT_WRITABLE" and "`bad`" in e.message and "`id`" not in e.message


def test_a_column_name_a_cell_cannot_hold_is_refused(s, work):
    e = error(write(s, pa.table({"ok": [1], "bad\x01": [2]})))
    assert e.code == "COLUMN_NAME_NOT_WRITABLE" and "column 2" in e.message


def test_a_table_larger_than_a_sheet_is_refused_before_a_row_is_written(s, work):
    rows = pa.table({"id": pa.nulls(1_048_576, pa.int8())})
    for dry_run in (True, False):
        e = error(write(s, rows, dry_run=dry_run))
        assert e.code == "TOO_MANY_ROWS" and "1,048,575" in e.message and "Parquet" in e.hint
    e = error(write(s, pa.table({f"c{i}": [1] for i in range(16_385)})))
    assert e.code == "TOO_MANY_COLUMNS" and "16,384" in e.message
    # a stream can't say how many it has: refused as the batch past the last row comes
    batches = pa.RecordBatchReader.from_batches(rows.schema, iter(rows.to_batches()))
    assert error(write(s, batches)).code == "TOO_MANY_ROWS"
    assert list(work.iterdir()) == []


def test_the_widest_sheet_reads_back(s, work):
    names = [f"c{i}" for i in range(16_384)]
    ok(write(s, pa.table({n: [i] for i, n in enumerate(names)})))
    page = openpyxl.load_workbook(work / "a.xlsx").active
    assert page["XFD1"].value == "c16383" and page["XFD2"].value == 16_383


def test_days_are_counted_as_openpyxl_counts_them(tmp_path):
    """Excel's 1900 has a 29 February that never was."""
    days = [dt.datetime(1900, 1, 1), dt.datetime(1900, 2, 28), dt.datetime(1900, 3, 1),
            dt.datetime(2026, 12, 22, 6), dt.datetime(9999, 12, 31, 23, 59, 59)]  # fmt: skip
    path = tmp_path / "days.xlsx"
    with path.open("wb") as sink:
        sheet_format(ExcelOptions()).write(
            iter([pa.record_batch({"at": pa.array(days, pa.timestamp("us"))})]), sink
        )
    with zipfile.ZipFile(path) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    serials = [float(part.split("</v>")[0]) for part in sheet.split("<v>")[1:]]
    assert serials == [to_excel(day) for day in days]


def test_no_row_is_ever_in_the_systems_temp_folder(s, work, monkeypatch, tmp_path):
    """openpyxl's own streaming keeps a sheet's rows in a file of the system's temp folder,
    outside TOFT_HOME, until the last one came: that folder is empty at every batch."""
    system = tmp_path / "system"
    system.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(system))
    held: list[list[Path]] = []

    def batches():
        for _ in range(3):
            held.append(list(system.iterdir()))
            yield pa.record_batch({"note": ["hunter2"] * 20_000})
        held.append(list(system.iterdir()))

    schema = pa.schema({"note": pa.string()})
    ok(write(s, pa.RecordBatchReader.from_batches(schema, batches())))
    assert held == [[]] * 4 and list(system.iterdir()) == []


def test_a_disk_full_at_the_header_leaves_no_zip_open(monkeypatch):
    """The workbook's zip is closed as its first row fails, not when it is collected, which
    would write to a file closed long before."""
    made: list[zipfile.ZipFile] = []

    class Zip(zipfile.ZipFile):
        def __init__(self, *args, **kw) -> None:
            super().__init__(*args, **kw)
            made.append(self)

    class Full(io.BytesIO):
        def write(self, data) -> int:
            if b"xl/worksheets/sheet1.xml" in self.getvalue():
                raise OSError(errno.ENOSPC, "No space left on device")
            return super().write(data)

    monkeypatch.setattr(zipfile, "ZipFile", Zip)
    wide = pa.schema([(os.urandom(40).hex(), pa.int64()) for _ in range(5_000)])
    with pytest.raises(OSError) as raised:
        sheet_format(ExcelOptions()).open(Full(), wide)
    assert raised.value.errno == errno.ENOSPC
    assert made and [z.fp for z in made] == [None] * len(made)


def test_without_openpyxl_the_hint_says_how_to_get_it(s, work):
    with refused_imports({"openpyxl"}):
        e = error(write(s, one(pa.array([1]))))
    assert e.code == "NOT_INSTALLED" and "`main`" in e.hint
    assert ok(s.dispatch("files.write", one(pa.array([1])), to_scope="work", to_name="a.parquet"))
