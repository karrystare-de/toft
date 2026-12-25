"""The steps that work on lake tables: `lake` reads one, `write` puts rows in one.

A lake is read and written by dataset's own operations, as children of the run, so its links,
levels, locks and contracts hold for a pipeline as for any caller.

Light: no driver."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from toft.core.params import Params
from toft.dispatch.fetch import LAKE_TABLE
from toft_pipeline._common import bad_args
from toft_pipeline.ops import LAKE_READ, Call, Columns, Op, OpKind, register
from toft_pipeline.steps.shared import finds, hint_of


@dataclass(frozen=True, kw_only=True)
class LakeArgs(Params):
    """Read a lake table."""

    table: str = field(
        metadata={
            "help": "The table, as alias.table; alias.table@N reads its version N.",
            "complete": LAKE_TABLE,
        }
    )


@dataclass(frozen=True, kw_only=True)
class WriteArgs(Params):
    """Write the rows to a lake table; the first write makes it."""

    table: str = field(metadata={"help": "The table, as alias.table.", "complete": LAKE_TABLE})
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
            raise bad_args(
                "a merge needs `keys`",
                "Name the columns that say which rows are the same one, such as "
                "keys=['order_id'], or add every row with mode='append'.",
            )
        if self.keys and self.mode != "merge":
            raise bad_args(
                f"`keys` are for a merge, and `mode` is {self.mode}",
                "Leave out `keys`, or write with mode='merge'.",
            )


def _written(args: WriteArgs, inputs: tuple[Columns, ...]) -> Columns:
    """The input's columns, once each of a merge's `keys` is one of them, in whatever case, as
    `dataset.write` finds them. It tests the table's too, once the step runs."""
    (known,) = inputs
    if known is not None:
        for n, key in enumerate(args.keys, 1):
            if not finds(key, known):
                raise bad_args(f"column {n} of `keys` is none of its input's", hint_of(key, known))
    return known


register(
    Op(
        "lake",
        OpKind.SOURCE,
        LakeArgs,
        min_inputs=0,
        max_inputs=0,
        call=lambda args: Call(LAKE_READ, {"table": args.table}),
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
