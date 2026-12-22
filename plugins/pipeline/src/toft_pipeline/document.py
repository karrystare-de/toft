"""The pipeline document: what a saved pipeline is, as JSON.

    {"schema_version": 1, "name", "description", "vars": {...},
     "steps": [{"id", "op", "inputs": [ids], "args": {...}}]}

and `runtime`, when it names the one it runs in. `PipelineDocument` holds one and never
changes. `to_json()` is its canonical text: sorted keys, no spaces, text as it is. The same
document gives the same bytes on every system, so `sha256()` names a revision. To keep that
true, what JSON would not give back as it was is refused when the document is made or read: a
number that is not finite, a whole number of more than 38 digits, a lone surrogate, a key
written twice. Nothing is changed to fit: `1` and `1.0` are two values, and so are the two
ways to write `é`.

Making or reading a document takes its shape only, so an old one can still be shown.
`validate()` says whether it may be saved or run, before a row is read: its steps' ids and
inputs, the ops they name (`toft_pipeline.ops.OPS`), their args and expressions, and that it
holds no credential and no arg that would loosen a guard. Everything refused is
INVALID_PIPELINE, naming the step and the arg but never a value; a name that breaks the name
rule may be a value typed in the wrong place, so its place is said instead."""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import heapq
import json
import math
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, ClassVar, NoReturn, Self

from toft.contracts import canonical, json_value, refuse_not_json
from toft.contracts.schema import frozen, refuse_other_version
from toft.core.config import fix_hint, matches_type, mismatch
from toft.core.dsl import VARIABLE_NAME, Expression, VariableKind, parse, to_sql
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.names import SEGMENT_HINT, is_reserved, is_segment
from toft.core.params import MAX_NESTING, Params, nested_too_deep
from toft.core.params import parse as parse_params
from toft.core.redact import holds_credential, is_secret_name
from toft_pipeline.ops import BANNED_ARGS, NAME, NAME_RULE, OPS, OVERRIDES, Columns, Op, OpKind

PIPELINE_SCHEMA_VERSION = 1
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
MAX_DIGITS = 38  # a whole number's: DuckDB's widest decimal, so no column holds more
MAX_VARIABLE_CHARS = 64
_WHERE = "pipeline document"
_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")
_SHOWN_STEPS = 5  # of a cycle, in a message
_SAID_CHARS = 2000  # the most a message or a hint says: run history keeps both
# a longer key is no secret's name, and the pattern's time grows with the square of its length
_SECRET_NAME_CHARS = 128
_SHAPE = (
    f"A pipeline document is an object with schema_version ({PIPELINE_SCHEMA_VERSION}), name "
    "and steps, and may have description, vars and runtime. Each step has an op, and may have "
    "an id, inputs (a list of step ids) and args (an object)."
)
_VAULT = (
    "Keep the credential in the vault (toft vault add NAME --platform PLATFORM --secret -, "
    "typed hidden) and name its profile here."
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

    schema_version: ClassVar[int] = PIPELINE_SCHEMA_VERSION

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
        return hashlib.sha256(self.to_json().encode("utf-8")).hexdigest()

    @classmethod
    def from_dict(cls, data: Any) -> Self:
        """Read a document, ignoring a field it does not know. Another schema version is
        UNSUPPORTED_SCHEMA_VERSION; a document of another shape is INVALID_PIPELINE. Its steps
        are not validated yet: `validate` does that."""
        if not isinstance(data, Mapping):
            raise _refused(f"the {_WHERE} is no object", _SHAPE)
        version = data.get("schema_version")
        if type(version) is not int:
            raise _refused("`schema_version` is missing or no whole number", _SHAPE)
        _refuse_unkept(version, "`schema_version`")
        refuse_other_version(dict(data), PIPELINE_SCHEMA_VERSION, _WHERE)
        for name in ("name", "steps"):
            if name not in data:
                raise _refused(f"the {_WHERE} has no `{name}`", _SHAPE)
        given = {f.name: data[f.name] for f in dataclasses.fields(cls) if f.name in data}
        if isinstance(given["steps"], list | tuple):
            given["steps"] = [_step(n, item) for n, item in enumerate(given["steps"], 1)]
        return cls(**given)

    @classmethod
    def from_json(cls, text: str) -> Self:
        """Read a document's JSON. Text that is no JSON, or that would come back as something
        else (a key written twice, a NaN, a number of too many digits), is INVALID_PIPELINE."""
        if len(text) > MAX_DOCUMENT_BYTES:
            raise _too_big()
        why = "is not JSON"
        try:
            data = json.loads(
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
        else:
            return cls.from_dict(data)
        # outside the handler: a JSONDecodeError holds the whole text
        raise _refused(f"the {_WHERE} {why}", _SHAPE)

    # -- its order ---------------------------------------------------------------------------

    def order(self) -> tuple[Step, ...]:
        """The steps, each after every step it takes an input from; among those that could come
        next, the first in the document does. So steps listed in a working order stay in it.
        An id that is no id or is taken twice, an input that is no step, and a cycle are
        INVALID_PIPELINE."""
        places = self._places()
        takers: list[list[int]] = [[] for _ in self.steps]
        waiting = [len(s.inputs) for s in self.steps]
        for place, step in enumerate(self.steps):
            for name in step.inputs:
                takers[places[name]].append(place)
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
            raise self._cycle(places, waiting)
        return tuple(ordered)

    def _places(self) -> dict[str, int]:
        """Each step's id and its index, once every id and input is a step's."""
        places: dict[str, int] = {}
        for place, step in enumerate(self.steps):
            _refuse_id(place + 1, step)
            first = places.setdefault(step.id, place)
            if first != place:
                raise _refused(
                    f"steps {first + 1} and {place + 1} are both called `{step.id}`",
                    f"Give one of the two steps called `{step.id}` another id.",
                )
        for step in self.steps:
            for n, name in enumerate(step.inputs, 1):
                if name not in places:
                    raise _unknown_input(step, n, name, places)
        return places

    def _cycle(self, places: Mapping[str, int], waiting: Sequence[int]) -> HandlerError:
        """The refusal of a cycle, found by going from a step that still waits to an input it
        waits for until one comes round again."""
        at = next(place for place, count in enumerate(waiting) if count)
        walked: dict[int, None] = {}
        while at not in walked:
            walked[at] = None
            at = next(places[i] for i in self.steps[at].inputs if waiting[places[i]])
        back = list(walked)
        circle = back[back.index(at) :][::-1]  # as the rows would go
        first = circle.index(min(circle))
        ids = [f"`{self.steps[p].id}`" for p in circle[first:] + circle[:first]]
        if len(ids) == 1:
            what = f"step {ids[0]} takes its own output"
        else:
            shown = ids if len(ids) <= _SHOWN_STEPS else [*ids[:_SHOWN_STEPS], "..."]
            what = f"{len(ids):,} steps wait for each other: {' -> '.join([*shown, ids[0]])}"
        return _refused(what, f"Give step {ids[0]} an input that does not come from itself.")

    # -- whether it may be saved or run ------------------------------------------------------

    def validate(self) -> None:
        """Refuse a document that may not be saved or run (see the module). Reads no row and
        asks no other module. Each step is looked at once, in time that grows with the
        document's size."""
        if len(self.to_json().encode("utf-8")) > MAX_DOCUMENT_BYTES:
            raise _too_big()
        for name in ("name", "description", "runtime"):
            if holds_credential(getattr(self, name) or ""):
                raise _credential(f"`{name}`")
        if self.runtime is not None and not is_segment(self.runtime):
            raise _refused("`runtime` is no runtime's name", SEGMENT_HINT)
        kinds = _variable_kinds(self.vars)
        if not self.steps:
            raise _refused("the pipeline has no steps", "Give it at least one step.")
        columns: dict[str, Columns] = {}
        for step in self.order():
            inputs = tuple(columns[i] for i in step.inputs)
            columns[step.id] = _validate_step(step, inputs, kinds)


# -- making and reading ---------------------------------------------------------------------


def _refused(what: str, hint: str) -> HandlerError:
    said, fix = (t if len(t) <= _SAID_CHARS else t[: _SAID_CHARS - 1] + "…" for t in (what, hint))
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PIPELINE", said, fix)


def _refused_in(who: str, what: str, refusal: HandlerError) -> HandlerError:
    """`refusal`, of a part of the step `who`, as the document's own: `what` was wrong."""
    return _refused(f"{who}: {what}", f"In {who}: {refusal.hint or _SHAPE}")


def _too_big() -> HandlerError:
    return _refused(
        f"the {_WHERE} is over {MAX_DOCUMENT_BYTES // 1024**2} MiB as JSON",
        "Keep data in a lake table or a file, and name that in a step.",
    )


def _refuse_types(made: Step | PipelineDocument, **kinds: Any) -> None:
    for name, kind in kinds.items():
        value = getattr(made, name)
        if not matches_type(value, kind):
            raise _refused(f"`{name}`: {mismatch(value, kind)}", fix_hint(value, kind, name))


def _refuse_unkept(value: Any, what: str, around: int = 0) -> None:
    """Refuse what canonical JSON, in UTF-8, could not give back as it was. `around` is how
    many lists and objects the document puts around `value`: with them it may nest as deep as
    a param may, since a document is one (`pipeline.save`)."""
    whole = value
    for _ in range(around):
        whole = [whole]
    if nested_too_deep(whole):
        raise _refused(
            f"{what} nests lists or objects too deeply",
            f"A {_WHERE} nests at most {MAX_NESTING}, itself, its steps and each step included; "
            "keep data nested deeper in a file.",
        )
    try:
        refuse_not_json(value, what)
    except HandlerError as exc:
        raise _refused(exc.message, exc.hint or _SHAPE) from None
    for key, item in _inside([value]):
        if any(isinstance(text, str) and _LONE_SURROGATE.search(text) for text in (key, item)):
            raise _refused(
                f"{what} holds text that is not Unicode (a lone surrogate)",
                "Write the text again: a character in it was cut in half, or a file's name was "
                "read as the wrong encoding.",
            )
        if isinstance(item, int) and abs(item) >= 10**MAX_DIGITS:
            raise _too_many_digits(what)


def _too_many_digits(what: str) -> HandlerError:
    return _refused(
        f"{what} holds a whole number of more than {MAX_DIGITS} digits",
        "Give it as text: no column holds a number that long.",
    )


def _inside(value: Any) -> Iterator[tuple[str | None, Any]]:
    """Everything `value` holds at any depth, in the order written: each mapping's key with
    its item, and each list's item with None."""
    levels = [iter(_entries(value))]
    while levels:
        for key, item in levels[-1]:
            yield key, item
            if isinstance(item, Mapping | list | tuple):
                levels.append(iter(_entries(item)))
                break
        else:
            levels.pop()


def _entries(value: Any) -> Iterable[tuple[str | None, Any]]:
    return value.items() if isinstance(value, Mapping) else ((None, item) for item in value)


def _named(steps: Sequence[Step]) -> tuple[Step, ...]:
    """`steps` with an id for each nobody named: `s` and its place (`s3` for the third), or
    the next number free."""
    taken = {s.id for s in steps}
    number, named = 0, []
    for place, step in enumerate(steps, 1):
        if step.id is None:
            number = max(number + 1, place)
            while f"s{number}" in taken:
                number += 1
            step = dataclasses.replace(step, id=f"s{number}")
        named.append(step)
    return tuple(named)


def _step(place: int, item: Any) -> Step:
    """The step at `place` (from 1) of a document that is read."""
    if not isinstance(item, Mapping):
        raise _refused(f"step {place} is no object", f"In step {place}: {_SHAPE}")
    if "op" not in item:
        raise _refused(f"step {place} has no `op`", f"In step {place}: {_SHAPE}")
    known = {f.name: item[f.name] for f in dataclasses.fields(Step) if f.name in item}
    try:
        return Step(**known)
    except HandlerError as exc:
        raise _refused_in(f"step {place}", exc.message, exc) from None


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data = dict(pairs)
    if len(data) < len(pairs):
        raise _refused(
            f"an object in the {_WHERE} holds one key twice",
            "Keep one of the two: readers differ in which one they take.",
        )
    return data


def _no_constant(constant: str) -> NoReturn:
    raise _not_finite()


def _not_finite() -> HandlerError:
    return _refused(
        f"the {_WHERE} holds a number that is not finite",
        "Give a finite number, or null: JSON has no NaN or infinity.",
    )


def _whole(text: str) -> int:
    if len(text.lstrip("-")) > MAX_DIGITS:
        raise _too_many_digits(f"the {_WHERE}")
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
        raise _refused(
            f"the {_WHERE} holds a number with more digits than a double keeps",
            "Give it as text, or round it: it would come back as another number.",
        )
    return value


# -- validating -----------------------------------------------------------------------------


def _is_name(text: str) -> bool:
    """Whether `text` may be said in a message: a name by the rule, and no token's shape."""
    return NAME.fullmatch(text) is not None and not holds_credential(text)


_HOLDS = "holds a credential (a login, a password, a token or a connection string)"


def _credential(what: str, more: str = "", who: str = "", why: str = _HOLDS) -> HandlerError:
    """The refusal of `what`, which holds a credential or, by its name, would (`why`); `who`
    names the step it is in."""
    before, hint = (f"{who}: ", f"In {who}: ") if who else ("", "")
    return _refused(
        f"{before}{what} {why}, and a saved pipeline never holds one", f"{hint}{_VAULT}{more}"
    )


def _refuse_id(place: int, step: Step) -> None:
    if not _is_name(step.id):
        why = "breaks the rule for ids"
    elif is_reserved(step.id):  # its rows go to a file of that name
        why = "is a name Windows keeps for a device"
    else:
        return
    raise _refused(
        f"step {place}: its id {why}",
        f"In step {place}: an id is {NAME_RULE} (a letter a-z, then at most 40 of a-z, 0-9 "
        f"and _), and none of Windows' device names. Without one the step is called s{place}.",
    )


def _unknown_input(step: Step, n: int, name: str, ids: Iterable[str]) -> HandlerError:
    who = f"step `{step.id}`"
    if not _is_name(name):
        return _refused(
            f"{who}: input {n} is no step's id", f"In {who}: `inputs` lists the ids of steps."
        )
    fix = did_you_mean(name, ids) or "`inputs` lists the ids of steps in this pipeline."
    return _refused(f"{who}: its input `{name}` is no step here", f"In {who}: {fix}")


def _variable_kinds(vars: Mapping[str, Any]) -> dict[str, VariableKind]:
    """Each variable's kind, from its value; a variable no expression could name, or whose
    value is neither one value nor a list of them, is refused, and so is a credential."""
    kinds: dict[str, VariableKind] = {}
    lower: dict[str, str] = {}
    for n, (name, value) in enumerate(vars.items(), 1):
        if (
            not VARIABLE_NAME.fullmatch(name)
            or len(name) > MAX_VARIABLE_CHARS
            or holds_credential(name)
        ):
            raise _refused(
                f"`vars`: the name of variable {n} breaks the rule",
                "A variable's name is letters a-z in either case, digits and _, starts with a "
                f"letter and has at most {MAX_VARIABLE_CHARS} characters.",
            )
        _refuse_banned(name, "`vars`", "In `vars`: ")
        other = lower.setdefault(name.lower(), name)
        if other != name:
            raise _refused(
                f"the variables `{other}` and `{name}` differ only in case",
                "Rename one: DuckDB reads $a and $A as one parameter.",
            )
        held = value if isinstance(value, tuple) else (value,)
        if any(isinstance(item, Mapping | tuple) for item in held):
            raise _refused(
                f"the variable `{name}` is neither one value nor a list of values",
                "Give it text, a number, true, false or null, or a list of those.",
            )
        if any(isinstance(item, str) and holds_credential(item) for item in held):
            raise _credential(f"the variable `{name}`")
        if value is not None and is_secret_name(name):
            raise _credential(
                f"the variable `{name}`",
                " A value given only when the pipeline runs is null here; anything else needs "
                "a name that is no secret's.",
                why="is named after a credential and has a value",
            )
        kinds[name] = VariableKind.LIST if isinstance(value, tuple) else VariableKind.SCALAR
    return kinds


def _refuse_banned(key: str, who: str, place: str) -> None:
    banned = key.casefold()
    if banned not in BANNED_ARGS:
        return
    if banned in OVERRIDES:
        fix = f"Give {banned} each time the pipeline runs: a saved one never loosens a guard."
    else:
        fix = f"{_VAULT} A column of that name can be no key here: rename it before this step."
    raise _refused(f"{who} may not hold `{banned}`", place + fix)


def _validate_step(
    step: Step, inputs: tuple[Columns, ...], kinds: Mapping[str, VariableKind]
) -> Columns:
    """Refuse a step its op does not take; give back the columns of its output."""
    who = f"step `{step.id}`"
    op = OPS.get(step.op)
    if op is None:
        raise _unknown_op(who, step.op)
    who = f"{who} ({op.name})"
    _refuse_input_count(who, op, len(inputs))
    for key, _ in _inside(step.args):
        if key is not None:
            _refuse_banned(key, f"{who}: its args", f"In {who}: ")
    args = _read_args(who, op, step)
    _refuse_credentials(who, op, step)
    # with one input, its columns are the ones an expression names; with more, the op's to say
    known = inputs[0] if len(inputs) == 1 else None
    for place, text in _expressions(op, step):
        try:
            expression = _compile(text, known, kinds)
        except HandlerError as exc:
            raise _refused_in(who, f"{place}: {exc.message}", exc) from None
        if _literal_credential(expression.tree):
            raise _credential(
                place, " Or compare with a variable (:name), given when the pipeline runs.", who
            )
    if op.columns is None:
        return None
    try:
        return op.columns(args, inputs)
    except HandlerError as exc:
        raise _refused_in(who, exc.message, exc) from None


def _unknown_op(who: str, name: str) -> HandlerError:
    named = _is_name(name)
    what = f"{who}: `{name}` is no op" if named else f"{who}: its op is none toft has"
    near = did_you_mean(name, OPS) if named else ""
    ops = f"The ops are {', '.join(sorted(OPS))}." if OPS else "This toft has no ops yet."
    return _refused(what, " ".join(part for part in (f"In {who}:", near, ops) if part))


def _refuse_input_count(who: str, op: Op, count: int) -> None:
    least, most = op.min_inputs, op.max_inputs
    if count >= least and (most is None or count <= most):
        return
    if most is None:
        takes = f"{least} or more inputs"
    elif most == 0:
        takes = "no input"
    elif least == most:
        takes = "1 input" if most == 1 else f"{most} inputs"
    else:
        takes = f"{least} to {most} inputs"
    raise _refused(
        f"{who} takes {takes}, and has {count:,}",
        f"In {who}: `inputs` lists the ids of the steps whose rows it takes.",
    )


def _read_args(who: str, op: Op, step: Step) -> Params:
    """The step's args as its op declares them; what is wrong with them all at once."""
    for n, name in enumerate(step.args, 1):
        if not _is_name(name):
            takes = ", ".join(f"`{f.name}`" for f in dataclasses.fields(op.args)) or "no args"
            raise _refused(
                f"{who}: arg {n} is none `{op.name}` takes", f"In {who}: it takes {takes}."
            )
    try:
        return parse_params(op.args, json_value(step.args))
    except HandlerError as exc:
        what = exc.message.removeprefix(f"{op.args.__name__}: ")
        raise _refused_in(who, what, exc) from None


def _refuse_credentials(who: str, op: Op, step: Step) -> None:
    """Refuse a credential typed as a value or a key. An expression's text is left to
    `_literal_credential`: `token == :t` reads like a password being set, and is none."""
    expressions = _expression_args(op)
    for name, value in step.args.items():
        for key, item in _inside([value]):
            texts = (key,) if name in expressions else (key, item)
            if any(isinstance(text, str) and holds_credential(text) for text in texts):
                raise _credential(f"`{name}`", who=who)
            # a source's mapping goes to another system (headers, binds); in any other step
            # its keys are columns, and a column may be called `token`
            named = key is not None and item is not None and _names_secret(key)
            if named and op.kind is OpKind.SOURCE:
                raise _credential(f"`{name}`", who=who, why="has a key named after a credential")


def _names_secret(key: str) -> bool:
    return len(key) <= _SECRET_NAME_CHARS and is_secret_name(key)


def _expression_args(op: Op) -> frozenset[str]:
    return frozenset(f.name for f in dataclasses.fields(op.args) if f.metadata.get("expression"))


def _expressions(op: Op, step: Step) -> Iterator[tuple[str, str]]:
    """Each expression in the step's args, after where it is: `` `columns`, `total` ``."""
    for f in dataclasses.fields(op.args):
        value = step.args.get(f.name)
        if value is None or not f.metadata.get("expression"):
            continue
        if isinstance(value, str):
            yield f"`{f.name}`", value
            continue
        for n, (key, text) in enumerate(_entries(value), 1):
            named = key is not None and _is_name(key)
            yield f"`{f.name}`, {f'`{key}`' if named else f'entry {n}'}", text


def _compile(text: str, columns: Columns, kinds: Mapping[str, VariableKind]) -> Expression:
    """Read `text` as DuckDB SQL would be made from it. With `columns` not known yet, any name
    is taken for a column, and the rest is read all the same."""
    expression = parse(text)
    if columns is None:
        names = (n.id for n in ast.walk(expression.tree) if isinstance(n, ast.Name))
        columns = frozenset(names)
    used = {name: kinds[name] for name in expression.variables if name in kinds}
    # only those it uses, as each call reads them all; every one when one is unknown, so the
    # refusal names the close ones
    to_sql(text, columns, variables=used if len(used) == len(expression.variables) else kinds)
    return expression


def _literal_credential(tree: ast.expr) -> bool:
    """Whether an expression holds a credential: in a text it writes, or as the text it
    compares a column named after a secret with (`password == 'x'`)."""
    for node in ast.walk(tree):
        if _is_text(node) and holds_credential(node.value):
            return True
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            sides += [e for s in sides if isinstance(s, ast.Tuple | ast.List) for e in s.elts]
            secret = any(isinstance(s, ast.Name) and _names_secret(s.id) for s in sides)
            if secret and any(_is_text(s) for s in sides):
                return True
    return False


def _is_text(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)
