"""The steps that put inputs together: `join`, `union` and `lookup`.

What DuckDB would settle by itself is refused here: a text compared with a number, two columns of
one name, a key that is there twice, a number that the type of both inputs can't hold (`types`).

Light: no driver."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from toft.core.dsl import Compiled
from toft.core.params import Params
from toft.core.sql import VALUE_NOT_TAKEN, fitted, ident, literal
from toft_pipeline._common import bad_args
from toft_pipeline.ops import Columns, Input
from toft_pipeline.steps.shared import (
    SAME_CASE,
    Parts,
    free_name,
    is_column_name,
    made,
    named,
    numbered,
    refuse_clash,
    refuse_list,
    refuse_odd_number,
    refuse_unknown,
    sql_op,
)
from toft_pipeline.steps.types import (
    ONLY_NULLS,
    alike,
    as_keys,
    common,
    comparable,
    own_type,
    read,
    said,
    written,
)

LOOKUP_MISSING = "LOOKUP_MISSING"
_LEFT, _RIGHT = "the first input", "the second input"


def _refuse_other_kinds(where: str, one: str, other: str) -> None:
    """Refuse two columns whose values DuckDB would compare only by casting one side."""
    if not comparable(one, other):
        raise bad_args(
            f"{where} compares {said(one)} with {said(other)}",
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
            raise bad_args("`suffix` ends no column's name", 'Give one such as suffix="_right".')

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
            raise bad_args(
                "two columns would have the same name",
                f"One is `{name}` of the second input. Give another `suffix`, or `rename` or "
                "`drop` the column before this step.",
            )
        taken.add(new.casefold())
    return names


def _join(args: JoinArgs, inputs: tuple[Input, ...]) -> Compiled:
    left, right = inputs
    for n, (one, other) in enumerate(args.keys.items(), 1):
        _refuse_other_kinds(f"key {n} of `on`", left.columns[one], right.columns[other])
    (a, b), row = _aliases(left, right), free_name("_row", left, right)
    first, second = f"{numbered(left, row)} AS {a}", f"{right.view} AS {b}"
    keys = {one: (f"{a}.{ident(one)}", f"{b}.{ident(other)}") for one, other in args.keys.items()}
    types = {one: (left.columns[one], right.columns[other]) for one, other in args.keys.items()}
    equal = " AND ".join(" = ".join(as_keys(keys[one], types[one])) for one in keys)
    join = f"{_HOWS[args.how]} JOIN"
    if args.how in ("semi", "anti"):
        return Compiled(
            f"SELECT {named(left.columns, f'{a}.')} FROM {first} {join} {second} ON {equal} "
            f"ORDER BY {a}.{ident(row)}"
        )
    columns = {name: f"{a}.{ident(name)}" for name in left.columns}
    parts = Parts(left)
    if args.how == "full":  # a row the second input alone has shows its keys too
        for one, both in keys.items():
            columns[one] = f"coalesce({', '.join(_in_one_type(parts, one, both, types[one]))})"
    brought = _brought(args, left.columns, right.columns)
    columns |= {new: f"{b}.{ident(name)}" for name, new in brought.items()}
    return parts.compiled(
        f"SELECT {made(columns)} FROM {first} {join} {numbered(right, row)} AS {b} ON {equal} "
        f"ORDER BY {a}.{ident(row)} NULLS LAST, {b}.{ident(row)}"
    )


def _in_one_type(parts: Parts, name: str, values: Sequence[str], types: Sequence[str]) -> list[str]:
    """The SQL of each of `values`, columns of these `types` that make the one column `name`, as
    the type for all of them: each number as it is, or VALUE_NOT_TAKEN."""
    made = common(types)
    if made is None:
        return [*values]
    error = parts.error(
        VALUE_NOT_TAKEN,
        f"a number has too many digits for {made}, the type for that column of all inputs",
        f"The column is `{name}`. Make it one type in a `cast` step before this one.",
    )
    return [fitted(value, type_, made, error) for value, type_ in zip(values, types, strict=True)]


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
                raise bad_args(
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


def _union(args: UnionArgs, inputs: tuple[Input, ...]) -> Compiled:
    """Every input's columns are written out: DuckDB's own union by name makes text of a number
    that stands beside one."""
    names = _together([rows.columns for rows in inputs]) if args.by_name else [*inputs[0].columns]
    parts = Parts(inputs[0])
    placed = [_own(args, names, rows) for rows in inputs]
    made_: list[dict[str, str]] = [{} for _ in inputs]
    for n, name in enumerate(names):
        having = [place for place, own in enumerate(placed) if own[n]]
        types = [inputs[place].columns[placed[place][n]] for place in having]
        _refuse_other_types(name, types)
        values = [ident(placed[place][n]) for place in having]
        fit = dict(zip(having, _in_one_type(parts, name, values, types), strict=True))
        for place, columns in enumerate(made_):
            columns[name] = fit.get(place, "NULL")
    selects = (
        f"SELECT {made(columns)} FROM {rows.view}"
        for columns, rows in zip(made_, inputs, strict=True)
    )
    return parts.compiled(" UNION ALL ".join(selects))


def _own(args: UnionArgs, names: list[str], rows: Input) -> list[str]:
    """The input's own column for each of `names`, "" for one it has not."""
    if not args.by_name:
        return [*rows.columns]
    its = {name.casefold(): name for name in rows.columns}
    return [its.get(name.casefold(), "") for name in names]


def _refuse_other_types(name: str, types: Sequence[str]) -> None:
    """Refuse a column that holds values of two kinds: DuckDB would make text of both."""
    if alike(types):
        return
    held = [type_ for type_ in types if type_ != ONLY_NULLS]
    other = next(type_ for type_ in held if not alike([held[0], type_]))
    raise bad_args(
        f"a column is {said(held[0])} in one input and {said(other)} in another",
        f"The column is `{name}`. Make it one type in a `cast` step before this one.",
    )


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
            raise bad_args(
                "`mapping` goes with no `key` and no `value`",
                "Those name columns of a second input. Look in the one or in the other.",
            )
        if self.mapping is None and self.value is None:
            raise bad_args("it has nothing to look in", _LOOK_IN)
        if self.mapping is not None:
            if not self.mapping:
                raise bad_args("`mapping` has no entry", _LOOK_IN)
            _value_type(self.mapping)
        if self.to is not None and not is_column_name(self.to):
            raise bad_args("`to`: no column can be called so", "Give the new column a name.")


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
        for n, value in enumerate(mapping.values(), 1):
            if value is not None and written(value, "DOUBLE") is None:
                raise bad_args(
                    f"`mapping`, entry {n}: that whole number has too many digits for a DOUBLE",
                    "All values are DOUBLEs when one has a point, and keep some 15 digits. Give "
                    "all of them as text.",
                )
        return "DOUBLE"
    if len(types) > 1:
        raise bad_args(
            "the values of `mapping` are not of one kind",
            "Give all texts, all numbers or all booleans.",
        )
    return types.pop() if types else "VARCHAR"


def _looked_up(args: LookupArgs, inputs: tuple[Columns, ...]) -> Columns:
    known, table = inputs[0], inputs[1] if len(inputs) == 2 else None
    if (len(inputs) == 2) == (args.mapping is not None):
        both = "a `mapping` and a second input" if args.mapping is not None else "no second input"
        raise bad_args(f"it has {both} to look in", _LOOK_IN)
    refuse_unknown("column", args.column, known, _LEFT)
    if args.value is not None:
        refuse_unknown("key", args.key or args.column, table, _RIGHT)
        refuse_unknown("value", args.value, table, _RIGHT)
    if known is None:
        return None
    to = args.to or args.column
    refuse_clash("`to`", to, known - {to}, SAME_CASE)
    return known | {to}


def _lookup(args: LookupArgs, inputs: tuple[Input, ...]) -> Compiled:
    rows, parts = inputs[0], Parts(inputs[0])
    type_ = rows.columns[args.column]
    if args.mapping is not None:
        table, held = _table_of(args.mapping, type_, parts), type_
        key, value = '"key"', '"value"'
    else:
        table, held = inputs[1].view, inputs[1].columns[args.key or args.column]
        _refuse_other_kinds("`column`", type_, held)
        key, value = ident(args.key or args.column), ident(args.value or "")
    (a, b), row = _aliases(rows, rows), free_name("_row", rows)
    twice = parts.error(
        "LOOKUP_KEY_TWICE",
        "toft pipeline: a lookup has more than one entry for a source key",
        "Leave one row of each key in the table, with a `dedupe` step before this one."
        if args.mapping is None
        else f"Two keys of `mapping` are one as {said(type_)}, such as 1 and 01: leave one of "
        "them out.",
    )
    looked = f"{a}.{ident(args.column)}"
    equal = " = ".join(as_keys([looked, f"{b}.k"], [type_, held]))
    missing = ""
    if args.on_missing == "error":
        error = parts.error(
            LOOKUP_MISSING,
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
        f"ON {equal} ORDER BY {a}.{ident(row)}"
    )


def _table_of(mapping: _Mapping, type_: str, parts: Parts) -> str:
    """The mapping as a table with a `key` and a `value`. Its keys are text, and are made the type
    of the column they are looked up for."""
    keys = [written(key, type_) for key in mapping]
    if None in keys:
        n = keys.index(None) + 1
        raise bad_args(f"`mapping`, entry {n}: {_NO_KEY.format(said(type_))}", _WRITE_KEYS)
    entries = (
        f"SELECT unnest([{_listed(keys)}]) AS key, "
        f"unnest(CAST([{_listed(mapping.values())}] AS {_value_type(mapping)}[])) AS value"
    )
    if type_ in ("VARCHAR", ONLY_NULLS):
        return f"({entries})"
    error = parts.error("KEY_NOT_TAKEN", f"`mapping`: {_NO_KEY.format(said(type_))}", _WRITE_KEYS)
    key = f"coalesce({read('key', type_)}, {error})"
    return f"(SELECT {key} AS key, value FROM ({entries}))"


def _listed(values: Iterable[str | int | float | bool | None]) -> str:
    """The values as a list of texts, for DuckDB to cast at once: a number in a text is read
    digit by digit."""
    return ", ".join("NULL" if value is None else literal(str(value)) for value in values)


_NO_KEY = "a key is none a {} column can hold"
_WRITE_KEYS = "Write each key as the column has it, or `cast` the column to varchar first."


# -- the ops ----------------------------------------------------------------------------------

sql_op("join", JoinArgs, _joined, _join, min_inputs=2, max_inputs=2)
sql_op("union", UnionArgs, _united, _union, max_inputs=None)
sql_op("lookup", LookupArgs, _looked_up, _lookup, max_inputs=2)
