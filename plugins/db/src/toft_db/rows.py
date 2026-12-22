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

if TYPE_CHECKING:
    import pyarrow as pa

Convert = Callable[[Any], Any]


@dataclass(frozen=True)
class ResultColumn:
    """One column of a query's rows: its name, its Arrow type, and how a value the driver gave
    becomes one Arrow takes (None: as it is)."""

    name: str
    type: pa.DataType
    convert: Convert | None = None


def schema_of(columns: Sequence[ResultColumn]) -> pa.Schema:
    """The rows' schema; DUPLICATE_COLUMNS when two columns share a name, as a lake table
    could not take them."""
    import pyarrow as pa

    names = [c.name for c in columns]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "DUPLICATE_COLUMNS",
            f"the query gives two columns named {twice[0]!r}",
            "Give each column a name of its own in the query: SELECT a.id AS order_id, "
            "b.id AS customer_id ...",
        )
    return pa.schema([pa.field(c.name, c.type) for c in columns])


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
    return pa.RecordBatch.from_arrays(arrays, schema=schema_of(columns))


def columns_batch(columns: Sequence[ResultColumn]) -> pa.RecordBatch:
    """The columns, with no rows: the first batch of every query, and the only one of a query
    that finds none. DUPLICATE_COLUMNS when two share a name."""
    return batch_of([], columns)


def read_lob(value: Any) -> Any:
    """A LOB object's whole value (text or bytes); any other value as it is."""
    return value.read() if hasattr(value, "read") else value


def as_int(value: Any) -> int:
    """A whole number a driver gave as a decimal (`Decimal('7')`)."""
    return int(value)


def unconstrained(column: str, scale: int) -> Issue:
    """UNCONSTRAINED_NUMBER: a number column with no declared scale, read at `scale` places."""
    return Issue(
        "UNCONSTRAINED_NUMBER",
        f"{column}: a number with no declared precision is read as a decimal with {scale} "
        "places; a value with more fails rather than rounds",
        "Cast it in the query (CAST(x AS NUMBER(18, 2)), x::numeric(18, 2)), or set "
        "number_scale for this call (--oracle number_scale=N or --postgres number_scale=N).",
    )


def _does_not_fit(column: ResultColumn) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "VALUE_DOES_NOT_FIT",
        f"column {column.name!r} holds a value that does not fit {column.type}",
        "Cast the column in the query to a type that holds it (a wider decimal, or text), or "
        "raise number_scale for this call when it is a decimal with more places.",
    )
