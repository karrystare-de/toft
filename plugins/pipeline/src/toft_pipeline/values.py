"""What a variable of a pipeline may hold: one value, or a list of values of one type, which is a
column of a Parquet file by the time a step reads it.

Light: pyarrow is imported for a list alone."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from toft.core.dsl import LIST_COLUMN
from toft.core.sql import ident
from toft_pipeline._common import is_text

if TYPE_CHECKING:
    import pyarrow as pa

# what a variable may be given: what JSON has for one value, and what a notebook has beside it. A
# type stands before the one it is a kind of: a bool is an int to Python, a datetime a date
_TYPES = (bool, int, float, Decimal, str, dt.datetime, dt.date, dt.time)
ONE_VALUE = (*_TYPES, type(None))
# the types that make one column together
_TOGETHER = (*({type_} for type_ in _TYPES), {int, float}, {int, Decimal})
_DIGITS = 38  # the most a DECIMAL of DuckDB's holds

OF_ONE_TYPE = (
    "Give all texts, or all numbers (whole ones or decimals of at most 38 digits, or floats that "
    "hold each one as it is), all true or false, all dates, or all times."
)


def list_column(values: Sequence[Any]) -> pa.Array | None:
    """`values`, a variable's list, as the column that a step reads; None when no one type holds
    them all as they are. A list with no value in it is of the type that goes with any other."""
    import pyarrow as pa

    types = _types(values)
    if types is None or (types and types not in _TOGETHER):
        return None
    if dt.datetime in types and len({one.tzinfo is None for one in _held(values)}) > 1:
        return None
    if dt.time in types and any(one.tzinfo is not None for one in _held(values)):
        return None
    if str in types and not all(map(is_text, _held(values))):
        return None
    try:
        if float in types:
            return pa.array(values, pa.float64())
        if types != {int}:
            made = pa.array(values)
            return None if pa.types.is_decimal256(made.type) else made
        try:
            return pa.array(values, pa.int64())
        except OverflowError:
            return pa.array(values, pa.decimal128(_DIGITS, 0))
    except pa.ArrowInvalid:
        return None


def as_variable(sql: str) -> str:
    """The SELECT of one column `sql`, as the one a variable's values are read from."""
    # newlines around the SQL: a trailing `-- comment` must not swallow the bracket
    return f"SELECT {ident(LIST_COLUMN)} FROM (\n{sql}\n) AS _cut({ident(LIST_COLUMN)})"


def _held(values: Iterable[Any]) -> Iterable[Any]:
    return (one for one in values if one is not None)


def _types(values: Iterable[Any]) -> set[type] | None:
    """The types of `_TYPES` the values are of, with no word of a null; None when one is of
    another."""
    found = set(map(type, values)) - {type(None)}
    known = {next((of for of in _TYPES if issubclass(type_, of)), None) for type_ in found}
    return None if None in known else {type_ for type_ in known if type_ is not None}
