"""A query's rows as Arrow (light: pyarrow is imported where it is used).

Each engine decides every column's Arrow type from what its driver describes, before a row
is read (`ResultColumn`): it gives them first, as a batch of no rows (`columns_batch`), so
what takes the rows can refuse a column before one is fetched. Each fetch of rows goes to
`batch_of`, which builds one record batch of those types. A value that does not fit its type
fails, never rounds: a decimal with more places than the column's scale, a number too large.
The error names the column and the type, never the value.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql_text import sql_tokens

if TYPE_CHECKING:
    import pyarrow as pa

Convert = Callable[[Any], Any]

_IN_A_LAKE, _MOST_DIGITS = 38, 76  # of a decimal: in a lake table, and in Arrow


@dataclass(frozen=True)
class ResultColumn:
    """One column of a query's rows: its name, its Arrow type, and how a value the driver gave
    becomes one Arrow takes (None: as it is)."""

    name: str
    type: pa.DataType
    convert: Convert | None = None


def refuse_twice(names: Sequence[str], sql: str, platform: str) -> None:
    """DUPLICATE_COLUMNS when two of a query's columns share a name, as a lake table could not
    take them. It says which two, and the name unless that may be a value."""
    first: dict[str, int] = {}
    for place, name in enumerate(names, start=1):
        if first.setdefault(name, place) == place:
            continue
        said = may_say(name, sql, platform)
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "DUPLICATE_COLUMNS",
            f"columns {first[name]} and {place} of the query "
            + (f"are both called `{name}`" if said else "have the same name"),
            "Give each column a name of its own in the query: SELECT a.id AS order_id, "
            "b.id AS customer_id ...",
        )


def may_say(name: str, sql: str, platform: str) -> bool:
    """Whether an error may hold `name`: a plain word that `sql` does not write in quotes, where
    a value may stand. A column with no name of its own has its whole text for one."""
    quoted = (t for t in sql_tokens(sql, platform) if t.kind in ("name", "string"))
    asked = name.casefold()
    return name.isidentifier() and not any(
        asked in sql[token.start : token.end].casefold() for token in quoted
    )


def batch_of(rows: Sequence[Sequence[Any]], columns: Sequence[ResultColumn]) -> pa.RecordBatch:
    """One record batch of `rows`, each column built with its own type."""
    import pyarrow as pa

    arrays = []
    for i, column in enumerate(columns):
        values = [row[i] for row in rows]
        if column.convert is not None:
            values = [None if v is None else column.convert(v) for v in values]
        try:
            arrays.append(pa.array(values, type=column.type))
        except (pa.ArrowException, OverflowError, TypeError, ValueError):
            raise _does_not_fit(column) from None  # pyarrow's message holds the value
    schema = pa.schema([pa.field(column.name, column.type) for column in columns])
    return pa.RecordBatch.from_arrays(arrays, schema=schema)


def columns_batch(columns: Sequence[ResultColumn], sql: str, platform: str) -> pa.RecordBatch:
    """The columns of `sql`, with no rows: the first batch of every query, and the only one of a
    query that finds none. DUPLICATE_COLUMNS when two share a name."""
    refuse_twice([column.name for column in columns], sql, platform)
    return batch_of([], columns)


def read_lob(value: Any) -> Any:
    """A LOB object's whole value (text or bytes); any other value as it is."""
    return value.read() if hasattr(value, "read") else value


def as_int(value: Any) -> int:
    """A whole number a driver gave as a decimal (`Decimal('7')`)."""
    return int(value)


def decimal_type(precision: int, scale: int) -> pa.DataType:
    """The Arrow decimal for a number declared with `precision` digits, `scale` of them after the
    point. A database has two kinds that Arrow writes nowhere: a scale below 0 (whole hundreds) and
    one above the precision (0.00012 as (3, 5)). A number of up to 38 digits is no wider here where
    it can be helped, as a lake table takes no more; Arrow itself takes 76."""
    import pyarrow as pa

    if scale < 0:
        whole = precision - scale
        precision, scale = whole if precision > _IN_A_LAKE else min(_IN_A_LAKE, whole), 0
    precision, scale = min(_MOST_DIGITS, max(precision, scale)), min(_MOST_DIGITS, scale)
    wide = precision > _IN_A_LAKE
    return pa.decimal256(precision, scale) if wide else pa.decimal128(precision, scale)


def unconstrained(column: str, scale: int) -> Issue:
    """UNCONSTRAINED_NUMBER: a number column with no declared scale, read at `scale` places."""
    return Issue(
        "UNCONSTRAINED_NUMBER",
        f"{column}: a number with no declared precision is read as a decimal with {scale} "
        "places; a value with more fails rather than rounds",
        "Cast it in the query (CAST(x AS NUMBER(18, 2)), x::numeric(18, 2)), or set "
        "number_scale for this call (--oracle number_scale=N or --postgres number_scale=N).",
    )


def no_such_moment(names: Sequence[str]) -> HandlerError:
    """VALUE_DOES_NOT_FIT for a date or a time that Python has not, in one of the columns `names`,
    or somewhere when nobody can say where. A driver gives up on all rows of that fetch."""
    said = " or ".join(repr(name) for name in names)
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "VALUE_DOES_NOT_FIT",
        f"{f'column {said}' if said else 'a column'} holds a date or a time that can't be read: "
        "one from before the year 1 or after 9999, 24:00 or infinity",
        "Cast the column in the query to text (valid_to::text on PostgreSQL, TO_CHAR(valid_to, "
        "'SYYYY-MM-DD') on Oracle), or turn such a value into none: NULLIF(valid_to, 'infinity').",
    )


def _does_not_fit(column: ResultColumn) -> HandlerError:
    import pyarrow as pa

    nan = " NaN is no decimal: x::float8 reads it." if pa.types.is_decimal(column.type) else ""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "VALUE_DOES_NOT_FIT",
        f"column {column.name!r} holds a value that does not fit {column.type}",
        "Cast the column in the query to a type that holds it (a wider decimal, or text), or "
        f"raise number_scale for this call when it is a decimal with more places.{nan}",
    )
