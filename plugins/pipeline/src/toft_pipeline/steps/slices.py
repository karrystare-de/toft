"""The steps that keep something under a name, beside the chain: `slice` cuts rows and columns out
of its input, and `var` holds a constant.

What a slice makes is said by its args alone, so a pipeline is looked at before any of its rows
is: one column is a variable, a list or with `scalar` one value, and several are a temporary table.
The step after a slice takes the rows the slice was given.

Light: no driver."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from toft.core.dsl import Compiled, VariableKind
from toft.core.params import Params
from toft.core.sql import ident
from toft.dispatch.fetch import LAKE_TABLE
from toft_pipeline._common import VARIABLE_RULE, bad_args, is_variable_name
from toft_pipeline.ops import Columns, Input, Made, Op, OpKind, register
from toft_pipeline.steps.shared import (
    Parts,
    at_most,
    expression_op,
    free_name,
    named,
    numbered,
    refuse_list,
    refuse_unknown,
    where,
)

_BY_PLACE = re.compile(r"input(?:_\d+)?", re.IGNORECASE)  # `toft_pipeline._common.views`


def _refuse_name(name: str) -> None:
    if not is_variable_name(name):
        raise bad_args("`name` breaks the rule for the name of a variable", VARIABLE_RULE)


# -- slice ------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class SliceArgs(Params):
    """Cut rows and columns out of the rows, or out of a lake table, and keep them under a name,
    beside the chain: the next step takes the same rows as this one. One column makes a variable,
    a list for `id in :ids`; several make a temporary table, which `sql`, `join` and `lookup`
    steps read by its name."""

    name: str = field(
        metadata={"help": "What later steps call it: `:ids` for a variable, `big` for a table."}
    )
    from_: str | None = field(
        default=None,
        metadata={
            "help": "The lake table to cut, as alias.table or alias.table@N, instead of the rows "
            "of a step.",
            "complete": LAKE_TABLE,
        },
    )
    where: str | None = field(
        default=None,
        metadata={
            "help": "Which rows, such as amount > 100; every row without it. A column's name "
            "stands without quotes: in quotes it is a text."
        },
    )
    columns: tuple[str, ...] | None = field(
        default=None,
        metadata={
            "help": "Which columns; every column without it, which is a table. One makes a list, "
            "without its nulls."
        },
    )
    offset: int | None = field(
        default=None, metadata={"help": "How many rows to leave out at the start."}
    )
    length: int | None = field(
        default=None, metadata={"help": "How many rows to keep at most, after `offset`."}
    )
    distinct: bool = field(
        default=True, metadata={"help": "Whether to keep one of the rows that are the same."}
    )
    scalar: bool = field(
        default=False,
        metadata={"help": "Whether its one column has one value, for `amount > :top`."},
    )

    def __post_init__(self) -> None:
        _refuse_name(self.name)
        if self.columns is not None:
            refuse_list("columns", self.columns, 'columns=["id"]')
        if self.from_ is not None and "." not in self.from_:
            raise bad_args(
                "`from_` is no lake table",
                "Give a table as alias.table. The rows of another step are taken by its handle, "
                "p.slice(rows, ...), or by its id among the `inputs` of a document's step.",
            )
        for arg, count in (("offset", self.offset), ("length", self.length)):
            if count is not None and count < 0:
                raise bad_args(f"`{arg}` is less than 0", "Give a whole number, 0 or more.")
        if self.scalar and len(self.columns or ()) != 1:
            raise bad_args(
                "`scalar` is for one value, and `columns` does not name one column",
                'Name the column that holds it, such as columns=["total"].',
            )
        if self.kind is None and _BY_PLACE.fullmatch(self.name):
            raise bad_args(
                "`name` is what a `sql` step calls its inputs", "Give the table another name."
            )

    @property
    def kind(self) -> VariableKind | None:
        """The kind of variable it makes; None for a temporary table."""
        if self.columns is None or len(self.columns) > 1:
            return None
        return VariableKind.SCALAR if self.scalar else VariableKind.LIST


def _sliced(args: SliceArgs, inputs: tuple[Columns, ...]) -> Columns:
    known = inputs[0] if inputs else None  # a lake table's are known once it is read
    if args.columns is None:
        return known
    refuse_unknown("columns", args.columns, known)
    return frozenset(args.columns)


def _slice(
    args: SliceArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    """The rows `where` keeps, then the first of each that are the same, in the order they came in,
    and of those the ones `offset` and `length` say. A null is no value, so a variable has none."""
    (rows,) = inputs
    parts, row = Parts(rows, kinds), free_name("_row", rows)
    columns = named(args.columns or rows.columns)
    tests = [] if args.where is None else [parts.expression(args.where, "`where`")]
    if args.kind is not None:
        tests.append(f"{columns} IS NOT NULL")
    made = parts.select(columns, tests)
    if args.distinct:
        made = parts.compiled(
            f"SELECT {columns} FROM (SELECT {columns}, min({ident(row)}) AS {ident(row)} "
            f"FROM {numbered(rows, row)}{where(tests)} GROUP BY {columns}) ORDER BY {ident(row)}"
        )
    limit = "" if args.length is None else f" LIMIT {at_most(args.length)}"
    limit += "" if args.offset is None else f" OFFSET {at_most(args.offset)}"
    return dataclasses.replace(made, sql=made.sql + limit)


# -- var --------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class VarArgs(Params):
    """Hold a constant under a name, for the expressions and the SQL of other steps: one value, or a
    list of values of one type. A run may give it another: p.run(least=5)."""

    name: str = field(metadata={"help": "What it is called: `:least` in an expression."})
    value: str | int | float | bool | tuple[str | int | float | bool | None, ...] | None = field(
        metadata={
            "help": "Text, a number, true or false, or a list of those; null for one that each run "
            "gives.",
            "unrecorded": True,  # nor is it in the pipeline's text
        }
    )

    def __post_init__(self) -> None:
        _refuse_name(self.name)


def _constant(args: VarArgs) -> Made:
    kind = VariableKind.LIST if isinstance(args.value, tuple) else VariableKind.SCALAR
    return Made(args.name, kind, constant=True, value=args.value)


# -- the ops ----------------------------------------------------------------------------------

expression_op(
    "slice",
    SliceArgs,
    _sliced,
    _slice,
    kind=OpKind.SLICE,
    expressions=("where",),
    conditions=("where",),
    makes=lambda args: Made(args.name, args.kind),
    lake="from_",
)
register(Op("var", OpKind.SLICE, VarArgs, min_inputs=0, max_inputs=0, makes=_constant))
