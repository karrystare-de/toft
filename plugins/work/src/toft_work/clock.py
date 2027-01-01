"""The work module's clock. A day is the owner's own, by their computer's clock and time zone:
at 23:30 in Oslo a task due today is not late, whatever day it is in UTC."""

from __future__ import annotations

from datetime import date, datetime

from toft.core import ages


def now() -> datetime:
    """The time, in the computer's zone, by toft's one clock (a test sets it with
    `toft.testing.clock_at`)."""
    return here(ages.now())


def today() -> date:
    return now().date()


def here(at: datetime) -> datetime:
    """A moment in the computer's zone as it was then, with summer time or without (a seam:
    a test puts the computer in another)."""
    return at.astimezone()


def day_of(at: str) -> date:
    """The owner's day of a moment a catalog keeps (in UTC)."""
    return here(datetime.fromisoformat(at)).date()
