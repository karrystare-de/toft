"""A cursor handed off: a `fetch_many` that runs in main and only finds out what to fetch (a
saved query: its SQL, its profile, its binds) gives the call it wants opened as its outcome's
value, a `HandOff`. Its own run ends there, and the Dispatcher makes the call as a top-level
one: a run of its own, whose cursor the caller steps and closes. So no child holds a cursor
(CURSOR_IN_CHILD stays true), and nothing stays open but the source's own.

The params handed over are never recorded with the first run: they may hold what its own
params do not. The caller gets the opened call's result, with the first call's warnings before
its own and what the first call's report adds.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.handler import Handler, Returns

INVALID_HAND_OFF = "INVALID_HAND_OFF"


@dataclass(frozen=True)
class HandOff:
    """The call that opens the cursor: an operation that returns one, and its params."""

    operation: str
    params: Mapping[str, Any] = field(repr=False)  # they may hold a value


def refuse_hand_off(cls: type[Handler], target: type[Handler]) -> None:
    """INVALID_HAND_OFF for one that would leave the caller with no cursor: from an operation
    that returns none, or to one."""
    for handler in (cls, target):
        if handler.returns is not Returns.CURSOR:
            raise _invalid(
                f"{cls.name} hands off to {target.name}, and {handler.name} returns no cursor"
            )


def handed_on(first: ExecutionResult, opened: ExecutionResult) -> ExecutionResult:
    """What the caller of `first` gets: `opened`, the call it handed off to."""
    if isinstance(opened.value, HandOff):  # one step only, so no two hand off for ever
        exc = _invalid(f"{first.operation} hands off to {opened.operation}, which hands off too")
        return ExecutionResult.failed(opened.run_id, opened.operation, Issue.from_error(exc))
    return dataclasses.replace(
        opened,
        report={**first.report, **opened.report} if opened.ok else opened.report,
        warnings=(*first.warnings, *opened.warnings),
    )


def _invalid(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INTERNAL,
        INVALID_HAND_OFF,
        why,
        "This is a bug in toft or its plugin: only a fetch_many hands its cursor off, and only "
        "to a fetch_many that opens it.",
    )
