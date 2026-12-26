"""The schedule's clock: the time in this computer's zone. A day is the owner's own."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from toft_schedule import zones


def zone() -> ZoneInfo:
    """This computer's time zone (a seam: a test gives another, so call it as `clock.zone()`)."""
    return zones.this_zone()


def now() -> datetime:
    """The time, in UTC (a seam too)."""
    return datetime.now(UTC)


def today() -> date:
    return now().astimezone(zone()).date()
