"""The ops a pipeline's steps may be so far: `lake` reads a lake table, `filter` keeps some
rows, `write` puts them in a lake table. Importing the package registers them.

A lake is read and written by dataset's own operations, as children of the run, so its links,
levels, locks and contracts hold for a pipeline as for any caller.

Light: no driver."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from toft.core.dsl import Compiled, VariableKind, to_sql
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.params import Params
from toft_pipeline.ops import Call, Columns, Input, Op, OpKind, register


@dataclass(frozen=True, kw_only=True)
class LakeArgs(Params):
    """Read a lake table."""

    table: str = field(
        metadata={"help": "The table, as alias.table; alias.table@N reads its version N."}
    )


@dataclass(frozen=True, kw_only=True)
class FilterArgs(Params):
    """Keep the rows an expression is true for."""

    expr: str = field(metadata={"help": "The condition, such as amount > 100 and status == 'new'."})


@dataclass(frozen=True, kw_only=True)
class WriteArgs(Params):
    """Write the rows to a lake table; the first write makes it."""

    table: str = field(metadata={"help": "The table, as alias.table."})
    mode: Literal["append", "overwrite", "merge"] = field(
        default="append",
        metadata={
            "help": "append adds the rows to the table's, overwrite replaces the table with them, "
            "and merge puts each in place of the table's rows with the same `keys`, or adds it."
        },
    )
    keys: tuple[str, ...] = field(
        default=(),
        metadata={"help": "The columns that say which rows are the same one (merge needs them)."},
    )

    def __post_init__(self) -> None:
        if self.mode == "merge" and not self.keys:
            raise _bad_keys(
                "a merge needs `keys`",
                "Name the columns that say which rows are the same one, such as "
                "keys=['order_id'], or add every row with mode='append'.",
            )
        if self.keys and self.mode != "merge":
            raise _bad_keys(
                f"`keys` are for a merge, and `mode` is {self.mode}",
                "Leave out `keys`, or write with mode='merge'.",
            )


def _bad_keys(problem: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", problem, hint)


def _same_columns(args: Params, inputs: tuple[Columns, ...]) -> Columns:
    return inputs[0]


def _written(args: WriteArgs, inputs: tuple[Columns, ...]) -> Columns:
    """The input's columns, once each of a merge's `keys` is one of them, in whatever case, as
    `dataset.write` finds them. It tests the table's too, once the step runs."""
    (known,) = inputs
    if known is not None:
        lower = {column.lower() for column in known}
        for n, key in enumerate(args.keys, 1):
            if key.lower() not in lower:
                near = did_you_mean(key, known)
                listed = f"The input's columns are {', '.join(sorted(known))}."
                raise _bad_keys(
                    f"column {n} of `keys` is none of its input's",
                    f"{near} {listed}" if near else listed,
                )
    return known


def _filtered(
    args: FilterArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    (rows,) = inputs
    where = to_sql(args.expr, rows.columns, variables=kinds, place="`expr`")
    return dataclasses.replace(where, sql=f"SELECT * FROM {rows.view} WHERE {where.sql}")


register(
    Op(
        "lake",
        OpKind.SOURCE,
        LakeArgs,
        min_inputs=0,
        max_inputs=0,
        call=lambda args: Call("dataset.fetch_all", {"table": args.table}),
    )
)
register(
    Op(
        "filter",
        OpKind.SQL,
        FilterArgs,
        columns=_same_columns,
        expressions=("expr",),
        select=_filtered,
    )
)
register(
    Op(
        "write",
        OpKind.WRITE,
        WriteArgs,
        columns=_written,
        call=lambda args: Call(
            "dataset.write", {"table": args.table, "mode": args.mode, "keys": args.keys}
        ),
    )
)
