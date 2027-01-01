"""The binds of a person's own query, for each module that runs one: what a value may be, and the
day of each date word among them (light: no driver).

`validate_binds` keeps a call's binds to values a ticket can carry: each named like an
identifier, with text, a number, true/false or null. A message names a bind by its name when
run history would keep that name, else by its place (`bind 2`): a key typed wrong can be a
value.

`with_days` puts the day of each date word in a call's binds (`@last-month`), as a pipeline does,
and `told_days` is what the call's report says of them."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any, Protocol, cast

from toft.core.days import Dated, day_given, run_day
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql_text import (
    BIND_NAME,
    POSTGRES,
    STRAY_PERCENT,
    bind_label,
    has_stray_percent,
)
from toft.dispatch.handler import HandlerContext
from toft.dispatch.module import SHORTCUT_WORDS


def validate_binds(binds: Mapping[str, Any], *, sql: str | None, platform: str) -> None:
    """INVALID_PARAMS for a bind whose name is not an identifier, or whose value is not text,
    a number, true/false or null (a ticket carries JSON values only); on PostgreSQL, for a %
    in SQL with binds that psycopg would read as a bind."""
    for place, (name, value) in enumerate(binds.items(), start=1):
        label = bind_label(name, place)
        if not isinstance(name, str) or not BIND_NAME.fullmatch(name):
            raise _invalid(
                f"{label} is not named with letters, digits and _",
                "Name each bind as the SQL does (:region on Oracle and SQLite, %(region)s on "
                "PostgreSQL, $region over the lakes): binds={'region': 'EU'}.",
            )
        if value is not None and not isinstance(value, str | int | float | bool):
            raise _invalid(
                f"{label} is a {type(value).__name__}: a bind is text, a number, true/false "
                "or null",
                "Pass a date or a decimal as text and convert it in the query, e.g. "
                "TO_DATE(:day, 'YYYY-MM-DD') on Oracle, CAST(%(day)s AS date) on PostgreSQL or "
                "CAST($day AS date) over the lakes.",
            )
    if platform == POSTGRES and binds and sql is not None and has_stray_percent(sql):
        raise _invalid(*STRAY_PERCENT)


class _Dated(Protocol):
    """A call with binds, and the day that their date words count from."""

    @property
    def binds(self) -> Mapping[str, Any]: ...

    @property
    def today(self) -> str | None: ...


def with_days[P: _Dated](p: P) -> tuple[P, list[Dated]]:
    """`p`, whose binds are checked (`validate_binds`), with the day of each date word in them, and
    what became of each: the same in the plan and in the job, as both have the call's day."""
    today = None if p.today is None else run_day(p.today)  # none for a call without a word
    binds, dates = {}, []
    for place, (name, value) in enumerate(p.binds.items(), start=1):
        who = f"the {bind_label(name, place)}"
        binds[name], found = day_given(name, value, today, who=who, names=SHORTCUT_WORDS)
        dates += [found] if found else []
    return cast(P, dataclasses.replace(cast(Any, p), binds=binds)), dates


def told_days(context: HandlerContext, dates: Sequence[Dated]) -> dict[str, Any]:
    """What a call's report says of its date words, each with its day, which is no secret; nothing
    when it had none."""
    context.mark_open(*(one.day for one in dates))
    return {"dates": [one.to_dict() for one in dates]} if dates else {}


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
