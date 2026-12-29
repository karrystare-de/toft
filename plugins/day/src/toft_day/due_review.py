"""The review that waits to be finished, as the day says it: of which week, and how many entries of
it are left to plan or to drop (`toft_day.deciding`).

**One at a time.** From Monday it is last week's, unless that was finished or the level held
nothing then. This week's waits from Friday, or as soon as notes are typed for it. Finishing this
week's ends both: what is open is as it is now, so all of it was decided then."""

from __future__ import annotations

from toft_day.asked import Asked, Report
from toft_day.deciding import still_open
from toft_day.finished import held_anything, rows_of
from toft_day.update import FRIDAY
from toft_day.weeks import Week, week_of


def review(asked: Asked) -> Report:
    week = _waits(asked)
    if week is None:
        return {"week": None, "hint": "No review waits. This week so far: toft day week"}
    left = still_open(asked, week).to_decide
    decide = f"Plan or drop what is left: toft day week {week.name} --parts open"
    return {
        "week": week.name,
        "over": asked.day > week.sunday,
        "left": left,
        "hint": decide if left else asked.none(f"Finish it: toft day week-finish {week.name}"),
    }


def _waits(asked: Asked) -> Week | None:
    if asked.context.tenant.archived:
        return None  # nothing can be finished there
    this = week_of(asked.day)
    row, was = rows_of(asked, this, this.before)
    if row is not None:
        return None
    if was is None and held_anything(asked, this):
        return this.before
    return this if asked.day.weekday() >= FRIDAY or _has_notes(asked, this) else None


def _has_notes(asked: Asked, week: Week) -> bool:
    """Whether notes are typed for it, and not saved."""
    typed = asked.read("artifacts.typed", save="day.week_finish", of=week.name)
    return typed["texts"] is not None
