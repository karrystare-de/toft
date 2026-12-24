"""The calls that take the values of many rows, `sum(price * qty)` or `lag(amount, 1)`: what the
`agg` and the `outputs` of a step hold, and no expression may (`toft.core.dsl` reads one row).

Each is one call, and nothing around it. What it takes is an expression over a row, in toft's own
language, so its variables and lookups are known as any other's are (`toft_pipeline.names`), and it
is refused as the pipeline is saved. What the calls give is worked out in `steps.aggregates`.

Light: no driver."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass

from toft.core.dsl import AGGREGATES, WINDOW_FUNCTIONS, ExpressionError, outer_call
from toft.core.errors import close_names
from toft_pipeline._common import expression_at

EVERY_ROW = "*"
_COUNT = re.compile(r"[0-9]{1,18}")  # a BIGINT holds each
_WRITTEN = {
    **{name: f"{name}(x)" for name in (*AGGREGATES, *WINDOW_FUNCTIONS)},
    **{name: f"{name}()" for name in ("row_number", "rank", "dense_rank", "cumcount")},
    **{name: f"{name}(x, n)" for name in ("lag", "lead", "moving_avg")},
}
_COUNT_LEFT_OUT = {"lag": 1, "lead": 1}


@dataclass(frozen=True)
class RowsCall:
    """One call: the function's name, the expression it takes the value of in each row (`of`: None
    for one that takes none, and for `count(*)`), and its `n`."""

    name: str
    of: str | None = None
    n: int = 0


def rows_call(text: object, place: str, names: Collection[str] | None = None) -> RowsCall:
    """The call that `text`, the entry at `place`, is: of one of `names`, or of any function there
    is. The expression in it is not read here."""
    with expression_at(place):
        call = outer_call(text)  # type: ignore[arg-type]  # which refuses what is no text
        _refuse_name(call.name, _WRITTEN if names is None else names)
        return _read(call.name, call.args)


def _refuse_name(name: str, names: Collection[str]) -> None:
    if name in names:
        return
    if name in WINDOW_FUNCTIONS:
        raise ExpressionError(
            f"{name} goes along the rows of a group, and this makes one row of them",
            "Write it in the `outputs` of a `window` step.",
        )
    close = close_names(name, names)
    hint = f"Did you mean {', '.join(close)}? " if close else ""
    raise ExpressionError(
        f"{name!r} is no function that takes many rows",
        f"{hint}Write one of {', '.join(_WRITTEN[name] for name in names)}, and calculate with "
        "what it gives in an `add` step after this one.",
    )


def _read(name: str, args: tuple[str, ...]) -> RowsCall:
    written = _WRITTEN[name]
    takes = 0 if written.endswith("()") else 2 if written.endswith(", n)") else 1
    least = takes - (name in _COUNT_LEFT_OUT)
    if not least <= len(args) <= takes or "" in args:
        example = " or ".join(["count(x)", "count(*)"] if name == "count" else [written])
        raise ExpressionError(f"{name} does not take {_counted(len(args))}", f"Write {example}.")
    if takes == 0:
        return RowsCall(name)
    if args[0] == EVERY_ROW:
        if name != "count":
            raise ExpressionError(f"{name} takes no `*`", f"Write {written}, x being a column.")
        return RowsCall(name)
    return RowsCall(name, args[0], _count(name, args[1:]))


def _counted(n: int) -> str:
    return "no argument" if n == 0 else "1 argument" if n == 1 else f"{n} arguments"


def _count(name: str, args: tuple[str, ...]) -> int:
    if not args:
        return _COUNT_LEFT_OUT.get(name, 0)
    if _COUNT.fullmatch(args[0]) is None or not (n := int(args[0])):
        raise ExpressionError(
            f"the `n` of {name} is no whole number above 0",
            f"Write how many rows it is, such as {_WRITTEN[name].replace('n)', '3)')}.",
        )
    return n
