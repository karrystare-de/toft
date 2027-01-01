"""The inbox's clock: when a change was made, and which day it is."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from toft.core import ages

UNDO_FOR = timedelta(hours=1)  # as every module has it


def now() -> datetime:
    """The time, in UTC, by toft's one clock (a test sets it with `toft.testing.clock_at`)."""
    return ages.now()


def day_of(at: str) -> date:
    """The owner's own day at a moment that a catalog keeps, by their computer's time zone."""
    return datetime.fromisoformat(at).astimezone().date()


def today() -> date:
    return now().astimezone().date()
