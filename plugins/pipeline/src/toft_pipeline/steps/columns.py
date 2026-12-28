"""The steps that work on columns and leave the rows as they are: `select`, `drop`, `reorder`,
`rename`, `map`, `add` and `cast`.

Light: no driver."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from toft.core.dsl import CAST_TYPES, Compiled, VariableKind, cast_type
from toft.core.params import Params
from toft.core.sql import ident
from toft_pipeline._common import bad_args, place_of
from toft_pipeline.ops import Columns, Input
from toft_pipeline.steps.shared import (
    SAME_CASE,
    Parts,
    changed,
    expression_op,
    made,
    named,
    refuse_clash,
    refuse_list,
    refuse_names,
    refuse_unknown,
    same_columns,
    sql_op,
)
from toft_pipeline.steps.types import cast_to, goes, said

_ONE = 'columns=["id"]'
_FREE_IT = "Give it another name, or drop or rename the other column first."


# -- which columns, and in which order --------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class SelectArgs(Params):
    """Keep some columns, in the order they are named."""

    columns: tuple[str, ...] = field(metadata={"help": "The columns to keep."})

    def __post_init__(self) -> None:
        refuse_list("columns", self.columns, _ONE)


@dataclass(frozen=True, kw_only=True)
class DropArgs(Params):
    """Leave some columns out."""

    columns: tuple[str, ...] = field(metadata={"help": "The columns to leave out."})

    def __post_init__(self) -> None:
        refuse_list("columns", self.columns, _ONE)


@dataclass(frozen=True, kw_only=True)
class ReorderArgs(Params):
    """Put some columns first, in the order they are named; the others follow as they stood."""

    columns: tuple[str, ...] = field(metadata={"help": "The columns that come first."})

    def __post_init__(self) -> None:
        refuse_list("columns", self.columns, _ONE)


def _selected(args: SelectArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("columns", args.columns, inputs[0])
    return frozenset(args.columns)


def _dropped(args: DropArgs, inputs: tuple[Columns, ...]) -> Columns:
    (known,) = inputs
    refuse_unknown("columns", args.columns, known)
    if known is None:
        return None
    left = known.difference(args.columns)
    if not left:
        raise bad_args("it drops every column", "Leave at least one: a step's rows have columns.")
    return left


def _reordered(args: ReorderArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("columns", args.columns, inputs[0])
    return inputs[0]


def _select(args: SelectArgs, inputs: tuple[Input, ...]) -> Compiled:
    return Compiled(f"SELECT {named(args.columns)} FROM {inputs[0].view}")


def _drop(args: DropArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    left = [name for name in rows.columns if name not in args.columns]
    return Compiled(f"SELECT {named(left)} FROM {rows.view}")


def _reorder(args: ReorderArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    rest = [name for name in rows.columns if name not in args.columns]
    return Compiled(f"SELECT {named([*args.columns, *rest])} FROM {rows.view}")


# -- their names ------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class RenameArgs(Params):
    """Give columns other names, as {old: new}. All change at once, so two may swap theirs."""

    columns: Mapping[str, str] = field(
        metadata={"help": 'Each column\'s name now, and its new one: {"cust_id": "customer_id"}.'}
    )

    def __post_init__(self) -> None:
        refuse_list("columns", self.columns, 'columns={"cust_id": "customer_id"}')
        refuse_names("columns", self.columns.values(), keys=False)


def _renamed(args: RenameArgs, inputs: tuple[Columns, ...]) -> Columns:
    (known,) = inputs
    refuse_unknown("columns", args.columns, known)
    if known is None:
        return None
    others = known.difference(args.columns)
    for n, (old, new) in enumerate(args.columns.items(), 1):
        refuse_clash(place_of("columns", n, old), new, others, _FREE_IT)
    return others.union(args.columns.values())


def _rename(args: RenameArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    columns = {args.columns.get(name, name): ident(name) for name in rows.columns}
    return Compiled(f"SELECT {made(columns)} FROM {rows.view}")


# -- what they hold ---------------------------------------------------------------------------

_EXPRESSIONS = {
    "help": 'Each column\'s name and its expression: {"total": "price * qty"}. An expression '
    "reads the input's columns, by their names without quotes, and not another one made here. No "
    "number in it is rounded to the type of another: one that doesn't fit fails the step, and the "
    "hint has the cast to write."
}


@dataclass(frozen=True, kw_only=True)
class MapArgs(Params):
    """Make columns from expressions, and leave out the others but those in `keep`. The new ones
    come in the order of their names."""

    columns: Mapping[str, str] = field(metadata=_EXPRESSIONS)
    keep: tuple[str, ...] = field(
        default=(), metadata={"help": "The input's columns to keep, before the new ones."}
    )

    def __post_init__(self) -> None:
        refuse_list("columns", self.columns, 'columns={"total": "price * qty"}')
        refuse_names("columns", self.columns)
        if self.keep:
            refuse_list("keep", self.keep, 'keep=["id"]')


@dataclass(frozen=True, kw_only=True)
class AddArgs(Params):
    """Add columns made from expressions, after the others and in the order of their names. One
    that has the name of a column takes its place."""

    columns: Mapping[str, str] = field(metadata=_EXPRESSIONS)

    def __post_init__(self) -> None:
        refuse_list("columns", self.columns, 'columns={"total": "price * qty"}')
        refuse_names("columns", self.columns)


def _mapped(args: MapArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("keep", args.keep, inputs[0])
    for n, name in enumerate(args.columns, 1):
        where = place_of("columns", n, name)
        refuse_clash(where, name, args.keep, "Leave it out of `keep`, or give this another name.")
    return frozenset((*args.keep, *args.columns))


def _added(args: AddArgs, inputs: tuple[Columns, ...]) -> Columns:
    (known,) = inputs
    if known is None:
        return None
    for n, name in enumerate(args.columns, 1):
        refuse_clash(place_of("columns", n, name), name, known - {name}, SAME_CASE)
    return known.union(args.columns)


def _made(parts: Parts, columns: Mapping[str, str]) -> dict[str, str]:
    """Each new column's SQL, in the order of their names: a saved document keeps no other, and a
    step must give one order before it is saved and after."""
    sql = {
        name: parts.expression(text, place_of("columns", n, name))
        for n, (name, text) in enumerate(columns.items(), 1)
    }
    return dict(sorted(sql.items()))


def _map(args: MapArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]) -> Compiled:
    (rows,) = inputs
    parts = Parts(rows, kinds)
    columns = {name: ident(name) for name in args.keep} | _made(parts, args.columns)
    return parts.select(made(columns))


def _add(args: AddArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]) -> Compiled:
    (rows,) = inputs
    parts = Parts(rows, kinds)
    columns = {name: ident(name) for name in rows.columns} | _made(parts, args.columns)
    return parts.select(made(columns))


# -- their types ------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class CastArgs(Params):
    """Give columns another type. A number with more places than its type has is rounded, half
    away from zero. A moment with an offset is taken in UTC, and a text that says anything beside
    a moment, such as PM, is none."""

    columns: Mapping[str, str] = field(
        metadata={"help": f'Each column and its type: {{"day": "date"}}. {CAST_TYPES}'}
    )
    on_error: Literal["error", "null"] = field(
        default="error",
        metadata={
            "help": "What becomes of a row whose value can't be made the type: error fails the "
            "step, null makes that value null."
        },
    )

    def __post_init__(self) -> None:
        refuse_list("columns", self.columns, 'columns={"day": "date"}')
        for n, (name, text) in enumerate(self.columns.items(), 1):
            if cast_type(text) is None:
                where = place_of("columns", n, name)
                raise bad_args(f"{where}: that is no type a cast makes", CAST_TYPES)


def _known(args: CastArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("columns", args.columns, inputs[0])
    return same_columns(args, inputs)


def _of_a_comma(name: str, held: str, made_: str) -> str:
    """How a text such as `409,83` becomes a number, for the hint of a cast that failed: files of
    much of the world have a comma there."""
    if held != "VARCHAR" or not made_.startswith(("DECIMAL", "DOUBLE")) or not name.isidentifier():
        return ""
    made = f"cast(replace({name}, ',', '.'), '{made_.lower()}')"
    step = f'{{"{name}": "{made}"}}'
    return (
        f" Texts with a decimal comma (1,50) become numbers in an `add` step in its place: {step}."
    )


def _cast(args: CastArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    parts, columns = Parts(rows), {}
    for n, (name, text) in enumerate(args.columns.items(), 1):
        where, held, made_ = place_of("columns", n, name), rows.columns[name], cast_type(text)
        assert made_ is not None  # as `CastArgs` says
        if not goes(held, made_):
            raise bad_args(
                f"{where}: {said(held)} can't be made {made_}",
                "No value of the one is one of the other. Leave the column out, or make the "
                "value with an expression in an `add` step.",
            )
        value = ident(name)
        cast = cast_to(value, held, made_)
        if args.on_error == "error":
            error = parts.error(
                "CAST_FAILED",
                f"{where}: a value can't be made {made_}",
                'To make each such value null instead, give the step on_error="null".'
                + _of_a_comma(name, held, made_),
            )
            cast = f"CASE WHEN {value} IS NOT NULL AND {cast} IS NULL THEN {error} ELSE {cast} END"
        columns[name] = cast
    return parts.compiled(changed(rows, columns))


# -- the ops ----------------------------------------------------------------------------------

sql_op("select", SelectArgs, _selected, _select)
sql_op("drop", DropArgs, _dropped, _drop)
sql_op("rename", RenameArgs, _renamed, _rename)
sql_op("reorder", ReorderArgs, _reordered, _reorder)
expression_op("map", MapArgs, _mapped, _map, expressions=("columns",))
expression_op("add", AddArgs, _added, _add, expressions=("columns",))
sql_op("cast", CastArgs, _known, _cast)
