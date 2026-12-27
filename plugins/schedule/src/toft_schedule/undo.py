"""`schedule.undo`: take back one of the owner's last changes to the schedule, and nothing else.

Each change (`schedule.create`, `update`, `remove`, `put_back`, `import`) keeps what it replaced in
the level's catalog under its run's id (`changing`): the columns it set, the changed days it wrote,
the titles it gave, the links it changed, what it removed, and what it made. Undo holds that
against what is there now, in one transaction, and puts it back: CHANGED_SINCE, with nothing
changed, when a later change set the same thing, or when anything at all was done to what it made:
here, or by another door, which artifacts is asked for (`Entries.marks`). A change of when a series
is undone only while its changed days are as that change left them: they are known by their dates in
the series, which it may have moved.

What an undo puts back has the `edit` it had before that change too, so the change before it finds
the entry as it left it, and can be undone next: down to the one that made it.

How long a change is kept, and how many, is the core's (`toft.core.undo_store`). A change another
module's operation asked for is that module's to take back, so none is kept of it.
`schedule.undoable` says which there are, for the page of a run and for Ctrl+Z in the console."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import AbstractContextManager
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.undo_store import changed_since
from toft.dispatch import Outcome, Request
from toft_schedule import clock
from toft_schedule.base import ScheduleChange, ScheduleRead
from toft_schedule.catalog import (
    WHEN,
    DayRow,
    EntryRow,
    Journal,
    Left,
    NotesRow,
    ScheduleCatalog,
)
from toft_schedule.entries import Entries, refuse_removed
from toft_schedule.halfway import Making, end_undo
from toft_schedule.params import UndoParams


def is_owners(request: Request[Any]) -> bool:
    """Whether the owner made the call, and no other module for one of its own operations."""
    return request.caller is None


def changing(
    catalog: ScheduleCatalog, request: Request[Any], making: Making | None = None
) -> AbstractContextManager[Journal]:
    """One transaction of `request`'s, with what it replaces kept for undo when the owner made
    the call; what it was `making` is made with it. Dispatch nothing in it: it holds the catalog's
    lock."""
    run_id = request.run_id if is_owners(request) else None
    return catalog.changing(run_id, request.operation, making)


def undo_id(journal: Journal, request: Request[Any]) -> dict[str, str]:
    """What a change's report says of undoing it: the run `schedule.undo` takes, if it is kept."""
    return {"undo": request.run_id} if journal and is_owners(request) else {}


class Undo(ScheduleChange):
    """Undo one of your last changes to the schedule.

    It may be a time, a title, a rule, a day that was changed or removed, a new entry or a whole
    calendar file. It takes back that change only, and is refused once a later one changed the same
    thing."""

    name = "schedule.undo"
    params_cls = UndoParams
    history_keys = ("undone", "run_id", "removed")

    def on_handle(self, request: Request[UndoParams]) -> Outcome:
        its, run_id = self.entries, request.params.run_id.strip().upper()
        with its.to_write() as catalog:
            before = catalog.change_to_undo(run_id).journal
            marks = seen_beside(its, catalog, before)
            with catalog.transaction():
                kept = catalog.change_to_undo(run_id)
                what = kept.journal
                take_back(catalog, what, marks, request.run_id)
                catalog.drop_change(run_id)
                left = Left(
                    gone=list(what.made), at=what.at, links=what.links,
                    titles={id_: [now, was] for id_, (was, now) in what.titles.items()},
                    stages={id_: [now, was] for id_, (was, now) in what.stages.items()},
                )  # fmt: skip
                if left:
                    catalog.begin(request.run_id, stamp(clock.now()), left, back=True)
        # someone may have renamed one just now: theirs stays, which is said
        warnings = end_undo(its, request.run_id, left) if left else ()
        told = [id_ for id_ in what.changed if id_ not in what.stages]
        warnings += its.tell(told, request.run_id, what.at)
        report = {"undone": kept.operation, "run_id": kept.run_id, "entries": what.changed,
                  "removed": len(what.made)}  # fmt: skip
        return Outcome(report=report, warnings=warnings, artifacts=tuple(what.changed))


class Undoable(ScheduleRead):
    """The changes that `schedule.undo` can still take back, the newest first (screens only).

    Each names the entry that it changed first, or made."""

    name = "schedule.undoable"
    params_cls = Params
    hidden = True

    def on_handle(self, request: Request[Params]) -> Outcome:
        catalog = self.entries.catalog()
        if catalog is None:
            return Outcome(report={"changes": []})
        with catalog:
            kept = catalog.kept_changes()
        lines = [one.told((*one.journal.changed, *one.journal.made)) for one in kept]
        return Outcome(report={"changes": lines})


def seen_beside(its: Entries, catalog: ScheduleCatalog, what: Journal) -> dict[str, dict[str, Any]]:
    """What a change is held against that is in the artifacts' catalog, which is read before this
    one is locked: refused when an entry was renamed, removed or brought back since. The marks of
    what it made."""
    for id_, one in its.about(what.changed).items():
        if id_ in what.stages:
            if one["status"] != what.stages[id_][1]:
                raise changed_since("the entry was brought back already")
            continue
        refuse_removed(one)
        if id_ in what.titles and one["name"] != what.titles[id_][1]:
            raise changed_since("its title was changed again")
    return its.marks(what.made)


def as_left(
    catalog: ScheduleCatalog, what: Journal, marks: Mapping[str, Any]
) -> tuple[dict[str, EntryRow], dict[str, list[DayRow]]]:
    """The entries that a change made or changed, and their changed days; CHANGED_SINCE when one
    isn't as the change left it, or one that it made has other `marks` than it had then."""
    ids = (*what.changed, *what.made)
    rows, days = catalog.entries(ids), catalog.days(ids)
    for id_, mark in what.made.items():
        if id_ not in rows:
            raise changed_since("what it made is gone")
        if rows[id_].edit != what.edits[id_][1] or marks.get(id_) != mark:
            raise _worked_on(id_)
    for id_ in what.changed:
        if id_ not in rows:
            raise changed_since("what it changed is gone")
    for id_, columns in what.rows.items():
        for column, (_, after) in columns.items():
            if getattr(rows[id_], column) != after:
                said = {
                    "start": "its time",
                    "zone": "its time",
                    "fold": "its time",
                    "free": "whether it takes time",
                    "last": "its rule",
                    "repeat": "its rule",
                }
                raise changed_since(f"{said.get(column, f'its {column}')} was changed again")
    for id_, each in what.days.items():
        now = {day.day: day.own for day in days[id_]}
        left = {day: after for day, (_, after) in each.items()}
        if any(now.get(day) != after for day, after in left.items()):
            raise changed_since("the same day of it was changed again")
        if WHEN & what.rows.get(id_, {}).keys() and now != {
            d: own for d, own in left.items() if own
        }:
            raise changed_since("a day of it was changed by itself")
    return rows, days


def take_back(
    catalog: ScheduleCatalog, what: Journal, marks: Mapping[str, Any], run_id: str
) -> None:
    """Put back what a change replaced; CHANGED_SINCE when anything isn't `as_left`."""
    rows, days = as_left(catalog, what, marks)
    for id_, row in rows.items():
        if id_ in what.made:
            continue
        before, after = what.edits.get(id_, [row.edit, row.edit])
        # as it was before the change, unless something else of it was changed since
        edit = before if row.edit == after else run_id
        columns = what.rows.get(id_, {})
        catalog.mark(row, edit, **{name: was for name, (was, _) in columns.items()})
        if each := what.days.get(id_):
            now = [day for day in days[id_] if day.day in each]
            put = [DayRow(entry=id_, day=day, **was) for day, (was, _) in each.items()
                   if was is not None]  # fmt: skip
            catalog.set_days(row, edit, now, put)
    for id_, moves in what.notes.items():
        catalog.move_notes(id_, back_again(catalog.notes([id_]), moves))
    catalog.delete(what.made)


def back_again(notes: Iterable[NotesRow], moves: Mapping[str, list[str]]) -> dict[str, list[str]]:
    """The dates that `moves` gave to a day's notes, taken back, of those that still have it."""
    at = {one.document: one.day for one in notes}
    return {document: [now, was] for document, (was, now) in moves.items()
            if at.get(document) == now}  # fmt: skip


def _worked_on(id_: str) -> HandlerError:
    """CHANGED_SINCE for a change that made an entry: what was done to it since would go too."""
    exc = changed_since("the entry it made was changed since")
    exc.hint = (
        "Undo would take the entry away with what you did to it, so nothing was changed. If it is "
        f"not to be there: toft schedule remove {id_} --every"
    )
    return exc


HANDLERS = (Undo, Undoable)
