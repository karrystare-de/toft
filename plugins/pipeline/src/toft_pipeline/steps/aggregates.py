"""What the calls of `toft_pipeline.over_rows` give, as SQL: `sum(x)` of a group's rows, or
`cumsum(x)` along them.

DuckDB's own functions would give a wrong number here and there without a word, and another one on
the next run. So a number that is kept digit by digit is worked with so to the end: the median of
19.99 and 20.00, as decimals, is 19.99 to DuckDB, and an average is a DOUBLE. And DOUBLEs are added
in the rows' order, by Kahan's sum: DuckDB adds them as its threads get them, and the last digits
differ from run to run. What has no room for its result fails with NUMBER_OVERFLOW.

`OverRows` puts the SELECT of such a step together, in three layers: `values`, what each row gives;
`pieces`, what DuckDB works out over many rows; and the columns made of those.

Light: no driver."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from toft.core.dsl import VariableKind
from toft.core.sql import (
    DECIMAL_DIGITS,
    FLOATS,
    NUMBER_OVERFLOW,
    WHOLE,
    as_number,
    digits_of,
    fitted,
    ident,
    is_number,
)
from toft_pipeline._common import bad_args
from toft_pipeline.ops import Input
from toft_pipeline.over_rows import RowsCall
from toft_pipeline.steps.shared import Parts, free_name, numbered
from toft_pipeline.steps.types import ONLY_NULLS, said

ROW = "_row"  # each row's place in the input
_HUGE = frozenset({"HUGEINT", "UHUGEINT"})  # which a file has no type for
_MORE_PLACES = 10  # an average has so many more than its values, so rounding it again is right
_SURE_WHOLE = 18  # and room for as many digits before the point at least
_SAFE_LOG = 700  # a DOUBLE holds e to the power of this, and of minus this, with all its digits
_MIDDLES = "[0.5, 0.500000000001]"  # the two in the middle: one and the same of an odd number

# An aggregate's call, such as `sum(_v1)`, as SQL over the rows it is asked of. `in_order`: whether
# the order of the rows changes what it gives
type Over = Callable[[str, bool], str]


def grouped(call: str, in_order: bool) -> str:
    """The call over the rows of a group of a GROUP BY."""
    return f"{call[:-1]} ORDER BY {ROW})" if in_order else call


def along(window: str) -> Over:
    """The call over the rows that a window has for each row."""
    return lambda call, in_order: f"{call} OVER ({window})"


@dataclass(frozen=True)
class Held:
    """What each row gives: SQL over a row of the input, and its DuckDB type."""

    sql: str
    type: str


class OverRows:
    """What a step's SELECT over many rows is put together from. The columns of its layers have
    names of their own (`_v1`, `_p1`): the owner's are given by the outermost SELECT alone, so that
    none of them is taken for another."""

    def __init__(self, rows: Input, kinds: Mapping[str, VariableKind] = {}) -> None:
        self.rows, self.parts = rows, Parts(rows, kinds)
        self._values: dict[str, str] = {}
        self._pieces: dict[str, str] = {}

    # -- the layers ---------------------------------------------------------------------------

    def value(self, sql: str) -> str:
        """The column that holds `sql`, an expression over a row of the input."""
        return self._values.setdefault(sql, f"_v{len(self._values) + 1}")

    def piece(self, sql: str) -> str:
        """The column that holds `sql`, an aggregate or a window function over `values`."""
        return self._pieces.setdefault(sql, f"_p{len(self._pieces) + 1}")

    @property
    def values(self) -> str:
        """The input's rows, each with its place and what it gives."""
        row = free_name(ROW, self.rows)
        columns = "".join(f", {sql} AS {name}" for sql, name in self._values.items())
        # its place is named by its table, as an input's own column may be called as one of these
        return f"(SELECT _in.{ident(row)} AS {ROW}{columns} FROM {numbered(self.rows, row)} AS _in)"

    @property
    def pieces(self) -> list[str]:
        """What a SELECT from `values` lists of what was asked for with `piece`."""
        return [f"{sql} AS {name}" for sql, name in self._pieces.items()]

    # -- what a row gives ---------------------------------------------------------------------

    def column(self, name: str) -> Held:
        """A column of the input."""
        return Held(ident(name), self.rows.columns[name])

    def key(self, name: str) -> str:
        """A column that says which group a row is in."""
        return self.value(_one_of_equals(self.column(name)).sql)

    def argument(self, call: RowsCall, place: str) -> Held:
        """What a call takes of each row."""
        assert call.of is not None
        return Held(*self.parts.typed(call.of, place))

    def kept(self, held: Held, place: str) -> Held:
        """A value that comes out as it is. A file has no type for a whole number of more than 64
        bits, and it is a decimal there."""
        if held.type not in _HUGE:
            return held
        made = f"DECIMAL({DECIMAL_DIGITS},0)"
        error = self._too_large(place, "a whole number is", f"a {made}")
        return Held(fitted(held.sql, held.type, made, error), made)

    def number(self, held: Held, place: str, what: str) -> Held:
        """A number to work with: a whole one, a decimal or a DOUBLE."""
        if held.type == ONLY_NULLS:
            return Held(f"CAST({held.sql} AS BIGINT)", "BIGINT")
        if not is_number(held.type):
            raise bad_args(
                f"{place}: {what} takes numbers, and this is {said(held.type)}",
                "Make it a number in a `cast` step before this one. To count where something is "
                "so, add up 1 and 0: sum(case(status == 'open', 1, 0)).",
            )
        if held.type == "FLOAT":
            return Held(f"CAST({held.sql} AS DOUBLE)", "DOUBLE")
        return self.kept(held, place)

    # -- over many rows -----------------------------------------------------------------------

    def aggregate(self, call: RowsCall, over: Over, place: str) -> str:
        """The SQL, over `pieces`, of what an aggregate gives of the rows that `over` says."""
        if call.of is None:
            return self.piece(over("count(*)", False))
        held = self.argument(call, place)
        if call.name in ("count", "count_distinct"):
            distinct = "DISTINCT " if call.name == "count_distinct" else ""
            return self.piece(over(f"count({distinct}{self.value(held.sql)})", False))
        if call.name in ("min", "max"):
            return self.extreme(call.name, held, over, place)
        works = {
            "sum": self.total,
            "avg": self.average,
            "median": self._median,
            "geomean": self._geomean,
            "product": self._product,
        }
        return works[call.name](self.number(held, place, call.name), over, place)

    def extreme(self, function: str, held: Held, over: Over, place: str) -> str:
        """The lowest or the highest value (`min`, `max`)."""
        value = self.value(_one_of_equals(self.kept(held, place)).sql)
        return self.piece(over(f"{function}({value})", False))

    def total(self, x: Held, over: Over, place: str) -> str:
        """The sum: each digit of it, but of DOUBLEs."""
        total = self.sum_of(x, over)
        if x.type == "DOUBLE":
            finite = self.piece(over(f"bool_and(isfinite({self.value(x.sql)}))", False))
            error = self._too_large(place, "the sum is", "a DOUBLE")
            return f"CASE WHEN {finite} AND NOT isfinite({total}) THEN {error} ELSE {total} END"
        if x.type in WHOLE:
            error = self.parts.error(
                NUMBER_OVERFLOW,
                f"{place}: the sum has more digits than a BIGINT holds",
                "Add decimals instead: sum(cast(x, 'decimal(38,0)')).",
            )
            return _of_any(total, f"coalesce(TRY_CAST({total} AS BIGINT), {error})")
        return total  # of decimals: DuckDB fails where it has more digits than 38

    def sum_of(self, x: Held, over: Over) -> str:
        """The sum in DuckDB's own type, which is a HUGEINT for whole numbers."""
        if x.type == "DOUBLE":
            return self.piece(over(f"fsum({self.value(x.sql)})", True))
        return self.piece(over(f"sum({self.value(x.sql)})", False))

    def average(self, x: Held, over: Over, place: str) -> str:
        """The mean: a decimal with more places than its values, rounded half away from zero, but
        of DOUBLEs."""
        count = self.piece(over(f"count({self.value(x.sql)})", False))
        if x.type == "DOUBLE":
            return f"{self.total(x, over, place)} / {count}"
        before, after = digits_of(x.type)
        room = DECIMAL_DIGITS - min(before, _SURE_WHOLE)
        places = max(after, min(after + _MORE_PLACES, room))
        return self._mean(unscaled(self.sum_of(x, over), x.type), count, after, places, place)

    def _median(self, x: Held, over: Over, place: str) -> str:
        """The middle value, or the mean of the two in the middle, with the one place more that it
        needs. The second is the one just above the middle, of as many rows as a file can have."""
        value = self.value(_one_of_equals(x).sql)
        both = self.piece(over(f"quantile_disc({value}, {_MIDDLES})", False))
        low, high = f"{both}[1]", f"{both}[2]"
        if x.type == "DOUBLE":
            beyond = f"isfinite({low}) AND isfinite({high}) AND NOT isfinite({low} + {high})"
            halves = f"{low} / 2 + {high} / 2"
            return f"CASE WHEN {beyond} THEN {halves} ELSE ({low} + {high}) / 2 END"
        after = digits_of(x.type)[1]
        two = f"({unscaled(low, x.type)} + {unscaled(high, x.type)})"
        return self._mean(two, "2", after, min(after + 1, DECIMAL_DIGITS), place)

    def _mean(self, total: str, count: str, after: int, places: int, place: str) -> str:
        """`total`, a HUGEINT of numbers with `after` places written without their point, over
        `count`: with so many `places`, rounded half away from zero."""
        count, more = f"CAST({count} AS HUGEINT)", 10 ** (places - after)
        rest = (
            f"(2 * {more} * ({total} % {count}) + CAST(sign({total}) AS HUGEINT) * {count}) "
            f"// (2 * {count})"
        )
        whole = f"DECIMAL({DECIMAL_DIGITS},0)"
        made = f"TRY_CAST(TRY({total} // {count} * {more} + {rest}) AS {whole})"
        digits = "1 digit" if places == 1 else f"{places} digits"
        error = self._too_large(place, "it is", f"a decimal with {digits} after its point")
        last = f"'0.{'1':0>{places}}'"  # 0.01, for two places
        point = f"CAST({last} AS DECIMAL({min(places + 1, DECIMAL_DIGITS)},{places}))"
        return _of_any(total, f"coalesce({made}, {error}) * {point}")

    def _geomean(self, x: Held, over: Over, place: str) -> str:
        """exp(avg(ln(x))), of the values above 0."""
        log = self.value(f"CASE WHEN {x.sql} > 0 THEN ln({as_double(x)}) END")
        total = self.piece(over(f"fsum({log})", True))
        return f"exp({total} / {self.piece(over(f'count({log})', False))})"

    def _product(self, x: Held, over: Over, place: str) -> str:
        return self.product(as_double(x), over, place)

    def product(self, double: str, over: Over, place: str) -> str:
        """The product of `double`, a DOUBLE: multiplied out where nothing on the way can leave what
        a DOUBLE holds with all its digits, else worked out from the logarithms."""
        value = self.value(double)
        log = self.value(
            f"CASE WHEN {double} <> 0 AND isfinite({double}) THEN ln(abs({double})) END"
        )
        logs = self.piece(over(f"fsum({log})", True))
        far = self.piece(over(f"fsum(abs({log}))", True))
        zero = self.piece(over(f"bool_or({value} = 0)", False))
        finite = self.piece(over(f"bool_and(isfinite({value}))", False))
        below = self.piece(over(f"count(CASE WHEN {value} < 0 THEN 1 END)", False))
        product = self.piece(over(f"product({value})", True))
        error = self._too_large(place, "the product is too near 0 or", "a DOUBLE")
        return (
            f"CASE WHEN {finite} AND {zero} THEN 0 "
            f"WHEN {far} IS NULL OR {far} <= {_SAFE_LOG} OR NOT {finite} THEN {product} "
            f"WHEN abs({logs}) > {_SAFE_LOG} THEN {error} "
            f"ELSE CASE WHEN {below} % 2 = 1 THEN -1 ELSE 1 END * exp({logs}) END"
        )

    # -- errors -------------------------------------------------------------------------------

    def _too_large(self, place: str, what: str, holds: str) -> str:
        return self.parts.error(
            NUMBER_OVERFLOW,
            f"{place}: {what} too large for {holds}",
            "Leave out the values that are too large, or work with a double when some 15 digits "
            "are enough: a `cast` step before this one makes the column one.",
        )


# -- pieces of SQL ----------------------------------------------------------------------------


def _of_any(value: str, sql: str) -> str:
    """`sql` where there is a `value`, else null."""
    return f"CASE WHEN {value} IS NOT NULL THEN {sql} END"


def _one_of_equals(held: Held) -> Held:
    """A DOUBLE as the one that stands for all equal to it: 0.0 and -0.0 are equal, and so are all
    NaNs to DuckDB. Which of them it picks would be up to which thread came first."""
    if held.type not in FLOATS:
        return held
    zero, nan = f"CAST(0 AS {held.type})", f"CAST('nan' AS {held.type})"
    settled = f"CASE WHEN {held.sql} = 0 THEN {zero} WHEN isnan({held.sql}) THEN {nan} "
    return Held(f"{settled}ELSE {held.sql} END", held.type)


def as_double(x: Held) -> str:
    """A number as the closest DOUBLE."""
    return x.sql if x.type == "DOUBLE" else as_number(x.sql, x.type, "DOUBLE")


def unscaled(sql: str, type_: str) -> str:
    """The digits of a number that is kept digit by digit, as a HUGEINT: 1999 of 19.99. DuckDB has
    no function for it, and a product with 100 would have no room for the largest decimals."""
    if type_ in WHOLE:
        return f"CAST({sql} AS HUGEINT)"
    return f"CAST(replace(CAST({sql} AS VARCHAR), '.', '') AS HUGEINT)"
