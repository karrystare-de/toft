"""A table as an Excel workbook of one sheet: `files.write`'s xlsx (openpyxl, imported where it
is used; it runs in main: ADR 0006).

openpyxl makes the workbook: its parts, its styles and its sheet's name. The rows are written
here, straight into the sheet's part of the zip, because openpyxl's own way to stream them
keeps them in a file of the system's temp folder, outside TOFT_HOME, and rounds a number to 16
digits.

The header is row 1. Text is text: a cell that starts with `=`, `+`, `-` or `@` is an inline
string, never a formula. A number Excel can't keep every digit of, a NaN, a date outside 1900
to 9999, a text over 32,767 characters or a control character is VALUE_NOT_WRITABLE, never
rounded or cut; a time zone, a list or a struct is TYPE_NOT_WRITABLE. A null is an empty cell.
Excel keeps a time to the millisecond: finer digits are cut, never rounded up (the last
microsecond of a day would be the next one), and an EXCEL_TIMES_CUT warning counts them.
"""

from __future__ import annotations

import contextlib
import io
import zipfile
from collections.abc import Iterable
from decimal import Decimal
from typing import IO, TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.files import MAX_COLUMN, MAX_ROW, SHEET_NAME, ExcelOptions
from toft.dispatch.row_files import (
    RowFormat,
    TextRowWriter,
    ValueRefused,
    some,
    texts_of,
    xml_texts,
)
from toft_files.reading import Warn
from toft_files.types.excel.cells import escaped

if TYPE_CHECKING:
    import pyarrow as pa

SHEET = "xl/worksheets/sheet1.xml"  # the sheet's part, where openpyxl puts it
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
MAX_TEXT = 32_767  # a cell's characters, as UTF-16 counts them
EPOCH = 25_569  # 1970-01-01 as Excel counts days
FIRST, LAST = 1, 2_958_466  # 1900-01-01, and the day after 9999-12-31
LEAP = 61  # 1900-03-01: Excel counts a 29 February 1900 before it, which never was
MS_PER_DAY = 86_400_000
# a count of each unit in milliseconds: times the first, whole after it is divided by the second
IN_MS = {"s": (1_000, 1), "ms": (1, 1), "us": (1, 1_000), "ns": (1, 1_000_000)}
# the number format that shows a serial number as what it is, by kind of column
FORMATS = {
    "date": "yyyy-mm-dd",
    "timestamp": "yyyy-mm-dd hh:mm:ss",
    "time": "hh:mm:ss",
    "duration": "[h]:mm:ss",
}


def sheet_format(options: ExcelOptions, warn: Warn = lambda issue: None) -> RowFormat:
    """xlsx with its options: a sheet named `options.sheet`. `warn` is told, once the rows are
    written, of what was cut (EXCEL_TIMES_CUT)."""
    name = str(options.sheet or SHEET_NAME)
    return RowFormat(
        "xlsx", lambda sink, schema: _SheetWriter(sink, schema, name, warn), rows=MAX_ROW - 1
    )


class _SheetWriter(TextRowWriter):
    """The workbook's zip, open at its sheet: a column's text is a cell from its style on
    (` s="1"><v>46000</v></c>`), "" for a null, and a row puts each cell's place before it."""

    fmt = "xlsx"

    def __init__(self, sink: IO[bytes], schema: pa.Schema, sheet: str, warn: Warn) -> None:
        _refuse_wide(schema)
        self._warn = warn
        self._cut: dict[str, int] = {}  # the values of each column that lost digits
        self._styles = dict.fromkeys(FORMATS, 0)
        super().__init__(sink, schema)  # refuses a type a cell can't hold
        header = _header(schema.names)
        parts, self._styles = _workbook(sheet)
        self._letters = [_letters(i) for i in range(1, len(schema) + 1)]
        self._row = 1
        with contextlib.ExitStack() as opened:  # on a full disk closed now, not when collected
            book = opened.enter_context(zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED))
            for name, data in parts.items():
                book.writestr(name, data)
            self.sink = opened.enter_context(book.open(SHEET, "w", force_zip64=True))
            self.sink.write(
                b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                + f'<worksheet xmlns="{NS}"><sheetData>'.encode()
            )
            self.sink.write(self.rows_text([tuple(header)]).encode("utf-8"))
            self._opened = opened.pop_all()

    def column_texts(self, column: pa.Array, name: str) -> list[str]:
        """Each value of `column` as a cell's XML after its place; "" for a null."""
        import pyarrow as pa

        t, type_ = pa.types, column.type
        if isinstance(type_, pa.BaseExtensionType):
            return self.column_texts(column.storage, name)
        if t.is_dictionary(type_):
            return self.column_texts(column.dictionary_decode(), name)
        if t.is_boolean(type_):
            return ["" if v is None else f' t="b"><v>{v:d}</v></c>' for v in column.to_pylist()]
        if t.is_date(type_):
            days = column.cast(pa.date32()).cast(pa.int32()).to_pylist()
            counts = [None if day is None else day * MS_PER_DAY for day in days]
            return _serials(counts, self._styles["date"], dated=True)
        if t.is_timestamp(type_):
            if type_.tz is not None:
                raise pa.ArrowNotImplementedError("Excel has no time zones")
            return _serials(self._milliseconds(column, name), self._styles["timestamp"], dated=True)
        if t.is_time(type_):
            return _serials(self._milliseconds(column, name), self._styles["time"])
        if t.is_duration(type_):
            return _serials(self._milliseconds(column, name), self._styles["duration"])
        texts = texts_of(column)
        if t.is_integer(type_) or t.is_decimal(type_) or t.is_floating(type_):
            return ["" if v is None else f"><v>{_number(v)}</v></c>" for v in texts]
        return _text_cells(texts)

    def _milliseconds(self, column: pa.Array, name: str) -> list[int | None]:
        """The times of `column` in milliseconds, finer digits cut and counted under `name`: a
        time of day or a timestamp to the one it is in, a duration towards none."""
        import pyarrow as pa

        whole = pa.int32() if pa.types.is_time32(column.type) else pa.int64()
        times, parts = IN_MS[column.type.unit]
        towards_zero = pa.types.is_duration(column.type)
        counts: list[int | None] = []
        cut = 0
        for count in column.cast(whole).to_pylist():
            if count is None:
                counts.append(None)
                continue
            ms, rest = divmod(count * times, parts)
            if rest:
                cut += 1
                ms += towards_zero and count < 0
            counts.append(ms)
        if cut:
            self._cut[name] = self._cut.get(name, 0) + cut
        return counts

    def rows_text(self, rows: Iterable[tuple[str, ...]]) -> str:
        lines = []
        for row in rows:
            n = self._row
            cells = zip(self._letters, row, strict=True)
            lines.append(
                f'<row r="{n}">'
                + "".join([f'<c r="{letter}{n}"{cell}' for letter, cell in cells if cell])
                + "</row>"
            )
            self._row += 1
        return "".join(lines)

    def close(self) -> None:
        with self._opened:
            self.sink.write(b"</sheetData></worksheet>")
        if self._cut:
            cut = [f"`{n}` ({c:,} value{'s' if c > 1 else ''})" for n, c in self._cut.items()]
            self._warn(
                Issue(
                    "EXCEL_TIMES_CUT",
                    "Excel keeps a time to the millisecond, and finer digits were cut in "
                    f"{some(cut)}",
                    "Write the table as Parquet to keep every digit.",
                )
            )


def _workbook(sheet: str) -> tuple[dict[str, bytes], dict[str, int]]:
    """Every part of an empty workbook but its sheet, and the style of each kind of FORMATS."""
    try:
        import openpyxl
    except ModuleNotFoundError as exc:
        if exc.name != "openpyxl":
            raise
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "NOT_INSTALLED",
            "openpyxl is not installed, so no Excel file can be written",
            "Main gets it with the `main` extra: uv sync --extra main (in a checkout: "
            "uv sync --all-packages --all-extras).",
        ) from None
    book = openpyxl.Workbook()
    page = book.active
    page.title = sheet
    styles = {}
    for row, (kind, number_format) in enumerate(FORMATS.items(), 1):
        cell = page.cell(row=row, column=1, value=0)
        cell.number_format = number_format
        styles[kind] = cell.style_id
    made = io.BytesIO()
    book.save(made)
    with zipfile.ZipFile(made) as z:
        return {name: z.read(name) for name in z.namelist() if name != SHEET}, styles


def _refuse_wide(schema: pa.Schema) -> None:
    if len(schema) > MAX_COLUMN:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "TOO_MANY_COLUMNS",
            f"an Excel sheet holds {MAX_COLUMN:,} columns, and there are {len(schema):,}",
            "Write it as Parquet, or fewer columns (table.select([...])).",
        )


def _header(names: list[str]) -> list[str]:
    """Row 1: the columns' names, each a text cell."""
    bad = []
    cells: list[str] = []
    for i, name in enumerate(names, 1):
        try:
            cells += _text_cells([name])
        except ValueRefused:
            bad.append(f"column {i}")
    if bad:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "COLUMN_NAME_NOT_WRITABLE",
            f"the name of {some(bad)} holds a control character, or is longer than a cell",
            "Rename it before writing (table.rename_columns([...])).",
        )
    return cells


def _text_cells(texts: list[str | None]) -> list[str]:
    for v in texts:
        if v is not None and len(v) > MAX_TEXT // 2 and len(v.encode("utf-16-le")) // 2 > MAX_TEXT:
            raise ValueRefused(f"a text longer than the {MAX_TEXT:,} characters a cell holds")
    return [
        "" if v is None else f' t="inlineStr"><is><t xml:space="preserve">{escaped(v)}</t></is></c>'
        for v in xml_texts(texts)
    ]


def _number(text: str) -> str:
    """`text`, a number, when the double Excel keeps it as gives every digit back."""
    if text in ("nan", "-nan", "inf", "-inf"):
        raise ValueRefused("NaN or an infinity, and Excel has no number for it")
    if len(text) > 15 and Decimal(repr(float(text))) != Decimal(text):
        raise ValueRefused("a number with more digits than Excel keeps")
    return text


def _serials(counts: list[int | None], style: int, *, dated: bool = False) -> list[str]:
    """Milliseconds as Excel's days: since 1900 for a date or a timestamp (`dated`), else how
    long."""
    cells = []
    for count in counts:
        if count is None:
            cells.append("")
            continue
        whole, rest = divmod(count, MS_PER_DAY)
        if dated:
            whole += EPOCH - (whole + EPOCH < LEAP)
            if not FIRST <= whole < LAST:
                raise ValueRefused(
                    "a date outside 1900-01-01 to 9999-12-31, Excel's first and last"
                )
        serial = whole + rest / MS_PER_DAY if rest else whole
        cells.append(f' s="{style}"><v>{serial!r}</v></c>')
    return cells


def _letters(column: int) -> str:
    """Column 1 is A, 27 AA."""
    letters = ""
    while column:
        column, rest = divmod(column - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


__all__: list[Any] = ["sheet_format"]
