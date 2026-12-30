"""An Arrow column's type, rewritten part by part, and the rows of a Parquet file, a few at a time.

A lake keeps fewer types than Arrow has, and so does a step's file. Dataset and the pipeline each
say what theirs makes of a type that holds no others, a function for `retyped`, which does the
lists, maps, structs and dictionaries around it.

Both read a step's file too, however many rows it has and however wide they are, and hold a few MiB
of it at a time (`parquet_reader`).

An interval or a duration is said in one form everywhere rows show (`length_text`,
`lengths_said`), a decimal with its digits (`decimal_text`), and a value that Python has no type for
is a text there (`values`).

Light: pyarrow is imported when it is used."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, BinaryIO

if TYPE_CHECKING:
    import pyarrow as pa
    import pyarrow.parquet as pq

PIECE_BYTES = 16 * 2**20  # of rows in a batch; a row that is wider is one by itself
_A_DAY = 86_400 * 10**9  # in nanoseconds


def retyped(type_: pa.DataType, leaf: Callable[[pa.DataType], pa.DataType]) -> pa.DataType:
    """`type_` with `leaf` applied to each type in it that is not a list, map, struct or
    dictionary; a dictionary becomes its values' type, and every kind of list a plain one."""
    import pyarrow as pa

    t = pa.types
    if t.is_dictionary(type_):
        return retyped(type_.value_type, leaf)
    if t.is_struct(type_):
        return pa.struct([field.with_type(retyped(field.type, leaf)) for field in type_])
    if t.is_map(type_):
        item = type_.item_field.with_type(retyped(type_.item_type, leaf))
        return pa.map_(retyped(type_.key_type, leaf), item, keys_sorted=type_.keys_sorted)
    if is_list(type_):
        return pa.list_(type_.value_field.with_type(retyped(type_.value_type, leaf)))
    return leaf(type_)


def is_list(type_: pa.DataType) -> bool:
    """Whether it is a list of any kind: large, of a fixed size and a view too."""
    import pyarrow as pa

    t = pa.types
    plain = t.is_list(type_) or t.is_large_list(type_) or t.is_fixed_size_list(type_)
    return plain or is_list_view(type_)


def is_list_view(type_: pa.DataType) -> bool:
    import pyarrow as pa

    return pa.types.is_list_view(type_) or pa.types.is_large_list_view(type_)


def holds(type_: pa.DataType, kind: Callable[[pa.DataType], bool]) -> bool:
    """Whether `type_` is of `kind`, or holds one in a list, map, struct or dictionary."""
    return kind(type_) or any(holds(inner, kind) for inner in inner_types(type_))


def structs(type_: pa.DataType) -> Iterator[pa.StructType]:
    """The struct `type_` is, or the first ones in it: not those in a struct's own fields."""
    import pyarrow as pa

    if pa.types.is_struct(type_):
        yield type_
    else:
        for inner in inner_types(type_):
            yield from structs(inner)


def no_file_holds(schema: pa.Schema) -> pa.Field | None:
    """The first column of a type that Arrow writes to no Parquet file, such as an interval, a
    union or a decimal of negative scale; None when a file holds them all."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    for field in schema:
        try:
            pq.write_table(pa.schema([field]).empty_table(), pa.BufferOutputStream())
        except (OSError, pa.ArrowException):
            return field
    return None


def inner_types(type_: pa.DataType) -> list[pa.DataType]:
    """The types `type_` holds one level down: a struct's fields', a map's key and item, a
    list's or dictionary's values; none for a plain type."""
    import pyarrow as pa

    t = pa.types
    if t.is_struct(type_):
        return [field.type for field in type_]
    if t.is_map(type_):
        return [type_.key_type, type_.item_type]
    if t.is_dictionary(type_) or is_list(type_):
        return [type_.value_type]
    return []


# -- a length of time, in words -----------------------------------------------------------------


def length_text(months: int, days: int, nanoseconds: int) -> str:
    """A length of time as DuckDB writes an interval: `1 month 2 days`, `2 days 03:00:00`,
    `-1 day -00:00:01.5`. Each part has its own sign, and none is made of another's: a month has no
    fixed number of days, and a day may have 23 hours."""
    years, months = (_signed(n, months) for n in divmod(abs(months), 12))
    parts = ((years, "year"), (months, "month"), (days, "day"))
    said = [f"{n} {unit}{'s' * (abs(n) != 1)}" for n, unit in parts if n]
    if nanoseconds or not said:
        seconds, part = divmod(abs(nanoseconds), 10**9)
        clock = f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
        rest = f".{part:09d}".rstrip("0") if part else ""
        said.append(f"{'-' * (nanoseconds < 0)}{clock}{rest}")
    return " ".join(said)


def duration_text(nanoseconds: int) -> str:
    """The same of a duration, whose days have 24 hours."""
    days, rest = (_signed(n, nanoseconds) for n in divmod(abs(nanoseconds), _A_DAY))
    return length_text(0, days, rest)


def lengths_said(value: Any) -> Any:
    """`value`, as Arrow gives one to Python, with each interval and duration in it as text; a
    tuple is a list then, as it is in JSON."""
    if isinstance(value, timedelta):
        return duration_text(value // timedelta(microseconds=1) * 1000)
    if isinstance(value, Mapping):
        return {key: lengths_said(inner) for key, inner in value.items()}
    if isinstance(value, tuple) and hasattr(value, "nanoseconds"):  # `pa.MonthDayNano`, which
        return length_text(*value)  # only a process that has pyarrow loaded can hold
    if isinstance(value, list | tuple):
        return [lengths_said(inner) for inner in value]
    return value


# -- decimals ------------------------------------------------------------------------------------

_PLACES = 100  # more than a decimal of Arrow has: a number of JSON's may have a million


def decimal_text(value: Decimal) -> str:
    """`value` with its digits: `0.0000000000`, where `str` says `0E-10`. An Oracle NUMBER is a
    decimal of ten places in toft, so this is what every zero in one is."""
    if not value.is_finite() or abs(int(value.as_tuple().exponent)) > _PLACES:
        return str(value)
    return f"{value:f}"


def as_text(value: Any) -> str:
    """`str(value)`, but for a decimal (`decimal_text`): what `json.dumps` takes as `default`."""
    return decimal_text(value) if isinstance(value, Decimal) else str(value)


def has_exponent(column: pa.Array) -> bool:
    """Whether Arrow writes one of the decimals of `column` with an exponent (`0E-10`), by
    Python's rule: of a scale below 0 each, and otherwise one with more than six zeros first."""
    import pyarrow as pa
    import pyarrow.compute as pc

    type_ = column.type
    precision, scale = type_.precision, type_.scale
    if 0 <= scale <= 6:
        return False
    if scale < 0 or precision <= scale - 6:  # or none is as much as 0.000001
        return column.null_count < len(column)
    if type_.bit_width < 128:  # Arrow does no arithmetic with these
        column = column.cast(pa.decimal128(precision, scale))
    least = pa.scalar(Decimal(1).scaleb(-6), column.type)
    return bool(pc.any(pc.less(pc.abs(column), least)).as_py())


def decimal_texts(column: pa.Array) -> pa.Array:
    """The text of each decimal of `column`, with its digits (`decimal_text`), where Arrow's cast
    has `0E-10`. One that comes often is worked out once."""
    import pyarrow as pa
    import pyarrow.compute as pc

    text = pc.cast(column, pa.large_string())
    if not has_exponent(column):
        return text
    short = pc.match_substring(text, "E")
    found = pc.filter(text, short).dictionary_encode()
    digits = [decimal_text(Decimal(one)) for one in found.dictionary.to_pylist()]
    return pc.replace_with_mask(text, short, pa.array(digits, text.type).take(found.indices))


def _signed(n: int, like: int) -> int:
    return -n if like < 0 else n


# -- cells that Python has no value for ----------------------------------------------------------


def values(column: pa.Array | pa.ChunkedArray) -> list[Any]:
    """Python's value of each cell; where it has none, a text: of a moment to the nanosecond, one
    past its calendar (9999-12-31 in +07:00) or in a zone that nobody knows, and of a text that is
    not UTF-8. Inside a list or a struct too, so that one such value hides no other."""
    import pyarrow as pa

    try:
        return column.to_pylist()
    except (ValueError, OverflowError, LookupError, pa.ArrowException):
        chunks = column.chunks if isinstance(column, pa.ChunkedArray) else [column]
        return [_value(chunk.slice(n, 1)) for chunk in chunks for n in range(len(chunk))]


def _value(one: pa.Array) -> Any:
    """The value of an array's only cell, or the text that stands for it."""
    import pyarrow as pa
    import pyarrow.compute

    t = one.type
    try:
        return one[0].as_py()
    except (ValueError, OverflowError, LookupError, pa.ArrowException):
        if pa.types.is_dictionary(t):
            return _value(one.dictionary_decode())
        if pa.types.is_run_end_encoded(t):
            return _value(pa.compute.run_end_decode(one))
        if pa.types.is_struct(t):
            return {f.name: _value(part) for f, part in zip(t, one.flatten(), strict=True)}
        if pa.types.is_map(t):  # its pairs, as `as_py` gives them
            return [tuple(pair.values()) for pair in values(one[0].values)]
        if is_list(t):
            return values(one[0].values)
        if pa.types.is_duration(t):
            return duration_text(one.cast(pa.int64())[0].as_py() * _NANOSECONDS[t.unit])
        if pa.types.is_string(t) or pa.types.is_large_string(t) or pa.types.is_string_view(t):
            return bytes(one[0].as_buffer()).decode("utf-8", "backslashreplace")
        return one.to_string(skip_new_lines=True)[1:-1]  # `[9999-12-31 23:59:59.000000Z]`


_NANOSECONDS = {"s": 10**9, "ms": 10**6, "us": 10**3, "ns": 1}


# -- a Parquet file, a few rows at a time -------------------------------------------------------


@contextmanager
def parquet_reader(raw: BinaryIO, rows: int) -> Iterator[pa.RecordBatchReader]:
    """The rows of the open Parquet file `raw` in their order, in batches of up to `rows`, fewer
    where they are wide: about `PIECE_BYTES`, but for one wide value that many lists or structs
    hold, which the file has once and nothing in it tells of. What is not taken yet is not read, and
    what was read is let go of, which a dataset's scanner does neither of. A file that is not
    Parquet is refused here, by pyarrow's own error, and a damaged page as its rows are read."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    def opened(**more: object) -> pq.ParquetFile:
        # `pre_buffer` would keep the bytes of every row group it has read until it is closed
        return pq.ParquetFile(raw, pre_buffer=False, buffer_size=2**20, **more)

    with opened() as file:
        meta, schema, texts = file.metadata, file.schema_arrow, _texts(file)

        def batches() -> Iterator[pa.RecordBatch]:
            for n in range(meta.num_row_groups):
                group = meta.row_group(n)
                fit = PIECE_BYTES * group.num_rows // max(group.total_byte_size, 1) + 1
                most = min(rows, fit)
                wide = _may_repeat(group, texts, most)
                if wide:
                    with opened(metadata=meta, read_dictionary=wide) as again:
                        wide = _repeats(again, n, wide, most)
                if not wide:
                    yield from file.iter_batches(most, row_groups=[n])
                    continue
                with opened(metadata=meta, read_dictionary=wide) as again:
                    for batch in again.iter_batches(most, row_groups=[n]):
                        yield from _spelled_out(batch, schema)

        yield pa.RecordBatchReader.from_batches(schema, batches())


def _texts(file: pq.ParquetFile) -> set[str]:
    """The columns of text or bytes that can be read as a dictionary."""
    import pyarrow as pa

    t = pa.types
    kinds = (t.is_string, t.is_large_string, t.is_string_view)
    kinds += (t.is_binary, t.is_large_binary, t.is_binary_view)
    plain = {field.name for field in file.schema_arrow if any(is_(field.type) for is_ in kinds)}
    # a field `b` of a struct `a`, and a column `a.b`, are called the same
    called = Counter(file.schema.column(n).path for n in range(file.metadata.num_columns))
    return {name for name in plain if called[name] == 1}


def _may_repeat(group: pq.RowGroupMetaData, texts: set[str], rows: int) -> list[str]:
    """Those of `texts` that may hold a wide value in many rows of `group`. The file keeps it once,
    in a dictionary, so its own numbers don't say how much `rows` rows of it are."""
    columns = map(group.column, range(group.num_columns))
    return [
        column.path_in_schema
        for column in columns
        if column.has_dictionary_page
        and column.total_uncompressed_size * rows > PIECE_BYTES
        and column.path_in_schema in texts
    ]


def _repeats(file: pq.ParquetFile, group: int, names: list[str], rows: int) -> list[str]:
    """Those of the columns `names`, which `file` gives as dictionaries, that have a value so wide
    that `rows` rows of it are over `PIECE_BYTES`: the first row comes with all of a dictionary."""
    import pyarrow.compute as pc

    first = next(file.iter_batches(1, row_groups=[group], columns=names))

    def longest(name: str) -> int:
        return pc.max(pc.binary_length(first.column(name).dictionary)).as_py() or 0

    return [name for name in names if longest(name) * rows > PIECE_BYTES]


def _spelled_out(batch: pa.RecordBatch, schema: pa.Schema) -> Iterator[pa.RecordBatch]:
    """`batch` with the columns `schema` has, in pieces of about `PIECE_BYTES`: a column that was
    read as a dictionary holds its values once, and each row holds one here."""
    import pyarrow as pa
    import pyarrow.compute as pc

    short = [n for n, field in enumerate(schema) if batch.schema.field(n).type != field.type]
    if not short:
        yield batch
        return
    weights = pa.repeat(pa.scalar(0, pa.int64()), batch.num_rows)
    for n in short:
        lengths = pc.binary_length(batch.column(n).dictionary).cast(pa.int64())
        weights = pc.add(weights, pc.fill_null(lengths.take(batch.column(n).indices), 0))
    ends = pc.cumulative_sum(weights)
    start = before = 0
    while start < batch.num_rows:
        fit = pc.sum(pc.less_equal(ends, before + PIECE_BYTES)).as_py()
        stop = max(fit, start + 1)
        piece = batch.slice(start, stop - start)
        columns = [
            column.dictionary_decode().cast(field.type) if n in short else column
            for n, (column, field) in enumerate(zip(piece.columns, schema, strict=True))
        ]
        yield pa.RecordBatch.from_arrays(columns, schema=schema)
        start, before = stop, ends[stop - 1].as_py()
