"""What a variable of a pipeline may hold: one value, or a list of values of one type, which is a
column of a Parquet file by the time a step reads it.

Light: pyarrow is imported for a list alone."""

from __future__ import annotations

import datetime as dt
import math
import re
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
_NUMBER = re.compile(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?")
_TRUTHS = {"true": True, "false": False}
_TOO_LONG = "a number of more digits than DuckDB keeps"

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


def said(value: Any, own: Iterable[Any]) -> Any:
    """`value`, given to a run, as what the document's `own` values are: a text that says a number
    is that number when they are numbers, and one that says true or false is that. It stays as
    it is when they are texts, nulls or of no one kind. Raises ValueError, with why and no word
    of the text, when it says none.

    A command line has only text, and a number it can't read back as typed, such as 2.50 or 1e3,
    comes as one."""
    if not isinstance(value, str):
        return value
    kinds = {type(one) for one in own if one is not None}
    if kinds == {bool}:
        if value.lower() not in _TRUTHS:
            raise ValueError("text that is neither")
        return _TRUTHS[value.lower()]
    if kinds and kinds <= {int, float, Decimal}:
        return _number(value, whole=kinds == {int})
    return value


def _number(text: str, *, whole: bool) -> int | float | Decimal:
    """The number `text` says, with every digit: a whole one where the document has whole ones, a
    float that says the same, or else a decimal."""
    if not _NUMBER.fullmatch(text):
        raise ValueError("text that is none")
    try:
        exact = Decimal(text)
    except ArithmeticError:  # an exponent past Decimal's
        raise ValueError(_TOO_LONG) from None
    small = exact.adjusted() < _DIGITS  # so no exponent makes a number that fills the memory
    if small and exact == exact.to_integral_value() and (whole or text.lstrip("+-").isdecimal()):
        return int(exact)
    near = float(text)
    if math.isfinite(near) and Decimal(repr(near)) == exact:
        return near
    places = max(0, -int(exact.as_tuple().exponent))
    if not small or max(places, exact.adjusted() + 1 + places) > _DIGITS:
        raise ValueError(_TOO_LONG)
    return exact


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
