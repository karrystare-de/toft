"""How every operation names the files it reads and writes.

`FileSource` says where a file is read from (a scope, a folder in it and a name or pattern, or
a path outside toft) and how it is parsed; `FileTarget` says where files are written (a scope,
a folder and a name, and what `if_exists` does). A module mixes them into its own params. The
format option blocks are frozen configs passed per call (`csv={...}`). Names that come from a
source are made safe with `safe_name`; a caller's own `to_name` is refused, never rewritten
(`check_name_template`). `to_dir` / `to_name` may use `{date}`-style placeholders
(`fill_dir_template`, `fill_name_template`).

The planner's file helpers (`Planner.resolve_source`, `stage` and `download_targets`) use
what is here: `check_folder` (the one folder rule, `path_under`'s too), `check_name_template`
and the templates.
`download_report` builds
the `files` rows main adds to a call's report when it applies `storage.write_file` effects
(`apply_result`). Paths inside a scope are text with `/` between names, on every system:
storage resolves each one to a `ScopedPath`.

In the runtime, `planned_dir`, `planned_name` and `planned_path` fill `to_dir` and `to_name`
exactly as main planned them: with the plan's run id and time (`Request.planned`), never the
runtime's clock (`target_name` is the rule, for a plan too). A call stages each file it
writes in its temp scope (`staging_file`) before storage moves it into place;
`toft.dispatch.row_files` writes record batches into one, with the option block
`options_for_writing` gives.
"""

from __future__ import annotations

import codecs
import dataclasses
import errno
import re
import string
import sys
import unicodedata
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from typing import IO, TYPE_CHECKING, Any, Literal, Protocol, get_args

from toft.core.classification import Classification
from toft.core.config import Config, field_default
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.names import (
    FORBIDDEN,
    MAX_NAME_BYTES,
    RESERVED_TEXT,
    WINDOWS_NAME_RULE,
    name_problem,
)
from toft.core.params import Params, day_of_call
from toft.core.paths import (
    LONG_PATHS_HINT,
    WIN_ACCESS_DENIED,
    folder_closed,
    held_open,
    is_full,
    is_within,
    path_too_long,
    plain_spelling,
)
from toft.core.scoped_paths import OutsidePath, ScopedPath, relative_parts, scope_path
from toft.core.tenant import toft_home
from toft.dispatch.values import temp_scope

if TYPE_CHECKING:
    from toft.dispatch.handler import Planned, Request

FileFormat = Literal["csv", "json", "jsonl", "parquet", "xlsx", "xml"]
# what a write does with a file that is there: storage.write_file's rule, which every
# FileTarget write carries to it
IfExists = Literal["fail", "overwrite", "skip"]
IF_EXISTS_FIELD = {
    "help": "What to do with a file that is there: fail (the default), overwrite or skip.",
    "was": {"--overwrite": "--if-exists overwrite"},
    "asks_first": {
        "overwrite": "A file that is already there is replaced, and toft keeps no copy of it."
    },
}

_EXTENSIONS: dict[str, FileFormat] = {
    ".csv": "csv",
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".parquet": "parquet",
    ".xlsx": "xlsx",
    ".xlsm": "xlsx",  # a workbook with macros: read as data, its macros never run
    ".xml": "xml",
}
_BLOCK_FORMATS: dict[str, tuple[str, ...]] = {  # option block -> the formats it applies to
    "csv": ("csv",),
    "excel": ("xlsx",),
    "json": ("json", "jsonl"),
    "xml": ("xml",),
}
_BLOCK_OF = {f: block for block, formats in _BLOCK_FORMATS.items() for f in formats}
_NOT_UTF8 = re.compile("[\udc80-\udcff]")
# characters nobody sees that turn the text after them around: with one, `gnp.exe` shows as
# `exe.png`. What joins or parts letters (U+200C, U+200D) is spelling, and stays
_TURNS_TEXT = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
_WILDCARDS = frozenset("*?[")
# a source's name and its parts, as `check_name_template` stands in for them while planning
_SOURCE_STAND_IN = "x.y"
FOLDER_EXAMPLE = "orders/2026"
# the codecs Parquet writes with ("none": uncompressed)
PARQUET_CODECS = ("none", "snappy", "gzip", "brotli", "lz4", "zstd")
# whether one file name is another in another case: Windows' and macOS's file systems
NAMES_FOLD_CASE = sys.platform in ("win32", "darwin")


def _invalid(message: str, hint: str, code: str = "INVALID_PARAMS") -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


# -- Arrow type names (XmlOptions.types) ------------------------------------------------------

# the type names a hint suggests: the common ones, in the form `arrow_type` reads
TYPE_NAMES = (
    "string",
    "int64",
    "int32",
    "double",
    "float",
    "bool",
    "date32",
    "time64[us]",
    "timestamp[us]",
    "timestamp[us, tz=UTC]",
    "decimal128(38, 2)",
    "binary",
)
_DECIMAL = re.compile(r"^decimal128\((\d+),\s*(\d+)\)$")
_TIMESTAMP = re.compile(r"^timestamp\[(s|ms|us|ns)(?:,\s*tz=([\w/+:-]+))?\]$")
_OFFSET = re.compile(r"^[+-]\d{2}:\d{2}$")


def arrow_type(text: str) -> Any:
    """The `pyarrow.DataType` a type name stands for: an alias (`string`, `int64`, `double`,
    `bool`, `date32`, `time64[us]`), `decimal128(p, s)`, or `timestamp[unit]` with an optional
    `, tz=ZONE` (`UTC`, `+02:00` or an IANA name). INVALID_PARAMS, with a close name, for any
    other text. pyarrow is imported here, when a type is read: main's CLI starts without it."""
    import pyarrow as pa

    name = text.strip()
    if match := _DECIMAL.match(name):
        precision, scale = int(match[1]), int(match[2])
        if 1 <= precision <= 38 and scale <= precision:
            return pa.decimal128(precision, scale)
        raise _bad_type(text, "decimal128(38, 2)", "precision is 1 to 38, and scale at most it")
    if match := _TIMESTAMP.match(name):
        zone = match[2]
        if zone is not None and not _known_zone(zone):
            raise _bad_type(text, "timestamp[us, tz=UTC]", f"{zone!r} is not a time zone")
        return pa.timestamp(match[1], tz=zone)
    try:
        return pa.type_for_alias(name)
    except (ValueError, KeyError):
        raise _bad_type(text) from None


def _known_zone(zone: str) -> bool:
    import zoneinfo

    if zone == "UTC" or _OFFSET.match(zone):
        return True
    try:
        zoneinfo.ZoneInfo(zone)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return False
    return True


def _bad_type(text: str, near: str | None = None, why: str = "") -> HandlerError:
    if near is None:
        found = did_you_mean(text.strip(), TYPE_NAMES)
        near = found.split("`")[1] if found else "string"
    return _invalid(
        f"{text!r} is not an Arrow type" + (f": {why}" if why else ""),
        f"Did you mean `{near}`? Type names: {', '.join(TYPE_NAMES)}.",
    )


def _check_types(owner: str, types: Mapping[str, str]) -> None:
    """Every column of a `types` option names a type `arrow_type` reads."""
    for column, text in types.items():
        if not column:
            raise _invalid(
                f"{owner}.types names an empty column",
                "Name each column as the file has it, e.g. types={'amount': 'string'}.",
            )
        try:
            arrow_type(text)
        except HandlerError as exc:
            raise _invalid(
                f"{owner}.types, column `{column}`: {exc.message}", exc.hint or ""
            ) from None


# -- the format option blocks -------------------------------------------------------------------


def _bad_option(message: str, hint: str) -> HandlerError:
    return _invalid(message, hint, "INVALID_CONFIG")


def _refuse_read_only(options: Config, names: tuple[str, ...], instead: str) -> None:
    """INVALID_CONFIG when one of `names`, the options that say how a file is read, is given
    for a file that is written; `instead` says what a written file has."""
    defaults = {f.name: field_default(f) for f in dataclasses.fields(options)}
    given = [n for n in names if getattr(options, n) != defaults[n]]
    if given:
        raise _bad_option(
            f"{type(options).__name__}.{given[0]} says how a file is read, not how one is written",
            f"Drop {', '.join(given)}: {instead}",
        )


@dataclass(frozen=True, kw_only=True)
class CsvOptions(Config):
    """CSV files: one-character `delimiter` and `quote`, whether the first line is a
    `header`, the `encoding` (a Python codec name), the lines to skip before the header, the
    texts read as null (the first is written for one), and `types`: a column's Arrow type
    (`arrow_type`), over the one the reader would take from its values."""

    delimiter: str = ","
    quote: str = '"'
    header: bool = True
    encoding: str = "utf-8"
    skip_rows: int = 0
    null_values: tuple[str, ...] = ("",)
    types: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        for name in ("delimiter", "quote"):
            if len(getattr(self, name)) != 1:
                raise _bad_option(
                    f"CsvOptions.{name} must be one character",
                    f"Set `{name}` to a single character (defaults: delimiter ',' and quote '\"').",
                )
        if self.skip_rows < 0:
            raise _bad_option(
                "CsvOptions.skip_rows must be 0 or more",
                "Set `skip_rows` to the number of lines to skip before the header (0 for none).",
            )
        if not is_text_encoding(self.encoding):
            raise _bad_option(
                "CsvOptions.encoding is not a text encoding Python knows",
                " ".join(
                    part
                    for part in (
                        did_you_mean(self.encoding, text_encodings()),
                        "Use a Python codec name, e.g. utf-8, utf-8-sig (UTF-8 with a BOM), "
                        "utf-16, cp1252 or latin-1.",
                    )
                    if part
                ),
            )
        _check_types("CsvOptions", self.types)

    @property
    def null_text(self) -> str:
        """The text a written null has: the first of `null_values` (an empty field without
        any)."""
        return self.null_values[0] if self.null_values else ""

    def validate_for_writing(self) -> None:
        """INVALID_CONFIG for what a written file can't follow: the options that say how one is
        read (`skip_rows`, `types`), a `quote` other than `"` (Arrow's writer quotes with it
        alone), and a `delimiter` or null text that would break its rows. Only text is
        quoted: a number, a date or a null is written bare, so no character of one can
        separate the fields."""
        _refuse_read_only(
            self,
            ("skip_rows", "types", "quote"),
            "a written CSV file starts with its header, holds the rows' own types and quotes "
            'text with ".',
        )
        if self.delimiter in _IN_A_BARE_FIELD or not self.delimiter.isascii():
            raise _bad_option(
                f"CsvOptions.delimiter {self.delimiter!r} would break the rows of a written file",
                "Use a character no number, date or line end holds: ',' (the default), ';', "
                "'\\t' or '|'.",
            )
        if any(c in self.null_text for c in ('"', "\r", "\n", self.delimiter)):
            raise _bad_option(
                "the first of CsvOptions.null_values, which is written for a null, holds a "
                "quote, a line end or the delimiter",
                "Make it plain text, e.g. null_values=['NA'], or leave it out for an empty field.",
            )


# what a value Arrow's CSV writer does not quote may hold, and what ends a field or a row
_IN_A_BARE_FIELD = frozenset(string.ascii_letters + string.digits + '+-.: "\r\n\0')


def is_text_encoding(name: str) -> bool:
    """Whether `name` is a codec Python decodes bytes into text with: rot13, base64, hex,
    zlib and uu are codecs too, but turn bytes into bytes. bytes.decode refuses those with
    LookupError, as it refuses a name it does not know (an empty input is never decoded, so
    one byte is given; what it says of that byte is no matter)."""
    try:
        b"x".decode(name)
    except LookupError:
        return False
    except UnicodeError:
        return True
    return True


def text_encodings() -> list[str]:
    """The text encodings Python knows, by their codec names (`utf-8`, `cp1252`)."""
    import encodings.aliases

    known = set(encodings.aliases.aliases) | set(encodings.aliases.aliases.values())
    return sorted({codecs.lookup(n).name for n in known if is_text_encoding(n)})


_CELL_RANGE = re.compile(r"^\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)$", re.IGNORECASE)
MAX_COLUMN, MAX_ROW = 16_384, 1_048_576  # XFD, a worksheet's last column; its last row


def cell_range(text: str) -> tuple[int, int, int, int] | None:
    """`B2:F100` as (first column, first row, last column, last row), counted from 1, with
    either corner first (`$` and any case allowed); None when it names no cells of a sheet."""
    match = _CELL_RANGE.match(text.strip())
    if match is None:
        return None
    cols = sorted((column_number(match[1]), column_number(match[3])))
    rows = sorted((int(match[2]), int(match[4])))
    if rows[0] < 1 or cols[1] > MAX_COLUMN or rows[1] > MAX_ROW:
        return None
    return cols[0], rows[0], cols[1], rows[1]


SHEET_NAME = "Sheet1"  # a written workbook's sheet, unless `sheet` names it
_NOT_IN_A_SHEET_NAME = re.compile(r"[:\\/?*\[\]\x00-\x1f\ufffe\uffff]|\A'|'\Z")


def column_number(letters: str) -> int:
    """A column's letters as its number from 1: A is 1, Z 26, AA 27."""
    number = 0
    for letter in letters.upper():
        number = number * 26 + ord(letter) - ord("A") + 1
    return number


@dataclass(frozen=True, kw_only=True)
class ExcelOptions(Config):
    """Excel workbooks. `sheet`: a name, or a position counted from 0 (None: the first);
    `header_row`: the row of the column names, from 1; `range` (`B2:F100`) reads those cells
    only, its first row the header (not with `header_row`); `skip_rows`: rows below the
    header to skip before the data; `types`, as CsvOptions.types: a column it names is read
    as its cells' text, cast to the type."""

    sheet: str | int | None = None
    header_row: int = 1
    range: str | None = None
    skip_rows: int = 0
    types: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.sheet == "" or (isinstance(self.sheet, int) and self.sheet < 0):
            raise _bad_option(
                "ExcelOptions.sheet names no sheet",
                "Set `sheet` to a sheet's name, or its position counted from 0 (0 is the "
                "first); leave it out to read the first sheet.",
            )
        if self.range is not None and cell_range(self.range) is None:
            raise _bad_option(
                "ExcelOptions.range is not a range of cells",
                "Name the cells by their corners, e.g. range='B2:F100' (columns A to XFD, rows "
                "1 to 1048576); its first row is the header.",
            )
        if self.range is not None and self.header_row != 1:
            raise _bad_option(
                "ExcelOptions: both `range` and `header_row` say where the header is",
                "A range's first row is its header: start the range on the header's row "
                "(range='A3:F100' for a header in row 3), and drop header_row.",
            )
        if self.header_row < 1:
            raise _bad_option(
                "ExcelOptions.header_row must be 1 or more",
                "Rows count from 1: set `header_row` to the row that holds the column names.",
            )
        if self.skip_rows < 0:
            raise _bad_option(
                "ExcelOptions.skip_rows must be 0 or more",
                "Set `skip_rows` to the number of rows to skip below the header (0 for none).",
            )
        _check_types("ExcelOptions", self.types)

    def validate_for_writing(self) -> None:
        """INVALID_CONFIG for the options that say how a workbook is read (a written sheet has
        its header in row 1 and its rows below), and for a `sheet` that is no name Excel takes."""
        _refuse_read_only(
            self,
            ("header_row", "range", "skip_rows", "types"),
            "a written sheet has its header in row 1, the rows below it and their own types.",
        )
        if self.sheet is None:
            return
        name = self.sheet
        if isinstance(name, int):
            raise _bad_option(
                "ExcelOptions.sheet is a position, and a written workbook has one sheet",
                "Give the sheet a name, e.g. excel={'sheet': 'Orders'}, or leave it out "
                f"({SHEET_NAME}).",
            )
        if len(name) > 31 or _NOT_IN_A_SHEET_NAME.search(name) or name.lower() == "history":
            raise _bad_option(
                "ExcelOptions.sheet is not a name Excel gives a sheet",
                "Use 31 characters at most, none of : \\ / ? * [ ] or a control character, no ' "
                "at either end, and not History, which Excel keeps for itself.",
            )

    def bounds(self) -> tuple[int, int, int, int] | None:
        """`range` as (first column, first row, last column, last row); None without one."""
        return None if self.range is None else cell_range(self.range)


@dataclass(frozen=True, kw_only=True)
class JsonOptions(Config):
    """JSON and JSON Lines. `records`: the dotted path to the list of records inside one
    JSON document (None: the document is the list); JSON Lines has one record a line.
    `flatten`: nested objects become `a.b` columns (`dotted`, lists as JSON text), Arrow
    structs (`struct`), or one `json` text column (`none`). `types`, as CsvOptions.types,
    sets single columns; the others take their types from the first `sample_rows` records."""

    records: str | None = None
    flatten: Literal["dotted", "struct", "none"] = "dotted"
    types: Mapping[str, str] = field(default_factory=dict)
    sample_rows: int = 10_000

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.records is not None and not self.records.strip("."):
            raise _bad_option(
                "JsonOptions.records is empty",
                "Set `records` to the dotted path of the list, e.g. records='data.items', or "
                "leave it out when the document is the list.",
            )
        if self.sample_rows < 1:
            raise _bad_option(
                "JsonOptions.sample_rows must be 1 or more",
                "Set `sample_rows` to how many records the types are taken from (default: 10_000).",
            )
        _check_types("JsonOptions", self.types)

    def validate_for_writing(self) -> None:
        """INVALID_CONFIG for the options that say how a document is read; `records` says where
        a written one has its list of records."""
        _refuse_read_only(
            self,
            ("flatten", "types", "sample_rows"),
            "a written record holds each column's own value, a struct as an object.",
        )
        if self.records is not None and "" in self.records.split("."):
            raise _bad_option(
                "JsonOptions.records has an empty step",
                "Name each object down to the list, e.g. records='data.items'.",
            )


_XML_NAME = re.compile(r"(?:[^\W\d][\w.-]*:)?([^\W\d][\w.-]*)")
_XML_PATH_HINT = (
    "Use a path of element names: orders/order (from the root) or //order (at any depth); "
    "a record's attributes are read as its @name columns."
)


def xml_name(text: str) -> str | None:
    """The name that an element or an attribute called `text` has without its prefix, by which toft
    finds it; None for what is no name."""
    found = _XML_NAME.fullmatch(text)
    return None if found is None else found[1]


@dataclass(frozen=True, kw_only=True)
class XmlOptions(Config):
    """XML. `records` (required): the element that repeats, one row each, as a path of
    element names from the root (`orders/order`) or at any depth (`//order`), namespaces
    left out. `types` sets a column's Arrow type (`arrow_type`); otherwise values are text."""

    records: str
    types: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.steps()
        _check_types("XmlOptions", self.types)

    def steps(self) -> tuple[tuple[bool, str], ...]:
        """`records` as steps: (whether any depth may come before the step, its local name).
        XML_RECORDS_UNSUPPORTED for what is not a path of element names."""
        any_depth = self.records.strip().startswith("//")
        body = self.records.strip().removeprefix("//" if any_depth else "/")
        steps: list[tuple[bool, str]] = []
        for part in body.split("/"):
            if part == "" and not any_depth:  # `a//b`: any depth before b
                any_depth = True
                continue
            name = xml_name(part.strip())
            if name is None:
                raise _records_unsupported(self.records, part)
            steps.append((any_depth, name))
            any_depth = False
        if any_depth or not steps:
            raise _records_unsupported(self.records, "")
        return tuple(steps)

    def validate_for_writing(self) -> None:
        """INVALID_CONFIG for `types` (a written value is its own text), and for `records`
        that don't say where a written record goes: a path from the root, two names at least
        (a document has one root)."""
        _refuse_read_only(self, ("types",), "a written value is text in its own type's form.")
        steps = self.steps()
        if len(steps) < 2 or any(anywhere for anywhere, _ in steps):
            raise _bad_option(
                "XmlOptions.records doesn't say where the records of a written file go",
                "Name the elements from the root down to the record, e.g. "
                "records='orders/order' (<orders> holds an <order> a row).",
            )


def written_records() -> XmlOptions:
    """The XML options of a written file when none are given: `<rows>` of `<row>`."""
    return XmlOptions(records="rows/row")


def _records_unsupported(records: str, part: str) -> HandlerError:
    reasons = (
        ("[", "a predicate ([...]) is not read"),
        ("@", "an attribute is not a record"),
        ("*", "a wildcard is not read"),
        ("::", "an axis is not read"),
        ("(", "a function is not read"),
    )
    if part == "":
        why = "it ends with / (or has /// in it)"
    elif part.strip() in (".", ".."):
        why = f"`{part.strip()}`: a relative step is not read"
    else:
        found = next((why for mark, why in reasons if mark in part), "not an element name")
        why = f"`{part.strip()}`: {found}"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "XML_RECORDS_UNSUPPORTED",
        f"XmlOptions.records {records!r}: {why}",
        _XML_PATH_HINT,
    )


@dataclass(frozen=True, kw_only=True)
class ParquetOptions(Config):
    """Parquet, when a file is written: its compression codec (`PARQUET_CODECS`)."""

    compression: str = "zstd"

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.compression not in PARQUET_CODECS:
            raise _bad_option(
                "ParquetOptions.compression is not a codec Parquet writes with",
                " ".join(
                    part
                    for part in (
                        did_you_mean(self.compression, list(PARQUET_CODECS)),
                        f"Use one of: {', '.join(PARQUET_CODECS)}.",
                    )
                    if part
                ),
            )

    def validate_for_writing(self) -> None:
        """Nothing more: every option is for writing, and was read when it was built."""


_BLOCK_CLASSES: dict[str, type[Config]] = {
    "csv": CsvOptions,
    "excel": ExcelOptions,
    "json": JsonOptions,
    "xml": XmlOptions,
}
# a written file's: a Parquet file has options only when it is written
_WRITTEN_CLASSES = {**_BLOCK_CLASSES, "parquet": ParquetOptions}
_WRITTEN_BLOCK = {**_BLOCK_OF, "parquet": "parquet"}
_NO_RECORDS_IN_LINES = (
    "`records` names a list inside one JSON document, and JSON Lines has none",
    "JSON Lines has one record a line: drop records (or pass format='json' for one document).",
)


# -- FileSource and FileTarget --------------------------------------------------------------------


def format_of(name: str) -> FileFormat | None:
    """The format a file name's extension says (`a.CSV`, `orders_*.ndjson`), or None."""
    return _EXTENSIONS.get(PurePosixPath(name.replace("\\", "/")).suffix.lower())


def options_for_writing(params: Params, fmt: FileFormat) -> Config:
    """The options a written `fmt` file follows, from `params`' block of that format (`csv`,
    `parquet`, `json`, `xml`, `excel`: JSON or built), its defaults when none is given.
    INVALID_PARAMS for options another format takes, INVALID_CONFIG for one that says how a
    file is read (the block's `validate_for_writing`). A caller that writes some of the formats
    has the blocks of those alone."""
    own = _WRITTEN_BLOCK[fmt]
    for block, cls in _WRITTEN_CLASSES.items():
        if block != own and _asks(getattr(params, block, {}), cls):
            raise _invalid(
                f"`{block}` options do not apply to a {fmt} file",
                f"Remove `{block}`, or pass {own}={{...}}.",
            )
    given, cls = getattr(params, own), _WRITTEN_CLASSES[own]
    options = written_records() if fmt == "xml" and given == {} else _as_block(given, cls)
    if fmt == "jsonl" and getattr(options, "records", None) is not None:
        raise _invalid(*_NO_RECORDS_IN_LINES)
    options.validate_for_writing()  # type: ignore[attr-defined]
    return options


def _as_block(value: Any, cls: type[Config]) -> Config:
    return value if isinstance(value, cls) else cls.from_dict(value)


def _asks(value: Any, cls: type[Config]) -> bool:
    """Whether a block asks for anything: a block of defaults asks for nothing (a ticket
    carries a default block as its fields)."""
    if isinstance(value, Mapping) and not value:
        return False
    return not _is_default(_as_block(value, cls))


def _block_field(what: str, example: str) -> Any:
    help_ = f"{what} options, as JSON, e.g. {example} (default: none)."
    return field(default_factory=dict, metadata={"help": help_})


@dataclass(frozen=True, kw_only=True)
class ReadOptions(Params):
    """How a file is parsed: its format, the columns to read and each format's option block.
    `FileSource` adds where the file is; a module whose fetch verbs read a file it downloads
    first (a shortcut, `toft.dispatch.shortcuts`) mixes these into its own source params."""

    format: FileFormat | None = field(
        default=None,
        metadata={
            "help": "The format (default: from the extension).",
            "ask_after": ("FORMAT_REQUIRED",),  # a file whose name says no format
        },
    )
    columns: tuple[str, ...] | None = field(
        default=None, metadata={"help": "The columns to read (default: all)."}
    )
    csv: CsvOptions | dict[str, Any] = _block_field("CSV", '{"delimiter": ";"}')
    excel: ExcelOptions | dict[str, Any] = _block_field("Excel", '{"sheet": "Q1"}')
    # --json-opts on the CLI, where --json is the global flag
    json: JsonOptions | dict[str, Any] = _block_field("JSON", '{"records": "data.items"}')
    xml: XmlOptions | dict[str, Any] = _block_field("XML", '{"records": "orders/order"}')

    def read_options(self) -> dict[str, Any]:
        """The read options alone, as given: what a shortcut passes on to `files.fetch_*`."""
        return {f.name: getattr(self, f.name) for f in dataclasses.fields(ReadOptions)}

    def check_options(self, found: FileFormat | None) -> None:
        """INVALID_PARAMS for an option block that format `found` does not take (None: the
        format is unknown). A block's own mistakes are its own refusals (INVALID_CONFIG)."""
        given = [b for b, cls in _BLOCK_CLASSES.items() if _asks(getattr(self, b), cls)]
        for block in given:
            self._block(block)  # reports unknown keys and bad values
        if not given:
            return
        if found is None:
            raise _invalid(
                f"`{given[0]}` options are given, and the file's format is unknown",
                "Pass format= so the options can be matched to it.",
            )
        for block in given:
            if found not in _BLOCK_FORMATS[block]:
                own = _options_of(found)
                raise _invalid(
                    f"`{block}` options do not apply to a {found} file",
                    f"Remove `{block}`"
                    + (f", or pass {own}." if own else f": {found} has no options."),
                )
        if found == "jsonl" and getattr(self._block("json"), "records", None) is not None:
            raise _invalid(*_NO_RECORDS_IN_LINES)

    def _block(self, block: str) -> Config:
        return _as_block(getattr(self, block), _BLOCK_CLASSES[block])


def is_pattern(name: str) -> bool:
    """Whether a file's name, in a scope or on a server, is a pattern: it has `*`, `?` or `[`."""
    return not _WILDCARDS.isdisjoint(name)


@dataclass(frozen=True, kw_only=True)
class _FilePlace(Params):
    """Where `FileSource`'s file is: apart from its class, so that these fields come before
    the read options."""

    scope: str | None = field(
        default=None,
        metadata={
            "help": "The storage scope (or give --outside).",
            "positional": True,
            "complete": "scope",
        },
    )
    dir: str = field(
        default="", metadata={"help": "The folder inside the scope.", "complete": "scope_path"}
    )
    name: str | None = field(
        default=None,
        metadata={
            "help": "The file name, a pattern (orders_*.csv), or DIR/NAME.",
            "positional": True,
            "complete": "file",  # the scope's files, by their paths in it (or in `dir`)
        },
    )
    outside: OutsidePath | None = field(
        default=None,
        metadata={
            "help": "A file outside toft, instead of a scope and a name: it is copied into "
            "the call's temp scope first."
        },
    )


@dataclass(frozen=True, kw_only=True)
class FileSource(ReadOptions, _FilePlace):
    """Where a file is read from and how it is parsed: a scope, a folder in it and a name (or
    a pattern such as `orders_*.csv`), or a path outside toft. `check()` refuses a source
    that names no file, names two, or carries options for another format."""

    add_file_column: str | None = field(
        default=None, metadata={"help": "A column that records the file each row came from."}
    )

    def is_pattern(self) -> bool:
        """Whether `name` is a pattern (`*`, `?` or `[`): a folder's files whose names match."""
        return self.name is not None and is_pattern(self.name)

    def source_format(self) -> FileFormat:
        """The format: `format`, or else the file name's extension (FORMAT_REQUIRED without
        one)."""
        found = self._format()
        if found is None:
            raise _invalid(
                "cannot tell the file's format from its name",
                f"Pass format= one of: {', '.join(get_args(FileFormat))} (e.g. format='csv').",
                "FORMAT_REQUIRED",
            )
        return found

    def options(self, fmt: str | None = None) -> Config | None:
        """The option block of format `fmt` (default: this file's format), its defaults if
        none was given; None for a format without options. A pattern's format can come from
        the files it matches, so a reader passes it."""
        block = _BLOCK_OF.get(fmt or self.source_format())
        return None if block is None else self._block(block)

    def check(self) -> None:
        """INVALID_PARAMS for a source that names no file (`scope` and `name`, or `outside`),
        names two, or holds a folder in `name`; and for an option block another format
        takes. A block's own mistakes are its own refusals (INVALID_CONFIG)."""
        given = self.outside.given if self.outside is not None else None
        for what, value in (("outside", given), ("scope", self.scope), ("name", self.name)):
            if value == "":
                raise _invalid(f"`{what}` is empty", f"Give `{what}` a value, or leave it out.")
        if self.outside is not None and (
            self.scope is not None or self.name is not None or self.dir
        ):
            raise _invalid(
                "`outside` and `scope`/`dir`/`name` both name the file",
                "Give either scope and name (a file in storage) or outside (a path outside "
                "toft), not both.",
            )
        if self.outside is None and (self.scope is None or self.name is None):
            if self.scope is not None and _is_path(self.scope):  # what a person types first
                raise _invalid(
                    "`scope` is the path of a file",
                    "Give a path outside toft as `outside` (on the command line: --outside PATH); "
                    "for a file in storage give its scope, then its name.",
                )
            raise _invalid(
                "no file is named",
                "Give scope and name (a file in storage), or outside (a path outside toft).",
            )
        if self.name is not None and ("/" in self.name or "\\" in self.name):
            raise _invalid(
                "`name` holds a folder",
                "Put the folder in dir= and keep name= a file name or a pattern (on the CLI, "
                "one DIR/NAME argument is split for you).",
            )
        self.check_options(self._format())

    def _format(self) -> FileFormat | None:
        if self.format is not None:
            return self.format
        named = self.name if self.name is not None else self.outside
        text = named.given if isinstance(named, OutsidePath) else named
        return format_of(text) if text else None


def _is_path(scope: str) -> bool:
    """Whether what was given as a scope is a file's path: none has a drive, a backslash, a root or
    the extension of a format."""
    return bool(re.match(r"[A-Za-z]:|[~/]", scope)) or "\\" in scope or format_of(scope) is not None


def _is_default(value: Config) -> bool:
    try:
        return value == type(value)()
    except TypeError:  # a required field (XmlOptions.records): never the default
        return False


def _options_of(found: str) -> str:
    block = _BLOCK_OF.get(found)
    return f"{block}={{...}}" if block else ""


@dataclass(frozen=True, kw_only=True)
class FileTarget(Params):
    """Where files are written: a scope, a folder in it (`to_dir`, made if missing) and a
    name (`to_name`, default the source's own). Both may be templates: `{date}`, `{time}` and
    `{run_id}`, and in `to_name` the source's `{name}`, `{stem}` and `{ext}`."""

    to_scope: str = field(
        metadata={"help": "The storage scope to write into.", "complete": "scope"}
    )
    to_dir: str = field(
        default="",
        metadata={
            "help": "The folder inside the scope, made if missing; may use {date}, {time} and "
            "{run_id} (e.g. orders/{date})."
        },
    )
    to_name: str | None = field(
        default=None,
        metadata={
            "help": "The file name (default: the source's own); may also use the source's "
            "{name}, {stem} and {ext} (e.g. {stem}_{date}{ext})."
        },
    )
    if_exists: IfExists = field(default="fail", metadata=IF_EXISTS_FIELD)
    dry_run: bool = field(
        default=False, metadata={"help": "List what would be written; write nothing."}
    )


class DownloadTarget(Protocol):
    """What `Planner.download_targets` reads: a `FileTarget`'s fields and the call's
    `allow_classification`, which every operation that writes files through storage declares
    (storage's own level gate takes it)."""

    @property
    def to_scope(self) -> str: ...

    @property
    def to_dir(self) -> str: ...

    @property
    def to_name(self) -> str | None: ...

    @property
    def if_exists(self) -> IfExists: ...

    @property
    def dry_run(self) -> bool: ...

    @property
    def allow_classification(self) -> Classification | None: ...


# -- names and templates ----------------------------------------------------------------------


def bytes_written_out(name: str, mark: str) -> str:
    """`name` with each byte that is no UTF-8 text (a lone surrogate, as Python's
    `surrogateescape` keeps one) as `mark` and its two digits, so that two such names differ."""
    return _NOT_UTF8.sub(lambda byte: f"{mark}{ord(byte[0]) - 0xDC00:02x}", name)


def safe_name(raw: str) -> str:
    """A file name safe to make anywhere, from a name that came from a source (a remote
    file's, an attachment's): its last segment, with the characters Windows forbids replaced
    by `_`, a byte that is no UTF-8 written out (`caf_xe9.csv`), and without a dot or space at
    its end (Windows drops them) or a character that turns text around. INVALID_NAME for a name
    that is empty, a Windows device name or longer than 255 bytes. Never for a caller's own
    name: `check_name_template` refuses one that is not plain."""
    name = bytes_written_out(re.split(r"[\\/]", raw)[-1], "_x")
    name = _TURNS_TEXT.sub("", name)
    name = FORBIDDEN.sub("_", name).rstrip(" .")
    why = name_problem(name)
    if why is None:
        return name
    if not name:
        message, hint = "the file name is empty", "Give a plain file name, e.g. orders.csv."
    elif len(name.encode("utf-8")) > MAX_NAME_BYTES:
        size = len(name.encode("utf-8"))
        message = f"the file name is {size} bytes long; the limit is {MAX_NAME_BYTES} bytes"
        hint = "Give a shorter name (to_name=...)."
    else:
        message = f"the file name {why}"
        hint = f"Give another name: {RESERVED_TEXT} are refused in any case and with any extension."
    raise _invalid(message, hint, "INVALID_NAME")


def _fill(template: str, values: Mapping[str, str], what: str) -> str:
    def one(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            valid = ", ".join("{" + k + "}" for k in values)
            raise _invalid(
                f"{what} uses {{{key}}}, which is not a placeholder here",
                f"Placeholders in {what}: {valid}.",
            )
        return values[key]

    return _PLACEHOLDER.sub(one, template)


def _when(now: datetime, run_id: str) -> dict[str, str]:
    return {"date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H%M%S"), "run_id": run_id}


def named_at(params: Params, at: datetime) -> datetime:
    """The time that the files of a call are named by, which was planned `at` that time. Its day is
    the one that the call's date words count from (`toft.core.params.day_of_call`), when it has
    one: so the call made again another day has the same name for the same rows, and one for a day
    that was missed has that day's. A pipeline's `{date}` is that day too. `{time}` is always the
    plan's."""
    day = day_of_call(params)
    return at if day is None else datetime.combine(day, at.timetz())


def fill_dir_template(to_dir: str, *, run_id: str, now: datetime) -> str:
    """`to_dir` with `{date}` (YYYY-MM-DD), `{time}` (HHMMSS) and `{run_id}` filled in."""
    return _fill(to_dir, _when(now, run_id), "to_dir")


def fill_name_template(to_name: str, *, source_name: str | None, run_id: str, now: datetime) -> str:
    """`to_name` with the folder's placeholders and the source file's `{name}`, `{stem}` and
    `{ext}` (with its dot) filled in; a file with no source name (rows from a database) has
    only the folder's. The result still goes through `safe_name`."""
    values = _when(now, run_id)
    if source_name is not None:
        source = PurePosixPath(source_name.replace("\\", "/"))
        values |= {"name": source.name, "stem": source.stem, "ext": source.suffix}
    return _fill(to_name, values, "to_name")


def check_name_template(to_name: str, *, run_id: str, now: datetime) -> None:
    """Refuse, while planning, a caller's `to_name` that is not a plain file name once its
    placeholders are filled (the source's with a stand-in, as the source is named at run
    time): INVALID_PARAMS for one that holds a folder (it goes in `to_dir`), INVALID_NAME for
    one Windows would refuse or change, and INVALID_PARAMS for an unknown placeholder. The
    caller's name is never made safe: `safe_name` is for names that come from a source."""
    filled = fill_name_template(to_name, source_name=_SOURCE_STAND_IN, run_id=run_id, now=now)
    _plain_name(filled)


def own_name(to_name: str, *, run_id: str, now: datetime, example: str) -> str:
    """The name of a file that comes from no other file (a table, an archive): the caller's
    `to_name` with `{date}`, `{time}` and `{run_id}` filled in, refused as
    `check_name_template` refuses one, with `example` in the hint."""
    filled = fill_name_template(to_name, source_name=None, run_id=run_id, now=now)
    return _plain_name(filled, example)


def refuse_other_format(
    to_name: str,
    fmt: str,
    *,
    writes: Sequence[str],
    others: Sequence[str] = (),
    cli: bool = True,
) -> None:
    """INVALID_PARAMS for a caller's `to_name` whose ending is another format's than `fmt`, the
    one the file is written in: what opens the file goes by its name. An ending no format has
    (`.dat`, `.csv.gz`), or none, is the caller's own. `writes`: the formats the caller may ask
    for, so the hint offers one only where it would be taken; `others`: the formats of the
    operation's own that `format_of` does not know (db.download's `sql`); `cli`: whether the
    command line runs it too, so the hint names the flag.

    Call it once `own_name` took the name: the hint's name is built on it. It takes the name as
    typed, so the hint keeps a daily call's `{date}`: no field a file with no source name has
    ends a name in a format's ending."""
    path = PurePosixPath(to_name)
    ending = path.suffix.lower().removeprefix(".")
    # `xls`: Excel's old workbook, which toft never writes. Excel opens the file by its name
    said = ending if ending in ("xls", *others) else format_of(to_name)
    if said is None or said == fmt:
        return
    ends_right = PurePosixPath(path.stem).suffix.lower() == f".{fmt}"  # `a.csv.parquet`, as csv
    right = path.stem if ends_right else f"{path.stem}.{fmt}"
    if said in writes:
        flag = f" (--format {said})" if cli else ""
        hint = f"Name it {right}, or pass format={said!r}{flag}."
    else:
        hint = f"Name it {right}: the formats to write here are {' or '.join(writes)}."
    raise _invalid(f"`to_name` names a {said} file, and format is {fmt}", hint)


def _plain_name(name: str, example: str = "{stem}_{date}{ext}") -> str:
    """`name` when it is a plain file name storage takes as it is; else the refusal
    `check_name_template` describes. Neither error repeats the name."""
    if "/" in name or "\\" in name:
        raise _invalid(
            "to_name holds a folder",
            "Put the folder in to_dir and keep to_name a file name, e.g. to_dir='orders/2026', "
            f"to_name={example!r}.",
        )
    why = name_problem(unicodedata.normalize("NFC", name))  # storage composes every name
    if why is not None:
        raise _invalid(f"to_name {why}", f"Give another name: {WINDOWS_NAME_RULE}.", "INVALID_NAME")
    return name


def planned_dir(params: FileTarget, request: Request) -> str:
    """The folder `Planner.download_targets` granted this call: `to_dir` filled with the
    plan's run id and time, exactly as main filled it. Write every file under it."""
    planned = _planned(request)
    now = named_at(params, planned.at)
    return fill_dir_template(params.to_dir, run_id=planned.run_id, now=now)


def planned_name(params: FileTarget, request: Request, source_name: str) -> str:
    """The name to write the file `source_name` as, filled as `planned_dir` fills the folder
    (`target_name`)."""
    planned = _planned(request)
    now = named_at(params, planned.at)
    return target_name(params, source_name, run_id=planned.run_id, now=now)


def target_name(
    params: FileTarget | DownloadTarget, source_name: str, *, run_id: str, now: datetime
) -> str:
    """The name the file `source_name` is written as, filled with a plan's run id and time:
    the source's own name made safe (`safe_name`), or `to_name` with its `{name}`, `{stem}`
    and `{ext}` taken from that safe name. The caller's own text is never rewritten: one
    that is not a plain name is refused here as the plan refused it. A plan compares these
    (`Planner.download_targets`' `sources`), and the job writes them (`planned_name`)."""
    source = safe_name(source_name)
    if params.to_name is None:
        return source
    return _plain_name(
        fill_name_template(params.to_name, source_name=source, run_id=run_id, now=now)
    )


def planned_path(params: FileTarget, request: Request, source_name: str) -> str:
    """The `storage.write_file` path of the file `source_name`: `planned_dir` and
    `planned_name` joined with `/`, just the name when the folder is empty (the scope itself;
    a leading `/` would leave the scope). Stage the file under `planned_name` too: a name from
    outside is untrusted."""
    folder = planned_dir(params, request)
    return path_in_folder(folder, planned_name(params, request, source_name))


def validate_outside(path: OutsidePath) -> None:
    """Refuse an `outside` file no read can take, even in a dry run or explain, which copy
    nothing: OUTSIDE_NOT_A_FILE for a folder, FILE_NOT_FOUND for no file (one written like
    SCOPE:PATH is told to read it by scope and name). `Planner.stage` validates it, and
    a reader before it looks at the file's format. Where it lies (TOFT_HOME, another tenant)
    the Dispatcher checked when it bound it."""
    if path.is_dir():
        raise _invalid(
            "`outside` is a folder",
            "Copy the folder in first (toft storage copy-in SCOPE FOLDER), then read its files "
            "with a pattern (name='*.csv').",
            "OUTSIDE_NOT_A_FILE",
        )
    if path.is_file():
        return
    if scope_path(path.given) is not None:
        hint = "A file in a scope is read by scope and name: toft files fetch-all SCOPE DIR/NAME."
    else:
        hint = "Give the path of a file outside toft, e.g. C:/data/a.csv or /data/a.csv."
    raise HandlerError(ErrorCategory.NOT_FOUND, "FILE_NOT_FOUND", "`outside` names no file", hint)


def staged_name(path: OutsidePath) -> str:
    """The name an outside file has in the call's temp scope once `Planner.stage` copied it:
    its own name made safe (`safe_name`: `in.csv:hidden` is `in.csv_hidden`)."""
    return safe_name(path.name)


def staged_file(request: Request, path: OutsidePath) -> ScopedPath:
    """The copy of the outside file `path` that main staged for this call
    (`Planner.stage`), found from the call's own params, never a path of the handler's: a
    read-only path in the call's temp scope. NOT_PLANNED outside a planned call."""
    return temp_scope(_temp_of(request), writable=False) / staged_name(path)


def staging_file(request: Request, name: str) -> ScopedPath:
    """Where the call stages a file it writes, before `storage.write_file` moves it into
    place: `name` made safe (`safe_name`), writable, in the call's temp scope. Give each
    file of a call a name of its own. NOT_PLANNED outside a planned call."""
    return temp_scope(_temp_of(request), writable=True) / safe_name(name)


@contextmanager
def onto_disk(staged: ScopedPath, name: str | None = None) -> Iterator[IO[bytes]]:
    """`staged`, a file in the call's temp scope, open to write; a full disk is DISK_FULL, and a
    path the system finds too long PATH_TOO_LONG, naming the file (`name`: what the caller calls
    it, when that is not its own)."""
    called = staged.name if name is None else name
    try:
        with staged.open("wb") as sink:
            yield sink
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise disk_full(called) from None
        raise too_long(exc, f"{called} can't be written") or exc from None


def disk_full(name: str) -> HandlerError:
    """DISK_FULL: the disk filled up while a call made `name` in its temp scope."""
    return HandlerError(
        ErrorCategory.RESOURCE,
        "DISK_FULL",
        f"the disk filled up while writing {name}, which was not kept",
        "Free space on the disk that holds TOFT_HOME, then try again.",
    )


def too_long(exc: BaseException, said: str) -> HandlerError | None:
    """PATH_TOO_LONG when `exc` is a path longer than the system allows (`path_too_long`: a deep
    folder while Windows' long paths are off), None when it is anything else. `said`: what can't be
    done for it."""
    if not isinstance(exc, OSError) or not path_too_long(exc):
        return None
    return HandlerError(
        ErrorCategory.RESOURCE,
        "PATH_TOO_LONG",
        f"{said}: its path is longer than the system allows",
        LONG_PATHS_HINT,
    )


def refused(exc: BaseException, operation: str) -> HandlerError | None:
    """What the computer refused `operation`, when that is no bug of toft's: a path too long, a full
    disk, a file that another program holds, a folder of toft's own that is closed to its person.
    None for any other error. It names no file but that folder: this is said of an error that
    nobody expected, so what it is about is not known to be safe to keep."""
    if long := too_long(exc, f"{operation} needs a file that can't be used"):
        return long
    if isinstance(exc, OSError) and is_full(exc):
        return HandlerError(
            ErrorCategory.RESOURCE,
            "DISK_FULL",
            f"{operation} stopped: the disk is full",
            "Free space on the disk that holds TOFT_HOME, or the one you write to, then try again.",
        )
    # Windows says "access denied" of a move, not "in use", when what it would replace is open
    moving = isinstance(exc, PermissionError) and exc.filename2 is not None
    if moving and getattr(exc, "winerror", None) == WIN_ACCESS_DENIED:
        said = "could not move a file: another program has it open, or you may not change it"
    elif held_open(exc):
        said = "stopped: another program has a file open that it needs"
    else:
        ours = isinstance(exc, PermissionError) and isinstance(exc.filename, str)
        return folder_closed(exc.filename) if ours and _in_home(exc.filename) else None
    return HandlerError(
        ErrorCategory.RESOURCE,
        "RESOURCE_BUSY",
        f"{operation} {said}",
        "Close the program that has it open (Excel, an editor, a notebook), then try again. A "
        "virus scanner lets go of a file by itself.",
    )


def _in_home(path: str) -> bool:
    return is_within(plain_spelling(path), toft_home())


def _temp_of(request: Request) -> str:
    """The folder of the call's temp scope; NOT_PLANNED when it has none."""
    planned = _planned(request)
    if planned.temp is None:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "NOT_PLANNED",
            f"{request.operation} has no temp scope, so nothing is staged there",
            "Run the call through the Dispatcher: main plans it, makes its temp scope and "
            "hands the runtime the ticket (in tests, use toft.testing.inline_session).",
        )
    return planned.temp


def _planned(request: Request) -> Planned:
    if request.planned is None:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "NOT_PLANNED",
            f"{request.operation} was not planned by main, so its target cannot be filled as "
            "planned",
            "Run the call through the Dispatcher: main plans it, and the ticket carries the "
            "plan's run id and time (in tests, use toft.testing.inline_session).",
        )
    return request.planned


def check_folder(folder: Any, what: str) -> None:
    """Refuse a folder (`to_dir`, filled, or a grant's `path_under`) that no grant could
    match, read by storage's own rule (`relative_parts`, which a grant matches files by: `/`
    or `\\` between names, `.` and empty names dropped, each name composed):
    INVALID_PARAMS for one that is not text or leaves a scope (a `..`, a drive, a leading
    `/`), INVALID_NAME for a name Windows would refuse or change: folder names are never
    rewritten silently. `what` names the param; neither error repeats the folder: a name is
    named by its place."""
    example = f"e.g. {what}={FOLDER_EXAMPLE!r}"
    if not isinstance(folder, str):
        raise _invalid(
            f"{what} is not text ({type(folder).__name__})",
            f"Give the folder as text with `/` between names, {example}.",
        )
    try:
        relative_parts(folder)
    except HandlerError as exc:
        if exc.code != "INVALID_NAME":
            raise _invalid(
                f"{what} is not a folder inside a scope, so no file could match the grant",
                "Use a relative folder with `/` between names: no `..`, no drive or leading "
                f"`/`, {example}.",
            ) from None
        raise _folder_name(folder, what, example) or exc from None


def _folder_name(folder: str, what: str, example: str) -> HandlerError | None:
    """The INVALID_NAME of the first name in `folder` storage refuses, by its place among the
    names storage reads."""
    names = [n for n in folder.replace("\\", "/").split("/") if n not in ("", ".")]
    for place, name in enumerate(names, start=1):
        why = name_problem(unicodedata.normalize("NFC", name))
        if why is not None:
            return _invalid(
                f"folder name {place} in {what} {why}",
                f"Rename the folder: {WINDOWS_NAME_RULE}; {example}.",
                "INVALID_NAME",
            )
    return None


def path_in_folder(folder: str, name: str) -> str:
    """A path in a scope: `name` in `folder`, or just `name` when the folder is the scope's
    own (a leading `/` would start at a root, outside the scope)."""
    return f"{folder}/{name}" if folder else name


def split_dir_name(text: str) -> tuple[str, str]:
    """`DIR/NAME` split at the last `/`; a bare name has no folder."""
    folder, _, leaf = text.rpartition("/")
    return folder, leaf


# -- the files of a call's report ----------------------------------------------------------------


def download_report(
    writes: Iterable[tuple[Mapping[str, Any], Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    """One row per file a call wrote through storage, in order: `source` (where the file came
    from, as the write named it: `source_name`, a remote file's name; None when it named
    none), `to_scope`, `to_dir`, `to_name`, `size`, `sha256` and `action` (written,
    overwritten or skipped). Built from each `storage.write_file` effect main applied: its
    params and its report. `apply_result` adds them to the call's report as `files`.
    BAD_EFFECT_REPORT for a report that lacks what a row needs."""
    rows = []
    for params, report in writes:
        missing = [k for k in ("scope", "rel_path", "size", "sha256", "action") if k not in report]
        if missing:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "BAD_EFFECT_REPORT",
                f"a storage.write_file effect report lacks {', '.join(missing)}",
                "This is a toft bug: storage.write_file's report carries scope, rel_path, "
                "size, sha256 and action. Report it with the run id.",
            )
        rows.append(
            download_row(
                params.get("source_name"),
                report["scope"],
                str(report["rel_path"]),
                size=report["size"],
                sha256=report["sha256"],
                action=report["action"],
            )
        )
    return rows


def download_row(
    source: str | None, scope: str, path: str, *, size: int, sha256: str | None, action: str
) -> dict[str, Any]:
    """A file's row in a download's report: where it came from and what is at `path` in
    `scope` now (`sha256` None: nobody read it)."""
    folder, name = split_dir_name(path)
    return {"source": source, "to_scope": scope, "to_dir": folder, "to_name": name,
            "size": size, "sha256": sha256, "action": action}  # fmt: skip


__all__ = [
    "CsvOptions",
    "DownloadTarget",
    "ExcelOptions",
    "FileFormat",
    "FileSource",
    "FileTarget",
    "IF_EXISTS_FIELD",
    "IfExists",
    "JsonOptions",
    "ParquetOptions",
    "XmlOptions",
    "arrow_type",
    "check_folder",
    "check_name_template",
    "validate_outside",
    "download_report",
    "fill_dir_template",
    "fill_name_template",
    "format_of",
    "is_pattern",
    "options_for_writing",
    "named_at",
    "own_name",
    "path_in_folder",
    "planned_dir",
    "planned_name",
    "planned_path",
    "refuse_other_format",
    "safe_name",
    "split_dir_name",
    "staged_file",
    "staged_name",
    "staging_file",
    "target_name",
    "written_records",
]
