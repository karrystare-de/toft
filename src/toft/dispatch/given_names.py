"""What the params of a call name: a saved query, a lake table, a lookup in a text of theirs. And
the same params as a level calls its own things, for what takes a call from one level to another
(promote, Use here), or tells what a call kept for later will need.

**A field says it itself**, in its metadata (`toft.core.params.Params`): `complete` is the type of
the name it takes, `revision_of` the field whose thing it gives a revision of, and `lookups` that a
text in it may read a lookup, as `{{lookup:NAME}}`. A pipeline's ops say it of their args the same
way (`toft_pipeline.touches`). So nobody who asks keeps a list of fields, and a new one is known
by what it says.

The params may be any JSON, as a preset or a document somebody wrote holds them: what is no name
names nothing."""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.params import FieldInfo, Params, describe
from toft.core.personal import own_part
from toft.dispatch.fetch import LAKE_TABLE

LOOKUP = "lookup"
HOLE = re.compile(r"\{\{([^{}]*)\}\}")  # what an API is asked is filled where one stands
_READS = f"{LOOKUP}:"  # how a hole that is filled from a lookup starts; any other is a bind


@dataclass(frozen=True)
class GivenName:
    """Something a call names: its type, as a field's `complete` has it, its name, and the revision
    of it that the call keeps to, a number of the level it was written at (None: the newest).
    `made`: a lake table that the call makes when it isn't there, as a pipeline says of its own."""

    type: str
    name: str
    revision: str | None = None
    made: bool = False

    @property
    def written(self) -> str:
        """The name as it is written: with its version, where that is a part of it."""
        in_it = self.type == LAKE_TABLE and self.revision is not None
        return f"{self.name}@{self.revision}" if in_it else self.name


def lookup_in(hole: str) -> str | None:
    """The lookup that the text between `{{` and `}}` names; None when it names a bind."""
    text = hole.strip()
    return text.removeprefix(_READS).strip() if text.startswith(_READS) else None


def names_any(cls: type[Params]) -> bool:
    """Whether params of `cls` can name anything at all."""
    return any(one.complete is not None or one.lookups for one in _fields(cls))


def named_by(cls: type[Params], given: Mapping[str, Any]) -> list[GivenName]:
    """What `given`, params of `cls`, name, each once and in the order of the fields."""
    fields, revisions = _fields(cls), _revisions(cls, given)
    found: dict[GivenName, None] = {}
    for one in fields:
        value = given.get(one.name)
        if one.complete is not None and one.revision_of is None:
            for text in _names(value):
                name, version = _apart(one.complete, text)
                of = revisions.get(one.name, [None]) if version is None else [version]
                found |= dict.fromkeys(GivenName(one.complete, name, rev) for rev in of)
        elif one.lookups:
            found |= dict.fromkeys(GivenName(LOOKUP, name) for name in _lookups(value))
    return list(found)


def kept_to(cls: type[Params], given: Mapping[str, Any]) -> list[GivenName]:
    """The revisions that `given`, params of `cls`, keep to, and what each is of: one with no name
    is of what the call does not say, as a preset has none that is not recorded."""
    types = {one.name: one.complete for one in _fields(cls)}
    nameless = [
        GivenName(types[of] or "", "", rev)
        for of, revisions in _revisions(cls, given).items()
        if not _names(given.get(of))
        for rev in revisions
    ]
    return [*(one for one in named_by(cls, given) if one.revision is not None), *nameless]


def own_names(cls: type[Params], given: Mapping[str, Any]) -> dict[str, Any]:
    """`given`, params of `cls`, as a level names its own things: with no `personal:` before a
    name, and with no revision, as that is a number of the level it was written at (`kept_to`
    tells which there were)."""
    out = dict(given)
    for one in _fields(cls):
        if one.name not in out:
            continue
        if one.revision_of is not None:
            del out[one.name]
        elif one.complete is not None:
            out[one.name] = _own(one.complete, out[one.name])
        elif one.lookups:
            out[one.name] = _own_lookups(out[one.name])
    return out


@functools.lru_cache(maxsize=1024)
def _fields(cls: type[Params]) -> tuple[FieldInfo, ...]:
    """What a class's fields say, once: a list of pipelines asks it of each of their steps."""
    return tuple(describe(cls))


def _revisions(cls: type[Params], given: Mapping[str, Any]) -> dict[str, list[str]]:
    """The numbers of revisions that are given, by the field with what they are of."""
    found: dict[str, list[str]] = {}
    for one in _fields(cls):
        if one.revision_of is not None and type(rev := given.get(one.name)) is int:
            found.setdefault(one.revision_of, []).append(str(rev))
    return found


def _names(value: Any) -> list[str]:
    """The names a param holds: one, or a list of them."""
    each = value if isinstance(value, list | tuple) else (value,)
    return [text for text in each if isinstance(text, str) and text]


def _apart(type_: str, name: str) -> tuple[str, str | None]:
    """A name and the version it says: `raw.orders@3` is version 3 of the table `raw.orders`."""
    if type_ != LAKE_TABLE:
        return name, None
    table, _, version = name.partition("@")
    return table, version or None


def _own(type_: str, value: Any) -> Any:
    if isinstance(value, list | tuple):
        return [_own(type_, one) for one in value]
    return own_part(_apart(type_, value)[0]) if isinstance(value, str) else value


def _lookups(value: Any) -> Iterator[str]:
    """The lookups that the texts in `value` name, at any depth. A mapping's keys are no text."""
    if isinstance(value, str):
        yield from filter(None, (lookup_in(hole) for hole in HOLE.findall(value)))
    elif isinstance(value, Mapping | list | tuple):
        for one in value.values() if isinstance(value, Mapping) else value:
            yield from _lookups(one)


def _own_lookups(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _own_lookups(one) for key, one in value.items()}
    if isinstance(value, list | tuple):
        return [_own_lookups(one) for one in value]
    return HOLE.sub(_own_hole, value) if isinstance(value, str) else value


def _own_hole(hole: re.Match[str]) -> str:
    name = lookup_in(hole[1])
    if name is None or (own := own_part(name)) == name:
        return hole[0]
    return hole[0].replace(name, own)
