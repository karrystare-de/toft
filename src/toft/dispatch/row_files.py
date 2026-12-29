"""Record batches as files: Parquet, CSV, JSON, JSON Lines and XML, in the option blocks of
`toft.dispatch.files` (light: pyarrow is imported where it is used).

A `RowFormat` is one format with its options (`row_format`): `refuse_columns` refuses a schema
the format can't hold before a row is read, and `write` writes the batches as they come, none
held. `files.write` and `db.download` both write with them; files' Excel writer is a
`RowFormat` of its own (`toft_files.types.excel.writer`), since only it may import openpyxl.

JSON, JSON Lines and XML are written with the standard library, one text a value, by Arrow's
own casts: a whole number or a decimal keeps every digit, a date or a time is ISO 8601. What a
format can't hold is refused, never changed: a union or a map in JSON, bytes in any text
format, a NaN in JSON, a control character in XML; and so is, in every format, a value that
is none of its type (text that is not UTF-8, a time of day past midnight). Messages name the
column, never a value, and never repeat what pyarrow says (it may quote one).
"""

from __future__ import annotations

import codecs
import contextlib
import io
import itertools
import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import IO, TYPE_CHECKING, Any, Protocol

from toft.core.arrow import decimal_texts, has_exponent
from toft.core.config import Config
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.files import CsvOptions, JsonOptions, ParquetOptions, XmlOptions, written_records

if TYPE_CHECKING:
    import pyarrow as pa

NAMED = 10  # the columns a message names; the rest it counts
GROUP_BYTES = 128 << 20  # what a row group of Parquet holds, unpacked
SLICE = 10_000  # the rows made text at a time: a table's batch may be all of it
CAST_HINT = "Cast the column to text first, or write it as Parquet."
DURATION_HINT = (
    "Such a file can't say whether a duration's number is of seconds or of parts of one. Make it a "
    "number of seconds or a text first, or write it as Parquet or Excel."
)
PARQUET_HINT = "Cast the column to a type Parquet holds first."


class RowWriter(Protocol):
    """An open file of one format: batches of its schema in, then closed."""

    def write_batch(self, batch: pa.RecordBatch) -> None: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class RowFormat:
    """A format rows are written in. `open` opens a writer on a file for a schema: it raises
    an Arrow error for a type the format can't hold, writes nothing before that, and names a
    value it can't write itself (`refused_value`), or leaves it to pyarrow's error. `rows` is
    the most a file holds (None: as many as come)."""

    name: str
    open: Callable[[IO[bytes], pa.Schema], RowWriter]
    rows: int | None = None

    def refuse_columns(self, schema: pa.Schema) -> None:
        """TYPE_NOT_WRITABLE naming each column the format can't hold (a list or bytes in a CSV
        file), before a row is read."""
        import pyarrow as pa

        if self._takes(schema):
            return
        holds = {t: self._takes(pa.schema([("c", t)])) for t in set(schema.types)}
        refused = [f for f in schema if not holds[f.type]]
        bad = [f"`{f.name}` ({f.type})" for f in refused]
        hint = PARQUET_HINT if self.name == "parquet" else CAST_HINT
        if hint is CAST_HINT and refused and all(_holds_duration(f.type) for f in refused):
            hint = DURATION_HINT
        raise _invalid(
            f"{_a(self.name)} file can't hold {some(bad) or 'a column'}", hint, "TYPE_NOT_WRITABLE"
        )

    def refuse_rows(self, count: int) -> None:
        """TOO_MANY_ROWS for more rows than a file of this format holds."""
        if self.rows is not None and count > self.rows:
            raise _invalid(
                f"{_a(self.name)} file holds {self.rows:,} rows, and there are more; nothing "
                "was written",
                "Write it as Parquet or CSV, or a part of the rows to each of several files.",
                "TOO_MANY_ROWS",
            )

    def write(
        self, batches: Iterator[pa.RecordBatch], sink: IO[bytes], schema: pa.Schema | None = None
    ) -> int:
        """Write `batches` to `sink` as they come; how many rows. `schema` is theirs, for a
        source that may have none. What the source raises passes by; a value the format can't
        hold is VALUE_NOT_WRITABLE, naming its column."""
        if schema is None:
            first = next(batches)
            schema, batches = first.schema, itertools.chain((first,), batches)
        self.refuse_columns(schema)
        rows, writer = 0, self.open(sink, schema)
        try:
            for batch in batches:
                if not batch.num_rows:  # a source may give its columns first, with no row
                    continue
                self.refuse_rows(rows + batch.num_rows)
                self._refuse_no_values(batch)
                self._put(writer, batch)
                rows += batch.num_rows
        except BaseException:
            with contextlib.suppress(Exception):  # the first failure is the one to report
                writer.close()
            raise
        writer.close()
        return rows

    def _put(self, writer: RowWriter, batch: pa.RecordBatch) -> None:
        import pyarrow as pa

        try:
            writer.write_batch(batch)
        except pa.ArrowException:  # its text may quote the value
            raise refused_value(self.name, self._refused_alone(batch)) from None

    def _refused_alone(self, batch: pa.RecordBatch) -> str | None:
        """The first column the writer refuses when each is written alone, to nowhere."""
        import pyarrow as pa

        for i, f in enumerate(batch.schema):
            try:
                alone = self.open(io.BytesIO(), pa.schema([f]))
                alone.write_batch(batch.select([i]))
                alone.close()
            except pa.ArrowException:
                return f.name
        return None

    def _refuse_no_values(self, batch: pa.RecordBatch) -> None:
        """VALUE_NOT_WRITABLE for a column holding what is no value of its type, as Arrow says
        of all its data: pyarrow's writers write it as it is (a CSV no one can read), or as
        words of their own."""
        import pyarrow as pa

        for name, column in zip(batch.schema.names, batch.columns, strict=True):
            try:
                column.validate(full=True)
            except pa.ArrowInvalid as exc:
                why = f"no value of its type, {column.type}"
                if "UTF8" in str(exc):
                    why = "text that is not UTF-8"
                raise refused_value(self.name, name, why) from None

    def _takes(self, schema: pa.Schema) -> bool:
        """Whether the format holds every type of `schema`: its writer opens, and takes a row of
        nulls, since pyarrow's refuse some types only once a row comes."""
        import pyarrow as pa

        try:  # written to memory: an OSError is Parquet's word on a type, not a disk's
            writer = self.open(io.BytesIO(), schema)
        except (pa.ArrowException, OSError):
            return False
        nulls = [pa.nulls(1, type_) for type_ in schema.types]
        try:
            writer.write_batch(pa.record_batch(nulls, schema=schema))
            writer.close()
        except pa.ArrowNotImplementedError:
            return False
        except pa.ArrowInvalid:  # a null, where the schema wants none
            pass
        return True


def row_format(fmt: str, options: Config | None = None) -> RowFormat:
    """`fmt` with its option block (its defaults when None), refused if it says how a file is
    read (`validate_for_writing`)."""
    if fmt == "parquet":
        parquet = options if isinstance(options, ParquetOptions) else ParquetOptions()
        return RowFormat(fmt, lambda sink, schema: _parquet(sink, schema, parquet))
    if fmt == "csv":
        csv = options if isinstance(options, CsvOptions) else CsvOptions()
        csv.validate_for_writing()
        return RowFormat(fmt, lambda sink, schema: _CsvWriter(sink, schema, csv))
    if fmt in ("json", "jsonl"):
        js = options if isinstance(options, JsonOptions) else JsonOptions()
        js.validate_for_writing()
        path = js.records.split(".") if js.records else []
        lines = fmt == "jsonl"
        return RowFormat(fmt, lambda sink, schema: _JsonWriter(sink, schema, path, lines))
    if fmt == "xml":
        xml = options if isinstance(options, XmlOptions) else written_records()
        xml.validate_for_writing()
        names = [name for _, name in xml.steps()]
        return RowFormat(fmt, lambda sink, schema: _XmlWriter(sink, schema, names))
    raise ValueError(f"{fmt} is written by its own plugin")


# -- errors ---------------------------------------------------------------------------------------


def _invalid(message: str, hint: str, code: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


def refused_value(
    fmt: str, column: str | None, why: str = "", hint: str | None = None
) -> HandlerError:
    """VALUE_NOT_WRITABLE: a value in `column` (None: which one is not known) can't be
    written as `fmt`, and `why` when it is known. It never holds the value."""
    subject = "the value" if column is None else f"a value in `{column}`"
    return _invalid(
        f"{subject} can't be written as {fmt}{f' ({why})' if why else ''}; nothing was written",
        hint or (PARQUET_HINT if fmt == "parquet" else CAST_HINT),
        "VALUE_NOT_WRITABLE",
    )


def _a(fmt: str) -> str:
    return f"{'an' if fmt in ('xml', 'xlsx') else 'a'} {fmt}"


def some(named: Sequence[str]) -> str:
    """The first of `named`, and how many more."""
    more = len(named) - NAMED
    return ", ".join(named[:NAMED]) + (f" and {more} more" if more > 0 else "")


def _refuse_twice(names: Sequence[str], fmt: str) -> None:
    """DUPLICATE_COLUMNS for a name two columns have: a reader of the file keeps one of them,
    or can't tell which is meant. (A CSV's or a sheet's reader names the second anew.)"""
    seen: set[str] = set()
    twice = dict.fromkeys(name for name in names if name in seen or seen.add(name))
    if twice:
        raise _invalid(
            f"two columns are named {some([f'`{name}`' for name in twice])}, and {_a(fmt)} "
            "file holds each name once",
            "Rename or drop one of them before writing (table.rename_columns([...])).",
            "DUPLICATE_COLUMNS",
        )


def _holds_bytes(type_: pa.DataType) -> bool:
    """Whether a column of `type_` holds bytes, at any depth."""
    import pyarrow as pa

    t = pa.types
    return _holds(type_, t.is_binary, t.is_large_binary, t.is_fixed_size_binary, t.is_binary_view)


def _holds_duration(type_: pa.DataType) -> bool:
    """Whether a column of `type_` holds a duration, at any depth."""
    import pyarrow as pa

    return _holds(type_, pa.types.is_duration)


def _holds(type_: pa.DataType, *kinds: Callable[[pa.DataType], bool]) -> bool:
    import pyarrow as pa

    t = pa.types
    if isinstance(type_, pa.BaseExtensionType):
        return _holds(type_.storage_type, *kinds)
    if t.is_dictionary(type_):
        return _holds(type_.value_type, *kinds)
    if t.is_nested(type_):
        return any(_holds(type_.field(i).type, *kinds) for i in range(type_.num_fields))
    return any(is_kind(type_) for is_kind in kinds)


# -- Parquet and CSV: pyarrow's writers -----------------------------------------------------------


def _parquet(sink: IO[bytes], schema: pa.Schema, options: ParquetOptions) -> RowWriter:
    import pyarrow as pa

    _refuse_twice(schema.names, "parquet")
    if any(pa.types.is_fixed_size_list(t) and t.list_size == 0 for t in schema.types):
        raise pa.ArrowNotImplementedError("a list of no items is written, and can't be read")
    codec = options.compression
    return _ParquetWriter(sink, schema, compression=None if codec == "none" else codec)


class _ParquetWriter:
    """Parquet through Arrow's writer, no row group of it with more than about `GROUP_BYTES`: a
    reader unpacks a part of one at a time, and refuses a large one that is packed small."""

    def __init__(self, sink: IO[bytes], schema: pa.Schema, compression: str | None) -> None:
        import pyarrow.parquet as pq

        self._writer = pq.ParquetWriter(sink, schema, compression=compression)

    def write_batch(self, batch: pa.RecordBatch) -> None:
        parts = batch.nbytes // GROUP_BYTES + 1
        rows = -(-batch.num_rows // parts) if parts > 1 else None
        self._writer.write_batch(batch, row_group_size=rows)

    def close(self) -> None:
        self._writer.close()


class _CsvWriter:
    """CSV through Arrow's writer, which writes UTF-8 and knows no string view (what a polars
    DataFrame gives): each is turned into what it takes, and its text into `encoding`. It writes a
    decimal's zero as `0E-10`: the lines of a batch with one are written here (`_lines`)."""

    def __init__(self, sink: IO[bytes], schema: pa.Schema, options: CsvOptions) -> None:
        import pyarrow as pa
        import pyarrow.csv as pacsv

        self._schema = pa.schema(
            [
                f.with_type(pa.large_string()) if pa.types.is_string_view(f.type) else f
                for f in schema
            ]
        )
        self._cast = self._schema != schema
        for f in self._schema:  # the writer takes bytes that happen to be text
            if _holds_bytes(f.type) or _holds_duration(f.type):  # or a bare number, of what?
                raise pa.ArrowInvalid("no text of its own")
        plain = codecs.lookup(options.encoding).name == "utf-8"
        self._recoded = None if plain else _Transcoded(sink, options.encoding)
        write = pacsv.WriteOptions(
            include_header=options.header,
            delimiter=options.delimiter,
            null_string=options.null_text,
        )
        self._sink, self._options = self._recoded or sink, options
        self._writer = pacsv.CSVWriter(self._sink, self._schema, write_options=write)

    def write_batch(self, batch: pa.RecordBatch) -> None:
        for name, column in zip(batch.schema.names, batch.columns, strict=True):
            try:
                _refuse_far(column)
            except ValueRefused as exc:
                raise refused_value("csv", name, str(exc)) from None
        batch = batch.cast(self._schema) if self._cast else batch
        lines = self._lines(batch)
        if lines is None:
            self._writer.write_batch(batch)
        else:
            self._sink.write(lines)

    def _lines(self, batch: pa.RecordBatch) -> bytes | None:
        """The lines of `batch`, as pyarrow writes them but with the digits of every decimal, and
        `""` for a null alone in its line, which would be blank, and so no row to a reader. None
        when it writes these itself: with neither."""
        import pyarrow as pa
        import pyarrow.compute as pc

        t = pa.types
        columns = [c.dictionary_decode() if t.is_dictionary(c.type) else c for c in batch.columns]
        null = self._options.null_text
        if len(columns) == 1 and columns[0].null_count and not null:
            null = '""'
        elif not any(t.is_decimal(c.type) and has_exponent(c) for c in columns):
            return None
        quote, two, none, end = (pa.scalar(s, pa.large_string()) for s in ('"', '""', "", "\n"))
        texts = []
        for column in columns:
            if t.is_decimal(column.type):
                text = decimal_texts(column)
            else:
                text = pc.cast(column, pa.large_string())
            if t.is_string(column.type) or t.is_large_string(column.type):
                doubled = pc.replace_substring(text, quote.as_py(), two.as_py())
                text = pc.binary_join_element_wise(quote, doubled, quote, none)
            texts.append(pc.fill_null(text, null))
        between = pa.scalar(self._options.delimiter, pa.large_string())
        lines = pc.binary_join_element_wise(*texts, between)
        lines = pc.binary_join_element_wise(lines, none, end)
        return lines.buffers()[2].slice(0, pc.sum(pc.binary_length(lines)).as_py()).to_pybytes()

    def close(self) -> None:
        self._writer.close()
        if self._recoded is not None:
            self._recoded.finish()


class _Transcoded:
    """A sink for Arrow's CSV writer, which writes UTF-8: its text re-encoded into `encoding`
    as one stream, so a byte order mark is written once (a character the encoding lacks is
    ENCODING_FAILED, naming the encoding only)."""

    def __init__(self, sink: IO[bytes], encoding: str) -> None:
        self.sink = sink
        self._encoding = encoding
        self._decoder = codecs.getincrementaldecoder("utf-8")()
        self._encoder = codecs.getincrementalencoder(encoding)()
        self.closed = False

    def write(self, data: Any) -> int:
        self._encode(self._decoder.decode(bytes(data)))
        return len(data)

    def finish(self) -> None:
        """The bytes an encoding ends its text with (iso2022_jp's last shift)."""
        self._encode("", final=True)

    def _encode(self, text: str, final: bool = False) -> None:
        try:
            self.sink.write(self._encoder.encode(text, final))
        except UnicodeEncodeError:
            raise _invalid(
                f"a value holds a character {self._encoding} cannot write",
                "Write the file as utf-8 (the default), or as an encoding that has every "
                "character of the rows.",
                "ENCODING_FAILED",
            ) from None

    def flush(self) -> None:
        self.sink.flush()

    def close(self) -> None:
        self.closed = True


# -- JSON and XML: a text a value -----------------------------------------------------------------


class ValueRefused(Exception):
    """A value of the column being written has no form in the format; why, for the message."""


def _refuse_far(column: pa.Array) -> None:
    """ValueRefused for a date in a year Arrow has no text for: it writes `<value out of range:
    N>`, or in a time zone another year. Only the first and the last date are asked."""
    import pyarrow as pa
    import pyarrow.compute as pc

    if pa.types.is_dictionary(column.type):
        _refuse_far(column.dictionary_decode())
        return
    if pa.types.is_timestamp(column.type):
        plain = pa.timestamp(column.type.unit)
    elif pa.types.is_date(column.type):
        plain = column.type
    else:
        return
    ends = pc.min_max(column)
    for end in (ends["min"], ends["max"]):
        if (end.cast(plain).cast(pa.string()).as_py() or "").startswith("<"):
            raise ValueRefused("a date in a year past 32767")


def texts_of(column: pa.Array) -> list[str | None]:
    """Each value of a column of single values as text, None for a null: Arrow's cast, which
    keeps every digit, with dates and times as ISO 8601. An Arrow error for a type with no
    such text (a duration: a number of what?), ValueRefused for a date with none."""
    import pyarrow as pa
    import pyarrow.compute as pc

    t, type_ = pa.types, column.type
    if isinstance(type_, pa.BaseExtensionType):
        return texts_of(column.storage)
    if t.is_dictionary(type_):
        return texts_of(column.dictionary_decode())
    if t.is_nested(type_) or t.is_duration(type_) or _holds_bytes(type_):
        raise pa.ArrowNotImplementedError("no single text")
    _refuse_far(column)
    if t.is_decimal(type_):
        return decimal_texts(column).to_pylist()
    text = pc.cast(column, pa.large_string())
    if t.is_timestamp(type_):
        text = pc.replace_substring(text, " ", "T", max_replacements=1)
        if type_.tz is not None:  # +0200: a basic offset in an extended time
            text = pc.replace_substring_regex(text, r"([+-]\d\d)(\d\d)$", r"\1:\2")
    return text.to_pylist()


def _json_texts(column: pa.Array) -> list[str]:
    """Each value of `column` as JSON text."""
    import pyarrow as pa
    import pyarrow.compute as pc

    t, type_ = pa.types, column.type
    if isinstance(type_, pa.BaseExtensionType):
        return _json_texts(column.storage)
    if t.is_dictionary(type_):
        return _json_texts(column.dictionary_decode())
    if t.is_struct(type_):
        return _json_objects(column, [f.name for f in type_])
    lists = (t.is_list, t.is_large_list, t.is_fixed_size_list, t.is_list_view, t.is_large_list_view)
    if any(is_list(type_) for is_list in lists):
        items = iter(_json_texts(column.flatten()))  # a null list's own items left out
        return [
            "null" if n is None else f"[{', '.join(itertools.islice(items, n))}]"
            for n in pc.list_value_length(column).to_pylist()
        ]
    texts = texts_of(column)
    if t.is_floating(type_):
        return ["null" if v is None else _json_float(v) for v in texts]
    if t.is_integer(type_) or t.is_decimal(type_) or t.is_boolean(type_) or t.is_null(type_):
        return ["null" if v is None else v for v in texts]
    return [json.dumps(v, ensure_ascii=False) for v in texts]


def _json_objects(column: pa.StructArray, names: list[str]) -> list[str]:
    import pyarrow as pa

    if len(set(names)) != len(names):
        raise pa.ArrowInvalid("two fields of one name")
    keys = [json.dumps(name, ensure_ascii=False) for name in names]
    values = [_json_texts(field) for field in column.flatten()]
    return [
        "{" + ", ".join(f"{k}: {v}" for k, v in zip(keys, row, strict=True)) + "}"
        if there
        else "null"
        for there, *row in zip(column.is_valid().to_pylist(), *values, strict=True)
    ]


def _json_float(text: str) -> str:
    if text in ("nan", "-nan", "inf", "-inf"):
        raise ValueRefused("NaN or an infinity, and JSON has no number for it")
    return text if "." in text or "e" in text else f"{text}.0"  # 2.0 stays a decimal number


class TextRowWriter:
    """What the writers of text share (JSON, XML, and a workbook's sheet): each column of a
    batch as one text a value (`column_texts`), then the rows as text (`rows_text`), a slice
    at a time. `fmt` names the format in messages."""

    fmt: str

    def __init__(self, sink: IO[bytes], schema: pa.Schema) -> None:
        import pyarrow as pa

        for f in schema:  # an Arrow error for a type without a text, before anything is written
            self.column_texts(pa.nulls(0, f.type), f.name)
        self.sink = sink

    def write_batch(self, batch: pa.RecordBatch) -> None:
        for start in range(0, batch.num_rows, SLICE):
            part = batch.slice(start, SLICE)
            columns = []
            for name, column in zip(part.schema.names, part.columns, strict=True):
                try:
                    columns.append(self.column_texts(column, name))
                except ValueRefused as exc:
                    raise refused_value(self.fmt, name, str(exc)) from None
            rows = zip(*columns, strict=True) if columns else [()] * part.num_rows
            self.sink.write(self.rows_text(rows).encode("utf-8"))

    def column_texts(self, column: pa.Array, name: str) -> list[str]:
        """Each value of the column `name` as the text its row holds. An Arrow error for a
        type the format can't hold (it is asked with no value first), ValueRefused for a
        value it can't."""
        raise NotImplementedError

    def rows_text(self, rows: Iterable[tuple[str, ...]]) -> str:
        """The rows, each a tuple of its columns' texts, as they stand in the file."""
        raise NotImplementedError


class _JsonWriter(TextRowWriter):
    """A list of records, each on its own line, at `path` in the document (`data.items`); or
    JSON Lines: the records alone."""

    def __init__(
        self, sink: IO[bytes], schema: pa.Schema, path: Sequence[str], lines: bool
    ) -> None:
        self.fmt = "jsonl" if lines else "json"
        _refuse_twice(schema.names, self.fmt)
        super().__init__(sink, schema)
        self._keys = [json.dumps(name, ensure_ascii=False) + ": " for name in schema.names]
        self._between = "\n" if lines else ",\n"
        head = "".join(f"{{{json.dumps(step, ensure_ascii=False)}: " for step in path)
        self._tail = "" if lines else "\n]" + "}" * len(path) + "\n"
        self._first = True
        self.sink.write(b"" if lines else f"{head}[\n".encode())

    def column_texts(self, column: pa.Array, name: str) -> list[str]:
        return _json_texts(column)

    def rows_text(self, rows: Iterable[tuple[str, ...]]) -> str:
        keys = self._keys
        records = [
            "{" + ", ".join([k + v for k, v in zip(keys, row, strict=True)]) + "}" for row in rows
        ]
        text = self._between.join(records)
        if self.fmt == "jsonl":
            return text + "\n"
        text = text if self._first else self._between + text
        self._first = False
        return text

    def close(self) -> None:
        self.sink.write(self._tail.encode())


# the characters no XML 1.0 document holds, escaped or not
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
# a carriage return is escaped too: a parser reads a bare one as a line feed
_XML_ESCAPES = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;", "\r": "&#13;"})
_XML_FLOATS = {"nan": "NaN", "-nan": "NaN", "inf": "INF", "-inf": "-INF"}  # XML Schema's
_ELEMENT_NAME = re.compile(r"[^\W\d][\w.-]*")


def xml_texts(values: Sequence[str | None]) -> list[str | None]:
    """`values` as text in an XML document, a null still None; ValueRefused for a character no
    XML document holds."""
    if _NOT_XML.search("".join(filter(None, values))):
        raise ValueRefused("a control character, which no XML file holds")
    return [None if v is None else v.translate(_XML_ESCAPES) for v in values]


class _XmlWriter(TextRowWriter):
    """An element a record, at `path` (`orders/order`), holding an element a column. A null and
    an empty text are both an empty element: XML has no null."""

    fmt = "xml"

    def __init__(self, sink: IO[bytes], schema: pa.Schema, path: Sequence[str]) -> None:
        _refuse_unnameable(schema.names)
        _refuse_twice(schema.names, self.fmt)
        super().__init__(sink, schema)
        *above, self._record = path
        self._tail = "".join(f"</{name}>" for name in reversed(above)) + "\n"
        head = "".join(f"<{name}>" for name in above)
        self.sink.write(f'<?xml version="1.0" encoding="UTF-8"?>\n{head}\n'.encode())

    def column_texts(self, column: pa.Array, name: str) -> list[str]:
        import pyarrow as pa

        texts = texts_of(column)
        if pa.types.is_floating(column.type):
            texts = [v if v is None else _XML_FLOATS.get(v, v) for v in texts]
        return [f"<{name}/>" if v is None else f"<{name}>{v}</{name}>" for v in xml_texts(texts)]

    def rows_text(self, rows: Iterable[tuple[str, ...]]) -> str:
        record = self._record
        return "".join([f"<{record}>{''.join(row)}</{record}>\n" for row in rows])

    def close(self) -> None:
        self.sink.write(self._tail.encode())


def _refuse_unnameable(names: Sequence[str]) -> None:
    """COLUMN_NAME_NOT_WRITABLE for a column whose name no element can have (`Order ID`), as
    the parser that reads the file back knows names."""
    bad = [f"column {i} (`{name}`)" for i, name in enumerate(names, 1) if not _element_name(name)]
    if bad:
        raise _invalid(
            f"an xml file names an element after each column, and no element can be named "
            f"after {some(bad)}",
            "Rename them before writing (table.rename_columns([...])): a letter or _ first, "
            "then letters, digits, `.`, `-` and `_`.",
            "COLUMN_NAME_NOT_WRITABLE",
        )


def _element_name(name: str) -> bool:
    """Whether an element can have this name. Parsers differ: a newer one takes letters an
    older one refuses (XML's fifth edition), so a file written on one system might not be
    read on another. A letter that is a form of others (`\u0132` for IJ, `\ufb01` for fi,
    `\u00b2`), which only the newer take, is refused on every system."""
    from xml.parsers import expat

    if not _ELEMENT_NAME.fullmatch(name):  # so nothing in it is markup
        return False
    if any(unicodedata.decomposition(c).startswith("<") for c in name):
        return False
    try:
        expat.ParserCreate().Parse(f"<{name}/>".encode(), True)
    except expat.ExpatError:  # a letter XML's own list of name characters lacks
        return False
    return True


__all__ = [
    "RowFormat",
    "RowWriter",
    "TextRowWriter",
    "ValueRefused",
    "refused_value",
    "row_format",
    "some",
    "texts_of",
    "xml_texts",
]
