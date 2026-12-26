"""Screen 6, Tasks: a level's tasks and personal's beside them, one task's page, and what the owner
may change of them.

The page holds every task there is left to do and those closed of late, and groups, filters and
counts them itself: a filter is no question, and a card that moves needs no answer first. A change
is an operation of the work plugin, whose report has an `undo` (`changes/RUN_ID/undo`)."""

from __future__ import annotations

import contextlib

from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.drafts import DRAFT, saved
from toft.core.errors import HandlerError
from toft.core.personal import PERSONAL

SHOWN = 2_000  # tasks in one answer
MANY = ("tasks", "seen", "dry_run")  # what each change to many takes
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
    waiting = _waiting(asked)
    tasks = [{**one, "unsorted": one["id"] in waiting} for one in listed["tasks"]]
    return {**listed, "tasks": tasks, "counts": counts}


def _waiting(asked: Asked) -> set[str]:
    """The ids of the level's own tasks that wait in the Inbox: the list marks them."""
    own = PERSONAL if asked.level == PERSONAL else "tenant"
    found = asked.read(
        "artifacts.find", type="task", unsorted=True, status="all", level=own, limit=SHOWN
    )
    return {one["id"] for one in found["artifacts"]}


def counts(asked: Asked) -> Report:
    """What Global says of a level: how many of its own are open, late and to chase, never which."""
    return asked.read("work.counts")


def task(asked: Asked) -> Report:
    shown = asked.read("work.show", task=asked.path["id"])
    if shown["read_only"]:
        return {**shown, "unsorted": False}
    return {**shown, "unsorted": asked.read("artifacts.get", id=shown["id"])["unsorted"]}


def create(asked: Action) -> Report:
    return asked.do("work.create", **asked.given)


def line(asked: Action) -> Report:
    """What is read off the end of a line while it is typed. No run, and a POST, as the words of a
    title are to be in no address."""
    return asked.read("work.read_line", from_cli=False, **asked.given)


def add(asked: Action) -> Report:
    return asked.do("work.add", from_cli=False, **asked.given)


def set_status(asked: Action) -> Report:
    return asked.do("work.set_status", **asked.given)


def set_due(asked: Action) -> Report:
    return asked.do("work.set_due", **asked.given)


def set_priority(asked: Action) -> Report:
    return asked.do("work.set_priority", **asked.given)


def update(asked: Action) -> Report:
    return saved(asked, "work.update", task=asked.path["id"], **asked.given)


ROUTES = (
    Route("GET", "tasks", found, takes=("closed",)),
    Route("GET", "tasks/counts", counts, opens=False),
    Route("GET", "tasks/{id}", task),
    Route("POST", "tasks/create", create,
          takes=("title", "due", "priority", "repeat", "parent", "initiative", "description")),
    Route("POST", "tasks/line", line, takes=("line", "keep")),
    Route("POST", "tasks/add", add, takes=("line", "keep", "read_on", "parent", "initiative")),
    Route("POST", "tasks/status", set_status, takes=("status", "waiting_for", *MANY)),
    Route("POST", "tasks/due", set_due, takes=("due", *MANY)),
    Route("POST", "tasks/priority", set_priority, takes=("priority", *MANY)),
    Route("POST", "tasks/{id}/update", update,
          takes=(
              "title", "due", "priority", "repeat", "waiting_for", "description", "was", "parent",
              DRAFT,
          )),
)  # fmt: skip
