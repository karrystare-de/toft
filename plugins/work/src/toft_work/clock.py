"""The work module's clock. A day is the owner's own, by their computer's clock and time zone:
at 23:30 in Oslo a task due today is not late, whatever day it is in UTC."""

from __future__ import annotations

from datetime import date, datetime


def now() -> datetime:
    """The time, in the computer's zone (a seam: a test moves it, so call it as `clock.now()`)."""
    return datetime.now().astimezone()


def today() -> date:
    return now().date()
