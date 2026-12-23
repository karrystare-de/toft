"""What run history kept of a call's params, read back: the other way around from
`toft.core.params.sanitize`, for a call that is made again (a re-run, a preset, its command
line).

`read_back` tells the params that were kept whole from those that were not (`dropped`), each
with why: a secret, bind values, a field history keeps only the size or the names of, a text
the scrub took something out of, and a relative path, which history keeps without the folder
it was taken from. The operation may have changed since the record was made: a param it no
longer takes, one it needs now, one it has with a default. Nothing here guesses: a value that
is not certain to be the one the call was given is dropped, to be given again.

One thing can't be seen in a record: a value JSON has no type for (a date in a mapping of
anything) was kept as its text, and comes back as that text."""

from __future__ import annotations

import dataclasses
import json
import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from toft.core.config import (
    as_declared,
    field_default,
    field_types,
    matches_type,
    required,
    union_members,
)
from toft.core.params import BIND_FIELDS, Params, sanitize
from toft.core.redact import CONNECTION_STRING, REDACTED
from toft.core.scoped_paths import Outside, OutsidePath, scope_path

# a field `sanitize` counts whole (`<3 not recorded>`), and a bound key's values (`<1 value>`)
_COUNTED = re.compile(r"<(\d+) not recorded>")
_BOUND = re.compile(r"<\d+ values?>")
_EMPTY: tuple[Any, ...] = ("", [], {})
# what a record holds of a param that was given nothing
_SAID_NOTHING: tuple[Any, ...] = (None, [], {}, "<0 not recorded>")
# a yes/no field that says the person confirmed the call: it was for that call alone
CONFIRM = "confirm"


class Why(StrEnum):
    """Why a param has to be given again, in the words a form and a terminal show."""

    SECRET = "a secret, which run history never keeps"
    BOUND = "bind values, which run history never keeps"
    COUNTED = "run history keeps only its size"
    NAMES = "run history keeps only its names"
    CHANGED = "run history took out what looks like a secret"
    FOLDER = "a relative path, and run history does not keep the folder it was taken from"
    NEW = "the operation needs it now, and did not then"


@dataclass(frozen=True)
class Dropped:
    """A param that was not kept whole, and what is left of it (`kept`, safe to show): the
    names, or the text with what was taken out marked."""

    why: Why
    kept: Any = None


@dataclass(frozen=True)
class Kept:
    """A record's params as the operation takes them now. `params`: those kept whole.
    `dropped`: those to give again. `gone`: those it no longer takes, and the record has a
    value for. `added`: those it has gained, with a default. `inner`: those only another
    operation may give, which gave them."""

    params: dict[str, Any] = field(default_factory=dict)
    dropped: dict[str, Dropped] = field(default_factory=dict)
    gone: tuple[str, ...] = ()
    added: tuple[str, ...] = ()
    inner: tuple[str, ...] = ()


def read_back(cls: type[Params], record: Mapping[str, Any]) -> Kept | None:
    """What `record`, history's params of a call, gives of `cls`, the params of its operation;
    None when the params were too long to be kept at all."""
    if record.get("truncated") is True and record.keys() == {"truncated", "bytes"}:
        return None
    hints, fields = field_types(cls), {f.name: f for f in dataclasses.fields(cls)}
    kept = Kept(
        gone=tuple(
            n for n in record if not (n in fields or n == CONFIRM or record[n] in _SAID_NOTHING)
        )
    )
    added, inner = [], []
    for name, f in fields.items():
        if f.metadata.get("internal"):
            if name in record and record[name] != _default(cls, f):
                inner.append(name)
        elif name == CONFIRM and hints[name] is bool:
            continue
        elif name not in record:
            if required(f):
                kept.dropped[name] = Dropped(Why.NEW)
            else:
                added.append(name)
        elif (dropped := _dropped(f, hints[name], record[name])) is not None:
            kept.dropped[name] = dropped
        else:
            kept.params[name] = _whole(hints[name], record[name])
    return dataclasses.replace(kept, added=tuple(added), inner=tuple(inner))


def marks(cls: type[Params], given: Mapping[str, Any], *, typed: bool = False) -> dict[str, Any]:
    """The params in `given` that hold the mark a record has in a value's place, and are no
    values: what `runs.show` shows of a call's params, given back. `typed`: they are the words
    of a form, where a list is KEY=VALUE pairs and not the names a record keeps."""
    names = {f.name for f in dataclasses.fields(cls) if f.metadata.get("names_only") and not typed}
    return {
        name: value
        for name, value in given.items()
        if any(map(_is_mark, _texts(value))) or (name in names and isinstance(value, list))
    }


def given_again(cls: type[Params]) -> dict[str, Any]:
    """The required params that history never keeps whole, each with the mark it has there: a
    call kept without one still says that it is to be given."""
    out: dict[str, Any] = {}
    for f in dataclasses.fields(cls):
        if not required(f) or f.metadata.get("internal"):
            continue
        if f.metadata.get("secret") or f.name in BIND_FIELDS:
            out[f.name] = REDACTED
        elif f.metadata.get("unrecorded"):
            out[f.name] = "<1 not recorded>"
        elif f.metadata.get("names_only"):
            out[f.name] = [REDACTED]
    return out


def _is_mark(text: str) -> bool:
    counted = _COUNTED.fullmatch(text) or _BOUND.fullmatch(text)
    return bool(counted) or REDACTED in text or CONNECTION_STRING in text


def _default(cls: type[Params], f: dataclasses.Field[Any]) -> Any:
    """A field's default as a record has it."""
    if required(f):
        return None
    one = dataclasses.make_dataclass(
        "One", [(f.name, Any, field(default=None))], bases=(Params,), frozen=True, kw_only=True
    )
    value = sanitize(one(**{f.name: field_default(f)}))[f.name]
    return json.loads(json.dumps(value, default=str))


def _dropped(f: dataclasses.Field[Any], annotation: Any, value: Any) -> Dropped | None:
    """Why `value`, of field `f` in a record, is not the one the call was given; None when it
    is."""
    if value == REDACTED:
        return Dropped(Why.BOUND if f.name in BIND_FIELDS else Why.SECRET)
    if isinstance(value, str) and (counted := _COUNTED.fullmatch(value)):
        nothing = counted[1] == "0" and len(_empties(annotation)) == 1
        return None if nothing else Dropped(Why.COUNTED)
    if f.metadata.get("names_only") and isinstance(value, list):
        return Dropped(Why.NAMES, value) if value else None
    texts = list(_texts(value))
    if any(_BOUND.fullmatch(text) for text in texts):
        return Dropped(Why.BOUND, value)
    if any(mark in text for text in texts for mark in (REDACTED, CONNECTION_STRING)):
        whole = not isinstance(value, str) and any(text == REDACTED for text in texts)
        return Dropped(Why.SECRET if whole else Why.CHANGED, value)
    if _is_path(annotation) and any(_is_relative(text, f) for text in texts):
        return Dropped(Why.FOLDER, value)
    return None


def _whole(annotation: Any, value: Any) -> Any:
    """`value` of a record, kept whole, as its field takes it: the empty list of a mapping's
    names is an empty mapping, and a count of nothing the empty value that was counted."""
    if isinstance(value, str) and _COUNTED.fullmatch(value):
        return _empties(annotation)[0]
    if value == [] and not matches_type(as_declared(value, annotation), annotation):
        return {}
    return value


def _empties(annotation: Any) -> list[Any]:
    """The empty text, list or mapping `annotation` takes."""
    return [e for e in _EMPTY if matches_type(as_declared(e, annotation), annotation)]


def _texts(value: Any) -> Iterator[str]:
    """Each text in `value`, a mapping's keys too."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, each in value.items():
            yield from (*_texts(key), *_texts(each))
    elif isinstance(value, list | tuple):
        for each in value:
            yield from _texts(each)


def _is_path(annotation: Any) -> bool:
    """Whether a field takes an `OutsidePath`, alone or in a list."""
    members = union_members(annotation)
    return any(a is OutsidePath or OutsidePath in getattr(a, "__args__", ()) for a in members)


def _is_relative(text: str, f: dataclasses.Field[Any]) -> bool:
    """Whether path `text` was taken from the working folder."""
    if f.metadata.get("outside", Outside()).scope_paths and scope_path(text) is not None:
        return False
    return not Path(os.path.expanduser(text)).is_absolute()
