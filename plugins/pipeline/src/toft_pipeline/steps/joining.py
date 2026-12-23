"""The steps that put inputs together: `join`, `union` and `lookup`.

What DuckDB would settle by itself is refused here, before a row is read: a text compared with a
number, two columns of one name, a key that is there twice.

Light: no driver."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Literal

from toft.core.dsl import Compiled, VariableKind, literal_of
from toft.core.params import Params
from toft.core.rules import Family
from toft.core.sql import ident, literal
from toft_pipeline.ops import Columns, Input
from toft_pipeline.steps.shared import (
    NUMBERS,
    ONLY_NULLS,
    SAME_CASE,
    Parts,
    free_name,
    is_column_name,
    kind_of,
    made,
    named,
    numbered,
    own_type,
    refuse_clash,
    refuse_list,
    refuse_odd_number,
    refuse_unknown,
    refused,
    sql_op,
)

_LEFT, _RIGHT = "the first input", "the second input"
_EXACT = frozenset({Family.INTEGER, Family.DECIMAL})  # numbers that compare digit by digit


def _refuse_other_kinds(where: str, one: str, other: str) -> None:
    """Refuse two columns whose values DuckDB would compare only by casting one side: '01' is no
    1, and a DOUBLE holds only some 15 digits of a whole number."""
    kinds = {kind_of(one), kind_of(other)}
    if len(kinds) > 1 and not kinds <= _EXACT and ONLY_NULLS not in (one, other):
        raise refused(
            f"{where} compares {one} with {other}",
            "Make both one type in a `cast` step before this one.",
        )


# -- join -------------------------------------------------------------------------------------

_HOWS = {"inner": "INNER", "left": "LEFT", "full": "FULL", "anti": "ANTI", "semi": "SEMI"}


@dataclass(frozen=True, kw_only=True)
class JoinArgs(Params):
    """Put the rows of two inputs side by side where their keys are equal. A key that several rows
    of both have gives each pair of them. A null key equals nothing. The rows come in the order
    of the first input, then of the second."""

    on: tuple[str, ...] | Mapping[str, str] = field(
        metadata={
            "help": 'The key columns, when both inputs call them the same: ["id"]. Else a mapping '
            'of the first input\'s name to the second\'s: {"customer": "id"}. They come out '
            "once, under the first's name."
        }
    )
    how: Literal["inner", "left", "full", "anti", "semi"] = field(
        default="inner",
        metadata={
            "help": "Which rows stay: inner those with a match, left all of the first input, full "
            "all of both. semi keeps the first input's rows that have a match and anti those that "
            "have none, once each and with the first input's columns alone."
        },
    )
    suffix: str = field(
        default="_right",
        metadata={
            "help": "What a column of the second input gets after its name when the first has one "
            "of that name too."
        },
    )

    def __post_init__(self) -> None:
        refuse_list("on", self.on, 'on=["id"]')
        if isinstance(self.on, Mapping):
            refuse_list("on", tuple(self.on.values()), 'on={"customer": "id"}')
        if not is_column_name(f"a{self.suffix}"):
            raise refused("`suffix` ends no column's name", 'Give one such as suffix="_right".')

    @property
    def keys(self) -> dict[str, str]:
        """Each key column of the first input, and the second's it is compared with."""
        return dict(self.on) if isinstance(self.on, Mapping) else {name: name for name in self.on}


def _joined(args: JoinArgs, inputs: tuple[Columns, ...]) -> Columns:
    left, right = inputs
    refuse_unknown("on", args.keys, left, _LEFT)
    refuse_unknown("on", args.keys.values(), right, _RIGHT)
    if args.how in ("semi", "anti"):
        return left
    if left is None or right is None:
        return None
    return left.union(_brought(args, left, right).values())


def _brought(args: JoinArgs, left: Collection[str], right: Collection[str]) -> dict[str, str]:
    """The second input's columns that come out, each with its name then."""
    taken = {name.casefold() for name in left}
    keys = set(args.keys.values())
    names = {
        name: f"{name}{args.suffix}" if name.casefold() in taken else name
        for name in right
        if name not in keys
    }
    for name, new in names.items():
        if new.casefold() in taken:
            raise refused(
                "two columns would have the same name",
                f"One is `{name}` of the second input. Give another `suffix`, or `rename` or "
                "`drop` the column before this step.",
            )
        taken.add(new.casefold())
    return names


def _join(args: JoinArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]) -> Compiled:
    left, right = inputs
    for n, (one, other) in enumerate(args.keys.items(), 1):
        _refuse_other_kinds(f"key {n} of `on`", left.columns[one], right.columns[other])
    (a, b), row = _aliases(left, right), free_name("_row", left, right)
    first, second = f"{numbered(left, row)} AS {a}", f"{right.view} AS {b}"
    equal = " AND ".join(
        f"{a}.{ident(one)} = {b}.{ident(other)}" for one, other in args.keys.items()
    )
    join = f"{_HOWS[args.how]} JOIN"
    if args.how in ("semi", "anti"):
        return Compiled(
            f"SELECT {named(left.columns, f'{a}.')} FROM {first} {join} {second} ON {equal} "
            f"ORDER BY {a}.{ident(row)}"
        )
    columns = {name: f"{a}.{ident(name)}" for name in left.columns}
    if args.how == "full":  # a row the second input alone has shows its keys too
        for one, other in args.keys.items():
            columns[one] = f"coalesce({a}.{ident(one)}, {b}.{ident(other)})"
    brought = _brought(args, left.columns, right.columns)
    columns |= {new: f"{b}.{ident(name)}" for name, new in brought.items()}
    return Compiled(
        f"SELECT {made(columns)} FROM {first} {join} {numbered(right, row)} AS {b} ON {equal} "
        f"ORDER BY {a}.{ident(row)} NULLS LAST, {b}.{ident(row)}"
    )


def _aliases(left: Input, right: Input) -> tuple[str, str]:
    """What the two inputs are called in the SQL: no column's name, as one that holds a struct
    could be read for the input."""
    return ident(free_name("_left", left, right)), ident(free_name("_right", left, right))


# -- union ------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class UnionArgs(Params):
    """Put the rows of all inputs under each other, the first input's first."""

    by_name: bool = field(
        default=True,
        metadata={
            "help": "true: columns of one name go together, in whatever case and order, and a "
            "column an input has not is null there. false: the first with the first and so on, "
            "under the first input's names; each input has as many columns."
        },
    )


def _united(args: UnionArgs, inputs: tuple[Columns, ...]) -> Columns:
    known = [columns for columns in inputs if columns is not None]
    if not args.by_name:
        for n, columns in enumerate(inputs, 1):
            if columns is not None and len(columns) != len(known[0]):
                raise refused(
                    f"input {n} has {len(columns)} columns, and another has {len(known[0])}",
                    "Give each input as many columns, or put them together with by_name=true.",
                )
        return inputs[0]
    return frozenset(_together(known)) if len(known) == len(inputs) else None


def _together(inputs: Sequence[Iterable[str]]) -> list[str]:
    """Each column of the inputs once, in the case the first input with it writes it."""
    names: dict[str, str] = {}
    for columns in inputs:
        for name in columns:
            names.setdefault(name.casefold(), name)
    return list(names.values())


def _union(
    args: UnionArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    """Every input's columns are written out: DuckDB's own union by name makes text of a number
    that stands beside one."""
    names = _together([rows.columns for rows in inputs]) if args.by_name else [*inputs[0].columns]
    placed = [_own(args, names, rows) for rows in inputs]
    types = [
        _one_type(
            [rows.columns[own[n]] for rows, own in zip(inputs, placed, strict=True) if own[n]], name
        )
        for n, name in enumerate(names)
    ]
    selects = []
    for rows, own in zip(inputs, placed, strict=True):
        columns = {}
        for name, its, type_ in zip(names, own, types, strict=True):
            value = ident(its) if its else "NULL"
            columns[name] = f"CAST({value} AS {type_})" if type_ else value
        selects.append(f"SELECT {made(columns)} FROM {rows.view}")
    return Compiled(" UNION ALL ".join(selects))


def _own(args: UnionArgs, names: list[str], rows: Input) -> list[str]:
    """The input's own column for each of `names`, "" for one it has not."""
    if not args.by_name:
        return [*rows.columns]
    its = {name.casefold(): name for name in rows.columns}
    return [its.get(name.casefold(), "") for name in names]


_SIGNED = frozenset({"TINYINT", "SMALLINT", "INTEGER", "BIGINT"})


def _one_type(types: list[str], name: str) -> str | None:
    """The type to cast a column to that has `types` in its inputs, None when DuckDB finds the one
    that holds them all. It would take a FLOAT for a whole number and a FLOAT, which holds some 7
    digits, and for a UBIGINT and a signed one a HUGEINT, which no file has."""
    held = [type_ for type_ in dict.fromkeys(types) if type_ != ONLY_NULLS]
    kinds = {kind_of(type_) for type_ in held}
    if len(kinds) > 1 and not kinds <= NUMBERS:
        other = next(type_ for type_ in held if kind_of(type_) != kind_of(held[0]))
        raise refused(
            f"a column is {held[0]} in one input and {other} in another",
            f"The column is `{name}`. Make it one type in a `cast` step before this one.",
        )
    if len(held) > 1 and Family.FLOAT in kinds:
        return "DOUBLE"
    if kinds == {Family.INTEGER} and "UBIGINT" in held and _SIGNED.intersection(held):
        return "DECIMAL(20,0)"
    return None


# -- lookup -----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class LookupArgs(Params):
    """Give each row the value its key has in a `mapping`, or in a second input. A null key is
    given null."""

    column: str = field(metadata={"help": "The column that holds the keys to look up."})
    mapping: Mapping[str, str | int | float | bool | None] | None = field(
        default=None,
        metadata={
            "help": 'Each key and its value: {"NL": "Netherlands"}. For a table instead, give it '
            "as the second input, with `key` and `value`."
        },
    )
    key: str | None = field(
        default=None,
        metadata={
            "help": "The second input's column of keys; the one named as `column` when left out."
        },
    )
    value: str | None = field(
        default=None, metadata={"help": "The second input's column of values."}
    )
    to: str | None = field(
        default=None,
        metadata={
            "help": "The column that is given the value: a new one, or one there is. `column` "
            "itself when left out."
        },
    )
    on_missing: Literal["error", "null"] = field(
        default="error",
        metadata={"help": "What becomes of a row whose key has no value: error fails the step."},
    )

    def __post_init__(self) -> None:
        if self.mapping is not None and (self.key is not None or self.value is not None):
            raise refused(
                "`mapping` goes with no `key` and no `value`",
                "Those name columns of a second input. Look in the one or in the other.",
            )
        if self.mapping is None and self.value is None:
            raise refused("it has nothing to look in", _LOOK_IN)
        if self.mapping is not None:
            if not self.mapping:
                raise refused("`mapping` has no entry", _LOOK_IN)
            _value_type(self.mapping)
        if self.to is not None and not is_column_name(self.to):
            raise refused("`to`: no column can be called so", "Give the new column a name.")


_LOOK_IN = (
    'Give a mapping={"NL": "Netherlands"}, or a second input and which of its columns is the '
    "`key` and which the `value`."
)
_NO_ENTRY = "toft pipeline: a lookup has no entry for a source key"


type _Mapping = Mapping[str, str | int | float | bool | None]


def _value_type(mapping: _Mapping) -> str:
    """The type of the column a mapping's values make."""
    for n, value in enumerate(mapping.values(), 1):
        refuse_odd_number(f"`mapping`, entry {n}", value)
    types = {own_type(value) for value in mapping.values() if value is not None}
    if types == {"BIGINT", "DOUBLE"}:
        return "DOUBLE"
    if len(types) > 1:
        raise refused(
            "the values of `mapping` are not of one kind",
            "Give all texts, all numbers or all booleans.",
        )
    return types.pop() if types else "VARCHAR"


def _looked_up(args: LookupArgs, inputs: tuple[Columns, ...]) -> Columns:
    known, table = inputs[0], inputs[1] if len(inputs) == 2 else None
    if (len(inputs) == 2) == (args.mapping is not None):
        both = "a `mapping` and a second input" if args.mapping is not None else "no second input"
        raise refused(f"it has {both} to look in", _LOOK_IN)
    refuse_unknown("column", [args.column], known, _LEFT)
    if args.value is not None:
        refuse_unknown("key", [args.key or args.column], table, _RIGHT)
        refuse_unknown("value", [args.value], table, _RIGHT)
    if known is None:
        return None
    to = args.to or args.column
    refuse_clash("`to`", to, known - {to}, SAME_CASE)
    return known | {to}


def _lookup(
    args: LookupArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    rows, parts = inputs[0], Parts(inputs[0], kinds)
    type_ = rows.columns[args.column]
    if args.mapping is not None:
        table = _table_of(args.mapping, type_, parts)
        key, value = '"key"', '"value"'
    else:
        held = inputs[1]
        _refuse_other_kinds("`column`", type_, held.columns[args.key or args.column])
        table, key, value = held.view, ident(args.key or args.column), ident(args.value or "")
    (a, b), row = _aliases(rows, rows), free_name("_row", rows)
    twice = parts.error(
        "LOOKUP_KEY_TWICE",
        "toft pipeline: a lookup has more than one entry for a source key",
        "Leave one row of each key in the table, with a `dedupe` step before this one.",
    )
    looked = f"{a}.{ident(args.column)}"
    missing = ""
    if args.on_missing == "error":
        error = parts.error(
            "LOOKUP_MISSING",
            _NO_ENTRY,
            'Add the entry. To give each row without one null instead, use on_missing="null", '
            "and `filter` for the nulls to see which they are.",
        )
        missing = f"WHEN {looked} IS NOT NULL AND {b}.k IS NULL THEN {error} "
    found = f"CASE {missing}WHEN {b}.n > 1 THEN {twice} ELSE {b}.v END"
    columns = {name: f"{a}.{ident(name)}" for name in rows.columns} | {
        args.to or args.column: found
    }
    entries = (
        f"SELECT {key} AS k, first({value}) AS v, count(*) AS n FROM {table} "
        f"WHERE {key} IS NOT NULL GROUP BY {key}"
    )
    return parts.compiled(
        f"SELECT {made(columns)} FROM {numbered(rows, row)} AS {a} LEFT JOIN ({entries}) AS {b} "
        f"ON {looked} = {b}.k ORDER BY {a}.{ident(row)}"
    )


def _table_of(mapping: _Mapping, type_: str, parts: Parts) -> str:
    """The mapping as a table with a `key` and a `value`. Its keys are text, and are made the type
    of the column they are looked up for."""
    kind, places = kind_of(type_), _places(type_)
    for n, key in enumerate(mapping, 1):
        if kind in _EXACT and not _is_exact(key, places):
            raise refused(f"`mapping`, entry {n}: {_NO_KEY.format(type_)}", _WRITE_KEYS)
    keys, values = ", ".join(map(literal, mapping)), ", ".join(map(literal_of, mapping.values()))
    entries = (
        f"SELECT unnest([{keys}]) AS key, "
        f"unnest(CAST([{values}] AS {_value_type(mapping)}[])) AS value"
    )
    if type_ in ("VARCHAR", ONLY_NULLS):
        return f"({entries})"
    error = parts.error("KEY_NOT_TAKEN", f"`mapping`: {_NO_KEY.format(type_)}", _WRITE_KEYS)
    made_ = f"TRY_CAST(key AS {type_})"
    key = f"CASE WHEN {made_} IS NULL THEN {error} ELSE {made_} END"
    return f"(SELECT {key} AS key, value FROM ({entries}))"


_NO_KEY = "a key is none a {} column can hold"
_WRITE_KEYS = "Write each key as the column has it, or `cast` the column to varchar first."


def _places(type_: str) -> int:
    """How many digits a number of the type has after its point."""
    scale = re.fullmatch(r"DECIMAL\(\d+,(\d+)\)", type_)
    return int(scale[1]) if scale else 0


def _is_exact(key: str, places: int) -> bool:
    """Whether `key` is a number with at most `places` digits after its point: a cast rounds one
    with more, and would find another key's value."""
    try:
        exponent = Decimal(key).normalize().as_tuple().exponent
    except InvalidOperation:
        return False
    return isinstance(exponent, int) and -exponent <= places


# -- the ops ----------------------------------------------------------------------------------

sql_op("join", JoinArgs, _joined, _join, min_inputs=2, max_inputs=2)
sql_op("union", UnionArgs, _united, _union, max_inputs=None)
sql_op("lookup", LookupArgs, _looked_up, _lookup, max_inputs=2)
