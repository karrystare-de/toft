"""What is still open in a level, and which of it is neither planned nor dropped: what a week can't
be finished with.

**Planned** is a task that has a day, today or a later one. So these are to decide:

- a task with no day, or one whose day went by, whatever its status: one that waits for somebody
  has no day to ask them again. A step whose own day went by is one too; a step with no day goes
  with its task for as long as that is open, and stands alone once it is not;
- what waits in the Inbox, but for a task there, which is one of the tasks;
- a task of which a half is lost (`unlisted`): artifacts lost it, and its title, or it has only
  that, as what made it stopped halfway. Nobody can say that it is planned.

A task that was archived is put away: no list has it, and nobody is asked about it here.

It is always as things are now, whichever week it is asked for, and of the level's own alone:
personal's are reviewed in personal. One read has every open task, so none can move from one list
to another between two of them; and the Inbox is read before it, so a capture that is made a task
meanwhile is in one of the two, or in both. What can't be read is no empty list: it fails."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from toft.core.errors import HandlerError
from toft_day.asked import Asked, Report
from toft_day.weeks import week_of

EVERY = 100_000  # there is no level with so many
TASK = "task"


@dataclass(frozen=True, kw_only=True)
class Open:
    """The open tasks that are to decide, each with its open `steps` (their id and edit), the
    captures to sort, and the tasks that have a day to come, the soonest first. `unlisted`: how
    many have no line here, as a half of them is lost. `last`: the Sunday of the week after
    this one."""

    tasks: Sequence[Report]
    captures: Sequence[Report]
    planned: Sequence[Report]
    unlisted: int
    last: str

    @property
    def to_decide(self) -> int:
        """How many. One that nobody can show counts: it is not known to be planned."""
        return len(self.tasks) + len(self.captures) + self.unlisted

    @property
    def soon(self) -> list[Report]:
        """What is planned until the end of next week."""
        return [one for one in self.planned if one["due"] <= self.last]


def still_open(asked: Asked) -> Open:
    waiting = _read(asked, "inbox.list", limit=EVERY)
    halves = _read(asked, "work.unfinished")  # before the tasks: a repair makes one an open one
    found = _read(asked, "work.list", subtasks=True, level=asked.own_level, limit=EVERY)
    lines = [] if found is None else found["tasks"]
    today, ids = str(asked.day), {one["id"] for one in lines}
    steps: dict[str, list[Report]] = defaultdict(list)
    for one in lines:
        if one["parent_id"] in ids:
            steps[one["parent_id"]].append({"id": one["id"], "edit": one["edit"]})
    tasks, planned = [], []
    for one in lines:
        if one["due"] is not None and one["due"] >= today:
            planned.append(one)
        elif one["due"] is not None or one["parent_id"] not in ids:
            tasks.append({**one, "steps": steps[one["id"]]})
    return Open(
        tasks=tasks,
        captures=[one for one in (waiting or {"captures": []})["captures"] if one["type"] != TASK],
        planned=planned,
        unlisted=0
        if found is None or halves is None
        else halves["tasks"] + max(found["lost"], found["total"] - len(lines)),
        last=str(week_of(asked.day + timedelta(days=7)).sunday),
    )


def _read(asked: Asked, operation: str, **params: object) -> Report | None:
    """None in a toft that has no such module, and so has none of what it holds. One that is there
    and lacks another that it asks fails: what it holds is not known."""
    try:
        return asked.read(operation, **params)
    except HandlerError as exc:
        if exc.code == "UNKNOWN_OPERATION" and f"'{operation}'" in exc.message:
            return None
        raise
