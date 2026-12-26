"""What is still open in a level, and which of it is neither planned nor dropped: what a week can't
be finished with.

**Planned** is a task that has a day, today or a later one. So these are to decide:

- a task with no day, or one whose day went by, whatever its status: one that waits for somebody
  has no day to ask them again. A step whose own day went by is one too; a step with no day goes
  with its task for as long as that is open, and stands alone once it is not;
- what waits in the Inbox, but for a task there, which is one of the tasks.

It is always as things are now, whichever week it is asked for, and of the level's own alone:
personal's are reviewed in personal. One read has every open task, so none can move from one list
to another between two of them. What can't be read is no empty list: it fails."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from toft.core.errors import HandlerError
from toft_day.asked import Asked, Report

EVERY = 100_000  # there is no level with so many
TASK = "task"


@dataclass(frozen=True, kw_only=True)
class Open:
    """The open tasks that are to decide, each with its open `steps` (their id and edit), the
    captures to sort, and the tasks that have a day to come, the soonest first. `unlisted`: tasks
    that artifacts lost, so nobody can say which they are."""

    tasks: Sequence[Report]
    captures: Sequence[Report]
    planned: Sequence[Report]
    unlisted: int

    @property
    def to_decide(self) -> int:
        return len(self.tasks) + len(self.captures)


def still_open(asked: Asked) -> Open:
    found = _read(asked, "work.list", subtasks=True, level=asked.own_level, limit=EVERY)
    waiting = _read(asked, "inbox.list", limit=EVERY)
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
        unlisted=0 if found is None else found["total"] - len(lines),
    )


def _read(asked: Asked, operation: str, **params: object) -> Report | None:
    """None in a toft that has no such module, and so has none of what it holds."""
    try:
        return asked.read(operation, **params)
    except HandlerError as exc:
        if exc.code == "UNKNOWN_OPERATION":
            return None
        raise
