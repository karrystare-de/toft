"""Which week a look back is of: Monday to Sunday, by this computer's days."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from toft.core.days import YEARS, monday
from toft.core.errors import ErrorCategory, HandlerError

WEEK_HELP = "this (default), last, 2026-W51, its number (51), or a day in it (2026-12-14)."
_NUMBERED = re.compile(r"(?:([0-9]{4})-)?w?([0-9]{1,2})")


@dataclass(frozen=True)
class Week:
    """A week, by its Monday."""

    monday: date

    @property
    def sunday(self) -> date:
        return self.monday + timedelta(days=6)

    @property
    def number(self) -> int:
        return self.monday.isocalendar().week

    @property
    def name(self) -> str:
        """`2026-W51`: a week is of the year that has most of its days."""
        return f"{self.monday.isocalendar().year}-W{self.number:02}"

    @property
    def before(self) -> Week:
        return Week(self.monday - timedelta(days=7))

    @property
    def begins(self) -> datetime:
        return _begins(self.monday)

    @property
    def ends(self) -> datetime:
        """The first moment after it."""
        return _begins(self.monday + timedelta(days=7))


def _begins(day: date) -> datetime:
    """The first moment of a day here, with summer time or without, as it is then."""
    return datetime.combine(day, time()).astimezone()


def week_of(day: date) -> Week:
    return Week(monday(day))


def week_named(text: str, today: date) -> Week:
    """The week `text` says. A number alone is the last week that had it. INVALID_PARAMS for what
    is no week, WEEK_NOT_BEGUN for one that is still to come."""
    this, word = week_of(today), text.strip().casefold()
    if word == "this":
        return this
    if word == "last":
        return this.before
    if (numbered := _NUMBERED.fullmatch(word)) is not None:
        year, number = numbered[1], int(numbered[2])
        found = _numbered(int(year), number) if year else _last_numbered(number, this)
    else:
        found = _with_day(word)
    if found is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "`week` is no week there is",
            f"Give {WEEK_HELP}",
        )
    if found.monday > this.monday:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "WEEK_NOT_BEGUN",
            f"week {found.name} has not begun, so there is nothing to look back at",
            "Look at this week, or at an earlier one: toft day week, toft day week last",
        )
    return found


def _numbered(year: int, number: int) -> Week | None:
    if year not in YEARS:
        return None
    try:
        return Week(date.fromisocalendar(year, number, 1))
    except ValueError:  # not every year has a week 53
        return None


def _last_numbered(number: int, this: Week) -> Week | None:
    year = this.monday.isocalendar().year
    for back in range(8):  # there are at most seven years between two that have a week 53
        found = _numbered(year - back, number)
        if found is not None and found.monday <= this.monday:
            return found
    return None


def _with_day(word: str) -> Week | None:
    try:
        day = date.fromisoformat(word)
    except ValueError:
        return None
    return week_of(day) if day.year in YEARS and str(day) == word else None
