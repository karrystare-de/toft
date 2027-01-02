"""When an initiative moved last, and what moved it.

It is read, never kept, from two places that can't be out of step with what happened: run history,
which says what changed each thing that belongs to it (`runs.touching`), and the links themselves,
which say since when each thing belongs. So nothing is written when a task is done, and a thing
that is linked today brings along what happened to it before.

**What counts** is a run that changed the initiative or a thing that belongs to it, by whichever
door: a task that is done or gets another date, a document's new version, a table that was
written, a pipeline that ran, also one that failed. So does what is done to a subtask of a task
that belongs, under its own title, though it is no task of the initiative.
**What doesn't** is upkeep, which is no work on it (`UPKEEP`): a new name or title, tags, a pin,
putting it away and back, a word that it is still right, a time in the schedule, what a `doctor`
repaired, a restore, and what came to nothing: a dry run, a change that changed nothing, one undone
since.

**Quiet** is counted in the owner's days (`toft_work.clock`): a thing that moved at 23:50 yesterday
moved one day ago. An active initiative is quiet from the seventh day on; of a paused one nothing is
expected, and an ended one is done."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.ids import made_at
from toft.core.personal import own_part
from toft.dispatch import HandlerContext
from toft_work import clock
from toft_work.belonging import Gathered, Thing, is_run
from toft_work.params import TASK
from toft_work.tasks import Tasks

QUIET_DAYS = 7
MOVES = 7  # how many of the last moves an initiative's page gives

# Whose runs are no work on a thing they change, for `runs.touching`: those of a module that keeps
# toft's own things in order (`notebook` registers what is in its folder, a connection or a runtime
# is what the work is done with, what `inbox` files is said by the runs it calls, `day` keeps only
# what was seen, and a meeting that is put on the calendar or moved there is still to come), those
# of an operation by its name, and those whose report says that nothing changed (all that is named
# here is so in it). `tests/test_what_counts.py` has every operation there is.
_NEVER = (
    "artifacts", "backup", "day", "inbox", "notebook", "parcel", "runs", "runtimes", "schedule",
    "sessions", "tenant", "vault",
)  # fmt: skip
_UPKEEP = (
    "rename", "undo", "undo_*", "doctor", "restore", "restore_*", "archive", "unarchive", "delete",
    "drop", "trash", "gc", "move", "mark", "sync_artifact", "annotate", "env_*",
    "take", "back",  # what came in a parcel was worked on where it is from
    "name_version", "library_rename", "library_delete", "library_restore",
    "library_put_back", "still_right",
    "initiative_link", "initiative_unlink",  # the links say it
)  # fmt: skip
UPKEEP: dict[str, dict[str, Any]] = {
    **{f"{module}.*": {} for module in _NEVER},
    **{f"*.{operation}": {} for operation in _UPKEEP},
    "*": {"changed": 0},
    "dataset.write": {"rows": 0, "created": 0, "mode": ["append", "merge"]},
    "docs.save": {"new": 0},  # the text it was given is the one it has
    "docs.daily": {"made": 0},  # today's log was there
    "docs.daily_carry": {"carried": 0},
    "docs.daily_tick": {"already": True},
    "docs.library_add": {"added": 0},  # the library has the same file
    "docs.library_put": {"added": 0},
    "work.*": {"only_name": True},
}
# But an idea's stage is work on it, as `docs.set_fields` sets it. That one, and a new document, set
# it through this operation too, and tell it themselves.
ASKED_FOR = ("artifacts.set_stage",)
_TELL = ("status", "failed")
_STATUS = {
    "done": ("is done", "are done"),
    "dropped": ("is dropped", "are dropped"),
    "waiting": ("waits", "wait"),
    "in_progress": ("is in progress", "are in progress"),
    "open": ("is open again", "are open again"),
}
_ADDED = ("was added", "were added")
_MADE = ("was made", "were made")
_WRITTEN = ("was written", "were written")
_CHANGED = ("changed", "changed")
_SAID = {
    "work.add": _ADDED,
    "work.create": _ADDED,
    "work.create_for": _ADDED,
    "dataset.write": _WRITTEN,
    "dataset.register": _WRITTEN,  # by a job, whose own write could not name it
    "docs.new": _MADE,
    "docs.add": _MADE,
    "docs.daily": _MADE,
    "docs.library_add": _ADDED,
    "docs.library_put": _ADDED,
    "docs.start_project": _MADE,  # it names the project
    "storage.create": _MADE,
    "pipeline.new": _MADE,  # the notebook it begins in
    "pipeline.run": ("ran", "ran"),
}


@dataclass(frozen=True)
class Move:
    """A time an initiative moved: when, what happened in words, and the run it was (None: a
    link, `link_id`)."""

    at: str
    what: str
    run_id: str | None = None
    link_id: str | None = None

    @property
    def order(self) -> tuple[str, str]:
        """By its time, and of two in one moment by the id of its run or link."""
        return self.at, own_part(self.run_id or self.link_id or "")


def moves(
    context: HandlerContext, tasks: Tasks, gathered: Mapping[str, Gathered], limit: int = 1
) -> tuple[dict[str, list[Move]], tuple[Issue, ...]]:
    """The last moves of each initiative (by its id, as `gather` has them), the newest first.
    One whose runs history no longer has, and nothing is linked to, moved when it was made. Where
    a level's run history can't be read, a warning says so, and what is left are the links."""
    parts = tasks.parts({one.id for each in gathered.values() for one in each.of(TASK)})
    groups = {
        ref: list(dict.fromkeys((
            ref,
            *(one.id for one in each.things if not is_run(one.id)),
            *(part for one in each.of(TASK) for part in parts.get(one.id, ())),
        )))
        for ref, each in gathered.items()
    }  # fmt: skip
    said = context.dispatch(
        "runs.touching", artifacts=groups, leave_out=UPKEEP, asked_for=list(ASKED_FOR),
        tell=list(_TELL), limit=limit,
    )  # fmt: skip
    runs = {group["key"]: group["runs"] for group in said.report["groups"]}
    names = tasks.titles(
        {part for its in parts.values() for part in its}
        & {id_ for its in runs.values() for run in its for id_ in run["artifacts"]}
    )
    subtasks = {id_: _name(TASK, name) for id_, name in names.items()}
    found = {}
    for ref, each in gathered.items():
        its = subtasks | {one.id: _name(one.type, one.name) for one in each.things}
        all_ = [
            *(Move(run["at"], _of_run(ref, run, its), run["run_id"]) for run in runs[ref]),
            *_linked(one for one in each.things if not _made_by(runs[ref], one)),
        ]
        made = Move(stamp(made_at(own_part(ref))), "Made")
        found[ref] = sorted(all_, key=lambda move: move.order, reverse=True)[:limit] or [made]
    return found, said.warnings


def _made_by(runs: Iterable[Mapping[str, Any]], thing: Thing) -> bool:
    """Whether one of the runs linked the thing as it made it: a new task of an initiative, or a
    repeating task's next one. The run says so already. One that began and ended in one moment may
    have been there before a link of that moment: only work's own surely link what they make."""
    return any(
        thing.id in run["artifacts"]
        and run["started_at"] <= thing.since <= run["at"]
        and (run["started_at"] < run["at"] or run["operation"].startswith("work."))
        for run in runs
    )


def _linked(things: Iterable[Thing]) -> Iterator[Move]:
    """That things belong to it now: those linked in one change are one move."""
    together: dict[str, list[Thing]] = {}
    for thing in things:
        together.setdefault(thing.since, []).append(thing)
    for at, each in together.items():
        last = max(one.link_id for one in each)
        runs = [one for one in each if one.type == "run"]
        if len(runs) == len(each):
            what = "A run belongs" if len(each) == 1 else f"{len(each)} runs belong"
            yield Move(at, f"{what} to it now", link_id=last)
        else:
            names = [_name(one.type, one.name) for one in each if one.type != "run"]
            what = _with(names, ("belongs to it now", "belong to it now"), len(runs))
            yield Move(at, what, link_id=last)


def _of_run(initiative: str, run: Mapping[str, Any], its: Mapping[str, str]) -> str:
    """What a run did, in a few words; `its`: the names of what it did it to."""
    operation, report = run["operation"], run["report"]
    if initiative in run["artifacts"]:
        if operation == "work.initiative_create":
            return "Made"
        if operation == "work.initiative_set_status":
            return f"Set to {report['status']}"
        return "Its goal or its dates changed"
    things = [its.get(id_, "A subtask") for id_ in run["artifacts"]]  # one that lost its title
    if operation == "work.set_status":
        said = _STATUS.get(str(report["status"]), _CHANGED)
    elif run["status"] == "failed" or report["failed"]:
        said = (f"failed ({operation})",) * 2
    else:
        said = _SAID.get(operation, _CHANGED)
    return _with(things, said)


def _with(things: Sequence[str], said: tuple[str, str], more: int = 0) -> str:
    """The things, by their names, and what is said of them. Those of one name are one: a
    repeating task and the next of it."""
    names = list(dict.fromkeys(things))
    more += len(names) - 1
    if not more:
        return f"{names[0]} {said[0]}"
    return f"{names[0]} and {more} more {said[1]}"


def _name(type_: str, name: str) -> str:
    return f"\u201c{own_part(name)}\u201d" if type_ == TASK else name


@dataclass(frozen=True)
class Quiet:
    """How long nothing moved: in whole days of the owner's, and whether that is long."""

    days: int
    long: bool


def quiet(at: str, status: str) -> Quiet:
    days = max((clock.today() - clock.day_of(at)).days, 0)
    return Quiet(days, status == "active" and days >= QUIET_DAYS)
