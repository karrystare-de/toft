"""Screen 6, Tasks: a level's tasks and personal's beside them, one task's page, and what the owner
may change of them.

The page holds every task there is left to do and those closed of late, and groups, filters and
counts them itself: a filter is no question, and a card that moves needs no answer first. A change
is an operation of the work plugin, whose report has an `undo` (`changes/RUN_ID/undo`)."""

from __future__ import annotations

import contextlib

from toft.console.screens.base import Action, Asked, Report, Route
from toft.core.errors import HandlerError
from toft.core.personal import PERSONAL

SHOWN = 2_000  # tasks in one answer
LATELY = "7d"  # how long a closed task stays on the page, until those from before are asked for


def found(asked: Asked) -> Report:
    """The tasks and subtasks left to do and those closed of late (`closed=all`: every one), how
    many there are, and how many tasks of each status each level has, however long ago closed."""
    lately = {} if asked.given.get("closed") == "all" else {"closed": LATELY}
    listed = asked.read("work.list", status="all", subtasks=True, limit=SHOWN, **lately)
    counts = {asked.level: asked.read("work.counts")}
    if asked.level != PERSONAL:
        with contextlib.suppress(HandlerError):  # the list left personal's out too, and said why
            counts[PERSONAL] = asked.read("work.counts", level=PERSONAL)
    return {**listed, "counts": counts}


def counts(asked: Asked) -> Report:
    """What Global says of a level: how many of its own are open and late, never which."""
    return asked.read("work.counts")


def task(asked: Asked) -> Report:
    return asked.read("work.show", task=asked.path["id"])


def create(asked: Action) -> Report:
    return asked.do("work.create", **asked.given)


def set_status(asked: Action) -> Report:
    return asked.do("work.set_status", **asked.given)


def update(asked: Action) -> Report:
    return asked.do("work.update", task=asked.path["id"], **asked.given)


ROUTES = (
    Route("GET", "tasks", found, takes=("closed",)),
    Route("GET", "tasks/counts", counts, opens=False),
    Route("GET", "tasks/{id}", task),
    Route("POST", "tasks/create", create,
          takes=("title", "due", "priority", "repeat", "parent", "initiative", "description")),
    Route("POST", "tasks/status", set_status, takes=("status", "tasks", "waiting_for", "dry_run")),
    Route("POST", "tasks/{id}/update", update,
          takes=("title", "due", "priority", "repeat", "waiting_for", "description", "parent")),
)  # fmt: skip
