"""The date words of a call that a form holds (`@yesterday`): what each is, for the page to say
above the button that runs it, and the call's one day.

**What the page said is what runs.** The page asks for the days again and again, as it may stay open
over midnight, and sends back what it last showed with the start (`days`). When that is no longer so
(another day began, or the pipeline was saved again), or it showed none, nothing starts: the page
gets the days as they are now (`begun`), and its reader presses again. Else the call is given that
day itself, as its `today`, so that it has it however long it waits for its turn. Nor does anything
start whose days can't be read: that is said in its place.

The operation of the call says the days (`Handler.days_by`), by what the run itself goes by, and
what of the values that were given can't be read (`wrong`): that is said at its own field."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from toft.console.changing import handler_of
from toft.console.screens.base import Asked, Report
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import OperationInfo

DAYS = "days"  # of a start: what the page showed
TODAY = "today"  # the param that is a call's day
NONE: Mapping[str, Any] = {"today": None, "now": None, "dates": []}
_TYPED_WRONG = (ErrorCategory.INVALID_INPUT, ErrorCategory.NOT_FOUND)


def has_days(info: OperationInfo) -> bool:
    return info.handler.days_by is not None


def days_of(
    asked: Asked, info: OperationInfo, params: Mapping[str, Any], *, typed: bool = True
) -> Report:
    """What the date words in a call of `info` with `params` are now, and the day they count from
    (`typed`: they are the words of a form). The rest of the call is not looked at."""
    says = info.handler.days_by
    if says is None:
        return dict(NONE)
    handler = handler_of(says, asked.modules)
    assert handler is not None, f"no module has {says}, which says the days of {info.name}"
    takes = {f.name for f in dataclasses.fields(handler.params_cls)}
    given = {name: value for name, value in params.items() if name in takes}
    return asked.read(says, from_cli=typed, **given)


def shown(asked: Asked, info: OperationInfo, params: Mapping[str, Any], **how: Any) -> Report:
    """`days_of`, for a form that is still being filled in: nothing for what is typed wrong so far.
    Why they can't be read otherwise is raised, and the page says it in their place."""
    try:
        return _told(days_of(asked, info, params, **how))
    except HandlerError as exc:
        if exc.category in _TYPED_WRONG:
            return dict(NONE)
        raise


def settled(
    asked: Asked, info: OperationInfo, params: Mapping[str, Any], **how: Any
) -> tuple[Mapping[str, Any], Report | None]:
    """What a start adds to `params` for the call to have the day that the page showed, and what is
    to be said instead of a start: the `days` when the page showed others or none, or the
    `problems`."""
    if not has_days(info):
        return {}, None
    try:
        now = days_of(asked, info, params, **how)
    except HandlerError as exc:
        if exc.param in {f.name for f in dataclasses.fields(info.params_cls)}:
            return {}, {"problems": [_problem(exc.param, exc.message, exc.hint)]}
        raise
    if wrong := now.get("wrong"):
        said = [_problem(w["param"], w["message"], w["hint"], w["name"]) for w in wrong]
        return {}, {"problems": said}
    if _said(asked.given.get(DAYS)) != _said(now):
        return {}, {"days": _told(now)}
    return ({TODAY: now["today"]} if now["dates"] else {}), None


def _problem(field: str | None, message: str, hint: str | None, key: str | None = None) -> Report:
    """A problem at its field; `key`: of the one value there, for a form with a field for each."""
    return {"field": field, "message": message, "hint": hint, **({"key": key} if key else {})}


def _told(days: Report) -> Report:
    """What the page is told of them: what is wrong it hears as it starts the call."""
    return {name: days[name] for name in NONE}


def _said(days: Any) -> Any:
    """What a reader was told by `days`: nothing, where no word is."""
    dates = days.get("dates") if isinstance(days, Mapping) else None
    return (days["today"], dates) if dates and "today" in days else None
