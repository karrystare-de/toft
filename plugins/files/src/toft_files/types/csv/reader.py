"""CSV files into Arrow (pyarrow.csv and pyarrow.compute, imported where they are used),
keeping what is in them.

Every column is read as text, then cast by a plan made from all of its values, in every file
a pattern reads (the old DuckDB reader's decisions, without a silent double):

- a column of numbers with a leading zero (`001`, `-007`) stays text: codes and ids keep their
  zeros;
- whole numbers are int64 (decimal128(38, 0) past it); numbers with a decimal point are
  decimal128(38, the widest scale); numbers no exact type holds (more than 38 digits, an
  exponent, NaN, infinity) stay text with a CSV_KEPT_AS_TEXT warning;
- true/false, t/f and yes/no (any case) are bool; ISO dates are date32, ISO timestamps
  timestamp (in UTC when every value has an offset), times of day time64; a value that is
  no real date (2026-02-30) keeps its column text;
- `csv={'types': {column: type}}` sets a column's type instead.

Values are trimmed before they are cast. The bytes are decoded strictly first: one that is
not `encoding` fails with its offset (ENCODING_MISMATCH), never a guess; and a quote that
opens a value and never closes (a file cut short) fails with its row (CSV_UNTERMINATED_QUOTE)
instead of reading the rest of the file into one value. Rows count from 1
with the header and the skipped rows; blank lines are not rows. Messages name the file, the
column and the row, never a value.
"""

from __future__ import annotations

import codecs
import contextlib
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import IO, TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sizes import human_size
from toft.dispatch import CsvOptions
from toft.dispatch.files import arrow_type
from toft_files.configs import FilesConfig
from toft_files.reading import (
    CastFailed,
    Tagged,
    Warn,
    cast_failed,
    cast_text,
    casts,
    column_names,
    no_typed_column,
    opened,
    same_columns,
    unreadable,
)
from toft_files.sources import Input

if TYPE_CHECKING:
    import pyarrow as pa

CHUNK = 1 << 20  # bytes decoded at a time while checking the encoding
KEPT_BYTES = 64 << 20  # the text kept between the passes, so small files are read once
BLOCK = 1 << 20  # bytes pyarrow parses at a time, at first: it grows for a longer row
# what pyarrow says of a row longer than its block: in the middle, or as the first row
LONG_ROW = ("straddling object", "CSV parse error: Empty CSV file or block")
UTF8_MAX = 4  # the most UTF-8 bytes pyarrow's transcoding makes of one byte of the file
BLANK = " \t\r\n﻿"  # what an empty file may still hold
DELIMITERS = (",", ";", "\t", "|")
# what every (trimmed) value of a column of each kind looks like, any case
_STAMP = r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?"
PATTERNS = {
    "bool": r"^(true|false|t|f|yes|no)$",
    "int": r"^-?\d+$",
    "decimal": r"^-?(\d+\.?\d*|\.\d+)$",
    "number": r"^-?((\d+\.?\d*|\.\d+)(e[+-]?\d+)?|nan|inf|infinity)$",
    "date": r"^\d{4}-\d{2}-\d{2}$",
    "timestamp": f"^{_STAMP}$",
    "timestamptz": f"^{_STAMP}(z|[+-]\\d{{2}}(:?\\d{{2}})?)$",
    "time": r"^\d{2}:\d{2}:\d{2}(\.\d{1,9})?$",
}


def read(inputs: Sequence[Input], options: CsvOptions, config: FilesConfig, warn: Warn) -> Tagged:
    """Each file's rows in order, cast by one plan made from every file's values, with the
    first file's columns in its order (SCHEMA_MISMATCH when a file has others). Each file is
    opened once to be checked and typed; its text is kept for the second pass while all that
    is kept stays under KEPT_BYTES, else the file is read again."""
    import pyarrow as pa

    files: list[_File] = []
    plan: _Plan | None = None
    kept = _Kept(KEPT_BYTES)
    for item in inputs:
        file = _File(item, options, config.max_csv_row_bytes)
        with file.held():
            file.read_header()
            if plan is None:
                _warn_about_names(file, options, warn)
                plan = _Plan(file, options)
            else:
                first = files[0]
                same_columns(
                    first.item, item, first.names, file.names, no_header="csv={'header': False}"
                )
            kept.start(file)
            for row, batch in file.batches():
                plan.add(batch)
                kept.add(file, row, batch)
        files.append(file)
    assert plan is not None  # a read has one input at least
    schema = pa.schema(plan.decide(warn).items())
    names = files[0].names
    any_rows = False
    for index, file in enumerate(files):
        given = kept.batches(file)
        for row, batch in file.batches() if given is None else given:
            any_rows = True
            yield index, _cast(file.item, row, batch.select(names), schema)
    if not any_rows:  # a header and nothing else: the columns, as text
        yield 0, pa.RecordBatch.from_pylist([], schema=schema)


class _Kept:
    """The text batches of the files read, kept for the second pass while they hold no more
    than `budget` bytes in all: a pattern of small files is read once. The file that passes
    it is dropped, and no later one is kept: those are read again."""

    def __init__(self, budget: int) -> None:
        self.budget, self.held = budget, 0
        self._files: dict[_File, list[tuple[int, pa.RecordBatch]]] = {}
        self._full = False

    def start(self, file: _File) -> None:
        if not self._full:
            self._files[file] = []

    def add(self, file: _File, row: int, batch: pa.RecordBatch) -> None:
        if file not in self._files:
            return
        self.held += batch.nbytes
        if self.held > self.budget:
            self._full = True
            del self._files[file]
            return
        self._files[file].append((row, batch))

    def batches(self, file: _File) -> list[tuple[int, pa.RecordBatch]] | None:
        """Every batch of `file`, kept (none for a file with no rows), or None: read it."""
        return self._files.get(file)


class _View:
    """The file's handle, from its start, as pyarrow reads it: closing a reader leaves the
    handle open for the next pass."""

    def __init__(self, raw: IO[bytes]) -> None:
        self._raw = raw
        raw.seek(0)

    def read(self, size: int = -1) -> bytes:
        return self._raw.read(size)

    def seek(self, offset: int, whence: int = 0) -> int:
        return self._raw.seek(offset, whence)

    def tell(self) -> int:
        return self._raw.tell()

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    @property
    def closed(self) -> bool:
        return self._raw.closed

    def close(self) -> None:
        """The handle is the file's, closed when its pass ends (`_File.held`)."""


class _RowTooLong(Exception):
    """A row longer than the block grows to: `row`, counted as the messages count rows."""

    def __init__(self, row: int) -> None:
        super().__init__(row)
        self.row = row


class _File:
    """One CSV file: its bytes checked, its header read; its rows given as text. Every pass
    while it is `held` reads one handle, opened through its scoped path. pyarrow parses a
    block at a time, which grows (doubling, up to `limit` bytes) when a row is longer: a read
    that met one starts again, past the rows it gave."""

    def __init__(self, item: Input, options: CsvOptions, limit: int) -> None:
        self.item, self.options, self.limit = item, options, limit
        self.block = min(BLOCK, limit)
        name = codecs.lookup(options.encoding).name
        # pyarrow reads UTF-8 itself (a BOM included); other encodings through Python's codec
        self.encoding = "utf8" if name in ("utf-8", "utf-8-sig") else options.encoding
        self.count = 0
        self.header: list[str | None] | None = None
        self.names: list[str] = []
        self.renamed: list[str] = []
        self._raw: IO[bytes] | None = None

    @contextlib.contextmanager
    def held(self) -> Iterator[None]:
        """The file open for the passes inside: once, through its scoped path."""
        if self._raw is not None:
            yield
            return
        with opened(self.item, "CSV_UNREADABLE") as raw:
            self._raw = raw
            try:
                yield
            finally:
                self._raw = None

    def read_header(self) -> None:
        """Check the bytes decode, count the columns and read the header: the file's first
        pass, while it is held."""
        unclosed = _decode_strictly(self.item, self._view(), self.options)
        self.count = self._count()
        if unclosed:
            raise self._unclosed()
        self.header = self._header() if self.options.header else None
        self.names, self.renamed = column_names(self.header, self.count)

    def _view(self) -> _View:
        assert self._raw is not None, "a pass reads the file while it is held"
        return _View(self._raw)

    def batches(self) -> Iterator[tuple[int, pa.RecordBatch]]:
        """The data rows as text (null where `null_values` says), named, each batch with the
        CSV row number of its first row. A row with too many or too few fields fails. The
        file is opened for the pass unless it is held."""
        import pyarrow as pa

        with self.held():
            row = self.options.skip_rows + 1
            skip_header = self.options.header
            for batch in self._text():
                if skip_header:
                    batch, row, skip_header = batch.slice(1), row + 1, False
                if batch.num_rows:
                    columns = [self._nulls(c) for c in batch.columns]
                    yield row, pa.RecordBatch.from_arrays(columns, names=self.names)
                    row += batch.num_rows

    def _text(self) -> Iterator[pa.RecordBatch]:
        bad: list[Any] = []

        def skip(row: Any) -> str:  # pyarrow ignores what a handler raises: note it, then fail
            bad.append(row)
            return "skip"

        try:
            for batch in self._parsed(skip):
                if bad:
                    raise self._bad_row(bad[0])
                yield batch
        except _RowTooLong as long:
            raise self._too_long(long.row) from None

    def _parsed(self, on_bad: Any) -> Iterator[pa.RecordBatch]:
        """pyarrow's batches of every row as text. A row longer than the block grows it and
        the file is read again, past the rows given; one longer than `limit` is _RowTooLong."""
        import pyarrow as pa

        types = {f"f{i}": pa.string() for i in range(self.count)}
        given = 0  # the rows given so far, from the first row read
        while True:
            reader, skip = self._open(types, on_bad), given
            try:
                while True:
                    try:
                        batch = reader.read_next_batch()
                    except StopIteration:
                        return
                    except pa.ArrowException as exc:
                        if self._grown(exc, self.options.skip_rows + given + 1):
                            break
                        raise unreadable("CSV_UNREADABLE", self.item.label, exc) from None
                    if skip:  # given before the block grew
                        cut = min(skip, batch.num_rows)
                        batch, skip = batch.slice(cut), skip - cut
                        if not batch.num_rows:
                            continue
                    given += batch.num_rows
                    yield batch
            finally:
                reader.close()

    def _grown(self, exc: BaseException, row: int) -> bool:
        """Whether pyarrow failed on a row longer than its block (`row` the first one it had
        not given), and the block grew to read it; _RowTooLong when it is at `limit`. A block
        that held the whole file, as UTF-8, held every row: the failure is another."""
        if not str(exc).startswith(LONG_ROW) or self.block > UTF8_MAX * self.item.bytes:
            return False
        if self.block >= self.limit:
            raise _RowTooLong(row)
        self.block = min(2 * self.block, self.limit)
        return True

    def _count(self) -> int:
        """How many columns the first row has (pyarrow's own guess at the types is dropped)."""
        try:
            reader = self._open({}, lambda row: "skip")
        except _RowTooLong as long:
            raise self._too_long(long.row) from None
        try:
            return len(reader.schema)
        finally:
            reader.close()

    def _header(self) -> list[str | None]:
        texts = self._text()
        try:
            first = next(texts, None)
        finally:
            texts.close()
        return [] if first is None else [c[0].as_py() for c in first.slice(0, 1).columns]

    def _open(self, types: dict[str, Any], on_bad: Any) -> Any:
        """pyarrow's reader of the held file, from its start. A first row longer than the
        block grows it (`_grown`), and the reader starts again."""
        import pyarrow as pa

        while True:
            try:
                return self._csv(self._view(), types, on_bad)
            except pa.ArrowException as exc:
                if not self._grown(exc, self.options.skip_rows + 1):  # no row in the block
                    raise self._unopened(exc) from None
            except OSError as exc:
                raise unreadable("CSV_UNREADABLE", self.item.label, exc) from None

    def _csv(self, raw: _View, types: dict[str, Any], on_bad: Any) -> Any:
        from pyarrow import csv

        o = self.options
        return csv.open_csv(
            raw,
            read_options=csv.ReadOptions(
                encoding=self.encoding,
                skip_rows=o.skip_rows,
                autogenerate_column_names=True,  # the header is read as a row, then named
                use_threads=False,  # rows numbered in order, for the messages
                block_size=self.block,
            ),
            parse_options=csv.ParseOptions(
                delimiter=o.delimiter,
                quote_char=o.quote,
                newlines_in_values=True,
                invalid_row_handler=on_bad,
            ),
            convert_options=csv.ConvertOptions(
                column_types=types,
                strings_can_be_null=False,  # `null_values` are applied here, as given
                quoted_strings_can_be_null=False,
                null_values=[],
            ),
        )

    def _nulls(self, column: pa.Array) -> pa.Array:
        import pyarrow as pa
        import pyarrow.compute as pc

        if not self.options.null_values:
            return column
        null = pc.is_in(column, value_set=pa.array(self.options.null_values, pa.string()))
        return pc.if_else(null, pa.scalar(None, pa.string()), column)

    def _unopened(self, exc: BaseException) -> HandlerError:
        text = str(exc)  # only pyarrow's fixed texts are matched; none is shown
        skipped = self.options.skip_rows
        if skipped and text.startswith("Could not skip"):
            return _empty(
                f"{self.item.label} has no rows after the {skipped} skipped",
                "Lower skip_rows (csv={'skip_rows': N}): it skips the lines before the header.",
            )
        if text.startswith("Empty CSV file"):
            return _empty(f"{self.item.label} is empty")
        return unreadable("CSV_UNREADABLE", self.item.label, exc)

    def _unclosed(self) -> HandlerError:
        """CSV_UNTERMINATED_QUOTE naming the row the quote opened on: pyarrow reads the rest
        of the file into that value, so it is the last row pyarrow reads."""
        bad: set[int] = set()  # the rows of the wrong width, by number: a block that grows
        rows = 0  # reads some again

        def count(row: Any) -> str:
            bad.add(row.number if row.number is not None else -len(bad))
            return "skip"

        try:
            for batch in self._parsed(count):
                rows += batch.num_rows
            row = self.options.skip_rows + rows + len(bad)
        except _RowTooLong as long:  # the open value runs on past the limit
            row = long.row
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "CSV_UNTERMINATED_QUOTE",
            f"{self.item.label}, row {row}: a quoted value opens there and never closes",
            "The file may be cut short: copy it again. If its values are quoted with another "
            "character, say which: csv={'quote': \"'\"} (a quote inside a quoted value is "
            "written twice).",
        )

    def _too_long(self, row: int) -> HandlerError:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "CSV_ROW_TOO_LONG",
            f"{self.item.label}, row {row}: longer than {human_size(self.limit)}, the most "
            "FilesConfig max_csv_row_bytes lets a row hold",
            "Check that the file is the one you meant (a CSV row is rarely that long); to read "
            "it, raise the limit: toft.init(files=FilesConfig(max_csv_row_bytes=N)).",
        )

    def _bad_row(self, row: Any) -> HandlerError:
        where = "the header has" if self.options.header else "the first row has"
        at = f", row {row.number}" if row.number is not None else ""
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "CSV_BAD_ROW",
            f"{self.item.label}{at}: {row.actual_columns} fields, where {where} "
            f"{row.expected_columns}",
            f"Check the delimiter (now {self.options.delimiter!r}; e.g. csv={{'delimiter': "
            "';'}) and the quotes: a value holding the delimiter or a line break must be "
            "quoted.",
        )


def _warn_about_names(first: _File, options: CsvOptions, warn: Warn) -> None:
    label = first.item.label
    if first.renamed:
        warn(
            Issue(
                "COLUMNS_RENAMED",
                f"{label}: header names that were empty or repeated were given names: "
                + ", ".join(f"`{n}`" for n in first.renamed),
                "Use these names in columns= and csv={'types': ...}; to change them, fix the "
                "file's header.",
            )
        )
    if first.count == 1 and first.header is not None:
        given = first.header[0] or ""
        other = next((d for d in DELIMITERS if d != options.delimiter and d in given), None)
        if other is not None:
            warn(
                Issue(
                    "CSV_ONE_COLUMN",
                    f"{label} has one column, and its header holds {other!r}, which may be "
                    "the delimiter",
                    f"Pass the delimiter: csv={{'delimiter': {other!r}}}.",
                )
            )


@dataclass
class _Stats:
    """What the values of one column, in every file read, allow it to be."""

    kinds: set[str] = field(default_factory=lambda: set(PATTERNS))
    seen: bool = False  # a value that is not null
    leading_zero: bool = False  # a number written 0N...
    fits_int64: bool = True
    digits: int = 0  # the widest integer part, leading zeros left out
    scale: int = 0  # the widest fraction
    nanos: bool = False  # a time with more than 6 digits of fraction

    def add(self, column: pa.Array) -> None:
        import pyarrow as pa
        import pyarrow.compute as pc

        values = pc.utf8_trim_whitespace(column.drop_null())
        if len(values) == 0:
            return
        self.seen = True
        self.kinds = {k for k in self.kinds if _all(values, PATTERNS[k])}
        if self.kinds & {"int", "decimal"}:
            self.leading_zero = self.leading_zero or _any(values, r"^[-+]?0\d")
            self.digits = max(self.digits, _widest(values, r"^-?0*(\d*).*$", r"\1"))
            self.scale = max(self.scale, _widest(values, r"^[^.]*\.?", ""))
        if "int" in self.kinds and self.fits_int64:
            self.fits_int64 = casts(values, pa.int64())
        if self.kinds & {"timestamp", "timestamptz", "time"}:
            self.nanos = self.nanos or _any(values, r"\.\d{7}")
        for kind, type_ in self._checked().items():  # the values must be real dates and times
            if kind in self.kinds and not casts(values, type_):
                self.kinds.discard(kind)

    def _checked(self) -> dict[str, pa.DataType]:
        import pyarrow as pa

        unit = "ns" if self.nanos else "us"
        return {
            "date": pa.date32(),
            "timestamp": pa.timestamp(unit),
            "timestamptz": pa.timestamp(unit, "UTC"),
            "time": pa.time64(unit),
        }

    def decide(self) -> tuple[pa.DataType, bool]:
        """The column's type, and whether it is text only because no exact type holds it."""
        import pyarrow as pa

        kinds = self.kinds
        if not self.seen:
            return pa.string(), False
        if "bool" in kinds:
            return pa.bool_(), False
        if kinds & {"int", "decimal"} and self.leading_zero:
            return pa.string(), False  # codes and ids: 007 stays 007
        if "int" in kinds and self.fits_int64:
            return pa.int64(), False
        if "decimal" in kinds:  # whole numbers past int64 too
            if self.digits + self.scale <= 38:
                return pa.decimal128(38, self.scale), False
            return pa.string(), True
        if "number" in kinds:
            return pa.string(), True
        return next((t for k, t in self._checked().items() if k in kinds), pa.string()), False


class _Plan:
    """Each column's type: from `types` when given, else from every file's values, added a
    batch at a time. The columns are the first file's; a name `types` gives that it has not
    is COLUMN_NOT_FOUND."""

    def __init__(self, first: _File, options: CsvOptions) -> None:
        self.names, self.options = first.names, options
        for name in options.types:
            if name not in self.names:
                raise no_typed_column(first.item.label, name, self.names, "csv")
        self.stats = {n: _Stats() for n in self.names if n not in options.types}

    def add(self, batch: pa.RecordBatch) -> None:
        for name, column in self.stats.items():
            column.add(batch.column(name))

    def decide(self, warn: Warn) -> dict[str, pa.DataType]:
        plan: dict[str, pa.DataType] = {}
        kept: list[str] = []
        for name in self.names:
            if name in self.options.types:
                plan[name] = arrow_type(self.options.types[name])
                continue
            plan[name], as_text = self.stats[name].decide()
            if as_text:
                kept.append(name)
        if kept:
            warn(
                Issue(
                    "CSV_KEPT_AS_TEXT",
                    ", ".join(f"`{n}`" for n in kept) + " kept as text: no exact type holds "
                    "their numbers (more than 38 digits, an exponent, NaN or infinity)",
                    f"To read them as numbers, pass csv={{'types': {{{kept[0]!r}: 'double'}}}} "
                    "(approximate), or a decimal128(P, S) that holds them.",
                )
            )
        return plan


def _cast(item: Input, row: int, batch: pa.RecordBatch, schema: pa.Schema) -> pa.RecordBatch:
    """The text batch as `schema`; CSV_CAST_FAILED names the column and the row."""
    import pyarrow as pa

    arrays = []
    for target, column in zip(schema, batch.columns, strict=True):
        if pa.types.is_string(target.type):
            arrays.append(column)
            continue
        try:
            arrays.append(cast_text(column, target.type))
        except CastFailed as failed:
            what = (
                "text cannot be read as that type"
                if failed.at is None
                else f"row {row + failed.at} holds a value that is not one"
            )
            raise cast_failed("CSV_CAST_FAILED", item.label, target, what, "csv") from None
    return pa.RecordBatch.from_arrays(arrays, schema=schema)


def _all(values: pa.Array, pattern: str) -> bool:
    import pyarrow.compute as pc

    return bool(pc.all(pc.match_substring_regex(values, pattern, ignore_case=True)).as_py())


def _any(values: pa.Array, pattern: str) -> bool:
    import pyarrow.compute as pc

    return bool(pc.any(pc.match_substring_regex(values, pattern)).as_py())


def _widest(values: pa.Array, pattern: str, replacement: str) -> int:
    import pyarrow.compute as pc

    kept = pc.replace_substring_regex(values, pattern, replacement)
    return pc.max(pc.utf8_length(kept)).as_py() or 0


class _Quotes:
    """Whether a CSV text ends inside a quoted value, read as pyarrow reads it: a quote opens
    a value only where the value starts (after a delimiter or a line end), "" inside one is a
    quote, and the next quote closes it; any other quote is a character. The first `skip`
    lines are passed over unread, as pyarrow skips them. The text comes in pieces (`feed`);
    one regex takes each stretch of whole values, so the scan runs at the regex engine's
    speed, never a Python loop per character."""

    def __init__(self, quote: str, delimiter: str, skip: int) -> None:
        q, starts = re.escape(quote), f"[{re.escape(delimiter)}\\r\\n]"
        # plain text, a quoted value that closes, or a quote that opens nothing
        self._whole = re.compile(
            f"(?:[^{q}]++|(?<={starts}){q}(?:[^{q}]++|{q}{q})*+{q}|(?<!{starts}){q})*+"
        )
        self._rest = re.compile(f"(?:[^{q}]++|{q}{q})*+{q}")  # the rest of an open value
        self._line = re.compile(r"\r\n?|\n")
        self.quote, self.skip = quote, skip
        self.open = False  # inside a quoted value
        self._before = "\n"  # the character before the text held: the file starts a value
        self._held = ""  # what the next piece decides: trailing quotes, a CR while skipping
        self._started = False

    def feed(self, piece: str, final: bool) -> None:
        if piece and not self._started:
            piece, self._started = piece.removeprefix("\ufeff"), True  # pyarrow drops a BOM
        text, self._held = self._held + piece, ""
        pos = 0
        while self.skip and pos < len(text):
            line = self._line.search(text, pos)
            if line is None:
                return
            if line.group() == "\r" and line.end() == len(text) and not final:
                self._held = "\r"  # a CR LF may be cut between the pieces
                return
            self.skip, pos = self.skip - 1, line.end()
        if self.skip:
            return
        self._scan(self._before + text[pos:], final)

    def _scan(self, text: str, final: bool) -> None:
        # a quote at the end may be the first of "" or close a value: the next piece says
        end = len(text) if final else max(len(text.rstrip(self.quote)), 1)
        pos = 1
        while pos < end:
            if self.open:
                closed = self._rest.match(text, pos, end)
                if closed is None:
                    break
                self.open, pos = False, closed.end()
            else:
                pos = self._whole.match(text, pos, end).end()  # type: ignore[union-attr]
                if pos < end:  # stopped at a quote whose value does not close here
                    self.open, pos = True, pos + 1
        self._before, self._held = text[end - 1], text[end:]


def _decode_strictly(item: Input, file: _View, options: CsvOptions) -> bool:
    """Every byte of `file` (`item`'s, held) decodes as the encoding (ENCODING_MISMATCH with
    the offset of the first that does not), and the file holds more than blanks (CSV_EMPTY).
    Returns whether the text ends inside a quoted value."""
    encoding = options.encoding
    decoder = codecs.getincrementaldecoder(encoding)()
    quotes = _Quotes(options.quote, options.delimiter, options.skip_rows)
    offset, text, lines = 0, False, 0
    try:
        while True:
            chunk = file.read(CHUNK)
            pending = len(decoder.getstate()[0])  # bytes held from the chunk before
            try:
                decoded = decoder.decode(chunk, final=not chunk)
            except UnicodeDecodeError as exc:
                raise _mismatch(item, encoding, offset - pending + exc.start) from None
            except UnicodeError as exc:  # no byte named: UTF-16 with no byte order mark
                raise _undecoded(item, encoding, lines + 1, exc) from None
            text = text or bool(decoded.strip(BLANK))
            lines += decoded.count("\n")
            quotes.feed(decoded, final=not chunk)
            if not chunk:
                break
            offset += len(chunk)
    except OSError as exc:
        raise unreadable("CSV_UNREADABLE", item.label, exc) from None
    if not text:
        raise _empty(f"{item.label} is empty")
    return quotes.open


def _mismatch(item: Input, encoding: str, offset: int) -> HandlerError:
    other = _suggest(item, encoding)
    why = _why(other)
    if other in (name for _, name in BOMS) and offset == 0:
        why = f"it starts with {other}'s byte order mark, and {why}"
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "ENCODING_MISMATCH",
        f"{item.label} is not {encoding} text: byte {offset} (from 0) does not decode",
        f"Pass the file's encoding: csv={{'encoding': {other!r}}} ({why}).",
    )


def _undecoded(item: Input, encoding: str, line: int, exc: UnicodeError) -> HandlerError:
    """CSV_UNREADABLE for bytes `encoding` failed on without naming one, from `line` on."""
    failed = unreadable("CSV_UNREADABLE", f"{item.label}, line {line}", exc)
    other = _suggest(item, encoding)
    return HandlerError(
        failed.category,
        failed.code,
        f"{failed.message}: its bytes are not {encoding} text",
        f"Pass the file's encoding: csv={{'encoding': {other!r}}} ({_why(other)}).",
    )


# a byte order mark, and the encoding that reads it (UTF-32's first: FF FE 00 00 starts
# with UTF-16's FF FE)
BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def _marked(item: Input) -> str | None:
    """The encoding the file's byte order mark names, if it starts with one of UTF-16's or
    UTF-32's (UTF-8's is read as UTF-8)."""
    with item.open() as file:
        start = file.read(4)
    return next((name for bom, name in BOMS if start.startswith(bom)), None)


def _why(other: str) -> str:
    if other == "latin-1":
        return "it decodes any byte: check that the text reads right"
    return "the whole file decodes as it"


def _suggest(item: Input, encoding: str) -> str:
    """The encoding the file's byte order mark names, or the first of utf-8 and cp1252
    (other than `encoding`), that the whole file decodes as; else latin-1, which decodes any
    byte."""
    try:
        marked = _marked(item)
    except OSError:
        marked = None
    for candidate in (*((marked,) if marked else ()), "utf-8", "cp1252"):
        if candidate == codecs.lookup(encoding).name:
            continue
        decoder = codecs.getincrementaldecoder(candidate)()
        try:
            with item.open() as file:
                while chunk := file.read(CHUNK):
                    decoder.decode(chunk)
                decoder.decode(b"", final=True)
        except (UnicodeDecodeError, OSError):
            continue
        return candidate
    return "latin-1"


def _empty(message: str, hint: str = "") -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "CSV_EMPTY",
        message,
        hint or "Check that the file was written completely: a CSV file starts with its header.",
    )
