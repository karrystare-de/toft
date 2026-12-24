"""The steps that give each row something of the other rows, or of its own numbers: `window`,
`ratio_to_total`, `pct_change` and `cagr`. Each keeps the rows, in the order they came in, and adds
columns.

Which of two rows that tie comes first is settled by the order they came in, so two runs give the
same: only `rank` and `dense_rank` tell of a tie.

Light: no driver."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from toft.core.dsl import AGGREGATES, WINDOW_FUNCTIONS, Compiled, VariableKind
from toft.core.params import Params
from toft.core.sql import NUMBER_OVERFLOW, ident, literal
from toft_pipeline._common import bad_args, place_of
from toft_pipeline.ops import Columns, Input
from toft_pipeline.over_rows import RowsCall, read_call
from toft_pipeline.steps.aggregates import ROW, OverRows, along, as_double, unscaled
from toft_pipeline.steps.shared import (
    SAME_CASE,
    expression_op,
    is_column_name,
    refuse_clash,
    refuse_list,
    refuse_names,
    refuse_unknown,
    sql_op,
)

_PER = (
    "The columns that say which group a row is in. Null is a group too. All rows are one without."
)


def _refuse_per(per: tuple[str, ...] | None) -> None:
    if per is not None:
        refuse_list("per", per, 'per=["region"]')


def _refuse_out(out: str) -> None:
    if not is_column_name(out):
        raise bad_args("`out`: no column can be called so", "Give the new column a name.")


def _with(known: Columns, new: Mapping[str, str]) -> Columns:
    """The input's columns and the new ones, each after where it is said."""
    if known is None:
        return None
    for name, where in new.items():
        refuse_clash(where, name, known - {name}, SAME_CASE)
    return known.union(new)


class _Groups:
    """The windows of a step: the rows of a row's group (`per`), in the step's order."""

    def __init__(
        self, work: OverRows, per: tuple[str, ...] | None, order: tuple[tuple[str, bool], ...] = ()
    ) -> None:
        keys = ", ".join(work.key(name) for name in per or ())
        self._per = f"PARTITION BY {keys} " if keys else ""
        self._by = ", ".join(
            f"{work.key(name)} {'DESC' if down else 'ASC'} NULLS LAST" for name, down in order
        )

    @property
    def by_value(self) -> str:
        """In the order asked for, in which rows may tie."""
        return f"{self._per}ORDER BY {self._by}"

    @property
    def in_order(self) -> str:
        """In the order asked for, and as they came in where that says nothing."""
        return f"{self._per}ORDER BY {f'{self._by}, ' if self._by else ''}{ROW}"

    def rows(self, first: str, last: str = "CURRENT ROW") -> str:
        """The rows of the group from the `first` to the `last`, by their place beside this one."""
        return f"{self.in_order} ROWS BETWEEN {first} AND {last}"

    @property
    def whole(self) -> str:
        return self.rows("UNBOUNDED PRECEDING", "UNBOUNDED FOLLOWING")

    @property
    def so_far(self) -> str:
        return self.rows("UNBOUNDED PRECEDING")


def _added(work: OverRows, new: Mapping[str, str]) -> Compiled:
    """All the input's rows as they stood, with the columns `new`, SQL over the pieces."""
    rows = work.rows
    columns = {name: work.value(ident(name)) for name in rows.columns} | new
    made = ", ".join(f"{sql} AS {ident(name)}" for name, sql in columns.items())
    every = ", ".join(["*", *work.pieces])
    return work.parts.compiled(
        f"SELECT {made} FROM (SELECT {every} FROM {work.values} AS _each) AS _all "
        f"ORDER BY _all.{ROW}"
    )


# -- window -----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class WindowArgs(Params):
    """Add columns worked out over the rows before and after each one: ranks, running totals, the
    value of the row before. They come after the others, in the order of their names."""

    order_by: tuple[str, ...] = field(
        metadata={
            "help": "The columns that put the rows of a group in order, the first one first. Rows "
            "that are equal in all of them follow as they came in. A null comes last."
        }
    )
    outputs: Mapping[str, str] = field(
        metadata={
            "help": 'Each new column and what it is: {"running": "cumsum(amount)", "before": '
            f'"lag(amount, 1)"}}. The functions are {", ".join(WINDOW_FUNCTIONS)}; '
            f"{', '.join(AGGREGATES)} are of the whole group."
        }
    )
    per: tuple[str, ...] | None = field(default=None, metadata={"help": _PER})
    descending: bool | tuple[bool, ...] = field(
        default=False,
        metadata={
            "help": "Whether the highest comes first: true or false for all, or one for each "
            "column of `order_by`."
        },
    )

    def __post_init__(self) -> None:
        refuse_list("order_by", self.order_by, 'order_by=["day"]')
        if not isinstance(self.descending, bool) and len(self.descending) != len(self.order_by):
            raise bad_args(
                f"`descending` says {len(self.descending)} and `order_by` names "
                f"{len(self.order_by)}",
                "Give one true or false for all, or one for each column of `order_by`.",
            )
        refuse_list("outputs", self.outputs, 'outputs={"n": "row_number()"}')
        refuse_names("outputs", self.outputs)
        for n, (name, text) in enumerate(self.outputs.items(), 1):
            read_call(text, place_of("outputs", n, name), (*WINDOW_FUNCTIONS, *AGGREGATES))
        _refuse_per(self.per)

    @property
    def order(self) -> tuple[tuple[str, bool], ...]:
        """Each column of `order_by`, and whether its highest value comes first."""
        down = self.descending
        ways = (down,) * len(self.order_by) if isinstance(down, bool) else down
        return tuple(zip(self.order_by, ways, strict=True))


def _windowed(args: WindowArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("order_by", args.order_by, inputs[0])
    refuse_unknown("per", args.per or (), inputs[0])
    places = {name: place_of("outputs", n, name) for n, name in enumerate(args.outputs, 1)}
    return _with(inputs[0], places)


def _window(
    args: WindowArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    work = OverRows(inputs[0], kinds)
    groups, new = _Groups(work, args.per, args.order), {}
    for n, (name, text) in enumerate(args.outputs.items(), 1):
        where = place_of("outputs", n, name)
        new[name] = _output(work, groups, read_call(text, where), where)
    return _added(work, dict(sorted(new.items())))


def _output(work: OverRows, groups: _Groups, call: RowsCall, place: str) -> str:
    """The SQL, over the pieces, of what one call gives each row."""
    name = call.name
    if name in AGGREGATES:
        return work.aggregate(call, along(groups.whole), place)
    if name in ("rank", "dense_rank"):
        return work.piece(f"{name}() OVER ({groups.by_value})")
    if name in ("row_number", "cumcount"):
        return work.piece(f"row_number() OVER ({groups.in_order})")
    held = work.argument(call, place)
    if name in ("lag", "lead", "first", "last"):
        value = work.value(work.kept(held, place).sql)
        if name in ("lag", "lead"):
            return work.piece(f"{name}({value}, {call.n}) OVER ({groups.in_order})")
        return work.piece(f"{name}_value({value}) OVER ({groups.whole})")
    so_far = along(groups.so_far)
    if name in ("cummin", "cummax"):
        return work.extreme(name.removeprefix("cum"), held, so_far, place)
    number = work.number(held, place, name)
    if name == "cumsum":
        return work.total(number, so_far, place)
    if name == "moving_avg":
        last_n = along(groups.rows(f"{call.n - 1} PRECEDING"))
        return work.average(number, last_n, place)
    above = f"CASE WHEN {number.sql} > 0 THEN {as_double(number)} END"
    return work.product(above, so_far, place)


# -- a part of the whole ----------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class RatioToTotalArgs(Params):
    """Add which part each value is of the sum of all, or of its group: 0.25 is a quarter. It is
    null where the value is null, or the sum is 0."""

    column: str = field(metadata={"help": "The column of numbers."})
    out: str = field(metadata={"help": "What the new column is called."})
    per: tuple[str, ...] | None = field(default=None, metadata={"help": _PER})

    def __post_init__(self) -> None:
        _refuse_out(self.out)
        _refuse_per(self.per)


def _shared(args: RatioToTotalArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("column", args.column, inputs[0])
    refuse_unknown("per", args.per or (), inputs[0])
    return _with(inputs[0], {args.out: "`out`"})


def _ratio_to_total(args: RatioToTotalArgs, inputs: tuple[Input, ...]) -> Compiled:
    work = OverRows(inputs[0])
    x = work.number(work.column(args.column), "`column`", "it")
    value, over = work.value(x.sql), along(_Groups(work, args.per).whole)
    if x.type == "DOUBLE":
        total = work.total(x, over, "`column`")
        part = _finite(work, f"{value} / {total}", (value, total))
    else:
        total = work.sum_of(x, over)
        part = f"{_digits(value)} / {_digits(total)}"
    return _added(work, {args.out: f"CASE WHEN {total} <> 0 THEN {part} END"})


def _digits(number: str) -> str:
    """The digits of a number that is kept digit by digit, without its point, as the closest DOUBLE.
    Of two with as many places the one over the other is the same, and rounded once: 0.1 / 0.3 as
    DOUBLEs is 0.33333333333333337."""
    return f"CAST(replace(CAST({number} AS VARCHAR), '.', '') AS DOUBLE)"


def _finite(work: OverRows, result: str, of: tuple[str, ...]) -> str:
    """`result`, a DOUBLE made of DOUBLEs, or an error where it is too large for one."""
    error = work.parts.error(
        NUMBER_OVERFLOW,
        "`column`: a result is too large for a DOUBLE",
        "`filter` the rows out whose value is nearly 0 beside the others'.",
    )
    finite = " AND ".join(f"isfinite({value})" for value in of)
    return f"CASE WHEN {finite} AND NOT isfinite({result}) THEN {error} ELSE {result} END"


# -- from one row to the next -----------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class PctChangeArgs(Params):
    """Add how much each value is above the one in the row before, as a part of that one: 0.1 is
    10 % more, -0.5 half of it. It is null in the first row of each group, where either value is
    null, and where the one before is 0."""

    column: str = field(metadata={"help": "The column of numbers."})
    order_by: tuple[str, ...] = field(
        metadata={
            "help": "The columns that put the rows of a group in order, the first one first. Rows "
            "that are equal in all of them follow as they came in. A null comes last."
        }
    )
    out: str = field(metadata={"help": "What the new column is called."})
    per: tuple[str, ...] | None = field(default=None, metadata={"help": _PER})

    def __post_init__(self) -> None:
        refuse_list("order_by", self.order_by, 'order_by=["month"]')
        _refuse_out(self.out)
        _refuse_per(self.per)


def _changing(args: PctChangeArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("column", args.column, inputs[0])
    refuse_unknown("order_by", args.order_by, inputs[0])
    refuse_unknown("per", args.per or (), inputs[0])
    return _with(inputs[0], {args.out: "`out`"})


def _pct_change(args: PctChangeArgs, inputs: tuple[Input, ...]) -> Compiled:
    work = OverRows(inputs[0])
    x = work.number(work.column(args.column), "`column`", "it")
    groups = _Groups(work, args.per, tuple((name, False) for name in args.order_by))
    value = work.value(x.sql)
    before = work.piece(f"lag({value}) OVER ({groups.in_order})")
    if x.type == "DOUBLE":
        change = _finite(work, f"({value} - {before}) / {before}", (value, before))
    else:
        more = f"{unscaled(value, x.type)} - {unscaled(before, x.type)}"
        change = f"{_digits(more)} / {_digits(before)}"
    return _added(work, {args.out: f"CASE WHEN {before} <> 0 THEN {change} END"})


# -- cagr -------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class CagrArgs(Params):
    """Add the compound growth rate: the part a value grows by in each period to get from `start` to
    `end`, (end / start) ** (1 / periods) - 1. From 100 to 121 in 2 periods is 0.1. It is null where
    one is null, `start` or `periods` is not above 0, or `end` is below 0."""

    start: str = field(metadata={"help": "The column with the value at the start."})
    end: str = field(metadata={"help": "The column with the value at the end."})
    periods: str | int | float = field(
        metadata={
            "help": "How many periods, such as years, are between them: a number, or the name of a "
            "column."
        }
    )
    out: str = field(metadata={"help": "What the new column is called."})

    def __post_init__(self) -> None:
        _refuse_out(self.out)
        if isinstance(self.periods, str):
            return
        if isinstance(self.periods, bool) or not (self.periods > 0 and math.isfinite(self.periods)):
            raise bad_args(
                "`periods` is no number above 0", "Give how many periods, or a column's name."
            )


def _growing(args: CagrArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("start", args.start, inputs[0])
    refuse_unknown("end", args.end, inputs[0])
    if isinstance(args.periods, str):
        refuse_unknown("periods", args.periods, inputs[0])
    return _with(inputs[0], {args.out: "`out`"})


def _cagr(args: CagrArgs, inputs: tuple[Input, ...]) -> Compiled:
    work = OverRows(inputs[0])

    def double(arg: str, name: str) -> str:
        return work.value(as_double(work.number(work.column(name), f"`{arg}`", "it")))

    start, end = double("start", args.start), double("end", args.end)
    if isinstance(args.periods, str):
        periods = double("periods", args.periods)
    else:
        periods = f"CAST({literal(repr(args.periods))} AS DOUBLE)"
    error = work.parts.error(
        NUMBER_OVERFLOW,
        "a growth rate is too large for a DOUBLE, or too near -1",
        "`filter` the rows out whose `start` is nearly 0 beside their `end`, or the other way "
        "round.",
    )
    times = f"{end} / {start}"
    rate = f"power({times}, CAST(1 AS DOUBLE) / {periods}) - 1"
    finite = f"isfinite({start}) AND isfinite({end})"
    lost = f"NOT isfinite({rate}) OR ({times} = 0 AND {end} > 0)"
    grows = f"{start} > 0 AND {end} >= 0 AND {periods} > 0"
    return _added(
        work,
        {
            args.out: f"CASE WHEN {grows} THEN CASE WHEN {finite} AND ({lost}) THEN {error} "
            f"ELSE {rate} END END"
        },
    )


# -- the ops ----------------------------------------------------------------------------------

expression_op("window", WindowArgs, _windowed, _window, calls=("outputs",))
sql_op("ratio_to_total", RatioToTotalArgs, _shared, _ratio_to_total)
sql_op("pct_change", PctChangeArgs, _changing, _pct_change)
sql_op("cagr", CagrArgs, _growing, _cagr)
