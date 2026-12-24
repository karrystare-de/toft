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
import io
import re
import threading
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
    refuse_changed,
    same_columns,
    unreadable,
)
from toft_files.sources import Input

if TYPE_CHECKING:
    import pyarrow as pa

CHUNK = 1 << 20  # bytes decoded at a time while checking the encoding
KEPT_BYTES = 64 << 20  # the text kept between the passes, so small files are read once
BLOCK = 1 << 20  # bytes pyarrow parses at a time, at first: it grows for a longer row
# the text the plan pools before it asks its type questions: a dozen pyarrow calls a batch,
# whatever its size, made 2,000 files of two rows slow; a block's batch is asked at once
POOLED_BYTES = BLOCK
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
        file = _File(item, options, config.max_csv_row_bytes, config.max_csv_columns)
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


class HandleView:
    """One reader's view of the held file's handle, from its start, at a place of its own.
    Every pyarrow reader of a file reads the one handle, and pyarrow reads ahead on a thread
    of its own: a reader given up on (a column count's probe) can still read after the next
    has started from the top. So each read goes to the view's own place, the seek and the
    read together under the handle's `lock`, and no view moves another. Closing a reader
    leaves the handle open for the next pass."""

    def __init__(self, raw: IO[bytes], lock: threading.Lock) -> None:
        self._raw, self._lock, self._at = raw, lock, 0

    def read(self, size: int = -1) -> bytes:
        with self._lock:
            self._raw.seek(self._at)
            data = self._raw.read(size)
        self._at += len(data)
        return data

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_CUR:
            offset += self._at
        elif whence == io.SEEK_END:
            with self._lock:
                offset += self._raw.seek(0, io.SEEK_END)
        self._at = offset
        return offset

    def tell(self) -> int:
        return self._at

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

    def __init__(self, item: Input, options: CsvOptions, limit: int, max_columns: int) -> None:
        self.item, self.options, self.limit, self.max_columns = item, options, limit, max_columns
        self.block = min(BLOCK, limit)
        name = codecs.lookup(options.encoding).name
        # pyarrow reads UTF-8 itself (a BOM included); other encodings through Python's codec
        self.encoding = "utf8" if name in ("utf-8", "utf-8-sig") else options.encoding
        self.count = 0
        self.header: list[str | None] | None = None
        self.names: list[str] = []
        self.renamed: list[str] = []
        self._raw: IO[bytes] | None = None
        self._last: HandleView | None = None  # the view made last: how far a pass read
        self._lock = threading.Lock()  # each view's seek and read of `_raw`, together
        self._going: tuple[pa.RecordBatch | None, Iterator[pa.RecordBatch]] | None = None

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
                if self._going is not None:  # a read the pass did not go on with
                    self._going[1].close()
                self._raw = self._going = None

    def read_header(self) -> None:
        """Check the bytes decode, count the columns and read the header: the file's first
        pass, while it is held."""
        unclosed = _decode_strictly(self.item, self._view(), self.options)
        self._refuse_part()
        self.count = self._count()
        if self.count > self.max_columns:  # before pyarrow holds an array of each
            raise self._too_wide()
        if unclosed:
            raise self._unclosed()
        self.header = self._header() if self.options.header else None
        self.names, self.renamed = column_names(self.header, self.count)

    def _view(self) -> HandleView:
        assert self._raw is not None, "a pass reads the file while it is held"
        self._last = HandleView(self._raw, self._lock)
        return self._last

    def _refuse_part(self) -> None:
        """SOURCE_CHANGED unless the pass that ends now read as many bytes as the file held."""
        assert self._raw is not None and self._last is not None
        refuse_changed(self.item, self._raw, self._last.tell())

    def batches(self) -> Iterator[tuple[int, pa.RecordBatch]]:
        """The data rows as text (null where `null_values` says), named, each batch with the
        CSV row number of its first row. A row with too many or too few fields fails. The
        file is opened for the pass unless it is held."""
        import pyarrow as pa

        with self.held():
            row = self.options.skip_rows + 1
            skip_header = self.options.header
            for batch in self._texts():
                if skip_header:
                    batch, row, skip_header = batch.slice(1), row + 1, False
                if batch.num_rows:
                    yield row, pa.RecordBatch.from_arrays(self._nulls(batch), names=self.names)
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
                        self._refuse_part()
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
        """How many columns the first row has. Told a row's width, pyarrow names the first row
        of another (`_odd_row`): told one column, then two, the first row is the first such
        row of one of them. pyarrow's own guess at each column's type took 15 s for 100,000
        columns."""
        one = self._odd_row(1)
        if one is None:
            return 1
        two = self._odd_row(2)
        if two is not None and two[0] < one[0]:  # the first row is one column wide
            return 1
        return one[1]

    def _odd_row(self, width: int) -> tuple[int, int] | None:
        """The first row pyarrow reads that is not `width` columns wide, as (its number, its
        width); None when every row of the first block is."""
        import pyarrow as pa

        found: list[tuple[int, int]] = []

        def odd(row: Any) -> str:
            found.append((row.number, row.actual_columns))
            return "error"  # the first is enough

        names = [f"f{i}" for i in range(width)]
        try:
            reader = self._open({n: pa.string() for n in names}, odd, names=names, odd=found)
        except _RowTooLong as long:
            raise self._too_long(long.row) from None
        if reader is not None:
            reader.close()
        return found[0] if found else None

    def _header(self) -> list[str | None]:
        """The first row's texts. The read goes on from there in the pass that follows, while
        the file is held: a wide file costs pyarrow as much to open as to read."""
        texts = self._text()
        first = next(texts, None)
        self._going = (first, texts)
        return [] if first is None else [c[0].as_py() for c in first.slice(0, 1).columns]

    def _texts(self) -> Iterator[pa.RecordBatch]:
        """The rows as text, from where the header's read left off, else from the start."""
        if self._going is None:
            yield from self._text()
            return
        (first, texts), self._going = self._going, None
        try:
            if first is not None:
                yield first
                yield from texts
        finally:
            texts.close()

    def _open(
        self,
        types: dict[str, Any],
        on_bad: Any,
        *,
        names: list[str] | None = None,
        odd: list[Any] | None = None,
    ) -> Any:
        """pyarrow's reader of the held file, from its start, its columns `names` (else
        f0, f1, ...). A first row longer than the block grows it (`_grown`), and the reader
        starts again. None once `on_bad` has failed the read, noting a row in `odd`."""
        import pyarrow as pa

        while True:
            try:
                return self._csv(self._view(), types, on_bad, names)
            except pa.ArrowException as exc:
                if odd:
                    return None
                if not self._grown(exc, self.options.skip_rows + 1):  # no row in the block
                    raise self._unopened(exc) from None
            except OSError as exc:
                raise unreadable("CSV_UNREADABLE", self.item.label, exc) from None

    def _csv(
        self, raw: HandleView, types: dict[str, Any], on_bad: Any, names: list[str] | None
    ) -> Any:
        from pyarrow import csv

        o = self.options
        return csv.open_csv(
            raw,
            read_options=csv.ReadOptions(
                encoding=self.encoding,
                skip_rows=o.skip_rows,
                column_names=names,
                autogenerate_column_names=names is None,  # the header is read as a row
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

    def _nulls(self, batch: pa.RecordBatch) -> list[pa.Array]:
        """The batch's columns, null where `null_values` says: every column in one call, each
        then sliced from it (a call a column took 100 µs)."""
        import pyarrow as pa
        import pyarrow.compute as pc

        if not self.options.null_values:
            return batch.columns
        values = pa.concat_arrays(batch.columns)
        null = pc.is_in(values, value_set=pa.array(self.options.null_values, pa.string()))
        values = pc.if_else(null, pa.scalar(None, pa.string()), values)
        rows = batch.num_rows
        return [values.slice(i * rows, rows) for i in range(batch.num_columns)]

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

    def _too_wide(self) -> HandlerError:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "CSV_TOO_WIDE",
            f"{self.item.label}: {self.count:,} columns, more than the {self.max_columns:,} "
            "FilesConfig max_csv_columns lets a file have",
            "Check the delimiter and that the file is the one you meant; to read it, raise the "
            "limit: toft.init(files=FilesConfig(max_csv_columns=N)).",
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
    """What the values of one column, in every file read, allow it to be (`_Plan.add`)."""

    kinds: set[str] = field(default_factory=lambda: set(PATTERNS))
    seen: bool = False  # a value that is not null
    leading_zero: bool = False  # a number written 0N...
    fits_int64: bool = True
    digits: int = 0  # the widest integer part, leading zeros left out
    scale: int = 0  # the widest fraction
    nanos: bool = False  # a time with more than 6 digits of fraction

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
        times = _time_types(self.nanos)
        return next((t for k, t in times.items() if k in kinds), pa.string()), False


class _Plan:
    """Each column's type: from `types` when given, else from every file's values, added a
    batch at a time and asked of in pools of POOLED_BYTES. The columns are the first file's;
    a name `types` gives that it has not is COLUMN_NOT_FOUND."""

    def __init__(self, first: _File, options: CsvOptions) -> None:
        self.names, self.options = first.names, options
        for name in options.types:
            if name not in self.names:
                raise no_typed_column(first.item.label, name, self.names, "csv")
        self.stats = {n: _Stats() for n in self.names if n not in options.types}
        self._pool: list[pa.RecordBatch] = []
        self._pooled = 0

    def add(self, batch: pa.RecordBatch) -> None:
        """Pool the batch's values (any file's: each has the first file's columns), and narrow
        the stats once the pool holds POOLED_BYTES."""
        if not self.stats:
            return
        self._pool.append(batch)
        self._pooled += batch.nbytes
        if self._pooled >= POOLED_BYTES:
            self._ask()

    def _ask(self) -> None:
        """Narrow each column's stats by the pooled values: every column at once, a pyarrow
        call per question asked, never per column (a CSV of 100,000 columns took 2.4 ms a
        column)."""
        import pyarrow as pa

        pool, self._pool, self._pooled = self._pool, [], 0
        if not pool:
            return
        stats = list(self.stats.values())
        if len(pool) == 1:  # a block's batch: no copy (100,000 columns are 100,000 calls)
            columns = [pool[0].column(n) for n in self.stats]
        else:
            columns = [pa.concat_arrays([b.column(n) for b in pool]) for n in self.stats]
        values = _Stacked.of(columns)
        for i in values.present:
            stats[i].seen = True
        for kind, pattern in PATTERNS.items():
            for i in values.failing([i for i in values.present if kind in stats[i].kinds], pattern):
                stats[i].kinds.discard(kind)
        numbers = [i for i in values.present if stats[i].kinds & {"int", "decimal"}]
        for i in values.matching([i for i in numbers if not stats[i].leading_zero], r"^[-+]?0\d"):
            stats[i].leading_zero = True
        digits = values.widest(numbers, r"^-?0*(\d*).*$", r"\1")
        for i, width in digits.items():
            stats[i].digits = max(stats[i].digits, width)
        for i, width in values.widest(numbers, r"^[^.]*\.?", "").items():
            stats[i].scale = max(stats[i].scale, width)
        for i in numbers:  # past 18 digits a whole number may not fit: cast it to know
            if "int" in stats[i].kinds and stats[i].fits_int64 and digits.get(i, 0) > 18:
                stats[i].fits_int64 = casts(values.column(i), pa.int64())
        times = [i for i in values.present if stats[i].kinds & {"timestamp", "timestamptz", "time"}]
        for i in values.matching([i for i in times if not stats[i].nanos], r"\.\d{7}"):
            stats[i].nanos = True
        for nanos in (False, True):  # the values must be real dates and times
            for kind, type_ in _time_types(nanos).items():
                having = [
                    i for i in values.present if kind in stats[i].kinds and stats[i].nanos is nanos
                ]
                for i in values.not_casting(having, type_):
                    stats[i].kinds.discard(kind)

    def decide(self, warn: Warn) -> dict[str, pa.DataType]:
        self._ask()  # what is pooled still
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


def _time_types(nanos: bool) -> dict[str, pa.DataType]:
    """The types a date or time column is read as, its values checked to cast to."""
    import pyarrow as pa

    unit = "ns" if nanos else "us"
    return {
        "date": pa.date32(),
        "timestamp": pa.timestamp(unit),
        "timestamptz": pa.timestamp(unit, "UTC"),
        "time": pa.time64(unit),
    }


@dataclass(frozen=True)
class _Stacked:
    """A batch's text columns stacked into one array, nulls left out and blanks trimmed, with
    the column (by position) of each value: a question is asked of the columns named, all in
    one pyarrow call, and answered for each column by a group-by."""

    values: pa.Array
    columns: pa.Array  # the column of each value
    present: list[int]  # the columns with a value

    @classmethod
    def of(cls, columns: Sequence[pa.Array]) -> _Stacked:
        import pyarrow as pa
        import pyarrow.compute as pc

        rows = len(columns[0])
        ends = pa.array(range(rows, rows * len(columns) + 1, rows), pa.int64())
        which = pa.RunEndEncodedArray.from_arrays(ends, pa.array(range(len(columns)), pa.int64()))
        values = pa.concat_arrays([c.cast(pa.string()) for c in columns])
        valid = pc.is_valid(values)
        kept = pc.run_end_decode(which).filter(valid)
        present = pc.unique(kept).to_pylist()
        return cls(pc.utf8_trim_whitespace(values.filter(valid)), kept, sorted(present))

    def _of(self, columns: Sequence[int]) -> tuple[pa.Array, pa.Array]:
        """The values of `columns`, and the column of each."""
        import pyarrow as pa
        import pyarrow.compute as pc

        if len(columns) == len(self.present):
            return self.values, self.columns
        keep = pc.is_in(self.columns, value_set=pa.array(columns, pa.int64()))
        return self.values.filter(keep), self.columns.filter(keep)

    def column(self, i: int) -> pa.Array:
        return self._of([i])[0]

    def _by_column(self, columns: pa.Array, answers: pa.Array, how: str) -> dict[int, Any]:
        import pyarrow as pa

        table = pa.table({"column": columns, "answer": answers})
        grouped = table.group_by("column").aggregate([("answer", how)])
        answered = grouped[f"answer_{how}"].to_pylist()
        return dict(zip(grouped["column"].to_pylist(), answered, strict=True))

    def failing(self, columns: Sequence[int], pattern: str) -> list[int]:
        """The columns with a value `pattern` does not match (in any case)."""
        import pyarrow.compute as pc

        if not columns:
            return []
        values, which = self._of(columns)
        matched = pc.match_substring_regex(values, pattern, ignore_case=True)
        if pc.all(matched).as_py():
            return []
        return [i for i, all_ in self._by_column(which, matched, "all").items() if not all_]

    def matching(self, columns: Sequence[int], pattern: str) -> list[int]:
        """The columns with a value `pattern` matches."""
        import pyarrow.compute as pc

        if not columns:
            return []
        values, which = self._of(columns)
        matched = pc.match_substring_regex(values, pattern)
        if not pc.any(matched).as_py():
            return []
        return [i for i, any_ in self._by_column(which, matched, "any").items() if any_]

    def widest(self, columns: Sequence[int], pattern: str, replacement: str) -> dict[int, int]:
        """Each column's longest value once `pattern` is replaced by `replacement`."""
        import pyarrow.compute as pc

        if not columns:
            return {}
        values, which = self._of(columns)
        lengths = pc.utf8_length(pc.replace_substring_regex(values, pattern, replacement))
        return self._by_column(which, lengths, "max")

    def not_casting(self, columns: Sequence[int], type_: pa.DataType) -> list[int]:
        """The columns with a value that does not cast to `type_`: all asked at once, then
        each, when one does not."""
        if not columns or casts(self._of(columns)[0], type_):
            return []
        return [i for i in columns if not casts(self.column(i), type_)]


class QuoteScan:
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


def _decode_strictly(item: Input, file: HandleView, options: CsvOptions) -> bool:
    """Every byte of `file` (`item`'s, held) decodes as the encoding (ENCODING_MISMATCH with
    the offset of the first that does not), and the file holds more than blanks (CSV_EMPTY).
    Returns whether the text ends inside a quoted value."""
    encoding = options.encoding
    decoder = codecs.getincrementaldecoder(encoding)()
    quotes = QuoteScan(options.quote, options.delimiter, options.skip_rows)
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
