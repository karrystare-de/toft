"""What to tell others of the work, as plain lines: what got done, what is in progress, what waits
for somebody and what comes next. A title stands as its writer has it, and nothing beside it.

It is of the level's own tasks alone: what is personal's never goes out with a tenant's. No part of
the day or of a week has it unless it is asked for by its name."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from toft.core.days import day_text
from toft_day.asked import Asked, Report
from toft_day.closed import closed, without_steps
from toft_day.deciding import EVERY
from toft_day.weeks import Week, week_of

HEADS = {"done": "Done", "in_progress": "In progress", "waiting": "Waiting", "next": "Next"}
FRIDAY = 4


def of_day(asked: Asked) -> Report:
    """What got done since the working day before this one began, and what is due until the one
    after it."""
    return _update(asked, _working_day(asked.day, -1), asked.day, _working_day(asked.day, 1))


def of_week(asked: Asked, week: Week) -> Report:
    """What got done in the week. What is open is as it is now, whichever week that is, and comes
    next until the end of next week, as the review has it (`Open.soon`)."""
    due_by = week_of(asked.day + timedelta(days=7)).sunday
    return _update(asked, week.monday, week.sunday, due_by)


def _working_day(day: date, step: int) -> date:
    """The one before that day, or after it."""
    day += timedelta(days=step)
    while day.weekday() > FRIDAY:
        day += timedelta(days=step)
    return day


def _update(asked: Asked, first: date, last: date, due_by: date) -> Report:
    left = asked.read("work.list", subtasks=True, level=asked.own_level, limit=EVERY)["tasks"]
    done = closed(asked, first, last, "done")  # after it: one that got done meanwhile is told as so
    told = {one["id"] for one in done}
    here: dict[str, list[Report]] = {"done": done, "in_progress": [], "waiting": [], "next": []}
    for one in left:
        if one["id"] in told:
            continue
        if one["status"] in here:
            here[one["status"]].append(one)
        elif one["due"] is not None and one["due"] <= str(due_by):
            here["next"].append(one)
    lines = {
        head: [{key: one[key] for key in ("title", "id")} for one in without_steps(found)]
        for head, found in here.items()
    }
    text = text_of(lines)
    days = {"first": str(first), "last": str(last), "due_by": str(due_by)}
    report: Report = {**days, **lines, "text": text}
    return report if text else report | {"hint": asked.none(_NOTHING.format(day_text(first)))}


def text_of(lines: Mapping[str, Sequence[Mapping[str, Any]]]) -> str:
    """The heads that have any, each with its lines. The console's page makes the same of the lines
    that stay ticked (`updateOf` in console/src/screens/today/update.ts)."""
    return "\n\n".join(
        "\n".join([head, *(f"- {one['title']}" for one in lines[key])])
        for key, head in HEADS.items()
        if lines.get(key)
    )


_NOTHING = (
    "Nothing to tell: no task got done since {}, and none is in progress, waits for somebody "
    "or is due soon"
)
