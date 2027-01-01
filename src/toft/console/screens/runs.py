"""Screen 28, Runs and jobs: a level's runs a page at a time, one run with its log, and the open
sessions; cancel a job, finish a session."""

from __future__ import annotations

from collections.abc import Mapping

from toft.console.changing import handler_of
from toft.console.screens.again import dropped, not_here
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.fields import invalid
from toft.console.screens.undoing import can_be_undone
from toft.core.kept import dates_in

PAGE = 50  # runs on a page
FILTERS = (
    "operation", "exact", "level", "status", "since", "all", "where", "find", "module",
    "in_environment", "runtime", "opened_by", "artifact",
)  # fmt: skip
ABOUT, LOOKED_AT = 20, 300  # runs about a thing in one answer, of those that name it somewhere
LOG_PART = 128 * 1024  # bytes of a log in one answer


def runs(asked: Asked) -> Report:
    """A page of runs, and whether there are older ones (`more`)."""
    found = asked.read("runs.list", wide=True, limit=PAGE + 1, **asked.given)["runs"]
    return {"runs": found[:PAGE], "more": len(found) > PAGE}


def counts(asked: Asked) -> Report:
    return asked.read("runs.counts", **asked.given)


def about(asked: Asked) -> Report:
    """The last runs of a module's operations about one thing (a project, a runtime), whoever
    started them: what a page of that thing shows of them, and how it finds one that still runs.
    Without a `name`, those about no one of them, as `runtimes.gc`."""
    module, name = asked.given.get("module"), asked.given.get("name") or None
    if not module:
        raise invalid("the runs about a thing need its `module`", "Reload the page.")
    find = {"find": name} if name else {}
    found = asked.read("runs.list", module=module, wide=True, limit=LOOKED_AT, **find)["runs"]
    mine = [row for row in found if row["about"] == name]
    return {"runs": mine[:ABOUT], "more": len(mine) > ABOUT}


def run(asked: Asked) -> Report:
    """One run, its artifacts by name (history keeps ids only); `no_rerun`: why the console
    does not make its call again; `asks_for`: the params history did not keep of it; `undo`:
    whether what it changed can be taken back now; `dates`: which day each date word was."""
    shown = asked.read("runs.show", run_id=asked.path["run_id"])
    if shown.get("artifacts"):
        shown["artifacts"] = asked.read("artifacts.named", ids=shown["artifacts"])["artifacts"]
    return {
        **shown,
        "no_rerun": not_here(asked, shown),
        "asks_for": dropped(asked, shown),
        "undo": can_be_undone(asked, shown),
        "dates": _dates(asked, shown),
    }


def _dates(asked: Asked, run: Report) -> list[Report]:
    """The day of each date word in the params of `run`: its report says them only as it ends, and
    history keeps no list of a report."""
    params, handler = run.get("params"), handler_of(run["operation"], asked.modules)
    if handler is None or not isinstance(params, Mapping):
        return []
    return [one.to_dict() for one in dates_in(handler.params_cls, params)]


def log(asked: Asked) -> Report:
    """A part of a run's log: its end, or what comes after or before a position."""
    return asked.read("runs.log", run_id=asked.path["run_id"], limit=LOG_PART, **asked.given)


def log_find(asked: Action) -> Report:
    """The next line of a run's log that has some words, or the one before; a POST, so that they
    are in no address."""
    return asked.read("runs.log_find", run_id=asked.path["run_id"], **asked.given)


def cancel(asked: Action) -> Report:
    return asked.do("runs.cancel", run_id=asked.path["run_id"])


def sessions(asked: Asked) -> Report:
    return asked.read("sessions.list")


def finish(asked: Action) -> Report:
    """`sessions.finish` is S0, so that an archived tenant's session is finished too, but it
    ends one: a run, as `toft sessions finish` is."""
    return asked.do("sessions.finish", token=asked.path["token"])


ROUTES = (
    Route("GET", "runs", runs, takes=(*FILTERS, "before")),
    Route("GET", "runs/counts", counts, takes=FILTERS, opens=False),
    Route("GET", "runs/about", about, takes=("module", "name"), apart=True),
    Route("GET", "runs/{run_id}", run),
    Route("GET", "runs/{run_id}/log", log, takes=("after", "before")),
    Route(
        "POST", "runs/{run_id}/log/find", log_find, takes=("text", "after", "before"), apart=True
    ),
    Route("POST", "runs/{run_id}/cancel", cancel),
    Route("GET", "sessions", sessions),
    Route("POST", "sessions/{token}/finish", finish),
)
