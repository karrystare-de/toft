"""The day's clock: one moment for a whole answer, and which day that is."""

from __future__ import annotations

from datetime import datetime, timedelta

from toft.core import ages

UNDO_FOR = timedelta(hours=1)  # as every module has it


def now() -> datetime:
    """The time, in UTC, by toft's one clock (a test sets it with `toft.testing.clock_at`)."""
    return ages.now()
