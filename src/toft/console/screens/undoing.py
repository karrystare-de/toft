"""Which changes of a level can still be taken back, and by what: the one place that says it, for
Undo on a run's page, for Ctrl+Z, and for the undo itself.

toft keeps what a change replaced for an hour, and the module that made it says which of its runs it
still has that of: `<module>.undo` takes one back, and `<module>.undoable`, which is beside every
such one, lists them. So a module is found here without being named. Two changes are taken back in
another way: the settings of the level, by `tenant.undo_settings`, and what went to the trash, by
`storage.restore`."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route
from toft.contracts import Issue
from toft.core.errors import HandlerError

UNDO_FOR = timedelta(hours=1)  # as the modules have it, for what went to the trash
CHANGED = ("success", "partial")  # how a run that changed something ended
SET_WORDS, UNDO_WORDS = "tenant.set_promote_words", "tenant.undo_settings"
TRASH = "storage.trash"
NAMED = 10  # as many changes as Ctrl+Z goes back through say what they were of by its name


def changes(asked: Asked) -> Report:
    """The changes that a console made in the level and that can still be undone, the newest
    first: what Ctrl+Z goes back through. The list is whole, or this fails: a change that is not
    in it can't be undone any more."""
    of = {run: thing for m in sorted(_modules(asked)) for run, thing in _of_module(asked, m)}
    ids = [*of, *_of_settings(asked), *_of_trash(asked)]
    named = asked.read("runs.named", ids=ids)["runs"] if ids else []
    # an undo is no change to go back through: Ctrl+Z again would only do it over
    mine = [r for r in named if r["opened_by"] == "console" and r["operation"] != UNDO_WORDS]
    mine.sort(key=lambda run: run["run_id"], reverse=True)
    things = [thing for run in mine[:NAMED] if (thing := of.get(run["run_id"]))]
    shown = asked.read("artifacts.named", ids=things)["artifacts"] if things else []
    names = dict(zip(things, (one["name"] for one in shown), strict=True))
    told = [
        {"run_id": r["run_id"], "operation": r["operation"],
         "about": names.get(of.get(r["run_id"])) or r["about"],
         "at": r["finished_at"] or r["started_at"]}
        for r in mine
    ]  # fmt: skip
    return {"changes": told}


def can_be_undone(asked: Asked, shown: Mapping[str, Any]) -> bool:
    """Whether the change of a run, as `runs.show` shows it, can be taken back now: whoever made
    it, in a terminal or a notebook too. When that can't be read, the run's page is without it, and
    says why."""
    operation, run_id = str(shown.get("operation", "")), shown.get("run_id")
    if shown.get("status") not in CHANGED:
        return False
    try:
        if operation == TRASH:
            return run_id in _of_trash(asked)
        if operation in (SET_WORDS, UNDO_WORDS):
            return run_id in _of_settings(asked)
        module = operation.partition(".")[0]
        return module in _modules(asked) and run_id in dict(_of_module(asked, module))
    except HandlerError as exc:
        asked.warnings.append(Issue.from_error(exc))
        return False


def undo(asked: Action) -> Report:
    """Take back what a run changed: the run says whose it was. That module says why it can't."""
    run_id = asked.path["run_id"]
    try:
        run = asked.read("runs.show", run_id=run_id)
    except HandlerError as exc:
        if exc.code != "RUN_NOT_FOUND":
            raise
        run = {}  # no run of this level: `artifacts.undo` says so of the change
    operation = str(run.get("operation", ""))
    if operation in (SET_WORDS, UNDO_WORDS):
        return asked.do(UNDO_WORDS, name=asked.level, run_id=run_id)
    if operation == TRASH and (trash_id := _report(run).get("trash_id")):
        return asked.do("storage.restore", trash_id=trash_id)
    module = operation.partition(".")[0]
    return asked.do(f"{module if module in _modules(asked) else 'artifacts'}.undo", run_id=run_id)


def _modules(asked: Asked) -> set[str]:
    """The modules that take back what their own operations changed."""
    names = (info.name.partition(".") for info in asked.operations())
    return {module for module, _, operation in names if operation == "undo"}


def _report(run: Mapping[str, Any]) -> Mapping[str, Any]:
    return (run.get("result") or {}).get("report") or {}


def _of_module(asked: Asked, module: str) -> list[tuple[str, str | None]]:
    """The runs it can take back, each with the artifact that it changed."""
    kept = asked.read(f"{module}.undoable")["changes"]
    return [(one["run_id"], one.get("artifact")) for one in kept]


def _of_settings(asked: Asked) -> Iterable[str]:
    changed = asked.read("tenant.settings", name=asked.level)["changes"]
    return [one["undo"] for one in changed if one["undo"]]


def _of_trash(asked: Asked) -> Iterable[str]:
    """The runs of the last hour whose scope, file or folder still is in the trash. One that was a
    part of another run is not among them: to restore that alone would undo half of the other."""
    if not (kept := {one["trash_id"] for one in asked.read("storage.trash_list")["trash"]}):
        return []
    ran = asked.read("runs.latest", operations=[TRASH], key="trash_id", dry_runs=False)["latest"]
    since = datetime.now(UTC) - UNDO_FOR
    return [
        one["run_id"]
        for one in ran
        if one["value"] in kept
        and one["parent_operation"] is None
        and one["finished_at"]
        and datetime.fromisoformat(one["finished_at"]) > since
    ]


ROUTES = (
    Route("GET", "changes", changes),
    Route("POST", "changes/{run_id}/undo", undo),
)
