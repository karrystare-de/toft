"""Which pipelines use a lake table or a saved query: for the page of that one, and in the question
before it is dropped, renamed or archived. It says which can't be read too, as one of those may use
it: a question that left them out would be answered with less than toft knows."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from toft.console.screens.base import Asked, Report
from toft.core.errors import HandlerError
from toft.core.params import Params

NAMED = 5  # pipelines that a sentence names
# the calls that ask first which pipelines use what they are about: the field that names it, whether
# it is a `table` or a `query`, and what comes of it
_BEFORE = {
    "dataset.drop": ("table", "table", "A pipeline that reads it fails until it is there again."),
    "query.rename": ("name", "query", "A pipeline that runs it fails until it has the new name."),
}


def uses(asked: Asked) -> Report:
    """The pipelines that use the `table` or the `query`, those that `may`, as they can't be read,
    and the same in sentences (`said`)."""
    found = asked.read("pipeline.uses", **asked.given)
    return {**found, "said": in_sentences(found, "query" if "query" in asked.given else "table")}


def before(asked: Asked, operation: str, params: Params) -> list[str]:
    """What a call says of the pipelines that use what it changes, for its question; nothing for a
    call that changes nothing of the kind, or when none uses it."""
    if operation not in _BEFORE or getattr(params, "dry_run", False):
        return []
    given, kind, then = _BEFORE[operation]
    try:
        found = asked.read("pipeline.uses", **{kind: getattr(params, given)})
    except HandlerError as exc:
        return [f"Whether a pipeline uses it is not known: toft could not look ({exc.code})."]
    said = in_sentences(found, kind)
    return [*said, then] if said else []


def in_sentences(found: Mapping[str, Any], kind: str) -> list[str]:
    """What `pipeline.uses` says of a `kind`: a table or a query."""
    used = [f"`{one['name']}` {_how(one, kind)}" for one in found["pipelines"]]
    may = [f"`{one['name']}`" for one in found["may"]]
    said = []
    if used:
        what = "One pipeline uses it" if len(used) == 1 else f"{len(used)} pipelines use it"
        said.append(f"{what}: {_few(used)}.")
    if may:
        what = "a pipeline that may" if len(may) == 1 else f"{len(may)} pipelines, and each may"
        said.append(f"toft can't read {what} use it: {_few(may)}.")
    return said


def _how(one: Mapping[str, Any], kind: str) -> str:
    """`reads it in step orders, and writes it in step store`."""
    ways = [("runs" if kind == "query" else "reads", one["reads"]), ("writes", one["writes"])]
    return ", and ".join(
        f"{does} it in {'step' if len(steps) == 1 else 'steps'} {', '.join(steps)}"
        for does, steps in ways
        if steps
    )


def _few(named: Sequence[str]) -> str:
    more = len(named) - NAMED
    return "; ".join([*named[:NAMED], *([f"and {more} more"] if more > 0 else [])])
