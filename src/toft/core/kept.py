"""What run history kept of a call's params, read back: the other way around from
`toft.core.params.sanitize`, for a call that is made again (a re-run, a preset, its command
line).

`read_back` tells the params that were kept whole from those that were not (`dropped`), each
with why: a secret, bind values, a field history keeps only the size or the names of, a text
the scrub took something out of, and a relative path, which history keeps without the folder
it was taken from. The operation may have changed since the record was made: a param it no
longer takes, one it needs now, one it has with a default. Nothing here guesses: a value that
is not certain to be the one the call was given is dropped, to be given again.

A date word that a call was given (`vars={"day": "@yesterday"}`) is kept as it was typed, beside
the count of the other values, and with it the day it counted from, in a field of its own
(`toft.core.params.on_day`). So a run made again has the day it had (`with_words`), and a preset,
which keeps the words and no day (`of_no_day`), the day of each run. A run's record with a word and
no day says that the day has to be given (`Why.DAY`): today's would be another day's rows.

One thing can't be seen in a record: a value JSON has no type for (a date in a mapping of
anything) was kept as its text, and comes back as that text. So whoever keeps a record keeps
which params had one (`other_types`), and `as_text` says which of them come back changed."""

from __future__ import annotations

import dataclasses
import json
import os
import re
import typing
from collections.abc import Iterable, Iterator, Mapping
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
from toft.core.days import IN_PATH, TODAY, Dated, date_word, day_of_word, run_day
from toft.core.params import (
    BIND_FIELDS,
    Params,
    date_words_in,
    day_fields,
    named_by_day,
    sanitize,
    secret_values,
)
from toft.core.redact import CONNECTION_STRING, REDACTED
from toft.core.scoped_paths import Outside, OutsidePath, scope_path

# a field `sanitize` counts whole (`<3 not recorded>`), and a bound key's values (`<1 value>`)
_COUNTED = re.compile(r"<(\d+) not recorded>")
_BOUND = re.compile(r"<\d+ values?>")
_EMPTY: tuple[Any, ...] = ("", [], {})
# what a record holds of a param that was given nothing
_SAID_NOTHING: tuple[Any, ...] = (None, [], {}, "<0 not recorded>")
# a mark for the place of a value, which says to give one each time: what a counted one looks like
GIVE_EACH_TIME = "<1 not recorded>"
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
    DAY = "run history has date words of it, and not the day they count from"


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

    @property
    def held(self) -> dict[str, Any]:
        """All that is left of the params: those kept whole, and what is left of the others."""
        return {name: dropped.kept for name, dropped in self.dropped.items()} | self.params


def read_back(cls: type[Params], record: Mapping[str, Any]) -> Kept | None:
    """What `record`, history's params of a call, gives of `cls`, the params of its operation;
    None when the params were too long to be kept at all."""
    if _is_too_long(record):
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
        elif f.metadata.get("as_seen"):
            continue  # what is there now, its caller has not seen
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
    for name, day in day_fields(cls).items():
        if record.get(day) is None and date_words_in(record.get(name)):
            kept.params.pop(day, None)
            kept.dropped[day] = Dropped(Why.DAY)
    added = [name for name in added if name not in kept.dropped]
    return dataclasses.replace(kept, added=tuple(added), inner=tuple(inner))


def holds_back(cls: type[Params], record: Mapping[str, Any]) -> bool:
    """Whether `record`, history's params of a call of `cls`, lacks a value that the call had, or
    the folder of a relative path: another call may have the same one then. A field that was given
    nothing (`<0 not recorded>`) lacks none."""
    given = {name: value for name, value in record.items() if value not in _SAID_NOTHING}
    return _is_too_long(record) or bool(marks(cls, given)) or _is_of_a_folder(cls, given)


def _is_of_a_folder(cls: type[Params], given: Mapping[str, Any]) -> bool:
    hints = field_types(cls)
    paths = [f for f in dataclasses.fields(cls) if f.name in given and _is_path(hints[f.name])]
    return any(_is_relative(text, f) for f in paths for text in _texts(given[f.name]))


def no_part(cls: type[Params]) -> tuple[str, ...]:
    """The fields of `cls` that are no part of what a call asks for: what its caller saw
    (`as_seen`), and how it is given what it asked for (`only_how`)."""
    marked = ("as_seen", "only_how")
    return tuple(f.name for f in dataclasses.fields(cls) if any(map(f.metadata.get, marked)))


def id_of(cls: type[Params]) -> tuple[str, str] | None:
    """The field of `cls` that says by its id which thing the call names (`is_id`), and the field
    that names it; None: there is none."""
    of = ((f.name, f.metadata["revision_of"]) for f in dataclasses.fields(cls) if _is_id(f))
    return next(of, None)


def _is_id(f: dataclasses.Field[Any]) -> bool:
    return bool(f.metadata.get("is_id"))


def _is_too_long(record: Mapping[str, Any]) -> bool:
    """Whether it says only how long the params were, as they were too long to be kept."""
    return record.get("truncated") is True and record.keys() == {"truncated", "bytes"}


def with_words(
    cls: type[Params], held: Mapping[str, Any], given: Mapping[str, Any]
) -> dict[str, Any]:
    """`given`, what a call of `cls` is given again, with the date words that its values had
    (`Kept.held`): whoever gives the values that were not kept, or one more, has the words still,
    but for one that is given anew."""
    out = dict(given)
    for name in day_fields(cls):
        value = given.get(name)
        if isinstance(value, Mapping) and (words := date_words_in(held.get(name))):
            out[name] = {**words, **value}
    return out


def dates_in(cls: type[Params], record: Mapping[str, Any]) -> list[Dated]:
    """Each date word that `record`, history's params of a call of `cls`, has, and the day that it
    was there, and so for `{date}` in the name of its file; none of a record that does not have the
    day of its call."""
    found = []
    for name, day in day_fields(cls).items():
        try:
            today = run_day(record.get(day) or "")
        except (TypeError, ValueError):  # an older toft kept none, or it is marked
            continue
        for key, words in date_words_in(record.get(name)).items():
            for word in map(date_word, [words] if isinstance(words, str) else words):
                if word is not None and (its := day_of_word(word, today)) is not None:
                    found.append(Dated(key, word, its.isoformat()))
        found += [Dated(one, IN_PATH, today.isoformat()) for one in named_by_day(record)]
    return found


def of_no_day(
    cls: type[Params], record: Mapping[str, Any], *, given: bool = False
) -> dict[str, Any]:
    """`record`, a call's params as they are kept, for a call that is of the day it is made on: it
    has no day of its own, but one that it was `given`, where that is to stay. One with a date word
    in it says so, `@today`: a toft that does not know those words doesn't know that field either,
    and refuses the call, where it would take the word for a text."""
    out = dict(record)
    for name, day in day_fields(cls).items():
        if day in out and not (given and out[day]):
            out[day] = TODAY if date_words_in(out.get(name)) else None
    return out


def other_types(record: Mapping[str, Any]) -> list[str]:
    """The params of `record`, as `sanitize` gives it, that hold a value JSON has no type for."""
    return [name for name, value in record.items() if _holds_other(value)]


def as_text(cls: type[Params], names: Iterable[str]) -> list[str]:
    """Those of `names` (`other_types`) that come back as another value: a field that takes any
    value takes the text too, as one of a type of its own reads its value back from it."""
    hints = field_types(cls)
    return [name for name in names if name in hints and _takes_any(hints[name])]


def left_out(cls: type[Params], params: Params) -> set[str]:
    """The text of every value of `params` (of `cls`, or a part of it) that history does not
    keep: a secret and a bound value, what an `unrecorded` field holds, and a value of which it
    keeps the name or the size. A field's default is no value of the owner's."""
    kept = {str(value) for value in _leaves(sanitize(params))}
    given = {
        f.name: value
        for f in dataclasses.fields(cls)
        if (value := getattr(params, f.name, None)) is not None
        if required(f) or value != field_default(f)
    }
    texts = {str(value) for value in _leaves(given) if value not in (None, "", True, False)}
    return secret_values(params) | (texts - kept)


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
            out[f.name] = GIVE_EACH_TIME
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
        # a field kept whole may have held this very text
        nothing = counted[1] == "0" and f.metadata.get("unrecorded")
        return None if nothing and len(_empties(annotation)) == 1 else Dropped(Why.COUNTED)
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


def _leaves(value: Any) -> Iterator[Any]:
    """Each value in `value` that holds no other: of a mapping, a list and a config, those in
    it, and no key."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        value = tuple(value.values())
    if isinstance(value, list | tuple | set | frozenset):
        for each in value:
            yield from _leaves(each)
    else:
        yield value


def _holds_other(value: Any) -> bool:
    return any(not isinstance(v, str | int | float | None) for v in _leaves(value))


def _takes_any(annotation: Any) -> bool:
    return annotation is Any or any(map(_takes_any, typing.get_args(annotation)))


def _is_path(annotation: Any) -> bool:
    """Whether a field takes an `OutsidePath`, alone or in a list."""
    members = union_members(annotation)
    return any(a is OutsidePath or OutsidePath in getattr(a, "__args__", ()) for a in members)


def _is_relative(text: str, f: dataclasses.Field[Any]) -> bool:
    """Whether path `text` was taken from the working folder."""
    if f.metadata.get("outside", Outside()).scope_paths and scope_path(text) is not None:
        return False
    return not Path(os.path.expanduser(text)).is_absolute()
