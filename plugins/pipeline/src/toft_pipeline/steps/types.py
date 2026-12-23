"""What a step makes of its columns' types: which ones hold the same kind of value, which type
holds the values of several, and whether a type holds a value somebody gave.

The rule of all of it: a step gives a value as it is, or an error. DuckDB makes one type of two
by rounding (`DECIMAL(38,0)` beside `DECIMAL(10,2)`, a BIGINT beside a DOUBLE), and reads the
part of a text it knows and drops the rest (an offset, a `PM`). So every cast a step makes of
values it was not told to change is written here.

Light: no driver."""

from __future__ import annotations

import re
import struct
from collections.abc import Iterable, Sequence
from decimal import Decimal, InvalidOperation

from toft.core.rules import Family, family
from toft.core.sql import literal

ONLY_NULLS = '"NULL"'  # DuckDB's type of a column with no value and no type of its own
NUMBERS = frozenset({Family.INTEGER, Family.DECIMAL, Family.FLOAT})
EXACT = frozenset({Family.INTEGER, Family.DECIMAL})  # numbers that are kept digit by digit
_WIDEST = 38  # the most digits a DECIMAL holds
_SURE_DOUBLE = 15  # a number of so many digits is the same one in a DOUBLE and back
_WHOLE = {  # the most digits of a whole number's type
    "TINYINT": 3, "SMALLINT": 5, "INTEGER": 10, "BIGINT": 19,
    "UTINYINT": 3, "USMALLINT": 5, "UINTEGER": 10, "UBIGINT": 20,
}  # fmt: skip
_BITS = {"TINYINT": 8, "SMALLINT": 16, "INTEGER": 32, "BIGINT": 64}

# Every character Python's `str.strip` takes off: spaces of any width, tabs, line breaks. The
# `trim` of an expression is SQL's, which takes off plain spaces alone
WHITE_SPACE = "".join(c for c in map(chr, range(1, 0x3001)) if c.isspace())


def stripped(value: str) -> str:
    """The SQL of a text without white space at its ends."""
    return f"trim({value}, {literal(WHITE_SPACE)})"


# -- alike ------------------------------------------------------------------------------------


def kind_of(type_: str) -> str:
    """What values of a DuckDB type are, for whether two columns hold the same: a family of core's,
    or the type itself for a list, a struct, a zoned timestamp and any other."""
    if "WITH TIME ZONE" in type_:
        return type_
    return str(family(type_) or type_)


def alike(types: Iterable[str]) -> bool:
    """Whether columns of these types hold values of one kind; numbers of any type are."""
    kinds = {kind_of(type_) for type_ in types if type_ != ONLY_NULLS}
    return len(kinds) < 2 or kinds <= NUMBERS


def said(type_: str) -> str:
    """`type_` as a message says it: with no names of a struct's fields, which a person wrote."""
    outer = type_.partition("(")[0]
    inner = "" if outer == "DECIMAL" else "[]" if type_.endswith("]") and "(" in type_ else ""
    return type_ if outer == "DECIMAL" else outer + inner


def comparable(one: str, other: str) -> bool:
    """Whether a value of the one can equal one of the other as they are: '01' is no 1, and a
    DOUBLE holds only some 15 digits of a whole number."""
    kinds = {kind_of(one), kind_of(other)}
    return len(kinds) == 1 or kinds <= EXACT or ONLY_NULLS in (one, other)


def own_type(value: str | int | float | bool) -> str:
    """The type of a column made of values such as `value`, as JSON has it."""
    kinds = {bool: "BOOLEAN", int: "BIGINT", float: "DOUBLE", str: "VARCHAR"}
    return kinds[type(value)]


_TIMES_OF = frozenset({Family.DATE, Family.TIMESTAMP})
_ANYTHING = frozenset({"JSON", ONLY_NULLS})  # JSON is a text all the same


def goes(held: str, made: str) -> bool:
    """Whether some value of the type `held` is one of the type `made`: DuckDB makes null of
    every value of any other, which would empty the column without a word."""
    held_as, made_as = kind_of(held.replace(" WITH TIME ZONE", "")), kind_of(made)
    if made_as == Family.STRING or held_as in (Family.STRING, made_as) or held in _ANYTHING:
        return True
    counted = NUMBERS | {Family.BOOLEAN}
    return any(held_as in kinds and made_as in kinds for kinds in (counted, _TIMES_OF))


# -- one type for several ---------------------------------------------------------------------


def _digits(type_: str) -> tuple[int, int]:
    """The most digits before and after the point of a type of `EXACT`."""
    found = re.fullmatch(r"DECIMAL\((\d+),(\d+)\)", type_)
    if found is None:
        return _WHOLE.get(type_, _WIDEST), 0
    return int(found[1]) - int(found[2]), int(found[2])


def common(types: Iterable[str]) -> str | None:
    """The type for the values of columns of these types, which are `alike`; None when DuckDB finds
    one that holds them all. With a FLOAT or a DOUBLE it is a DOUBLE. Else a decimal has the most
    places of any and, before them, as many digits as 38 leave: `fitted` refuses a value with
    more."""
    held = {type_ for type_ in types if type_ != ONLY_NULLS}
    kinds = {kind_of(type_) for type_ in held}
    if len(held) < 2 or not kinds <= NUMBERS:
        return None
    if Family.FLOAT in kinds:
        return "DOUBLE"
    if Family.DECIMAL not in kinds and not ("UBIGINT" in held and _BITS.keys() & held):
        return None
    digits = [_digits(type_) for type_ in held]
    places = max(after for _, after in digits)
    whole = max(before for before, _ in digits)
    return f"DECIMAL({min(whole + places, _WIDEST)},{places})"


def fitted(value: str, held: str, made: str, error: str) -> str:
    """The SQL of `value`, a column of the type `held`, as one of `made` (`common`'s): the same
    number, or `error`, the SQL of one."""
    if _always_fits(held, made):
        return f"CAST({value} AS {made})"
    cast = f"TRY_CAST({value} AS {made})"
    same = f"TRY_CAST({cast} AS {held}) = {value}" if made == "DOUBLE" else f"{cast} IS NOT NULL"
    return f"CASE WHEN {value} IS NULL OR {same} THEN {cast} ELSE {error} END"


def _always_fits(held: str, made: str) -> bool:
    if held == ONLY_NULLS or kind_of(held) not in EXACT:
        return True
    before, after = _digits(held)
    return before + after <= _SURE_DOUBLE if made == "DOUBLE" else before <= _digits(made)[0]


def as_keys(values: Sequence[str], types: Sequence[str]) -> list[str]:
    """The SQL of two columns, of these `types`, to compare by `=`. One that is null then holds a
    number with more digits than any the other can hold, so nothing equals it."""
    made = common(types)
    return [*values] if made is None else [f"TRY_CAST({value} AS {made})" for value in values]


# -- a value somebody gave --------------------------------------------------------------------


def is_a(value: str | int | float | bool, type_: str) -> bool:
    """Whether `value`, as JSON has it, is how a value of `type_` is given."""
    kind = kind_of(type_)
    if isinstance(value, bool):
        return kind == Family.BOOLEAN
    if isinstance(value, int | float):
        return kind in NUMBERS
    nested = type_.endswith(("]", ")"))
    return kind not in NUMBERS and kind != Family.BOOLEAN and not nested


def written(value: str | int | float | bool, type_: str) -> str | None:
    """`value`, a text of it or itself, as `read` reads it for a column of `type_`; None when that
    is a type of numbers that holds none with all its digits. `read` tells of any other type."""
    if isinstance(value, bool) or kind_of(type_) not in NUMBERS:
        return str(value)
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    if kind_of(type_) == Family.FLOAT:
        return str(value) if not number.is_finite() or _float_keeps(number, type_) else None
    return _exactly(number, type_) if number.is_finite() else None


def _exactly(number: Decimal, type_: str) -> str | None:
    """`number` with its digits written out, None when the type of `EXACT` has not as many."""
    before, after = _digits(type_)
    _, digits, exponent = number.as_tuple()
    assert isinstance(exponent, int)  # it is finite
    spare = len(digits) - len("".join(map(str, digits)).rstrip("0"))
    if number and (number.adjusted() >= before or exponent + spare < -after):
        return None
    if kind_of(type_) == Family.DECIMAL:
        return f"{number:.{after}f}"
    whole, bits = int(number), _BITS.get(type_.removeprefix("U"), 128)
    low, high = (0, 2**bits) if type_.startswith("U") else (-(2 ** (bits - 1)), 2 ** (bits - 1))
    return str(whole) if low <= whole < high else None


def _float_keeps(number: Decimal, type_: str) -> bool:
    """Whether the nearest number of `type_` shows the digits of `number`: 0.1 is none that a
    DOUBLE holds, and reads as 0.1 all the same, while 9007199254740993 reads as ...992."""
    nearest = float(number)
    if type_ != "DOUBLE":
        try:
            (nearest,) = struct.unpack("f", struct.pack("f", nearest))
        except OverflowError:
            return False
    count = len(number.normalize().as_tuple().digits)
    return Decimal(f"{nearest:.{count - 1}e}") == number


def read(text: str, type_: str) -> str:
    """The SQL of `text`, the SQL of one, read as a value of `type_`: null unless the whole of it
    says one that the type holds. A plain moment takes an offset of zero alone."""
    if type_ == "VARCHAR":
        return text
    if type_ not in _TIMES:
        return f"TRY_CAST({text} AS {type_})"
    cast, says = f"TRY_CAST({text} AS {type_})", moment(text)
    if type_ == "DATE":
        return f"CASE WHEN CAST(CAST({says} AS DATE) AS TIMESTAMP) = {says} THEN {cast} END"
    cut = rf"regexp_matches({text}, '\.[0-9]{{{_TIMES[type_]}}}[0-9]*[1-9]')"
    if type_.startswith("TIME") and not type_.startswith("TIMESTAMP"):
        whole = rf"regexp_matches({text}, '^\s*[0-9]+:')"  # else it drops the date before it
    elif type_ == "TIMESTAMP WITH TIME ZONE":
        whole = "true"  # it reads an offset, and refuses what it can't read
    else:
        whole = f"TRY_CAST({text} AS TIMESTAMP) = {says}"  # which drops an offset
    return f"CASE WHEN {whole} AND NOT {cut} THEN {cast} END"


# the types of days and moments, with how many digits of a second each keeps
_TIMES = {
    "DATE": 0, "TIME": 6, "TIME_NS": 9, "TIMESTAMP": 6, "TIMESTAMP_NS": 9,
    "TIMESTAMP WITH TIME ZONE": 6,
}  # fmt: skip


def moment(text: str) -> str:
    """The SQL of the moment that `text`, the SQL of one, says, in UTC; null when any part of it
    is none of a moment's. DuckDB's cast to a plain TIMESTAMP drops an offset and whatever
    follows the time, as in `11:30 PM`: only the one to a zoned moment reads all of it."""
    return f"timezone('UTC', TRY_CAST({stripped(text)} AS TIMESTAMP WITH TIME ZONE))"


def cast_to(value: str, held: str, made: str) -> str:
    """The SQL of `value`, a column of the type `held`, as the type `made` that somebody asked
    for: rounded when `made` has fewer places, and null when no value of it says the same."""
    if held == "VARCHAR" and made in ("DATE", "TIMESTAMP"):
        return moment(value) if made == "TIMESTAMP" else f"CAST({moment(value)} AS DATE)"
    if kind_of(held) == Family.FLOAT and kind_of(made) == Family.INTEGER:
        value = f"round({value})"  # half away from zero, as of a decimal and a text
    return f"TRY_CAST({value} AS {made})"
