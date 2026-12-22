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
from itertools import takewhile
from typing import Any

from toft.core.config import Config
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import FieldInfo, describe, help_lines, parameters
from toft_pipeline.ops import STEP_ID, Op

HANDLE, TABLE = "handle", "table"  # what an op works on, in a pipeline and directly
_BY_PLACE = inspect.Parameter.POSITIONAL_OR_KEYWORD
_BY_NAME = inspect.Parameter.KEYWORD_ONLY
_ID_HELP = "    id: What the step is called; without one, `s` and its place (default: None)"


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
    op: Op, given: Sequence[Any], named: Mapping[str, Any], is_input: Callable[[Any], bool]
) -> OpCall:
    """The call of `op` with `given` by place and `named` by name. Whether the args are right is
    the op's to say later."""
    inputs = tuple(takewhile(is_input, given))
    rest = given[len(inputs) :]
    fields = _args(op)
    names = [f.name for f in fields]
    if any(map(is_input, (*rest, *named.values()))):
        raise bad_call(
            "a table or a handle comes after an arg, or is one", f"Give it first: {usage(op)}."
        )
    if len(rest) > len(names):
        most = f"{len(names)} args at most" if names else "no args"
        raise bad_call(f"it takes {most}, and was given {len(rest)}", f"Call it so: {usage(op)}.")
    args = dict(zip(names, rest, strict=False))
    twice = sorted(args.keys() & named.keys())
    if twice:
        raise bad_call(f"`{twice[0]}` was given twice", f"Give it once: {usage(op)}.")
    args |= named
    name = args.pop(STEP_ID, None)
    return OpCall(inputs, {key: _as_json(value) for key, value in args.items()}, name)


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


def usage(op: Op) -> str:
    """`filter(..., expr)`: how a call of `op` looks, for a hint."""
    rows = [] if op.max_inputs == 0 else ["..."]
    args = [f.name if f.required else f"{f.name}=..." for f in _args(op)]
    return f"{op.name}({', '.join(rows + args)})"


def bad_call(what: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", what, hint)


@contextmanager
def hinted(who: str = "") -> Iterator[None]:
    """A refusal raised inside, saying `who` refused, and its hint in a traceback too: no
    operation ran, so nothing else shows it."""
    try:
        yield
    except HandlerError as exc:
        message = f"{who}: {exc.message}" if who else exc.message
        said = HandlerError(exc.category, exc.code, message, exc.hint)
        if exc.hint:
            said.add_note(f"hint: {exc.hint}")
        raise said from None


def method(
    op: Op,
    call: Callable[..., Any],
    *,
    takes: str | None,
    of: Any = None,
    returns: Any,
    note: str,
    named: bool,
) -> Callable[..., Any]:
    """`call`, as the method or the function a person sees of `op`: its name, a signature with
    the op's args, and its help with `note`. It works on what `takes` names, `HANDLE` or `TABLE`,
    of type `of` (None: on nothing), and `named` says whether its step can be given an id."""

    def made(*given: Any, **args: Any) -> Any:
        return call(*given, **args)

    fields = _args(op)
    taken = [f.name for f in fields]
    shown = [
        p.replace(name=f"{p.name}_" if p.name in taken else p.name)
        for p in (_inputs(op, takes, of) if takes else ())
    ]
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


def _inputs(op: Op, rows: str, of: Any) -> list[inspect.Parameter]:
    """The parameters for what `op` works on: one for each it always takes, else any number."""
    count = op.max_inputs
    if count == 0:
        return []
    if count is None or count != op.min_inputs or rows == HANDLE:
        kind = inspect.Parameter.VAR_POSITIONAL
        return [inspect.Parameter(f"{rows}s", kind, annotation=of)]
    names = [rows] if count == 1 else [f"{rows}_{n}" for n in range(1, count + 1)]
    kind = inspect.Parameter.POSITIONAL_ONLY
    return [inspect.Parameter(name, kind, annotation=of) for name in names]
