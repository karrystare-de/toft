"""The pipeline document: what a saved pipeline is, as JSON.

    {"schema_version": 1, "name", "description", "vars": {...},
     "steps": [{"id", "op", "inputs": [ids], "args": {...}}]}

and `runtime`, when it names the one it runs in. One with a date as a word in it is of version 2, as
a toft that does not know those words would take `@yesterday` for a text. `PipelineDocument` holds
one and never changes. `to_json()` is its canonical text: sorted keys, no spaces, text as it is. The
same document gives the same bytes on every system, so `sha256()` names a revision. To keep that
true, what JSON would not give back as it was is refused when the document is made or read: a
number that is not finite, a whole number of more than 38 digits, a lone surrogate, a key
written twice. Nothing is changed to fit: `1` and `1.0` are two values, and so are the two
ways to write `é`.

Making or reading a document takes its shape only, so an old one can still be shown.
`validate()` says whether it may be saved or run (`toft_pipeline.validation`). Everything
refused is INVALID_PIPELINE, naming the place and never a value."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import heapq
import json
import math
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cached_property
from typing import Any, NoReturn, Self

from toft.contracts import canonical, json_value, refuse_not_json
from toft.contracts.schema import frozen, refuse_other_version
from toft.core.config import fix_hint, matches_type, mismatch
from toft.core.dsl import VariableKind
from toft.core.errors import HandlerError, did_you_mean
from toft.core.names import is_reserved
from toft.core.params import MAX_NESTING, Params, nested_too_deep, sanitize
from toft.core.redact import redact
from toft.dispatch.given_names import GivenName, named_by
from toft_pipeline._common import (
    MAX_DOCUMENT_BYTES,
    NOT_UNICODE,
    WHERE,
    WRITE_AGAIN,
    all_unicode,
    inside,
    is_name,
    refused,
    too_big,
)
from toft_pipeline.dates import has_dates, of_version_1
from toft_pipeline.names import Names, made_by, read_args, variables_read, words_of
from toft_pipeline.ops import NAME_RULE, OPS, Made
from toft_pipeline.validation import kinds_made, names_of, validate, variable_kinds

PIPELINE_SCHEMA_VERSION = 2  # the newest that this toft reads: with dates as words (ticket 128)
_WITHOUT_DATES = 1  # any other document is of this one, so it stays the one an older toft reads
MAX_DIGITS = 38  # a whole number's: DuckDB's widest decimal, so no column holds more
_SHOWN_STEPS = 5  # of a cycle, in a message
_LONGEST = 200  # characters of an arg, in a pipeline's text
_CUT = "…"
_HIDDEN = re.compile(r'"(?:<redacted>|<\d+ (?:values?|not recorded)>)"')  # `sanitize`'s marks
_SHAPE = (
    f"A pipeline document is an object with schema_version ({PIPELINE_SCHEMA_VERSION}), name "
    "and steps, and may have description, vars and runtime. Each step has an op, and may have "
    "an id, inputs (a list of step ids) and args (an object)."
)


class _AsJson:
    """Equal when the canonical JSON is. Python calls 1, 1.0 and True equal; a document
    holding one is not the document holding another."""

    def to_dict(self) -> dict[str, Any]:
        raise NotImplementedError

    def to_json(self) -> str:
        """The canonical JSON: sorted keys, no spaces between items, text as it is."""
        return canonical(self.to_dict())

    def __eq__(self, other: object) -> bool:
        if type(other) is not type(self):
            return NotImplemented
        return self.to_json() == other.to_json()

    def __hash__(self) -> int:
        return hash(self.to_json())

    def _with(self, **fields: Any) -> Self:
        """A copy with these fields, which toft made itself: nothing in it is looked at again,
        and what the rest came to is kept (`dataclasses.replace` reads a long list anew)."""
        made = copy.copy(self)
        made._hold(fields)
        return made

    def _hold(self, fields: Mapping[str, Any]) -> None:
        for name, value in fields.items():
            object.__setattr__(self, name, value)


@dataclass(frozen=True, kw_only=True, eq=False)
class Step(_AsJson):
    """One step: the op it runs, the ids of the steps whose output it takes, and the op's
    args. `id` is None only until a document holds the step and names it by its place."""

    op: str
    inputs: tuple[str, ...] = ()
    args: Mapping[str, Any] = field(default_factory=dict, repr=False)
    id: str | None = None

    def __post_init__(self) -> None:
        _refuse_types(self, op=str, inputs=Sequence[str], args=Mapping, id=str | None)
        for name in ("op", "inputs", "id"):
            _refuse_unkept(getattr(self, name), f"`{name}`")
        # the document, its steps and the step are around the args wherever they go
        _refuse_unkept(self.args, "`args`", around=3)
        object.__setattr__(self, "inputs", tuple(self.inputs))
        object.__setattr__(self, "args", frozen(self.args, "args"))

    @classmethod
    def stored(cls, data: Mapping[str, Any]) -> Self:
        """The step of a document that was saved, from its JSON (`stored_steps`)."""
        step = cls.__new__(cls)
        given = {name: data[name] for name in ("id", "op", "args")}
        step._hold({**given, "inputs": tuple(data["inputs"])})
        return step

    # -- what its args come to (`toft_pipeline.names`): once, as a step never changes ---------

    @cached_property
    def read(self) -> Params:
        """Its args as its op takes them. Args it does not take are refused each time."""
        return read_args(OPS[self.op], self.args)

    @cached_property
    def named(self) -> tuple[GivenName, ...]:
        """What its args name, by what their fields hold. Args its op does not take are refused, as
        `read` refuses them: they may name anything."""
        _ = self.read
        return tuple(named_by(OPS[self.op].args, self.args))

    @cached_property
    def no_id(self) -> str | None:
        """Why its id is none; None for an id."""
        if not is_name(self.id):
            return "breaks the rule for ids"
        if is_reserved(self.id):  # its rows go to a file of that name
            return "is a name Windows keeps for a device"
        return None

    def says(self, name: str) -> bool:
        """Whether `name` is a part of its args' text, in any case. A step that does not say a
        name neither reads what is called so nor is refused for it."""
        return name.lower() in self._text

    @cached_property
    def _text(self) -> str:
        return canonical(json_value(self.args)).lower()

    @cached_property
    def kinds(self) -> Mapping[str, VariableKind]:
        """The kind of the variable it makes, by its name; nothing in it for one that makes none.
        A constant that no variable may hold is refused."""
        return kinds_made(self)

    def told(self) -> str:
        """Its args as a person reads them: `expr="amount > 5"`. What a bind, a `var` or a rule
        holds, or an API is sent, is an ellipsis (of its `params` the names show), and so is what
        looks like a secret; a long text is cut."""
        try:
            kept = sanitize(self.read, redact) if self.op in OPS else None
        except HandlerError:
            kept = None
        if kept is None:  # a step of another toft: which args it has is told, and nothing of them
            return ", ".join(f"{name}={_CUT}" for name in self.args)
        return ", ".join(f"{name}={_in_short(kept[name])}" for name in self.args)

    @property
    def output(self) -> str | None:
        """What the steps after it call its rows: its id, or the name of its temporary table."""
        return self.made.name if self.made is not None and self.made.is_table else self.id

    @cached_property
    def made(self) -> Made | None:
        """What it keeps under a name, if it does."""
        return made_by(self)

    @cached_property
    def variables(self) -> tuple[str, ...]:
        """The variables its args name."""
        return variables_read(self)

    @cached_property
    def _words(self) -> tuple[str, ...]:
        return words_of(self)

    def tables(self, names: Mapping[str, str]) -> tuple[str, ...]:
        """The temporary tables its own SQL reads, of `names`: each one's name, by that in upper
        case."""
        return tuple(names[word] for word in self._words if word in names) if names else ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "op": self.op,
            "inputs": list(self.inputs),
            "args": json_value(self.args),
        }


@dataclass(frozen=True, kw_only=True, eq=False)
class PipelineDocument(_AsJson):
    """A pipeline as it is saved (see the module). `vars` holds each variable's value: one
    value, or a list of them; null is one that is given when the pipeline runs."""

    name: str
    steps: tuple[Step, ...] = ()
    vars: Mapping[str, Any] = field(default_factory=dict, repr=False)
    description: str | None = None
    runtime: str | None = None

    def __post_init__(self) -> None:
        _refuse_types(
            self,
            name=str,
            steps=Sequence[Step],
            vars=Mapping,
            description=str | None,
            runtime=str | None,
        )
        for name in ("name", "description", "runtime"):
            _refuse_unkept(getattr(self, name), f"`{name}`")
        _refuse_unkept(self.vars, "`vars`", around=1)
        object.__setattr__(self, "steps", _named(self.steps))
        object.__setattr__(self, "vars", frozen(self.vars, "vars"))

    # -- written and read --------------------------------------------------------------------

    @property
    def schema_version(self) -> int:
        """The version it is written as: the oldest whose readers take it for what it is."""
        return PIPELINE_SCHEMA_VERSION if has_dates(self) else _WITHOUT_DATES

    def to_dict(self) -> dict[str, Any]:
        """The document as JSON values. A field added later is written only when it is set, as
        `runtime` is, so what was saved before it keeps its sha256."""
        data = {
            "schema_version": self.schema_version,
            "name": self.name,
            "description": self.description,
            "vars": json_value(self.vars),
            "steps": [s.to_dict() for s in self.steps],
        }
        return data if self.runtime is None else {**data, "runtime": self.runtime}

    def sha256(self) -> str:
        """The sha256 of the canonical JSON's UTF-8 bytes, in hex."""
        return digest(self.to_json().encode("utf-8"))

    @classmethod
    def from_dict(cls, data: Any, *, strict: bool = False) -> Self:
        """Read a document, ignoring a field it does not know; `strict`, for one given to be
        saved, refuses it (INVALID_PIPELINE, naming the close one): it would be written back
        without what it was meant to say. One of version 1 has no date words: its texts stay
        texts, as version 2 writes them (`of_version_1`), and `strict` refuses one that has such a
        text, naming each, as whoever writes it now may mean a date. Another schema version is
        UNSUPPORTED_SCHEMA_VERSION; a document of another shape is INVALID_PIPELINE. Its steps
        are not validated yet: `validate` does that."""
        if not isinstance(data, Mapping):
            raise refused(f"the {WHERE} is no object", _SHAPE)
        version = data.get("schema_version")
        if type(version) is not int:
            raise refused("`schema_version` is missing or no whole number", _SHAPE)
        _refuse_unkept(version, "`schema_version`")
        refuse_version(dict(data))
        for unknown in unknown_fields(data) if strict else ():
            raise unknown.refusal()
        for name in ("name", "steps"):
            if name not in data:
                raise refused(f"the {WHERE} has no `{name}`", _SHAPE)
        given = {f.name: data[f.name] for f in dataclasses.fields(cls) if f.name in data}
        if isinstance(given["steps"], list | tuple):
            given["steps"] = [_step(n, item) for n, item in enumerate(given["steps"], 1)]
        document = cls(**given)
        if version != _WITHOUT_DATES:
            return document
        document, changed = of_version_1(document)
        if strict and changed:
            raise refused(
                f"the {WHERE} is of version {_WITHOUT_DATES}, which has no date words, and has "
                f"what looks like one: {', '.join(changed)}",
                f'Write "schema_version": {PIPELINE_SCHEMA_VERSION}: a date word is then its day '
                "in each run, and {date} in a path the day of the run. For the very text, write "
                "one more @ before it, as in @@today, and two braces, as in {{date}}.",
            )
        return document

    @classmethod
    def from_json(cls, text: str) -> Self:
        """Read a document's JSON text: `from_dict` of what `read_json` gives."""
        return cls.from_dict(read_json(text))

    def adding(self, step: Step) -> Self:
        """This document with one step more. What it holds already is not looked at again, so a
        pipeline that is built takes a time that grows with its steps, not with their square."""
        made = self._with(steps=_named((*self.steps, step)))
        made.__dict__.pop("names", None)
        return made

    # -- its names ---------------------------------------------------------------------------

    @cached_property
    def kinds(self) -> Mapping[str, VariableKind]:
        """The kind of each of its `vars`; one that may be no variable is refused."""
        return variable_kinds(self.vars)

    @cached_property
    def names(self) -> Names:
        """What its steps may name: its variables and its temporary tables. One that two things
        have is INVALID_PIPELINE (`toft_pipeline.names`)."""
        return names_of(self)

    # -- its order ---------------------------------------------------------------------------

    def order(self) -> tuple[Step, ...]:
        """The steps, each after every step it takes an input from or whose variable or table it
        reads; among those that could come next, the first in the document does. So steps listed in
        a working order stay in it. An id that is no id or is taken twice, an input that is no
        step, and a cycle are INVALID_PIPELINE."""
        needs = self._needs()
        takers: list[list[int]] = [[] for _ in self.steps]
        waiting = [len(needed) for needed in needs]
        for place, needed in enumerate(needs):
            for other in needed:
                takers[other].append(place)
        ready = [place for place, count in enumerate(waiting) if not count]
        ordered = []
        while ready:
            place = heapq.heappop(ready)
            ordered.append(self.steps[place])
            for taker in takers[place]:
                waiting[taker] -= 1
                if not waiting[taker]:
                    heapq.heappush(ready, taker)
        if len(ordered) < len(self.steps):
            raise self._cycle(needs, waiting)
        return tuple(ordered)

    def shown_order(self) -> tuple[Step, ...]:
        """The steps in their `order`, for who looks at them; as the document has them when they
        have none, which a save refuses and a hand may write."""
        try:
            return self.order()
        except HandlerError:
            return self.steps

    def _needs(self) -> list[dict[int, str]]:
        """For each step the index of each one it needs, and what it reads of that one: `:ids`, or
        the name of a table; "" for its rows, as its `inputs` say so. Every id and input is a
        step's by then."""
        places = self.places()
        variables: dict[str, int] = {}
        tables: dict[str, int] = {}
        for place, step in enumerate(self.steps):
            if step.made is not None:
                (tables if step.made.is_table else variables)[step.made.name] = place
        by_word = {name.upper(): name for name in tables}
        needs: list[dict[int, str]] = []
        for step in self.steps:
            needed = {
                **{variables[name]: f"`:{name}`" for name in step.variables if name in variables},
                **{tables[name]: f"`{name}`" for name in step.tables(by_word)},
            }
            for n, name in enumerate(step.inputs, 1):
                if name in places:
                    self._refuse_kept(step, n, self.steps[places[name]])
                    needed[places[name]] = ""
                elif name in tables:
                    needed[tables[name]] = f"`{name}`"
                else:
                    raise _unknown_input(step, n, name, [*places, *tables])
            needs.append(needed)
        return needs

    @staticmethod
    def _refuse_kept(step: Step, n: int, given: Step) -> None:
        """Refuse an input that keeps what it makes under a name: it has no rows in the chain."""
        made = given.made
        if made is None:
            return
        cut = f", and take the rows of `{given.inputs[0]}`" if given.inputs else ""
        how = f"Name {made.shown} in the step's expression{cut}."
        if made.is_table:
            how = f"To take them, name the table in `inputs`: {made.shown}."
        raise refused(
            f"its input `{given.id}` keeps its {'value' if made.constant else 'rows'} as "
            f"{made.shown}, beside the chain",
            how,
            f"step `{step.id}`",
        )

    def places(self) -> dict[str, int]:
        """Each step's id and its index, once every id is one, and no other step's."""
        places: dict[str, int] = {}
        for place, step in enumerate(self.steps):
            _refuse_id(place + 1, step)
            first = places.setdefault(step.id, place)
            if first != place:
                raise refused(
                    f"steps {first + 1} and {place + 1} are both called `{step.id}`",
                    f"Give one of the two steps called `{step.id}` another id.",
                )
        return places

    def _cycle(self, needs: Sequence[Mapping[int, str]], waiting: Sequence[int]) -> HandlerError:
        """The refusal of a cycle, found by going from a step that still waits to one it waits
        for until one comes round again. It says which names make it one, as no `inputs` does."""
        at = next(place for place, count in enumerate(waiting) if count)
        walked: dict[int, None] = {}
        while at not in walked:
            walked[at] = None
            at = next(other for other in needs[at] if waiting[other])
        back = list(walked)
        circle = back[back.index(at) :][::-1]  # as the rows would go
        first = circle.index(min(circle))
        circle = circle[first:] + circle[:first]
        ids = [f"`{self.steps[p].id}`" for p in circle]
        by_name = [
            f"{ids[n]} reads {needs[place][circle[n - 1]]}, which {ids[n - 1]} makes"
            for n, place in enumerate(circle)
            if needs[place][circle[n - 1]]
        ]
        if len(ids) == 1:
            what = f"step {ids[0]} takes its own output"
            if by_name:
                what = f"step {ids[0]} waits for itself: it reads {needs[at][at]}, which it makes"
        else:
            shown = ids if len(ids) <= _SHOWN_STEPS else [*ids[:_SHOWN_STEPS], "..."]
            what = f"{len(ids):,} steps wait for each other: {' -> '.join([*shown, ids[0]])}"
            if by_name:
                what += f" ({'; '.join(by_name[:_SHOWN_STEPS])})"
        hint = f"Give step {ids[0]} an input that does not come from itself."
        if by_name:
            hint = (
                "A name is made before it is read. Cut it from a step that does not read it, or "
                "give it a name of its own: a word of a query that is a table's name reads the "
                "table."
            )
        return refused(what, hint)

    # -- shown -------------------------------------------------------------------------------

    def graph(self) -> list[str]:
        """Each step in a line, as they run, with the name it keeps something under and the steps
        whose rows it takes. No other arg is in it: a list of pipelines has no room for them."""
        kept = {step.id: f" {step.made.name}" for step in self.steps if step.made is not None}
        return [self._line(step, kept.get(step.id, "")) for step in self.shown_order()]

    def told(self) -> list[str]:
        """`graph`, with each step's args (`Step.told`)."""
        return [self._line(step, f"({step.told()})") for step in self.shown_order()]

    @staticmethod
    def _line(step: Step, said: str) -> str:
        takes = f" <- {', '.join(step.inputs)}" if step.inputs else ""
        return f"{step.id}: {step.op}{said}{takes}"

    # -- whether it may be saved or run ------------------------------------------------------

    def validate(self) -> None:
        """Refuse a document that may not be saved or run, with INVALID_PIPELINE: see
        `toft_pipeline.validation`."""
        validate(self)


def _in_short(value: Any) -> str:
    """A value that `sanitize` kept, as JSON on one line, with an ellipsis for what it hid. A
    character that shows as nothing, or turns the text around, is told by its number."""
    text = _HIDDEN.sub(_CUT, json.dumps(json_value(value), ensure_ascii=False))
    text = text if len(text) <= _LONGEST else f"{text[:_LONGEST]}{_CUT}"
    return "".join(char if char.isprintable() else json.dumps(char)[1:-1] for char in text)


# a step's fields and a document's, as their JSON names them
_STEP_FIELDS = tuple(f.name for f in dataclasses.fields(Step))
_FIELDS = ("schema_version", *(f.name for f in dataclasses.fields(PipelineDocument)))


# -- making and reading ---------------------------------------------------------------------


def digest(stored: bytes) -> str:
    """The sha256, in hex, that names a revision, from its document's stored bytes."""
    return hashlib.sha256(stored).hexdigest()


def read_json(text: str) -> Any:
    """What a document's JSON text holds, before it is read as a document. Text that is no
    JSON, or that would come back as something else (a key written twice, a NaN, a number of
    too many digits), is INVALID_PIPELINE."""
    if len(text) > MAX_DOCUMENT_BYTES:
        raise too_big()
    why = "is not JSON"
    try:
        return json.loads(
            text,
            object_pairs_hook=_object,
            parse_constant=_no_constant,
            parse_int=_whole,
            parse_float=_fraction,
        )
    except json.JSONDecodeError as exc:
        why += f" at line {exc.lineno}, column {exc.colno}"
    except RecursionError:
        why = f"nests lists or objects deeper than {MAX_NESTING}"
    # outside the handler: a JSONDecodeError holds the whole text
    raise refused(f"the {WHERE} {why}", _SHAPE)


def stored_steps(text: str) -> tuple[Step, ...]:
    """The steps of a document as a revision holds it, for who reads those of every pipeline: what
    saving it tested is not tested again, which is most of what `PipelineDocument.from_json` does.
    That a text is the one that was saved is for the caller to know (`digest`), and one that has
    not the shape toft gives it is read as any other document is, and refused as it is there."""
    data = read_json(text)
    if not _as_stored(data):
        return PipelineDocument.from_dict(data).steps
    return tuple(Step.stored(step) for step in data["steps"])


def refuse_version(data: Mapping[str, Any]) -> None:
    """UNSUPPORTED_SCHEMA_VERSION for a document of a version this toft does not read."""
    if data.get("schema_version") != _WITHOUT_DATES:
        refuse_other_version(data, PIPELINE_SCHEMA_VERSION, WHERE)


def _as_stored(data: Any) -> bool:
    """Whether a document's JSON has the shape that `PipelineDocument.to_dict` gives it."""
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        return False
    version, steps = data.get("schema_version"), data.get("steps")
    if type(version) is not int or version not in (_WITHOUT_DATES, PIPELINE_SCHEMA_VERSION):
        return False
    return isinstance(steps, list) and all(map(_is_stored_step, steps))


def _is_stored_step(step: Any) -> bool:
    return (
        isinstance(step, dict)
        and isinstance(step.get("id"), str)
        and isinstance(step.get("op"), str)
        and isinstance(step.get("args"), dict)
        and isinstance(inputs := step.get("inputs"), list)
        and all(isinstance(one, str) for one in inputs)
    )


@dataclass(frozen=True)
class UnknownField:
    """A field this toft does not know, in a document's JSON or in one of its steps (`step`,
    its place from 1). `shown` is its name, or its place (`field 3`) when the name breaks the
    name rule: it may be a value typed in the wrong place."""

    key: object
    shown: str
    step: int | None = None

    def refusal(self) -> HandlerError:
        """INVALID_PIPELINE, naming the close field."""
        of, known = ("a step", _STEP_FIELDS) if self.step else (f"a {WHERE}", _FIELDS)
        near = did_you_mean(self.key, known) if isinstance(self.key, str) else ""
        fields = f"The fields of {of} are {', '.join(known)}."
        who = f"step {self.step}" if self.step else ""
        return refused(f"{self.shown} is no field of {of}", f"{near} {fields}".lstrip(), who)

    def __str__(self) -> str:
        return f"{self.shown} of step {self.step}" if self.step else self.shown


def unknown_fields(data: Mapping[str, Any]) -> Iterator[UnknownField]:
    """Each field of a document's JSON (`read_json`'s, or a caller's) that this toft does not
    know: a mistake in a document given to be saved, or what a newer toft added."""
    for shown, key in _unknown(data, _FIELDS):
        yield UnknownField(key, shown)
    steps = data.get("steps")
    for n, step in enumerate(steps if isinstance(steps, list | tuple) else (), 1):
        if isinstance(step, Mapping):
            for shown, key in _unknown(step, _STEP_FIELDS):
                yield UnknownField(key, shown, n)


def _unknown(data: Mapping[Any, Any], known: Iterable[str]) -> Iterator[tuple[str, object]]:
    for n, key in enumerate(data, 1):
        if key not in known:
            yield (f"`{key}`" if isinstance(key, str) and is_name(key) else f"field {n}"), key


def _refuse_types(made: Step | PipelineDocument, **kinds: Any) -> None:
    for name, kind in kinds.items():
        value = getattr(made, name)
        if not matches_type(value, kind):
            raise refused(f"`{name}`: {mismatch(value, kind)}", fix_hint(value, kind, name))


def _refuse_unkept(value: Any, what: str, around: int = 0) -> None:
    """Refuse what canonical JSON, in UTF-8, could not give back as it was. `around` is how
    many lists and objects the document puts around `value`: with them it may nest as deep as
    a param may, since a document is one (`pipeline.save`)."""
    whole = value
    for _ in range(around):
        whole = [whole]
    if nested_too_deep(whole):
        raise refused(
            f"{what} nests lists or objects too deeply",
            f"A {WHERE} nests at most {MAX_NESTING}, itself, its steps and each step included; "
            "keep data nested deeper in a file.",
        )
    try:
        refuse_not_json(value, what)
    except HandlerError as exc:
        raise refused(exc.message, exc.hint or _SHAPE) from None
    if not all_unicode([value]):
        raise refused(f"{what} {NOT_UNICODE}", WRITE_AGAIN)
    for _, item in inside([value]):
        if isinstance(item, int) and abs(item) >= 10**MAX_DIGITS:
            raise _too_many_digits(what)


def _too_many_digits(what: str) -> HandlerError:
    return refused(
        f"{what} holds a whole number of more than {MAX_DIGITS} digits",
        "Give it as text: no column holds a number that long.",
    )


def _named(steps: Sequence[Step]) -> tuple[Step, ...]:
    """`steps` with an id for each nobody named: `s` and its place (`s3` for the third), or
    the next number that neither a step nor a temporary table has."""
    taken = {s.id for s in steps}
    # a table's name is no step's id either, in any case
    taken |= {s.made.name.lower() for s in steps if s.made is not None and s.made.is_table}
    number, named = 0, []
    for place, step in enumerate(steps, 1):
        if step.id is None:
            number = max(number + 1, place)
            while f"s{number}" in taken:
                number += 1
            step = step._with(id=f"s{number}")
        named.append(step)
    return tuple(named)


def _refuse_id(place: int, step: Step) -> None:
    if step.no_id is None:
        return
    raise refused(
        f"its id {step.no_id}",
        f"An id is {NAME_RULE} (a letter a-z, then at most 40 of a-z, 0-9 and _), and none of "
        f"Windows' device names. Without one the step is called s{place}.",
        f"step {place}",
    )


def _unknown_input(step: Step, n: int, name: str, ids: Iterable[str]) -> HandlerError:
    who = f"step `{step.id}`"
    fix = did_you_mean(name, ids) or "`inputs` lists the ids of steps in this pipeline."
    if not is_name(name):
        return refused(f"input {n} is no step's id", fix, who)
    return refused(f"its input `{name}` is no step here", fix, who)


def _step(place: int, item: Any) -> Step:
    """The step at `place` (from 1) of a document that is read."""
    if not isinstance(item, Mapping):
        raise refused("it is no object", _SHAPE, f"step {place}")
    if "op" not in item:
        raise refused("it has no `op`", _SHAPE, f"step {place}")
    known = {f.name: item[f.name] for f in dataclasses.fields(Step) if f.name in item}
    try:
        return Step(**known)
    except HandlerError as exc:
        raise refused(exc.message, exc.hint or _SHAPE, f"step {place}") from None


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data = dict(pairs)
    if len(data) < len(pairs):
        raise refused(
            f"an object in the {WHERE} holds one key twice",
            "Keep one of the two: readers differ in which one they take.",
        )
    return data


def _no_constant(constant: str) -> NoReturn:
    raise _not_finite()


def _not_finite() -> HandlerError:
    return refused(
        f"the {WHERE} holds a number that is not finite",
        "Give a finite number, or null: JSON has no NaN or infinity.",
    )


def _whole(text: str) -> int:
    if len(text.lstrip("-")) > MAX_DIGITS:
        raise _too_many_digits(f"the {WHERE}")
    return int(text)


def _fraction(text: str) -> float:
    """A number with a fraction or an exponent, refused when a double cannot hold it: `1.10`
    is 1.1, but `12345678901234567.89` would come back as another number."""
    value = float(text)
    if not math.isfinite(value):
        raise _not_finite()
    try:
        same = Decimal(text) == Decimal(repr(value))
    except ArithmeticError:  # an exponent past Decimal's: never what the double holds
        same = False
    if not same:
        raise refused(
            f"the {WHERE} holds a number with more digits than a double keeps",
            "Give it as text, or round it: it would come back as another number.",
        )
    return value
