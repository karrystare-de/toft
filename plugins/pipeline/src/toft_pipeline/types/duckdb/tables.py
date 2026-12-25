"""DuckDB over Arrow tables in memory: what a direct function runs a step's op on.

It is the DuckDB a run's step has (`engine`), with the same limits, except that it may open no
file at all and has nowhere to spill: the tables are the caller's, and so is what comes out.

A run reads its step's rows from a Parquet file, which keeps fewer types than Arrow and DuckDB
have, and its result goes to one. `read_back` and `_written` do to a column what the file would
have done, so an op sees the same columns here and the same ones come out."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from itertools import starmap
from typing import Any

import pyarrow as pa

from toft.core.arrow import holds, is_list_view, no_file_holds, retyped
from toft.core.dsl import Compiled
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import needs
from toft.core.rules import Verdict
from toft.core.sql import Stoppable, ident, sandboxed, sql_error
from toft_pipeline._common import views
from toft_pipeline.ops import Check, Input
from toft_pipeline.types.duckdb import engine

# Rows in a batch of what comes out. A batch holds a column's text in one piece, which DuckDB
# ends at 2 GiB with an error: of this few rows no text is so long that they reach it
_BATCH = 2048
MAX_DIGITS = 38  # a decimal's in DuckDB: of more, a file's is read as a DOUBLE
_ANOTHER_TYPE = "Cast the column to another type first, or leave it out."
_KEPT_EXTENSIONS = ("arrow.uuid", "arrow.json")  # Arrow's types that Parquet has too
# By their id, the DuckDB types a Parquet file has none for, and what COPY writes them as
_WRITTEN = {
    "hugeint": "DOUBLE",
    "uhugeint": "DOUBLE",
    "bignum": "VARCHAR",
    "bit": "VARCHAR",
    "enum": "VARCHAR",
    "timestamp_s": "TIMESTAMP",
}
_KEY_TWICE = ("Arrow map contains duplicate key", "Map keys must be unique")  # DuckDB's words
_MORE_MEMORY = (
    "A direct function holds all its rows in memory. Give it fewer or narrower columns, or more "
    "memory: toft.init(pipeline=PipelineConfig(memory_bytes=N)). Or save a pipeline with the "
    "step: a run spills to disk."
)


@contextmanager
def opened(tables: Sequence[pa.Table], *, memory_bytes: int, threads: int) -> Iterator[Tables]:
    """`tables` as the views a step's SELECT reads, called as `views` says. DuckDB is
    closed when the block ends."""
    with needs("duckdb", "a direct function cannot run", engine.IN_MAIN_OR_A_RUNTIME):
        import duckdb
    limits = engine.limited(memory_bytes, threads)
    names = views(len(tables))
    with closing(sandboxed(lambda: duckdb.connect(config=limits), None)) as con:
        yield Tables(con, dict(zip(names, map(read_back, tables), strict=True)))


class Tables:
    """Arrow tables a step's op runs on. A failed query is a `HandlerError` that keeps no row's
    value, as a run's is."""

    def __init__(self, con: Stoppable[Any], tables: Mapping[str, pa.Table]) -> None:
        self._con = con
        self.inputs = tuple(starmap(self._register, tables.items()))  # as the op is told of them

    def _register(self, view: str, table: pa.Table) -> Input:
        if not self._takes(view, table):
            # one by one, as DuckDB's words name the type and not the column
            taken = (self._takes(view, table.select([n])) for n in range(table.num_columns))
            field = table.schema.field(list(taken).index(False))
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "COLUMN_NOT_READ",
                f"DuckDB can't read the column `{field.name}` ({field.type})",
                _ANOTHER_TYPE,
            )
        _, described = engine.ran(self._con, f"DESCRIBE {ident(view)}")
        columns = {name: kind for name, kind, *_ in described}
        return Input(
            ident(view),
            columns,
            lambda part: engine.type_of(self._con, part, ident(view)),
            lambda sql: engine.ran(self._con, sql)[1],
        )

    def _takes(self, view: str, table: pa.Table) -> bool:
        """Make `table` the view `view`, or say that a column's type is none DuckDB reads."""
        import duckdb

        try:
            self._con.register(view, table)
        except (duckdb.Error, pa.ArrowException):  # its words may hold a value
            return False
        return True

    def select(self, query: Compiled) -> pa.Table:
        """The rows of a step's SELECT, which is read as a run reads it (`engine.columns_of`)."""
        import duckdb

        engine.columns_of(self._con, query)
        try:
            rows = self._con.run(lambda db: _read_all(db, query.sql))
        except (duckdb.Error, pa.ArrowException, OSError) as exc:
            if any(words in str(exc) for words in _KEY_TWICE):
                raise HandlerError(
                    ErrorCategory.UNSUPPORTED,
                    "COLUMN_NOT_READ",
                    "it reads or makes a map with one key twice",
                    "Give each key of a map one value, or leave the column out. DuckDB takes "
                    "such a map from a file alone, as in a pipeline.",
                ) from None
            error = sql_error(
                exc,
                query.sql,
                raises=query.raises,
                look=lambda sql: self._con.execute(sql).fetchall(),
            )
            if "Out of Memory Error" in str(exc) or isinstance(exc, duckdb.OutOfMemoryException):
                error.hint = _MORE_MEMORY
            raise error from None
        return _cast(rows, engine.plain_bool)

    def verdicts(self, check: Check) -> list[Verdict]:
        """Whether the one table keeps each of the check's rules."""
        return engine.verdicts(self._con, check)


# -- what a file makes of a column -------------------------------------------------------------


def read_back(table: pa.Table) -> pa.Table:
    """`table` as DuckDB would read it from a step's file. Refused is what a run refuses: two
    columns of one name, and no column at all."""
    if not table.num_columns:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "the table has no columns",
            "Give it a table with at least one column.",
        )
    table = as_read(table.rename_columns(engine.read_names(table.schema, "the table has")))
    odd = no_file_holds(table.schema)
    if odd is not None:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "COLUMN_NOT_READ",
            f"no step's file can hold the column `{odd.name}` ({odd.type}), so no step reads it",
            _ANOTHER_TYPE,
        )
    return table


def as_read(table: pa.Table) -> pa.Table:
    """`table` with each column that DuckDB would read from a file as another type as that type."""
    return _cast(table, _read)


def _digits(type_: pa.DataType) -> pa.DataType:
    """Text for a decimal that is to be a DOUBLE: Arrow's own cast is not to the nearest one."""
    wide = pa.types.is_decimal256(type_) and type_.precision > MAX_DIGITS
    return pa.string() if wide else type_


def _read(type_: pa.DataType) -> pa.DataType:
    """What a column of a plain type is once a file held it."""
    t = pa.types
    if t.is_duration(type_):  # Parquet has none, so its numbers are left
        return pa.int64()
    if t.is_float16(type_):
        return pa.float32()
    if t.is_decimal256(type_):
        small = type_.precision <= MAX_DIGITS
        return pa.decimal128(type_.precision, type_.scale) if small else pa.float64()
    if t.is_timestamp(type_) and type_.unit in ("s", "ms"):
        return pa.timestamp("us", type_.tz)
    if isinstance(type_, pa.BaseExtensionType) and type_.extension_name not in _KEPT_EXTENSIONS:
        return retyped(type_.storage_type, _read)
    return type_


def _cast(table: pa.Table, leaf: Callable[[pa.DataType], pa.DataType]) -> pa.Table:
    """`table` with each plain type in it as `leaf` gives it, and lists of a fixed size and
    dictionaries of dictionaries plain ones; columns that hold nothing of the kind are left as
    they are."""
    t = pa.types

    def other(type_: pa.DataType) -> bool:
        twice = t.is_dictionary(type_) and t.is_dictionary(type_.value_type)
        return twice or t.is_fixed_size_list(type_) or leaf(type_) != type_

    for place, field in enumerate(table.schema):
        if not holds(field.type, other):
            continue
        made = retyped(field.type, leaf)
        try:
            if holds(field.type, is_list_view):  # pyarrow loses values as it casts one
                raise pa.ArrowNotImplementedError
            column = table.column(place).cast(retyped(field.type, _digits)).cast(made)
        except pa.ArrowException:  # its words hold the value
            raise _not_read_as(field, made) from None
        table = table.set_column(place, field.with_type(made), column)
    return table


def _not_read_as(field: pa.Field, made: pa.DataType) -> HandlerError:
    """COLUMN_NOT_READ for the column `field`, which pyarrow can't cast to `made`."""
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "COLUMN_NOT_READ",
        f"the column `{field.name}` ({field.type}) can't be read as {made}, which it would be in "
        "a pipeline",
        "Cast the column to that type first, or leave it out.",
    )


def _read_all(db: Any, sql: str) -> pa.Table:
    """The rows of `sql`, with each column as COPY writes it to a file."""
    query = db.sql(sql)
    written = [
        f"{made} AS {ident(name)}"
        for name, kind in zip(query.columns, query.types, strict=True)
        if (made := _written(ident(name), kind)) is not None
    ]
    if written:
        query = db.sql(f"SELECT * REPLACE ({', '.join(written)}) FROM (\n{sql}\n)")
    return query.to_arrow_reader(_BATCH).read_all()


def _written(column: str, kind: Any) -> str | None:
    """`column`, of DuckDB type `kind`, as COPY writes it; None when that is as it is."""
    if kind.id == "time with time zone":  # as the time it is in UTC
        return f"timezone('UTC', {column})::TIME"
    made, changed = _file_type(kind)
    return f"{column}::{made}" if changed else None


def _file_type(kind: Any) -> tuple[str, bool]:
    """The DuckDB type a file has for `kind`, and whether it is another."""
    if kind.id in _WRITTEN:
        return _WRITTEN[kind.id], True
    inner = [(name, *_file_type(child)) for name, child in engine.inner_kinds(kind)]
    changed = any(is_other for _, _, is_other in inner)
    if kind.id in ("list", "array"):
        return f"{inner[0][1]}[]", changed or kind.id == "array"
    if kind.id == "map":
        return f"MAP({', '.join(made for _, made, _ in inner)})", changed
    if kind.id == "struct":
        return f"STRUCT({', '.join(f'{ident(n)} {made}' for n, made, _ in inner)})", changed
    return str(kind), False
