"""The docs module's clock: when a version is kept, how long a document was in the trash, and which
day it is."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from toft.core import ages

UNDO_FOR = timedelta(hours=1)  # how long a change can be undone, as those of tasks and artifacts


def now() -> datetime:
    """The time, in UTC, by toft's one clock (a test sets it with `toft.testing.clock_at`)."""
    return ages.now()


def day_of(at: str) -> date:
    """The owner's own day at a moment that a catalog keeps, by their computer's time zone."""
    return datetime.fromisoformat(at).astimezone().date()


def today() -> date:
    """The owner's own day, by their computer's clock and time zone, as a task's is
    (`toft_work.clock`): at 23:30 in Oslo today's log is that day's, whatever day it is in UTC."""
    return now().astimezone().date()
