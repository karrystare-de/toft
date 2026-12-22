"""The ops a pipeline's steps may be so far: `lake` reads a lake table, `filter` keeps some
rows, `write` puts them in a lake table. Importing the package registers them.

A lake is read and written by dataset's own operations, as children of the run, so its links,
levels, locks and contracts hold for a pipeline as for any caller.

Light: no driver."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from toft.core.dsl import Compiled, VariableKind, to_sql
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
    mode: Literal["append", "overwrite"] = field(
        default="append",
        metadata={"help": "Add the rows to the table's, or replace the table with them."},
    )


def _same_columns(args: Params, inputs: tuple[Columns, ...]) -> Columns:
    return inputs[0]


def _filtered(
    args: FilterArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    (rows,) = inputs
    where = to_sql(args.expr, rows.columns, variables=kinds)
    return Compiled(f"SELECT * FROM {rows.view} WHERE {where.sql}", where.scalars, where.lists)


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
        columns=_same_columns,
        call=lambda args: Call("dataset.write", {"table": args.table, "mode": args.mode}),
    )
)
