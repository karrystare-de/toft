"""Screen 5, the weekly review: what got done in a week, what is still open, what was written and
what failed (`day.week`); and the finish of that week (`day.week_finish`).

Each part is asked for by itself, as Today's are, and says too whether the week is finished. Looking
makes nothing and is no run. A task that is planned or dropped there is a change of that task's, by
the routes of Tasks, and a capture by those of the Inbox: each is one run, with one undo.

What is typed as notes is a draft of the finish, `drafts/day.week_finish:2026-W51`, and the finish
takes it along as any save does. The page names the week that it shows, never `this`: another one
may have begun since."""

from __future__ import annotations

from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.drafts import BODY, DRAFT, saved
from toft.console.screens.fields import invalid
from toft.console.screens.today import part_known, with_part


def part(asked: Asked) -> Report:
    return asked.read("day.week", week=asked.path["week"], parts=[asked.path["part"]], wide=True)


def finish(asked: Action) -> Report:
    """Finish the week. Without notes, what is typed as such in another window is taken."""
    if asked.path["week"] == "this":
        raise invalid("a finish names its week", "Reload the page.")
    done = saved(asked, "day.week_finish", week=asked.path["week"], from_cli=False, **asked.given)
    # the draft may lag behind the notes that came with it; one that is left, the page shows itself
    asked.warnings[:] = [one for one in asked.warnings if one.code != "NOTES_STAY_A_DRAFT"]
    return done


def counts(asked: Asked) -> Report:
    """What Global says of a level's week: how many, never which; None of what is not known."""
    week = with_part(asked, "day.week", "done")
    failed = part_known(asked, "day.week", "failed")
    if failed.get("deleted"):  # runs of the week were, and what they came to nobody knows
        failed = {}
    return {
        "finished": week["finished"] is not None if "finished" in week else None,
        "done": (week.get("done") or {}).get("total"),
        "to_decide": part_known(asked, "day.week", "open").get("to_decide"),
        "written": part_known(asked, "day.week", "written").get("total"),
        "failed": failed.get("total"),
        "still": failed.get("still"),
    }


ROUTES = (
    Route("GET", "review/counts", counts, opens=False),
    Route("GET", "review/{week}/{part}", part, apart=True),
    Route("POST", "review/{week}/finish", finish, takes=("notes", DRAFT), body=BODY),
)
