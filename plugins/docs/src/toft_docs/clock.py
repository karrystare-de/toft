"""The docs module's clock: when a version is kept, how long a document was in the trash, and which
day it is."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

UNDO_FOR = timedelta(hours=1)  # how long a change can be undone, as those of tasks and artifacts


def now() -> datetime:
    """The time, in UTC (a seam: a test moves it, so call it as `clock.now()`)."""
    return datetime.now(UTC)


def today() -> date:
    """The owner's own day, by their computer's clock and time zone, as a task's is
    (`toft_work.clock`): at 23:30 in Oslo today's log is that day's, whatever day it is in UTC."""
    return now().astimezone().date()


def begins(day: date) -> datetime:
    """The first moment of the owner's day, with summer time or without, as it is then."""
    return datetime.combine(day, time()).astimezone()
