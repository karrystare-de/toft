"""When a task is late, and when it is to chase: the one place that says so. Whoever shows or counts
either takes it from here, another module by `work.list` and `work.counts`.

A task is **late** when its day has passed and it is its owner's to do. One that waits for somebody
is never late: it is **to chase**, on its day and after it. A subtask with a day of its own can be
either, as any task can."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from toft_work.catalog import CLOSED, STATUSES, TaskRow

WAITS = "waiting"
OWN = tuple(status for status in STATUSES if status not in (WAITS, *CLOSED))  # its owner's to do


def is_late(row: TaskRow, today: date) -> bool:
    return row.due is not None and row.due < str(today) and row.status in OWN


def is_to_chase(row: TaskRow, today: date) -> bool:
    return row.due is not None and row.due <= str(today) and row.status == WAITS


def lateness(row: TaskRow, today: date) -> dict[str, bool]:
    """Both, as every report has them beside the day a task is due."""
    return {"late": is_late(row, today), "to_chase": is_to_chase(row, today)}


TOLD = {"late": bool, "to_chase": bool}


# the same, as the `Wanted` fields that a list or a count keeps them by


def late(today: date) -> dict[str, Any]:
    return {"statuses": OWN, "before": today - timedelta(days=1)}


def to_chase(today: date) -> dict[str, Any]:
    return {"statuses": (WAITS,), "before": today}
