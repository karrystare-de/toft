"""What a step reads and writes outside its pipeline, by name: the lake table that a source reads,
a slice cuts or a write writes, and the saved query that a source runs. A temporary table is the
pipeline's own, so a step that takes one reads nothing here. It is told of any document that can be
read, one that this toft can't run any more too, so a page finds and links what it can (light: no
driver)."""

from __future__ import annotations

from dataclasses import dataclass

from toft.core.errors import HandlerError
from toft_pipeline.document import Step
from toft_pipeline.ops import OPS, OpKind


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
    if op is None or (op.kind not in (OpKind.SOURCE, OpKind.WRITE) and op.lake is None):
        return Touched()
    try:
        args = step.read
    except HandlerError:
        return Touched()
    held = (op.lake or "table", "saved_query")
    table, query = (_name(getattr(args, arg, None)) for arg in held)
    if op.kind is OpKind.WRITE:
        return Touched(writes=table)
    return Touched(reads=None if table is None else table.partition("@")[0], query=query)


def connects_with(step: Step, profile: str) -> bool | None:
    """Whether a step reads through the vault profile `profile`, given in lower case; None when
    nobody can tell: its op or an arg is none of this toft's, and its args say the name."""
    op = OPS.get(step.op)
    if op is not None and op.kind is not OpKind.SOURCE:
        return False
    try:
        args = None if op is None else step.read
    except HandlerError:
        args = None
    if args is None:
        return None if step.says(profile) else False
    return (_name(getattr(args, "profile", None)) or "").lower() == profile


def _name(value: object) -> str | None:
    return value if isinstance(value, str) else None
