"""What a pipeline names outside itself: the lake table that a step reads, cuts or writes, the saved
query, the profile and the scope that a source reads with, the lookups its texts and its expressions
read, and the runtime it runs in. A temporary table is the pipeline's own, so a step that takes one
names nothing here. Every op says it of its own args, in their fields' metadata
(`toft.dispatch.given_names`), and of the expressions in them (`Op.expressions`, and `Op.calls`,
where one stands in a call over many rows).

`touched` and `connects_with` tell it of a step that can be read, one that this toft can't run any
more too, so a page finds and links what it can. `named_in` and `as_own` tell it of a document as
somebody wrote it, for a copy in another level: what can't be read names nothing there, as saving
it says what is wrong (light: no driver)."""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from toft.core.dsl import ExpressionError, outer_call, parse, rename_lookups
from toft.core.errors import HandlerError
from toft.core.names import same_name_key
from toft.core.personal import own_part
from toft.dispatch.fetch import LAKE_TABLE
from toft.dispatch.given_names import LOOKUP, GivenName, named_by, own_names
from toft_pipeline._common import entries, is_text
from toft_pipeline.document import Step
from toft_pipeline.names import expressions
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


def over_lakes(step: Step) -> str | None:
    """The sha256 of the saved query over the lakes that `step` runs, as the pipeline was saved
    with it: its text alone says which tables it reads. None of any other step."""
    return str(step.args.get("sha256")) if _is_over_lakes(_named(step) or ()) else None


def _is_over_lakes(named: Sequence[GivenName]) -> bool:
    """Whether a step that names these runs a saved query over the lakes: no other runs without a
    profile."""
    types = {one.type for one in named}
    return "query" in types and "profile" not in types


class SourceKind(StrEnum):
    """What a pipeline's rows and values come from outside it."""

    TABLE = "table"  # of a lake
    DATABASE = "database"  # by its profile
    ADDRESS = "address"  # of an API, by its profile
    FILES = "files"  # by their scope
    QUERY = "query"  # the lake tables that a saved query names, which only a run of it tells
    LOOKUP = "lookup"
    CONTRACT = "contract"  # of a table it writes, which can't be tested: the write is refused
    OTHER = "other"  # another source, by its step
    STEP = "step"  # a step this toft can't read, which may read anything
    STEPS = "steps"  # a pipeline whose steps can't be read
    NOT_KEPT = "not_kept"  # a lake table of which a run doesn't say what it read


@dataclass(frozen=True)
class Source:
    """One thing that a step reads from outside its pipeline, by its name as the step has it;
    `version`: the one of a lake table that it reads alone (`@N`)."""

    kind: SourceKind
    name: str
    version: int | None = None


_SOURCE_OPS = {
    "source": (SourceKind.DATABASE, "profile"),
    "api": (SourceKind.ADDRESS, "profile"),
    "file": (SourceKind.FILES, "scope"),
}


def sources(step: Step) -> list[Source]:
    """What `step` reads from outside its pipeline, each once: the table, the database, the
    address, the files or the query over the lakes its rows come from, and each lookup its texts
    and its expressions read. One that this toft can't read may read anything, and says so."""
    op, named = OPS.get(step.op), _named(step)
    if op is None or named is None:
        return [Source(SourceKind.STEP, step.id or "")]
    if op.kind is OpKind.WRITE:
        return []
    found: dict[Source, None] = {}
    tables = [one for one in named if one.type == LAKE_TABLE]
    for one in tables:
        found[_table(one)] = None
    if op.kind is OpKind.SOURCE and not tables:
        kind, by = _SOURCE_OPS.get(op.name, (SourceKind.OTHER, ""))
        if _is_over_lakes(named):
            kind, by = SourceKind.QUERY, "query"
        name = next((one.name for one in named if one.type == by), None)
        found[Source(kind, name or step.id or "")] = None
    lookups = [one.name for one in named if one.type == LOOKUP]
    read = _lookups_read(op, step.args)
    if read is None:
        found[Source(SourceKind.STEP, step.id or "")] = None
    lookups += read or ()
    return [*found, *(Source(SourceKind.LOOKUP, name) for name in dict.fromkeys(lookups))]


def _table(named: GivenName) -> Source:
    version = named.revision
    if version is None or (version.isascii() and version.isdigit()):
        return Source(SourceKind.TABLE, named.name, None if version is None else int(version))
    return Source(SourceKind.TABLE, named.written)  # no version: nothing is called so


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


def can_be_read(step: Step) -> bool:
    """Whether this toft has the op of `step`, and can read its args and each expression in them."""
    op = OPS.get(step.op)
    return op is not None and _named(step) is not None and _lookups_read(op, step.args) is not None


def _named(step: Step) -> Sequence[GivenName] | None:
    """What the args of `step` name; None for an op this toft lacks, or args it can't read: an arg
    of a later toft may name anything, in an op whose own args name nothing too."""
    if step.op not in OPS:
        return None
    try:
        return step.named
    except HandlerError:
        return None


# -- of a document, for a copy in another level --------------------------------------------------


def named_in(document: Mapping[str, Any]) -> list[GivenName]:
    """What a document names outside itself, each once, as it stands there. A lake table that it
    writes is `made` by its first run, unless it reads it too: a run is planned before any step
    writes, so the table must be there."""
    found: dict[GivenName, None] = {}
    wrote: set[str] = set()
    read: set[str] = set()
    if isinstance(runtime := document.get("runtime"), str) and runtime:
        found[GivenName("runtime", runtime)] = None
    for step in _steps(document):
        op, args = _read(step)
        if op is not None:
            named = named_by(op.args, args)
            found |= dict.fromkeys(named)
            tables = wrote if op.kind is OpKind.WRITE else read
            tables |= {_table_key(one) for one in named if one.type == LAKE_TABLE}
            texts = _expressions(op, args)
            found |= dict.fromkeys(GivenName(LOOKUP, one) for t in texts for one in _lookups(t))
    made = wrote - read
    return [replace(one, made=one.type == LAKE_TABLE and _table_key(one) in made) for one in found]


def _table_key(table: GivenName) -> str:
    return same_name_key(own_part(table.name))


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
    own |= {name: _own_texts(own[name], _own_expression) for name in op.expressions if name in own}
    own |= {name: _own_texts(own[name], _own_call) for name in op.calls if name in own}
    return {**step, "args": own}


def _steps(document: Mapping[str, Any]) -> list[Any]:
    steps = document.get("steps")
    return steps if isinstance(steps, list) else []


def _read(step: Any) -> tuple[Op | None, Mapping[str, Any]]:
    """A step's op and its args; no op when it is one this toft lacks, or its args are none."""
    if isinstance(step, Mapping) and isinstance(step.get("args"), Mapping):
        return OPS.get(str(step.get("op"))), step["args"]
    return None, {}


def _expressions(op: Op, args: Mapping[str, Any]) -> Iterator[str]:
    """Each expression over a row in an op's args, those that a call over many rows takes too."""
    for name in op.expressions:
        yield from _texts(args.get(name))
    for name in op.calls:
        for text in _texts(args.get(name)):
            yield from _taken(text)


def _texts(value: Any) -> Iterator[str]:
    """The expressions an arg holds: one, a list of them, or a mapping of a name to each."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping | list):
        for _, one in entries(value):
            yield from _texts(one)


def _own_texts(value: Any, own: Callable[[str], str]) -> Any:
    """An arg that holds texts as `_texts` finds them, each as `own` gives it."""
    if isinstance(value, Mapping):
        return {name: _own_texts(one, own) for name, one in value.items()}
    if isinstance(value, list):
        return [_own_texts(one, own) for one in value]
    return own(value) if isinstance(value, str) else value


def _own_expression(expression: str) -> str:
    return rename_lookups(expression, own_part) if _lookups(expression) else expression


def _taken(call: str) -> tuple[str, ...]:
    """What a call over many rows takes, each an expression (or a `*`); nothing when it is none."""
    if not is_text(call):
        return ()
    try:
        return outer_call(call).args
    except ExpressionError:
        return ()


def _own_call(call: str) -> str:
    taken = _taken(call)
    own = tuple(map(_own_expression, taken))
    return call if own == taken else f"{outer_call(call).name}({', '.join(own)})"


def _lookups(expression: str) -> tuple[str, ...]:
    """The lookups an expression reads; none when it can't be read."""
    if not is_text(expression):
        return ()
    try:
        return _parsed_lookups(expression)
    except ExpressionError:
        return ()


def _lookups_read(op: Op, args: Mapping[str, Any]) -> list[str] | None:
    """The lookups that the expressions in an op's args read; None when one of them can't be read:
    it may be a later toft's, and read anything."""
    try:
        return [name for _, text in expressions(op, args) for name in _parsed_lookups(text)]
    except HandlerError:
        return None


@functools.lru_cache(maxsize=4096)
def _parsed_lookups(expression: str) -> tuple[str, ...]:
    """The lookups of an expression, once: a list of pipelines asks for those of every step."""
    return parse(expression, lookups=True, stored=True).lookups
