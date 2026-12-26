"""The work module's clock. A day is the owner's own, by their computer's clock and time zone:
at 23:30 in Oslo a task due today is not late, whatever day it is in UTC."""

from __future__ import annotations

from datetime import date, datetime, time


def now() -> datetime:
    """The time, in the computer's zone (a seam: a test moves it, so call it as `clock.now()`)."""
    return datetime.now().astimezone()


def today() -> date:
    return now().date()


def here(at: datetime) -> datetime:
    """A moment in the computer's zone as it was then, with summer time or without (a seam too)."""
    return at.astimezone()


def begins(day: date) -> datetime:
    """The first moment of the owner's day, with summer time or without, as it is then."""
    return datetime.combine(day, time()).astimezone()


def day_of(at: str) -> date:
    """The owner's day of a moment a catalog keeps (in UTC)."""
    return here(datetime.fromisoformat(at)).date()
