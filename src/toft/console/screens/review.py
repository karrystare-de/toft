"""Screen 5, the weekly review: what got done in a week, what is still open, what was written and
what failed (`day.week`).

Each part is asked for by itself, as Today's are. Looking makes nothing and is no run. A task that
is planned or dropped there is a change of that task's, by the routes of Tasks, and a capture by
those of the Inbox: each is one run, with one undo."""

from __future__ import annotations

from toft.console.screens.base import Asked, Report, Route
from toft.console.screens.today import part_known


def part(asked: Asked) -> Report:
    return asked.read("day.week", week=asked.path["week"], parts=[asked.path["part"]], wide=True)


def counts(asked: Asked) -> Report:
    """What Global says of a level's week: how many, never which; None of what is not known."""
    failed = part_known(asked, "day.week", "failed")
    return {
        "done": part_known(asked, "day.week", "done").get("total"),
        "to_decide": part_known(asked, "day.week", "open").get("to_decide"),
        "written": part_known(asked, "day.week", "written").get("total"),
        "failed": failed.get("total"),
        "still": failed.get("still"),
    }


ROUTES = (
    Route("GET", "review/counts", counts, opens=False),
    Route("GET", "review/{week}/{part}", part),
)
