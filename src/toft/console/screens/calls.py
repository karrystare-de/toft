"""The calls that this console's pages started, in every level: which run, and how those ended that
no page has shown yet. Any page follows them by one question, wherever its reader is by then and
after a reload. They are in the console's memory, so asking opens no session, waits for no level
and is no run; a call of a terminal or a notebook is none of them."""

from __future__ import annotations

from toft.console.levels import problem_shown
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.fields import invalid
from toft.console.starts import Started, progress_of


def calls(asked: Asked) -> Report:
    return {"calls": [_told(one) for one in asked.starts.followed()]}


def seen(asked: Action) -> Report:
    """A page has shown how these (`ids`) ended: no other shows it again. What is left."""
    ids = asked.given.get("ids")
    if not isinstance(ids, list) or not all(isinstance(one, str) for one in ids):
        raise invalid("`ids` is a list of the ids of calls", "Reload the page.")
    asked.starts.see(ids)
    return calls(asked)


def _told(call: Started) -> Report:
    return {
        "id": call.id,
        "level": call.level,
        "operation": call.ran or call.operation,
        "dry_run": call.dry,
        "run_id": call.run_id,
        "began_at": call.began_at,
        "ended_at": call.ended_at,
        "status": call.status,
        "error": None if call.error is None else problem_shown(call.error),
        "progress": progress_of(call),
    }


ROUTES = (
    Route("GET", "calls", calls, of="tenants", beside=True),
    Route("POST", "calls/seen", seen, takes=("ids",), of="tenants", beside=True),
)
