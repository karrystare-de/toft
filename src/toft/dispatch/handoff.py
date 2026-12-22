"""A cursor handed off: a `fetch_many` that runs in main and only finds out what to fetch (a
saved query: its SQL, its profile, its binds) gives the call it wants opened as its outcome's
value, a `HandOff`. The Dispatcher makes the call as a top-level one: a run of its own, whose
cursor the caller steps and closes. So no child holds a cursor (CURSOR_IN_CHILD stays true), and
nothing stays open but the source's own.

The first run ends once the call is opened, or has failed: then it failed too, for the same
reason. Run history keeps on the opened run which one handed it over (`RunStart.handed_by`),
since its own params rarely say what was asked for. The params handed over are never recorded
with the first run: they may hold what its own params do not.

The caller gets the opened call's result, with the first call's warnings before its own and
what the first call's report adds; or, when it failed, the first call's own failure.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.handler import Handler, Returns, child_errors
from toft.dispatch.runlog import Capture

INVALID_HAND_OFF = "INVALID_HAND_OFF"


def _as_it_is(issue: Issue) -> Issue:
    return issue


@dataclass(frozen=True)
class HandOff:
    """The call that opens the cursor: an operation that returns one, and its params. `own`
    gives a warning or an error of that call in the words of the module that hands it over
    (`query.fetch_all` for `db.fetch_all`), as the caller knows no other."""

    operation: str
    params: Mapping[str, Any] = field(repr=False)  # they may hold a value
    own: Callable[[Issue], Issue] = field(default=_as_it_is, repr=False)


@dataclass(frozen=True)
class HandedBy:
    """The call that handed this one over: its run, when it is recorded, and its log, which
    learns every secret this one meets."""

    run_id: str | None
    capture: Capture | None


def refuse_hand_off(cls: type[Handler], handed_by: HandedBy | None) -> None:
    """INVALID_HAND_OFF for an operation that has no cursor to hand off: one that runs in a
    runtime (main opened the call and holds what it returns), that returns none, or that was
    itself handed the call (one step only, so no two hand off for ever)."""
    if cls.runs_in != "main":
        raise _invalid(f"{cls.name} hands off, and it runs in a runtime")
    if handed_by is not None:
        raise _invalid(f"{cls.name} was handed the call to open, and hands off too")
    _refuse_no_cursor(cls, cls)


def refuse_target(cls: type[Handler], target: type[Handler]) -> None:
    """INVALID_HAND_OFF for one to an operation that opens no cursor."""
    _refuse_no_cursor(cls, target)


def _refuse_no_cursor(cls: type[Handler], handler: type[Handler]) -> None:
    if handler.returns is not Returns.CURSOR:
        raise _invalid(f"{cls.name} hands its call off, and {handler.name} returns no cursor")


def handed_on(
    first: ExecutionResult, opened: ExecutionResult, own: Callable[[Issue], Issue]
) -> tuple[ExecutionResult, ExecutionResult]:
    """`first` as its run ends, and what its caller gets, once `opened`, the call it handed off
    to, is open or has failed (`own`: `HandOff.own`)."""
    warnings = (*first.warnings, *map(own, opened.warnings))
    if opened.ok:
        report = {**first.report, **opened.report}
        return first, dataclasses.replace(opened, report=report, warnings=warnings)
    errors = child_errors(dataclasses.replace(opened, errors=tuple(map(own, opened.errors))))
    failed = dataclasses.replace(
        first, status=opened.status, value=None, warnings=warnings, errors=errors
    )
    return failed, failed


def _invalid(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INTERNAL,
        INVALID_HAND_OFF,
        why,
        "This is a bug in toft or its plugin: only a fetch_many hands its cursor off, and only "
        "to a fetch_many that opens it.",
    )
