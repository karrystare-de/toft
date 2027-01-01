"""What was changed in a level in the last hour, what of it can still be taken back, and by what:
the one place that says it, for Ctrl+Z, for Undo on a run's page, and for the undo itself. The rule
is the design's ("Undo reaches back").

toft keeps what a change replaced for an hour, and the module that made it says which of its runs it
still has that of: `<module>.undo` takes one back, and `<module>.undoable`, which is beside every
such one, lists them. So a module is found here without being named. Two changes are taken back in
another way: the settings of the level, by `tenant.undo_settings`, and what went to the trash, by
`storage.restore`. For what no module keeps, the console itself does (`toft.console.backs`)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from toft.console.backs import BACKS, reads_in
from toft.console.changing import is_change
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.fields import invalid
from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.paths import same_name_key

UNDO_FOR = timedelta(hours=1)  # as the modules have it
CHANGED = ("success", "partial")  # how a run that changed something ended
SET_WORDS, UNDO_WORDS = "tenant.set_promote_words", "tenant.undo_settings"
TRASH = "storage.trash"
NOTEBOOK_TRASH = "notebook.trash"
NAMED = 10  # as many changes as Ctrl+Z goes back through say what they were of by its name
AT_ONCE = 200  # runs that one press takes back: as many files as are added at once, and more


def changes(asked: Asked) -> Report:
    """What the console's pages changed in the level in the last hour and is in effect, the newest
    first, each with whether it can be taken back: what Ctrl+Z goes back through. The list is
    whole, or this fails: a page that can't tell what is newest takes nothing back."""
    since = stamp(datetime.now(UTC) - UNDO_FOR)
    ran = asked.read("runs.ended", since=since, opened_by="console")["runs"]
    mine = [run for run in in_effect(asked, ran) if run["operation"] not in (UNDO_WORDS,)]
    of = {run: thing for m in sorted(_modules(asked)) for run, thing in _of_module(asked, m)}
    can = {*of, *_of_settings(asked), *_of_trash(asked)}
    named = [_thing_of(run, of) for run in mine[:NAMED]]
    ids = list(dict.fromkeys(thing for thing in named if thing))
    shown = asked.read("artifacts.named", ids=ids)["artifacts"] if ids else []
    names = dict(zip(ids, (one["name"] for one in shown), strict=True))
    told = [
        {"run_id": run["run_id"], "operation": run["operation"],
         "about": names.get(thing) if thing else run["about"], "others": _others(run),
         "at": run["at"], "undoable": _kept_by(run) in can or _here(asked, run["run_id"])}
        for run, thing in zip(mine, [*named, *[None] * len(mine)], strict=False)
    ]  # fmt: skip
    return {"changes": told}


def in_effect(asked: Asked, ran: Sequence[Report]) -> list[Report]:
    """Those of the runs, the last to end first, that changed something which nothing took back.
    An undo is no change to go back through: Ctrl+Z again would only do it over."""
    gone: set[str] = set()
    found = []
    for run in ran:
        run_id, kept = run["run_id"], asked.backs.of(run["run_id"])
        undoes = _undone_by(run) if kept is None or kept.undoes is None else kept.undoes
        if undoes is not None:
            if run_id not in gone:  # an undo that was undone took nothing back in the end
                gone.update(undoes)
        elif gone & {run_id, _kept_by(run)} or (kept is not None and kept.same):
            continue
        elif is_change(run["operation"], run["params"], run["report"], asked.modules):
            found.append(run)
    return found


def _undone_by(run: Mapping[str, Any]) -> tuple[str, ...] | None:
    """The run that this one took back, by run history; None of one that is no undo."""
    if not run["operation"].endswith(".undo") and run["operation"] != UNDO_WORDS:
        return None
    return (str(run["params"].get("run_id") or "").strip().upper(),)


def _kept_by(run: Mapping[str, Any]) -> str:
    """The run by which its module keeps the change: another one's, that this one went on with, when
    its report says so (`undo`)."""
    return str(run["report"].get("undo") or run["run_id"])


def _thing_of(run: Mapping[str, Any], of: Mapping[str, str | None]) -> str | None:
    return of.get(_kept_by(run)) or next(iter(run["artifacts"]), None)


def _others(run: Mapping[str, Any]) -> int:
    """How many more than the one it names a change of many at once was of. Any other run may touch
    what it does not change: a task that is made of a line touches the document too."""
    return len(run["artifacts"]) - 1 if run["operation"].endswith("_many") else 0


def _here(asked: Asked, run_id: str) -> bool:
    """Whether the console itself can take the level's run back."""
    kept = asked.backs.of(run_id)
    return kept is not None and kept.level == asked.kept_as and asked.backs.can(run_id)


def can_be_undone(asked: Asked, shown: Mapping[str, Any]) -> bool:
    """Whether the change of a run, as `runs.show` shows it, can be taken back now: whoever made
    it, in a terminal or a notebook too. When that can't be read, the run's page is without it, and
    says why."""
    operation, run_id = str(shown.get("operation", "")), str(shown.get("run_id"))
    if shown.get("status") not in CHANGED:
        return False
    if _here(asked, run_id):
        return True
    try:
        if operation == TRASH:
            return run_id in _of_trash(asked)
        if operation in (SET_WORDS, UNDO_WORDS):
            return run_id in _of_settings(asked)
        module = operation.partition(".")[0]
        kept_by = _report(shown).get("undo") or run_id
        return module in _modules(asked) and kept_by in dict(_of_module(asked, module))
    except HandlerError as exc:
        asked.warnings.append(Issue.from_error(exc))
        return False


def undo(asked: Action) -> Report:
    """Take back what a run changed, and the runs `with` it, which were made in one act: all of
    them or, when one can't be, none, and the module or the console says why. Those that were taken
    back already are left out: the page that asks may have lost the answer that said so, and with
    it which notebook went (`undone_before`)."""
    named = (asked.path["run_id"], *_with(asked))
    runs = [run_id for run_id in named if not asked.backs.undone(run_id)]
    if not runs:
        calls = [call for run_id in named for call in asked.backs.took(run_id)]
        gone = [params["notebook"] for operation, params in calls if operation == NOTEBOOK_TRASH]
        return {"undone_before": True, **({"notebook": gone[0]} if gone else {})}
    here = [run_id for run_id in runs if _here(asked, run_id)]
    if len(runs) > 1:  # none is taken back before each is known to be as it was left
        for run_id in here:
            asked.backs.calls(run_id, reads_in(asked.session))
    report: Report = {}
    for run_id in runs:
        asked.undoing = (run_id,)
        report = _undo_here(asked, run_id) if run_id in here else _undo_there(asked, run_id)
    return report


def _with(asked: Asked) -> list[str]:
    given = asked.given.get("with") or []
    if not isinstance(given, list) or len(given) > AT_ONCE or not all(
        isinstance(one, str) for one in given
    ):  # fmt: skip
        raise invalid("`with` is a list of runs' ids", "Reload the page.")
    return given


def _undo_here(asked: Action, run_id: str) -> Report:
    """What the console keeps of it says how; what may take long is started, and followed."""
    backs, read = asked.backs, reads_in(asked.session)
    report: Report = {}
    for operation, params in backs.calls(run_id, read):
        if operation == NOTEBOOK_TRASH:
            params |= _in_jupyterlab(asked, params["notebook"])
        if backs.waits(run_id):
            return {"started": asked.start(operation, params, new_id(), alike=f"undo {run_id}").id}
        report = asked.do(operation, from_cli=False, **params)
    backs.taken_back(run_id, read)
    return report


def _in_jupyterlab(asked: Asked, notebook: str) -> Report:
    """What the page that asks says of a notebook that goes, from the JupyterLab in it (`lab`): what
    is open there, and what of that has cells that are not saved. It knows of no other page, so
    JupyterLab is asked how many have it open. One more than this keeps the notebook, until the
    reader presses again (`sure`)."""
    said = asked.given.get("lab", {})
    is_open, is_unsaved = (_names(notebook, said, one) for one in ("open", "unsaved"))
    if is_unsaved:  # also when it is pressed again: its reader has it before them
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "NOTEBOOK_UNSAVED",
            "it has changes in JupyterLab that are not saved, so it stays",
            "Save it there to keep them. Or close it there without them, and press Undo again.",
        )
    return {"saved_in": int(is_open), "while_open": asked.given.get("sure") is True}


def _names(notebook: str, lab: Any, which: str) -> bool:
    """Whether the notebook is among those that the page names."""
    its = lab.get(which, []) if isinstance(lab, dict) else None
    if not isinstance(its, list) or not all(isinstance(one, str) for one in its):
        raise invalid("`lab` names what is open in JupyterLab, and unsaved", "Reload the page.")
    return same_name_key(notebook) in map(same_name_key, its)


def _undo_there(asked: Action, run_id: str) -> Report:
    """Its module keeps what it replaced: the run says whose it was."""
    if asked.kept_as is None:  # a tenant's own runs are read in the tenant alone
        raise forgotten()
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
    if operation in BACKS:
        raise forgotten()
    module = operation.partition(".")[0]
    kept_by = _report(run).get("undo") or run_id  # as `_kept_by` has it
    return asked.do(f"{module if module in _modules(asked) else 'artifacts'}.undo", run_id=kept_by)


def forgotten() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "it can't be undone any more: toft keeps what it replaced for an hour, while the console "
        "runs, and until it is undone",
        "Look at it, and change it as you want it now.",
    )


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
    ran = asked.read("runs.latest", operations=[TRASH], key="trash_id")["latest"]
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
    Route("POST", "changes/{run_id}/undo", undo, takes=("with", "lab", "sure")),
    # of a tenant itself, which is in no level
    Route("POST", "tenants/changes/{run_id}/undo", undo, of="tenants"),
)
