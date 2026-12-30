"""JSON values as Arrow arrays, each value unchanged or refused: `toft.dispatch.jsonrows` makes
its columns here.

pyarrow alone changes some values without a word: a fraction becomes a whole number (10.75 is
10 in an int64 column), a boolean 1.0, a time past midnight another time, and text the list of
its letters; a key a struct's type has not is left out. So every value is made what its type
holds before pyarrow sees it, and one that would change is `Unfit`. Two changes are what the
type itself means: a `double` or `float` column holds the nearest one to each number, and a
text column a number's or a nested value's text (`json_text`).
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Sequence
from decimal import Decimal, Inexact, InvalidOperation, localcontext
from typing import TYPE_CHECKING, Any

from toft.core.arrow import decimal_text

if TYPE_CHECKING:
    import pyarrow as pa

DIGITS = 38  # what a decimal128 holds, on both sides of its point
_LONGEST = 40  # digits of a whole number any type here may hold; an exponent can say billions
_A_DAY = {"s": 86_400, "ms": 86_400_000, "us": 86_400_000_000, "ns": 86_400_000_000_000}
_KINDS: dict[type, str] = {bool: "bool", int: "int", Decimal: "decimal", str: "str"}
ANY_KIND = frozenset({*_KINDS.values(), "nested"})

Convert = Callable[[Any], Any]


class Unfit(Exception):
    """A value its column's type cannot hold unchanged. `key`: the path of a nested key the
    type has not, None when it is the value itself."""

    def __init__(self, key: str | None = None) -> None:
        super().__init__()
        self.key = key


def kind(value: Any) -> str:
    """What JSON calls the value, objects and lists `nested`."""
    return _KINDS.get(type(value), "nested")


def kinds(values: Sequence[Any]) -> set[str]:
    """The kinds among `values`, nulls apart; one look at each value's type."""
    return {_KINDS.get(t, "nested") for t in set(map(type, values)) if t is not type(None)}


def array(values: Sequence[Any], type_: pa.DataType, *, text: bool = False) -> pa.Array:
    """`values` as an Arrow array of `type_`, or `Unfit`. Text is cast to another type only
    when `text` (the caller set the column's type, e.g. dates written as text): a column the
    sample made numeric never turns "0012" into 12."""
    import pyarrow as pa
    import pyarrow.compute as pc

    convert = _converter(type_)
    try:
        if text and not pa.types.is_string(type_) and kinds(values) == {"str"}:
            return pc.cast(pa.array(values, pa.string()), type_)
        return pa.array([None if v is None else convert(v) for v in values], type=type_)
    except (pa.ArrowException, OverflowError):
        raise Unfit() from None


def unfit(value: Any, type_: pa.DataType, *, text: bool = False) -> Unfit | None:
    """What of `value` does not fit `type_`, None when it does."""
    try:
        array([value], type_, text=text)
    except Unfit as exc:
        return exc
    return None


def fitting(value: Any, type_: pa.DataType) -> str:
    """The name of a type that holds `value` and what `type_` holds: decimals of enough places
    for a number in a column of numbers, else text."""
    import pyarrow as pa

    numbers = pa.types.is_integer(type_) or pa.types.is_decimal(type_)
    if not numbers or kind(value) not in ("int", "decimal"):
        return "string"
    number = Decimal(value)
    places = max(2, getattr(type_, "scale", 0), -int(number.as_tuple().exponent))
    whole = max(number.adjusted() + 1, 19 if pa.types.is_integer(type_) else 1)  # int64's 19
    return f"decimal128({DIGITS}, {places})" if whole + places <= DIGITS else "string"


def _converter(type_: pa.DataType, *, nested: bool = False) -> Convert:
    """What makes one JSON value (never None) what `type_` holds unchanged, or raises `Unfit`.
    A value of another kind that pyarrow itself refuses goes to it as it is."""
    import pyarrow as pa

    t = pa.types
    if t.is_string(type_):
        return _same if nested else _text
    if t.is_decimal(type_):
        return _decimals(type_.precision, type_.scale)
    if t.is_floating(type_):
        return _float32 if t.is_float32(type_) else _double
    if t.is_time(type_):
        return _time(_A_DAY[type_.unit])
    if t.is_integer(type_) or t.is_date(type_) or t.is_timestamp(type_) or t.is_duration(type_):
        return _whole
    if t.is_struct(type_):
        return _struct({f.name: _converter(f.type, nested=True) for f in type_})
    if t.is_list(type_):
        return _list(_converter(type_.value_type, nested=True))
    return _same


def _same(value: Any) -> Any:
    return value


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, Decimal):
        return _number(value)
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return json_text(value)


def _number(value: Decimal) -> str:
    """A number as a document writes it, with each of its digits: `0.0000000`, where `str` says
    `0E-7`. Nobody writes out 1E+400."""
    text = str(value)
    return decimal_text(value) if "E-" in text else text


# Half a character, which no text has here (`JsonRows.loads`)
MARK = "\ud800"


def json_text(value: Any) -> str:
    """The JSON of a value, each fraction in it a number with its digits. Python writes a number of
    a `float` alone, which has 17 of them: so a fraction is written as a text between two marks, and
    then taken out of its quotes."""
    return _written(value).replace(f'"{MARK}', "").replace(f'{MARK}"', "")


def _marked(number: Decimal) -> str:
    text = str(number)  # as `_number`, without a call: there may be millions
    return MARK + (decimal_text(number) if "E-" in text else text) + MARK


_written = json.JSONEncoder(ensure_ascii=False, default=_marked).encode


def _whole(value: Any) -> Any:
    """A decimal with no fraction as an int (11.0 is 11)."""
    if not isinstance(value, Decimal):
        return value
    if value.adjusted() > _LONGEST or value != value.to_integral_value():
        raise Unfit()
    return int(value)


def _time(a_day: int) -> Convert:
    def convert(value: Any) -> Any:
        number = _whole(value)
        if isinstance(number, int) and not 0 <= number < a_day:
            raise Unfit()
        return number

    return convert


def _double(value: Any) -> Any:
    """The nearest double: what the type means for a fraction. A whole number past 2**53 stays
    an int, which pyarrow refuses."""
    if isinstance(value, bool):  # 1.0 to pyarrow
        raise Unfit()
    if not isinstance(value, Decimal):
        return value
    number = float(value)
    if math.isinf(number):
        raise Unfit()
    return number


def _float32(value: Any) -> Any:
    number = _double(value)
    if isinstance(number, float) and abs(number) > (2 - 2**-23) * 2.0**127:
        raise Unfit()
    return number


def _decimals(precision: int, scale: int) -> Convert:
    quantum = Decimal(1).scaleb(-scale)

    def convert(value: Any) -> Any:
        if kind(value) not in ("int", "decimal"):
            return value
        # the column's own precision (up to 38 digits; the default context has 28), and a
        # value that would round or needs more digits fails: it does not fit the column
        try:
            with localcontext(prec=precision) as exact:
                exact.traps[Inexact] = True
                return Decimal(value).quantize(quantum)
        except (InvalidOperation, Inexact):
            raise Unfit() from None

    return convert


def _struct(fields: dict[str, Convert]) -> Convert:
    def convert(value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):  # pyarrow makes a list of pairs, or [], one
            raise Unfit()
        out = {}
        for key, inner in value.items():
            field = fields.get(key)
            if field is None:
                raise Unfit(key)
            try:
                out[key] = None if inner is None else field(inner)
            except Unfit as exc:
                if exc.key is not None:
                    exc.key = f"{key}.{exc.key}"
                raise
        return out

    return convert


def _list(item: Convert) -> Convert:
    def convert(value: Any) -> list[Any]:
        if not isinstance(value, list):  # pyarrow makes text the list of its letters
            raise Unfit()
        return [None if v is None else item(v) for v in value]

    return convert
