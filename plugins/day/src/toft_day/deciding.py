"""What is still open in a level, and which of it is neither planned nor dropped: what a week can't
be finished with.

**Planned** is a task that has a day, today or a later one, or that a time block of the schedule is
about, one that is not over (`schedule.set_aside` says which). So these are to decide:

- a task that no such block is about, with no day or with one that went by, whatever its status: one
  that waits for somebody has no day to ask them again. A step whose own day went by is one too; a
  step with no day goes with its task for as long as that is open, and stands alone once it is not;
- what waits in the Inbox, but for a task there, which is one of the tasks;
- a task of which a half is lost (`unlisted`): artifacts lost it, and its title, or it has only
  that, as what made it stopped halfway. Nobody can say that it is planned.

A task that was archived is put away: no list has it, and nobody is asked about it here.

It is as things are now, for this week and for the last one, whose reviews are the ones that wait:
to plan either is the same work. Of a week before those it is what was made until its end and is
open yet: what came later is of a later review (`later` says how many). And it is of the level's own
alone: personal's are reviewed in personal. One read has every open task, so none can move from one
list to another between two of them; and the Inbox is read before it, so a capture that is made a
task meanwhile is in one of the two, or in both. What can't be read is no empty list: it fails. But
a schedule that can't say what it plans is a warning: those tasks are to decide then, and none is
called planned that may not be."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft_day.asked import Asked, Report
from toft_day.weeks import Week, week_of

EVERY = 100_000  # there is no level with so many
TASK = "task"
BLOCKS = "schedule.set_aside"


@dataclass(frozen=True, kw_only=True)
class Open:
    """The open tasks that are to decide, each with its open `steps` (their id and edit), the
    captures to sort, and the tasks that are planned, the soonest first: each with the day of its
    `time_block`, when that plans it and its own day doesn't. `unlisted`: how many have no line
    here, as a half of them is lost. `later`: how many tasks and captures are left out, as they were
    made after the week. `last`: the Sunday of the week after this one. `not_known`: why a time
    block may plan more of the `tasks`."""

    tasks: Sequence[Report]
    captures: Sequence[Report]
    planned: Sequence[Report]
    unlisted: int
    last: str
    later: int = 0
    not_known: Issue | None = None

    @property
    def to_decide(self) -> int:
        """How many. One that nobody can show counts: it is not known to be planned."""
        return len(self.tasks) + len(self.captures) + self.unlisted

    @property
    def soon(self) -> list[Report]:
        """What is planned until the end of next week."""
        return [one for one in self.planned if day_of(one) <= self.last]


def day_of(planned: Mapping[str, Any]) -> str:
    """The day that a planned task is planned for."""
    return str(planned["time_block"] or planned["due"])


def still_open(asked: Asked, week: Week) -> Open:
    waiting = _read(asked, "inbox.list", limit=EVERY)
    halves = _read(asked, "work.unfinished")  # before the tasks: a repair makes one an open one
    found = _read(asked, "work.list", subtasks=True, level=asked.own_level, limit=EVERY)
    every = [] if found is None else found["tasks"]
    unsorted = [one for one in (waiting or {"captures": []})["captures"] if one["type"] != TASK]
    after = _made_after(asked, week) if every or unsorted else set()
    lines = [one for one in every if one["id"] not in after]
    captures = [one for one in unsorted if one["id"] not in after]
    today, ids = str(asked.day), {one["id"] for one in lines}
    steps: dict[str, list[Report]] = defaultdict(list)
    for one in lines:
        if one["parent_id"] in ids:
            steps[one["parent_id"]].append({"id": one["id"], "edit": one["edit"]})
    tasks, planned = [], []
    for one in lines:
        if one["due"] is not None and one["due"] >= today:
            planned.append({**one, "time_block": None})
        elif one["due"] is not None or one["parent_id"] not in ids:
            tasks.append(one)
    blocks, not_known = _time_blocks(asked, [one["id"] for one in tasks])
    planned += [{**one, "time_block": blocks[one["id"]]} for one in tasks if one["id"] in blocks]
    tasks = [{**one, "steps": steps[one["id"]]} for one in tasks if one["id"] not in blocks]
    if tasks and not_known is not None:
        asked.warnings.append(not_known)
    return Open(
        tasks=tasks,
        captures=captures,
        planned=sorted(planned, key=day_of),
        unlisted=0
        if found is None or halves is None
        else halves["tasks"] + max(found["lost"], found["total"] - len(every)),
        later=len(every) - len(lines) + len(unsorted) - len(captures),
        last=str(week_of(asked.day + timedelta(days=7)).sunday),
        not_known=not_known if tasks else None,
    )


def _made_after(asked: Asked, week: Week) -> set[str]:
    """What was made after a week that is before the last one, by its id: nothing of any other."""
    if week.monday >= week_of(asked.day).before.monday:
        return set()
    of_then = {"since": stamp(week.ends), "date": "created", "status": "all"}
    found = asked.read("artifacts.find", level=asked.own_level, limit=EVERY, **of_then)
    return {one["id"] for one in found["artifacts"]}


def _time_blocks(asked: Asked, tasks: Sequence[str]) -> tuple[dict[str, str], Issue | None]:
    """The day of the next time block about each of `tasks` that has one, by the task's id; and why
    there may be more, when the schedule can't say."""
    if not tasks:
        return {}, None
    said = asked.context.read(BLOCKS, check=False, tasks=list(tasks))
    issues = said.warnings if said.ok else said.errors
    days = {one["id"]: one["day"] for one in said.report["tasks"]} if said.ok else {}
    if not issues or _is_missing(BLOCKS, issues[0]):
        return days, None
    message = f"whether a time block plans more of the open tasks is not known: {issues[0].message}"
    return days, replace(issues[0], message=message)


def _read(asked: Asked, operation: str, **params: object) -> Report | None:
    """None in a toft that has no such module, and so has none of what it holds. One that is there
    and lacks another that it asks fails: what it holds is not known."""
    try:
        return asked.read(operation, **params)
    except HandlerError as exc:
        if _is_missing(operation, exc):
            return None
        raise


def _is_missing(operation: str, why: HandlerError | Issue) -> bool:
    return why.code == "UNKNOWN_OPERATION" and f"'{operation}'" in why.message
