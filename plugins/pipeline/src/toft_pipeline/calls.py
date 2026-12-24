"""How a person calls an op in Python: as a step of a pipeline (`toft_pipeline.builder`) or as a
direct function (`toft_pipeline.direct`). Both are made from the op's entry in `OPS`, here: what
they take, their signature and their help.

    p.filter(handle, "amount > 1")     toft.pipeline.filter(table, "amount > 1")

What the op works on comes first, handles or tables. The op's args follow, by place or by name:
those it needs in the order it declares them, then the others.

Light: no driver, and no pyarrow until a table is there."""

from __future__ import annotations

import dataclasses
import inspect
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from itertools import takewhile
from typing import Any

from toft.core.config import Config
from toft.core.errors import HandlerError
from toft.core.params import FieldInfo, describe, help_lines, parameters
from toft_pipeline._common import bad_args
from toft_pipeline.ops import STEP_ID, Op
from toft_pipeline.validation import takes

_BY_PLACE = inspect.Parameter.POSITIONAL_OR_KEYWORD
_BY_NAME = inspect.Parameter.KEYWORD_ONLY
_ID_HELP = "    id: What the step is called; without one, `s` and its place (default: None)"


class Holds(StrEnum):
    """What holds the rows an op works on, as its signature calls one."""

    HANDLE = "handle"  # in a pipeline
    TABLE = "table"  # directly


@dataclass(frozen=True)
class WorksOn:
    """What an op works on where it is called: what `holds` the rows, the type `of` one, and
    whether the first is the owner's of the method (`own`), as a handle's is."""

    holds: Holds
    of: Any
    own: bool = False


@dataclass(frozen=True)
class OpCall:
    """A call of an op, read: what it works on, its args as a document holds them, and the id
    given to the step."""

    inputs: tuple[Any, ...]
    args: Mapping[str, Any]
    id: str | None


def is_table(value: Any) -> bool:
    """Whether `value` holds rows, whichever library's: Arrow's, a data frame, a reader."""
    kind = type(value)
    return hasattr(kind, "__arrow_c_stream__") or hasattr(kind, "__arrow_c_array__")


def read_call(
    op: Op,
    given: Sequence[Any],
    named: Mapping[str, Any],
    is_input: Callable[[Any], bool],
    on: WorksOn | None,
) -> OpCall:
    """The call of `op` with `given` by place and `named` by name, where it works `on` that.
    Whether the args are right is the op's to say later, and whether each input is one that can
    be taken is the caller's."""
    names = [f.name for f in _args(op)]
    inputs = tuple(takewhile(is_input, given))
    rest = given[len(inputs) :]
    late = sum(map(is_input, (*rest, *named.values())))
    if late:
        if op.max_inputs is not None and len(inputs) >= op.max_inputs:
            refuse_count(op, len(inputs) + late, on)
        raise bad_args(
            "a table or a handle comes after an arg, or is one",
            f"Give it first: {usage(op, on)}.",
        )
    while on is not None and rest and (op.max_inputs is None or len(inputs) < op.max_inputs):
        if not _stands_as_input(rest, names, named, is_input):
            break
        inputs, rest = (*inputs, rest[0]), rest[1:]
    if len(rest) > len(names):
        most = f"{len(names)} arg{'s' if len(names) > 1 else ''} at most" if names else "no args"
        raise bad_args(
            f"it takes {most}, and was given {len(rest)}", f"Call it so: {usage(op, on)}."
        )
    args = dict(zip(names, rest, strict=False))
    twice = sorted(args.keys() & named.keys())
    if twice:
        raise bad_args(f"`{twice[0]}` was given twice", f"Give it once: {usage(op, on)}.")
    args |= named
    name = args.pop(STEP_ID, None)
    return OpCall(inputs, {key: _as_json(value) for key, value in args.items()}, name)


def rows_first(
    op: Op, given: Sequence[Any], named: Mapping[str, Any], on: WorksOn
) -> tuple[Sequence[Any], Mapping[str, Any]]:
    """The call of an op that may read a lake table in place of rows, as `read_call` takes it: a
    handle in the arg for that table, `slice("ids", from_=rows)`, is put where rows stand. What a
    handle's own method is given there is instead of the handle's rows."""
    if op.lake is None:
        return given, named
    first = next((n for n, one in enumerate(given) if not isinstance(one, on.of)), len(given))
    rows, args = given[on.own : first], [*given[first:]]
    at = [f.name for f in _args(op)].index(op.lake)
    source = args[at] if at < len(args) else named.get(op.lake)
    if source is None:
        return given, named
    if not isinstance(source, on.of):
        return (*rows, *args), named
    if at < len(args):
        args[at] = None
    return (source, *rows, *args), {**named, op.lake: None} if op.lake in named else named


def _stands_as_input(
    rest: Sequence[Any],
    names: Sequence[str],
    named: Mapping[str, Any],
    is_input: Callable[[Any], bool],
) -> bool:
    """Whether the first of `rest` stands where an input does, though it is none: `None`, a step's
    id, a dict, a list of tables. The caller then says what is wrong with it, and not with the arg
    it would be taken for. It does when the args given leave none for it to be."""
    if len(rest) > len(names) or any(name in named for name in names[: len(rest)]):
        return True
    return holds_inputs(rest[0], is_input)


def holds_inputs(value: Any, is_input: Callable[[Any], bool]) -> bool:
    """Whether `value` is a list of what an op takes one by one."""
    return isinstance(value, list | tuple) and any(map(is_input, value))


def refuse_count(op: Op, count: int, on: WorksOn | None) -> None:
    """Refuse a call that gives `op` a number of inputs it does not take."""
    most = op.max_inputs
    if count < op.min_inputs or (most is not None and count > most):
        raise bad_args(
            f"it takes {takes(op)}, and was given {count}", f"Call it so: {usage(op, on)}."
        )


def in_words(value: Any) -> str:
    """What `value` is, and nothing it holds: `None`, `text`, `a list`, `an int`."""
    if value is None or isinstance(value, str):
        return "None" if value is None else "text"
    kind = type(value).__name__
    return f"{'an' if kind[0] in 'aeiouAEIOU' else 'a'} {kind}"


def _args(op: Op) -> list[FieldInfo]:
    """The op's args as they are given by place: those it needs, then the others."""
    return sorted(describe(op.args), key=lambda f: not f.required)


def _as_json(value: Any) -> Any:
    """An option block as the mapping a document holds: the fields that say something."""
    if not isinstance(value, Config):
        return value
    fields = {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
    usual = {f.name: _default(f) for f in dataclasses.fields(value)}
    return {k: _as_json(v) for k, v in fields.items() if v != usual[k]}


def _default(field: dataclasses.Field[Any]) -> Any:
    made = field.default_factory
    return field.default if made is dataclasses.MISSING else made()


def usage(op: Op, on: WorksOn | None) -> str:
    """`filter(table, expr)`: how a call of `op` looks where it works `on` that, for a hint."""
    rows = _input_names(op, on)
    if on is not None and _takes_any_number(op):
        rows = [f"{on.holds}_1", f"{on.holds}_2", "..."]
    args = [f.name if f.required else f"{f.name}=..." for f in _args(op)]
    return f"{op.name}({', '.join([*rows, *args])})"


@contextmanager
def hinted(who: str = "", more: str = "") -> Iterator[None]:
    """A refusal raised inside, saying `who` refused, and its hint, with `more` after it, in a
    traceback too: no operation ran, so nothing else shows it."""
    try:
        yield
    except HandlerError as exc:
        message = f"{who}: {exc.message}" if who else exc.message
        hint = " ".join(filter(None, (exc.hint, more)))
        said = HandlerError(exc.category, exc.code, message, hint or None)
        if hint:
            said.add_note(f"hint: {hint}")
        raise said from None


def method(
    op: Op,
    call: Callable[..., Any],
    *,
    on: WorksOn | None,
    returns: Any,
    note: str,
    named: bool,
) -> Callable[..., Any]:
    """`call`, as the method or the function a person sees of `op`: its name, a signature with
    the op's args, and its help with `note`. It works `on` that (None: on nothing), and `named`
    says whether its step can be given an id."""

    def made(*given: Any, **args: Any) -> Any:
        return call(*given, **args)

    fields = _args(op)
    shown = _inputs(op, on)
    starred = any(p.kind is inspect.Parameter.VAR_POSITIONAL for p in shown)
    shown += parameters(fields, _BY_NAME if starred else _BY_PLACE)
    lines = help_lines(fields)
    if named:
        shown.append(inspect.Parameter(STEP_ID, _BY_NAME, default=None, annotation=str | None))
        lines.append(_ID_HELP)
    made.__name__ = made.__qualname__ = op.name
    made.__signature__ = inspect.Signature(shown, return_annotation=returns)  # type: ignore[attr-defined]
    head = f"{inspect.getdoc(op.args)}\n\n{note}"
    made.__doc__ = head + ("\n\nParameters:\n" + "\n".join(lines) if lines else "")
    return made


def _takes_any_number(op: Op) -> bool:
    return op.max_inputs is None or op.max_inputs > max(op.min_inputs, 1)


def _input_names(op: Op, on: WorksOn | None) -> list[str]:
    """What each input `op` takes is called, less the one a handle's method has itself; one name
    for any number of them. None is an arg's."""
    if on is None or op.max_inputs == 0:
        return []
    if _takes_any_number(op):
        names = [f"{on.holds}s"]
    else:
        count = op.max_inputs - on.own
        names = [f"{on.holds}"] if count == 1 else [f"{on.holds}_{n + 1}" for n in range(count)]
    taken = {f.name for f in describe(op.args)}
    return [f"{name}_" if name in taken else name for name in names]


def _inputs(op: Op, on: WorksOn | None) -> list[inspect.Parameter]:
    """The parameters for what `op` works on. The handle a pipeline's `filter` may be given first
    is in its help alone: to Python, no parameter before a needed one can be left out, and
    `p.filter("amount > 0")` would be a call without its arg."""
    if on is None or (on.holds is Holds.HANDLE and op.max_inputs == 1):
        return []
    kind = inspect.Parameter.POSITIONAL_ONLY
    if _takes_any_number(op):
        kind = inspect.Parameter.VAR_POSITIONAL
    return [inspect.Parameter(name, kind, annotation=on.of) for name in _input_names(op, on)]
