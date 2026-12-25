"""What a pipeline names outside itself: the lake table that a step reads, cuts or writes, the saved
query, the profile and the scope that a source reads with, the lookups its texts and its expressions
read, and the runtime it runs in. A temporary table is the pipeline's own, so a step that takes one
names nothing here. Every op says it of its own args, in their fields' metadata
(`toft.dispatch.given_names`), and of the expressions in them (`Op.expressions`).

`touched` and `connects_with` tell it of a step that can be read, one that this toft can't run any
more too, so a page finds and links what it can. `named_in` and `as_own` tell it of a document as
somebody wrote it, for a copy in another level: what can't be read names nothing there, as saving
it says what is wrong (light: no driver)."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.dsl import ExpressionError, parse, rename_lookups
from toft.core.errors import HandlerError
from toft.core.personal import own_part
from toft.dispatch.fetch import LAKE_TABLE
from toft.dispatch.given_names import LOOKUP, GivenName, named_by, own_names
from toft_pipeline._common import entries, is_text
from toft_pipeline.document import Step
from toft_pipeline.ops import OPS, Op, OpKind


@dataclass(frozen=True, kw_only=True)
class Touched:
    """The lake table a step `reads`, whatever its version, the one it `writes`, and the saved
    `query` it runs."""

    reads: str | None = None
    writes: str | None = None
    query: str | None = None


def touched(step: Step) -> Touched:
    """What `step` reads and writes: nothing for an op this toft lacks, or args it can't read."""
    named = _named(step)
    table, query = (
        next((one.name for one in named or () if one.type == type_), None)
        for type_ in (LAKE_TABLE, "query")
    )
    if step.op in OPS and OPS[step.op].kind is OpKind.WRITE:
        return Touched(writes=table)
    return Touched(reads=table, query=query)


def connects_with(step: Step, profile: str) -> bool | None:
    """Whether a step reads through the vault profile `profile`, given in lower case; None when
    nobody can tell: its op or an arg is none of this toft's, and its args say the name."""
    op = OPS.get(step.op)
    if op is not None and op.kind is not OpKind.SOURCE:
        return False
    named = _named(step)
    if named is None:
        return None if step.says(profile) else False
    return any(one.type == "profile" and one.name.lower() == profile for one in named)


def _named(step: Step) -> list[GivenName] | None:
    """What the args of `step` name; None for an op this toft lacks, or args it can't read."""
    op = OPS.get(step.op)
    if op is None:
        return None
    try:
        _ = step.read
    except HandlerError:
        return None
    return named_by(op.args, step.args)


# -- of a document, for a copy in another level --------------------------------------------------


def named_in(document: Mapping[str, Any]) -> list[GivenName]:
    """What a document names outside itself, each once, as it stands there."""
    found: dict[GivenName, None] = {}
    if isinstance(runtime := document.get("runtime"), str) and runtime:
        found[GivenName("runtime", runtime)] = None
    for step in _steps(document):
        op, args = _read(step)
        if op is not None:
            found |= dict.fromkeys(named_by(op.args, args))
            texts = (text for name in op.expressions for text in _texts(args.get(name)))
            found |= dict.fromkeys(GivenName(LOOKUP, one) for t in texts for one in _lookups(t))
    return list(found)


def as_own(document: Mapping[str, Any]) -> dict[str, Any]:
    """A document as a level calls its own things: with no `personal:` before a name, wherever one
    stands, and with no revision of what it names, a number of the level it was written at. All
    the rest is as it was."""
    out = dict(document)
    if isinstance(out.get("runtime"), str):
        out["runtime"] = own_part(out["runtime"])
    if steps := _steps(document):
        out["steps"] = [_own_step(step) for step in steps]
    return out


def _own_step(step: Any) -> Any:
    op, args = _read(step)
    if op is None:
        return step
    own = own_names(op.args, args)
    own |= {name: _own_texts(own[name]) for name in op.expressions if name in own}
    return {**step, "args": own}


def _steps(document: Mapping[str, Any]) -> list[Any]:
    steps = document.get("steps")
    return steps if isinstance(steps, list) else []


def _read(step: Any) -> tuple[Op | None, Mapping[str, Any]]:
    """A step's op and its args; no op when it is one this toft lacks, or its args are none."""
    if isinstance(step, Mapping) and isinstance(step.get("args"), Mapping):
        return OPS.get(str(step.get("op"))), step["args"]
    return None, {}


def _texts(value: Any) -> Iterator[str]:
    """The expressions an arg holds: one, a list of them, or a mapping of a name to each."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping | list):
        for _, one in entries(value):
            yield from _texts(one)


def _own_texts(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {name: _own_texts(one) for name, one in value.items()}
    if isinstance(value, list):
        return [_own_texts(one) for one in value]
    if isinstance(value, str) and _lookups(value):
        return rename_lookups(value, own_part)
    return value


def _lookups(expression: str) -> tuple[str, ...]:
    """The lookups an expression reads; none when it can't be read."""
    if not is_text(expression):
        return ()
    try:
        return parse(expression, lookups=True, stored=True).lookups
    except ExpressionError:
        return ()
