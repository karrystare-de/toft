"""Screen 25, Notebooks: whether the level's JupyterLab runs, and beside it the session of the
notebook that is open there, that session's jobs, and the level's other open sessions.

JupyterLab itself is on an address of its own (`toft.console.labs`). It starts and stops, and VS
Code opens, as every command does (`commands/notebook.start/start`); a job is cancelled, and a
session finished, as on screen 28."""

from __future__ import annotations

import functools
from collections.abc import Sequence
from pathlib import Path, PurePath

from toft.console.screens.base import Asked, Report, Route
from toft.core.paths import locate, same_name_key
from toft.core.tenant import toft_home
from toft.notebook import MODULE as NOTEBOOK

JOBS = 20  # of a session, that show beside its notebook
START, STOP = "notebook.start", "notebook.stop"
OTHERS = 20  # open sessions that are named below them
FOLDER = f"files/{NOTEBOOK.scope}/"  # a tenant's notebooks, in its own folder


def state(asked: Asked) -> Report:
    """The level's running JupyterLab, or None, and whether that is because it was `stopped`;
    NOT_INSTALLED when none could run. `console` is when this console began: JupyterLab's page of
    one before it is at an address that is gone."""
    found = asked.read("notebook.reach")
    stopped = found["server"] is None and _stopped(asked)
    return {**found, "stopped": stopped, "console": asked.began}


def _stopped(asked: Asked) -> bool:
    """Whether somebody stopped it since the console began, here or in a terminal, and started none
    since then: the page starts none by itself then."""
    newest = [
        run
        for operation in (START, STOP)
        for run in asked.read(
            "runs.list", operation=operation, exact=True, status="success", since=asked.began,
            limit=1,
        )["runs"]
    ]  # fmt: skip
    return bool(newest) and max(newest, key=lambda run: run["run_id"])["operation"] == STOP


def beside(asked: Asked) -> Report:
    """What the page shows beside JupyterLab: the session of the open `notebook` (its path in the
    level's folder) with its newest jobs, and the level's other open ones, but for a console's."""
    listed = asked.read("sessions.list")["sessions"]
    mine = _session_of(asked.level, str(asked.given.get("notebook", "")), listed)
    others = [
        s for s in listed if s is not mine and s["status"] == "open" and s["opened_by"] != "console"
    ]
    jobs: list[Report] = []
    if mine is not None:
        held = asked.read("sessions.jobs", token=mine["token"], limit=JOBS + 1)["runs"]
        jobs = asked.read("runs.named", ids=held)["runs"] if held else []
    return {
        "session": mine,
        "jobs": jobs[:JOBS],
        "more": len(jobs) > JOBS,
        "others": others[:OTHERS],
        "more_others": max(0, len(others) - OTHERS),
    }


def _session_of(level: str, notebook: str, sessions: Sequence[Report]) -> Report | None:
    """The session of `notebook`: the newest, as a kernel that was started again has one of its own
    once it called `toft.init()`, and VS Code may have the notebook open too."""
    if not notebook:
        return None
    wanted = same_name_key(FOLDER + notebook)
    name = PurePath(wanted).name
    named = [s for s in sessions if same_name_key(PurePath(s["notebook"] or "").name) == name]
    place = functools.cache(lambda path: _in_folder(level, path))  # it is asked of the system
    found = [s for s in named if place(s["notebook"]) == wanted]
    return next((s for s in found if s["status"] == "open"), found[0] if found else None)


def _in_folder(level: str, notebook: str) -> str | None:
    """Where in the level's folder a session's notebook lies, links followed; None elsewhere."""
    try:
        place = locate(toft_home(), "", Path(notebook))  # no tenant is "": each one's is its own
    except (OSError, ValueError):  # a name the system refuses
        return None
    return same_name_key(place.rest) if place.tenant == level else None


ROUTES = (
    # apart: JupyterLab is asked whether it answers, and one that hangs holds up nothing else
    Route("GET", "notebooks", state, apart=True),
    Route("GET", "notebooks/beside", beside, takes=("notebook",)),
)
