"""`work.tally`: what the global view shows of a level's tasks."""

from __future__ import annotations

from datetime import date
from itertools import accumulate

from toft.core.ages import stamp
from toft.core.ids import made_at
from toft.dispatch import Daily, Held, Span, Tallied, Tally, TallyHandler
from toft_work.catalog import CLOSED, WorkCatalog
from toft_work.lateness import WAITS
from toft_work.params import TASK


class TallyTasks(TallyHandler):
    """Count the level's tasks, those done on each day, and those open and late (modules only).

    What is open and late is told of each day as it ended. They are the tasks that Tasks counts:
    a subtask is a part of its task, and one that is archived is told nowhere.

    Late is what `toft_work.lateness` says: a subtask with a day of its own too, and no task that
    waits for somebody. One that is closed was late until then.

    How a day gone by ended is worked out from what a task holds now: when it was made and when it
    was closed. One that was closed and opened again was open all along, one that waits now waited
    all along, and each is late by the date it is due now, as no other is kept."""

    name = "work.tally"
    module = "work"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        catalog = WorkCatalog.existing(self.context.tenant)
        none = [0] * len(span)
        if catalog is None:
            return Tally(dict.fromkeys(TALLIED.held, 0), dict.fromkeys(TALLIED.daily, none))
        with catalog:
            rows = catalog.query("SELECT id, parent_id, status, due, closed_at FROM tasks")
        first = stamp(made_at(min(row["id"] for row in rows))) if rows else None
        away = self.away(TASK)
        rows = [row for row in rows if row["id"] not in away and row["parent_id"] not in away]
        whole = [row for row in rows if row["parent_id"] is None]
        days = len(span)
        after = {  # the day after it is due: of many tasks, few dates
            due: (date.fromisoformat(due) - span.since).days + 1
            for due in {row["due"] for row in rows} - {None}
        }
        opened, late = [0] * (days + 1), [0] * (days + 1)  # how each day changes the number
        for row in rows:
            begins = max(0, span.made_on(row["id"]))
            closed = days if row["closed_at"] is None else span.day_of(row["closed_at"])
            if (ends := min(closed, days)) <= begins:
                continue  # it was closed on the day it was made, or before the first day
            if row["parent_id"] is None:
                opened[begins] += 1
                opened[ends] -= 1
            if row["due"] is None or row["status"] == WAITS:
                continue
            since = max(begins, after[row["due"]])
            if since < ends:
                late[since] += 1
                late[ends] -= 1
        done = [row["closed_at"] for row in whole if row["status"] == "done"]
        return Tally(
            {
                Held.TASKS: len(whole),
                Held.OPEN_TASKS: sum(row["status"] not in CLOSED for row in whole),
            },
            {
                Daily.DONE: span.counted(done),
                Daily.OPEN: list(accumulate(opened))[:days],
                Daily.LATE: list(accumulate(late))[:days],
            },
            first,
        )


TALLIED = Tallied(
    TallyTasks.name,
    held=(Held.TASKS, Held.OPEN_TASKS),
    daily=(Daily.DONE, Daily.OPEN, Daily.LATE),
)
