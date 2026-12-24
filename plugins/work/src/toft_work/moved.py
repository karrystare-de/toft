"""When an initiative moved last, and what moved it.

It is read, never kept, from two places that can't be out of step with what happened: run history,
which says what changed each thing that belongs to it (`runs.touching`), and the links themselves,
which say since when each thing belongs. So nothing is written when a task is done, and a thing
that is linked today brings along what happened to it before.

**What counts** is a run that changed the initiative or a thing that belongs to it, by whichever
door: a task that is done or gets another date, a document's new version, a table that was
written, a pipeline that ran, also one that failed. **What doesn't** is upkeep, which is no work on
it (`UPKEEP`): a new name or title, tags, a pin, putting it away and back, what a `doctor` repaired,
a restore, and what came to nothing: a dry run, a change that changed nothing, one undone since.

**Quiet** is counted in the owner's days (`toft_work.clock`): a thing that moved at 23:50 yesterday
moved one day ago. An active initiative is quiet from the seventh day on; of a paused one nothing is
expected, and an ended one is done."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.core.ages import stamp
from toft.core.ids import made_at
from toft.core.personal import own_part
from toft.dispatch import HandlerContext
from toft_work import clock
from toft_work.belonging import Gathered, Thing, is_run
from toft_work.params import TASK

QUIET_DAYS = 7
MOVES = 7  # how many of the last moves an initiative's page gives

# whose runs are no work on a thing they change, for `runs.touching`
_NEVER = ("artifacts", "backup", "runs", "sessions", "tenant")
_UPKEEP = (
    "rename", "undo", "undo_*", "doctor", "restore", "restore_*", "archive", "unarchive", "delete",
    "trash", "gc", "move", "mark", "register", "sync_artifact", "annotate", "env_*",
    "initiative_link", "initiative_unlink",  # the links say it
)  # fmt: skip
UPKEEP: dict[str, dict[str, Any]] = {
    **{f"{module}.*": {} for module in _NEVER},
    **{f"*.{operation}": {} for operation in _UPKEEP},
    "*": {"changed": 0},
    "docs.*": {"new": 0},  # the text it was given is the one it has
    "work.*": {"only_name": 1},
}
_TELL = ("status", "failed")
_STATUS = {
    "done": ("is done", "are done"),
    "dropped": ("is dropped", "are dropped"),
    "waiting": ("waits", "wait"),
    "in_progress": ("is in progress", "are in progress"),
    "open": ("is open again", "are open again"),
}
_MADE = ("was made", "were made")
_WRITTEN = ("was written", "were written")
_CHANGED = ("changed", "changed")
_SAID = {
    "work.create": ("was added", "were added"),
    "dataset.write": _WRITTEN,
    "docs.new": _MADE,
    "docs.add": _MADE,
    "docs.daily": _MADE,
    "storage.create": _MADE,
    "pipeline.run": ("ran", "ran"),
}


@dataclass(frozen=True)
class Move:
    """A time an initiative moved: when, what happened in words, and the run it was (None: a
    link)."""

    at: str
    what: str
    run_id: str | None = None


def moves(
    context: HandlerContext, gathered: Mapping[str, Gathered], limit: int = 1
) -> dict[str, list[Move]]:
    """The last moves of each initiative (by its id, as `gather` has them), the newest first.
    One whose runs history no longer has, and nothing is linked to, moved when it was made."""
    groups = {
        ref: [ref, *(one.id for one in each.things if not is_run(one.id))]
        for ref, each in gathered.items()
    }
    said = context.dispatch(
        "runs.touching", artifacts=groups, leave_out=UPKEEP, tell=list(_TELL), limit=limit
    )
    runs = {group["key"]: group["runs"] for group in said.report["groups"]}
    found = {}
    for ref, each in gathered.items():
        its = {one.id: one for one in each.things}
        linked = [one for one in each.things if not _made_by(runs[ref], one)]
        all_ = [
            *(Move(run["at"], _of_run(ref, run, its), run["run_id"]) for run in runs[ref]),
            *_linked(linked),
        ]
        made = Move(stamp(made_at(own_part(ref))), "Made")
        found[ref] = sorted(all_, key=lambda move: move.at, reverse=True)[:limit] or [made]
    return found


def _made_by(runs: Iterable[Mapping[str, Any]], thing: Thing) -> bool:
    """Whether one of the runs linked the thing as it made it: a new task of an initiative, or a
    repeating task's next one. The run says so already."""
    return any(
        thing.id in run["artifacts"] and run["started_at"] <= thing.since <= run["at"]
        for run in runs
    )


def _linked(things: Sequence[Thing]) -> Iterable[Move]:
    """That things belong to it now: those linked in one change are one move."""
    together: dict[str, list[Thing]] = {}
    for thing in things:
        together.setdefault(thing.since, []).append(thing)
    for at, each in together.items():
        runs = [one for one in each if one.type == "run"]
        if len(runs) == len(each):
            what = "A run belongs" if len(each) == 1 else f"{len(each)} runs belong"
            yield Move(at, f"{what} to it now")
        else:
            yield Move(at, _with([one for one in each if one.type != "run"],
                                 ("belongs to it now", "belong to it now"), len(runs)))  # fmt: skip


def _of_run(initiative: str, run: Mapping[str, Any], its: Mapping[str, Thing]) -> str:
    """What a run did, in a few words."""
    operation, report = run["operation"], run["report"]
    if initiative in run["artifacts"]:
        if operation == "work.initiative_create":
            return "Made"
        if operation == "work.initiative_set_status":
            return f"Set to {report['status']}"
        return "Its goal or its dates changed"
    things = [its[id_] for id_ in run["artifacts"] if id_ in its]
    if operation == "work.set_status":
        said = _STATUS.get(str(report["status"]), _CHANGED)
    elif run["status"] == "failed" or report["failed"]:
        said = (f"failed ({operation})",) * 2
    else:
        said = _SAID.get(operation, _CHANGED)
    return _with(things, said)


def _with(things: Sequence[Thing], said: tuple[str, str], more: int = 0) -> str:
    """The things and what is said of them. Those of one name are one: a repeating task and the
    next of it."""
    names = list(dict.fromkeys(_name(thing) for thing in things))
    more += len(names) - 1
    if not more:
        return f"{names[0]} {said[0]}"
    return f"{names[0]} and {more} more {said[1]}"


def _name(thing: Thing) -> str:
    return f"\u201c{own_part(thing.name)}\u201d" if thing.type == TASK else thing.name


@dataclass(frozen=True)
class Quiet:
    """How long nothing moved: in whole days of the owner's, and whether that is long."""

    days: int
    long: bool


def quiet(at: str, status: str) -> Quiet:
    days = max((clock.today() - clock.day_of(at)).days, 0)
    return Quiet(days, status == "active" and days >= QUIET_DAYS)
