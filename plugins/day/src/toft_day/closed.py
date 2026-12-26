"""The tasks that were closed on some days: done or dropped, and of the level's own alone."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from toft_day.asked import Asked, Report
from toft_day.deciding import EVERY


def closed(asked: Asked, first: date, last: date, status: str) -> list[Report]:
    """The level's own tasks that were closed on those days, also one that was archived since. A
    step is told with its task when that was closed then too."""
    found = asked.read(
        "work.list",
        status=status, closed=f"{first}..{last}", subtasks=True,
        level=asked.own_level, put_away=True, limit=EVERY,
    )["tasks"]  # fmt: skip
    return without_steps(found)


def without_steps(found: Sequence[Report]) -> list[Report]:
    """These tasks, but for a step whose task is one of them."""
    ids = {one["id"] for one in found}
    return [one for one in found if one["parent_id"] not in ids]
