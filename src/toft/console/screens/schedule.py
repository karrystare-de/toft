"""Screen 7, Schedule: the entries of a week or a month with the tasks that are due then, one entry
or one day of it in the editor, the hours that are free, and a calendar file that is brought in.

The page asks for the days it shows and lays them out itself. What its owner types of a day, a time
or a rule is read by the schedule plugin while it is typed (`schedule/read`), so the page never
says another day than the one that will be kept. A change is one run of the plugin's, with one undo
(`changes/RUN_ID/undo`). Nothing here opens an address of an entry."""

from __future__ import annotations

from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.drafts import DRAFT, saved
from toft.console.screens.fields import invalid
from toft.core.personal import PERSONAL

WHEN = ("kind", "day", "at", "length", "all_day", "free", "repeat")
WHICH = ("on", "every")
LOOKED = ("dry_run", "since", "leave_out", "seen")  # what an import takes besides its file


def found(asked: Asked) -> Report:
    """What is on in some days, this week when none are named: `when` as `schedule.list` has it."""
    return asked.read("schedule.list", **asked.given)


def counts(asked: Asked) -> Report:
    """What Global says of a level: how many of its own there are this week, never which."""
    own = PERSONAL if asked.level == PERSONAL else "tenant"
    return {"week": asked.read("schedule.list", when="week", level=own)["total"]}


def plan(asked: Asked) -> Report:
    """Beside a week: the hours in it that are free, and the tasks due by its end that no time is
    set aside for."""
    return {
        "free": asked.read("schedule.free", **asked.given),
        "unplanned": asked.read("schedule.unplanned", **asked.given)["tasks"],
    }


def free(asked: Asked) -> Report:
    return asked.read("schedule.free", **asked.given)


def entry(asked: Asked) -> Report:
    return asked.read("schedule.show", entry=asked.path["id"], **asked.given)


def read(asked: Action) -> Report:
    """What is typed of when an entry is, as it is read. No run."""
    return asked.read("schedule.read", from_cli=False, **asked.given)


def create(asked: Action) -> Report:
    return saved(asked, "schedule.create", from_cli=False, **asked.given)


def update(asked: Action) -> Report:
    return saved(
        asked, "schedule.update", from_cli=False, entry=asked.path["id"], **asked.given
    )  # fmt: skip


def remove(asked: Action) -> Report:
    return asked.do("schedule.remove", from_cli=False, entry=asked.path["id"], **asked.given)


def put_back(asked: Action) -> Report:
    return asked.do("schedule.put_back", from_cli=False, entry=asked.path["id"], **asked.given)


def notes(asked: Action) -> Report:
    """Make a day's meeting notes, or say which document has them."""
    return asked.do("schedule.notes", from_cli=False, entry=asked.path["id"], **asked.given)


def bring(asked: Action) -> Report:
    """Bring in the calendar file at a path that was typed, or say what it would add."""
    return asked.do("schedule.import", **asked.given)


def bring_sent(asked: Action) -> Report:
    """The same of a file that was picked or dropped, whose bytes the request brings."""
    assert asked.file is not None  # the route brings one
    given: dict[str, Any] = dict(asked.given)
    if "name" not in given:
        raise invalid("`name` is missing", "Reload the page.")
    return asked.do("schedule.import_sent", from_cli=False, bytes=asked.file.size, **given)


ROUTES = (
    Route("GET", "schedule", found, takes=("when",)),
    Route("GET", "schedule/counts", counts, opens=False),
    Route("GET", "schedule/plan", plan, takes=("when",)),
    Route("GET", "schedule/free", free, takes=("when", "length")),
    Route("GET", "schedule/{id}", entry, takes=("on",)),
    Route("POST", "schedule/read", read, takes=("entry", *WHICH, *WHEN)),
    Route("POST", "schedule/create", create, takes=("title", *WHEN, "about", "description", DRAFT)),
    Route("POST", "schedule/import", bring, takes=("file", *LOOKED)),
    Route("POST", "schedule/sent", bring_sent, takes=("name", *LOOKED), brings=True),
    Route("POST", "schedule/{id}/update", update,
          takes=("title", *WHICH, *WHEN, "about", "description", "seen", DRAFT)),
    Route("POST", "schedule/{id}/remove", remove, takes=(*WHICH, "seen")),
    Route("POST", "schedule/{id}/put-back", put_back, takes=("on",)),
    Route("POST", "schedule/{id}/notes", notes, takes=("on",)),
)  # fmt: skip
