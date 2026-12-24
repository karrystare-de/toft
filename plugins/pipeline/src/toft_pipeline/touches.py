"""What a step reads and writes outside its pipeline, by name: the lake table that a source reads
or a write writes, and the saved query that a source runs. It is told of any document that can be
read, one that this toft can't run any more too, so a page finds and links what it can (light: no
driver)."""

from __future__ import annotations

from dataclasses import dataclass

from toft.core.errors import HandlerError
from toft_pipeline.document import Step
from toft_pipeline.ops import OPS, OpKind
from toft_pipeline.validation import read_args


@dataclass(frozen=True, kw_only=True)
class Touched:
    """The lake table a step `reads`, whatever its version, the one it `writes`, and the saved
    `query` it runs."""

    reads: str | None = None
    writes: str | None = None
    query: str | None = None


def touched(step: Step) -> Touched:
    """What `step` reads and writes: nothing for an op this toft lacks, or args it can't read."""
    op = OPS.get(step.op)
    if op is None or op.kind not in (OpKind.SOURCE, OpKind.WRITE):
        return Touched()
    try:
        args = read_args(op, step.args)
    except HandlerError:
        return Touched()
    table, query = (_name(getattr(args, arg, None)) for arg in ("table", "saved_query"))
    if op.kind is OpKind.WRITE:
        return Touched(writes=table)
    return Touched(reads=None if table is None else table.partition("@")[0], query=query)


def _name(value: object) -> str | None:
    return value if isinstance(value, str) else None
