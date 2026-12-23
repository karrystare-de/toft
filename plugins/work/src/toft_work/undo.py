"""`work.undo`: take back one of the owner's last changes to tasks, and nothing else.

Each change (`work.create`, `set_status`, `update`) keeps what it replaced in the level's catalog
under its run's id (`changing`): the columns it set, the titles it gave, and the tasks it made.
Undo holds that against what is there now, in one transaction, and puts it back: CHANGED_SINCE,
with nothing changed, when a later change set the same thing, or when anything at all was done to
a task it made: here, or by another door, which artifacts is asked for (`Tasks.marks`). So undoing
a repeating task's `done` takes the next one away again, and nothing of the owner's with it.

The last `CHANGES_KEPT` are kept, each once and for an hour: what one replaced may be a secret
typed by mistake. The next change erases those whose hour is over. A change another module's
operation asked for is that module's to take back."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkChange
from toft_work.catalog import CHANGES_KEPT, ChangeRow, Journal, Left, WorkCatalog
from toft_work.halfway import Making, settle
from toft_work.params import UndoParams
from toft_work.tasks import refuse_archived, refuse_parent


@contextmanager
def changing(
    catalog: WorkCatalog, request: Request[Any], making: Making | None = None
) -> Iterator[Journal]:
    """One transaction of `request`'s, with what it replaces kept for undo when the owner made
    the call; what it was `making` is made with it. Dispatch nothing in it: it holds the catalog's
    lock."""
    now = clock.now()
    with catalog.transaction():
        erased = catalog.forget_changes()
        catalog.journal = journal = Journal()
        try:
            yield journal
        finally:
            catalog.journal = None
        if making is not None:
            making.end(catalog)
        if journal and request.caller is None:
            catalog.keep_change(request.run_id, request.operation, stamp(now), journal)
    if erased:
        catalog.empty_log()


def undo_id(journal: Journal, request: Request[Any]) -> dict[str, str]:
    """What a change's report says of undoing it: the run `work.undo` takes, if it is kept."""
    return {"undo": request.run_id} if journal and request.caller is None else {}


class Undo(WorkChange):
    """Undo one of your last changes to tasks: a status, a date, a title, or a new task.

    It takes back that change only, and is refused once a later one changed the same thing. A
    repeating task's next one, made when it was done, goes with it."""

    name = "work.undo"
    params_cls = UndoParams
    history_keys = ("undone", "run_id")

    def on_handle(self, request: Request[UndoParams]) -> Outcome:
        tasks, run_id = self.tasks, request.params.run_id.strip().upper()
        with tasks.to_write() as catalog:
            before = kept_change(catalog, run_id).journal
            titles = before.titles
            # another catalog's: read before this one is locked
            held = tasks.about({*before.rows, *titles})
            for one in held.values():
                refuse_archived(one)
            if any(held.get(i, {}).get("name") != now for i, (_, now) in titles.items()):
                raise changed_since("its title was changed again")
            marks = tasks.marks(before.made)
            with catalog.transaction():
                kept = kept_change(catalog, run_id)
                what = kept.journal
                take_back(catalog, what, marks)
                catalog.drop_change(run_id)
                left = Left(
                    gone=list(what.made), titles={i: [now, was] for i, (was, now) in titles.items()}
                )
                if left:
                    catalog.begin(request.run_id, stamp(clock.now()), left, back=True)
        # someone may have renamed one just now: theirs stays, which is said
        warnings = settle(tasks, request.run_id, left) if left else ()
        back = list(dict.fromkeys((*what.rows, *what.titles)))
        warnings += tasks.tell(back)
        report = {"undone": kept.operation, "run_id": kept.run_id, "tasks": back,
                  "removed": list(what.made)}  # fmt: skip
        return Outcome(report=report, warnings=warnings, artifacts=tuple(back))


def kept_change(catalog: WorkCatalog, run_id: str) -> ChangeRow:
    kept = catalog.kept_change(run_id)
    if kept is None:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "CHANGE_NOT_FOUND",
            "no change to undo by that run here",
            f"The last {CHANGES_KEPT} changes made to tasks can be undone, each once and for an "
            "hour. A link's or a tag's is undone with toft artifacts undo RUN_ID.",
        )
    return kept


def take_back(catalog: WorkCatalog, what: Journal, marks: Mapping[str, Any]) -> None:
    """Put back what a change replaced; CHANGED_SINCE when a task isn't as the change left it, or
    one that it made has other `marks` than it had then."""
    rows = catalog.tasks({*what.rows, *what.made})
    for id_, mark in what.made.items():
        row = rows.get(id_)
        if row is None:
            raise changed_since("the task it made is gone")
        others = [sub for sub in catalog.subtasks(id_) if sub.id not in what.made]
        if row.edit != 1 or others or marks.get(id_) != mark:
            raise worked_on(row.parent_id if row.parent_id in what.made else id_)
    for id_, columns in what.rows.items():
        if (row := rows.get(id_)) is None:
            raise changed_since("the task is gone")
        if (parent := columns.get("parent_id", [None])[0]) is not None:
            try:
                refuse_parent(catalog, parent, id_)
            except HandlerError:
                raise changed_since("the tasks were moved again") from None
        for column, (_, after) in columns.items():
            if getattr(row, column) != after:
                raise changed_since(f"its {column.removesuffix('_id').replace('_', ' ')} was "
                                    "changed again")  # fmt: skip
        catalog.change(row, **{column: before for column, (before, _) in columns.items()})
    catalog.delete(what.made)


def worked_on(id_: str) -> HandlerError:
    """CHANGED_SINCE for a change that made task `id_`: what was done to it since would go too."""
    exc = changed_since("the task it made was changed since")
    exc.hint = (
        "Undo would take the task away with what you did to it, so nothing was changed. If it "
        f"is not to be done: toft work set-status dropped {id_}"
    )
    return exc


def changed_since(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CHANGED_SINCE",
        f"it can't be undone any more: {why}",
        "Undo takes back one change and no later one, so nothing was changed. Change it as you "
        "want it now.",
    )
