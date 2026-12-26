"""`work.undo`: take back one of the owner's last changes to tasks or initiatives, and nothing
else.

Each change (`work.create`, `set_status`, `update`, and the initiatives' own) keeps what it
replaced in the level's catalog under its run's id (`changing`): the columns it set, the titles it
gave, the links it changed, and what it made. Undo holds that against what is there now, in one
transaction, and puts it back: CHANGED_SINCE,
with nothing changed, when a later change set the same thing, or when anything at all was done to
what it made: here, or by another door, which artifacts is asked for (`Titled.marks`). So undoing
a repeating task's `done` takes the next one away again, and nothing of the owner's with it. What
an undo puts back is as the change before that one left it (`WorkCatalog.same_again`), so several
changes of one task are undone one after the other, down to the one that made it.

The last `CHANGES_KEPT` are kept, each once and for an hour: what one replaced may be a secret
typed by mistake. The next change erases those whose hour is over. A change another module's
operation asked for is that module's to take back, by the run it named (`toft_work.many`); what the
Inbox or Today asks for is the owner's own (`is_owners`).
`work.undoable` says which there are, for the page of a run and for Ctrl+Z in the console."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkChange, WorkRead
from toft_work.belonging import initiative_in
from toft_work.catalog import (
    CHANGES_KEPT,
    ChangeRow,
    InitiativeRow,
    Journal,
    Left,
    Row,
    TaskRow,
    WorkCatalog,
)
from toft_work.halfway import Making, settle
from toft_work.initiative_params import INITIATIVE
from toft_work.params import RefusedParams, UndoParams
from toft_work.tasks import refuse_parent
from toft_work.titled import Titled, refuse_archived

INBOX, DAY = "inbox", "day"


def is_owners(request: Request[Any]) -> bool:
    """Whether the owner made the call: by itself, or in the Inbox or on Today, whose operations
    make several of them for one act of the owner's and take each back here, by its own run
    (`toft_inbox.undo`, `toft_day.ticking`)."""
    return request.caller in (None, INBOX, DAY)


@contextmanager
def changing(
    catalog: WorkCatalog,
    request: Request[Any],
    making: Making | None = None,
    *,
    kept_as: str | None = None,
) -> Iterator[Journal]:
    """One transaction of `request`'s, with what it replaces kept for undo when the owner made
    the call, or as the change of the run `kept_as`; what it was `making` is made with it. Dispatch
    nothing in it: it holds the catalog's lock."""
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
        run = request.run_id if is_owners(request) else kept_as
        if journal and run is not None:
            catalog.keep_change(run, request.operation, stamp(now), journal)
    if erased:
        catalog.empty_log()


def undo_id(journal: Journal, request: Request[Any]) -> dict[str, str]:
    """What a change's report says of undoing it: the run `work.undo` takes, if it is kept."""
    return {"undo": request.run_id} if journal and is_owners(request) else {}


class Undo(WorkChange):
    """Undo one of your last changes to tasks and initiatives.

    It may be a status, a date, a title, what was linked to an initiative, or a new one. It takes
    back that change only, and is refused once a later one changed the same thing. A repeating
    task's next one, made when it was done, goes with it."""

    name = "work.undo"
    params_cls = UndoParams
    history_keys = ("undone", "run_id")

    def on_handle(self, request: Request[UndoParams]) -> Outcome:
        tasks, run_id = self.tasks, request.params.run_id.strip().upper()
        with tasks.to_write() as catalog:
            before = kept_change(catalog, run_id).journal
            marks = seen_beside(self, catalog, before)
            if any(before.links.values()):  # its only change, and all of it in the other catalog
                self.put_links_back(before.links)
            with catalog.transaction():
                kept = kept_change(catalog, run_id)
                what = kept.journal
                ids = (*what.rows, *what.titles, *what.made)
                kind = self.initiatives if catalog.rows(InitiativeRow, ids) else tasks
                take_back(catalog, what, marks)
                catalog.drop_change(run_id)
                titles = {id_: [now, was] for id_, (was, now) in what.titles.items()}
                left = Left(gone=list(what.made), titles=titles, at=what.at, of=kind.TYPE)
                if left:
                    catalog.begin(request.run_id, stamp(clock.now()), left, back=True)
        back = list(dict.fromkeys((*what.rows, *what.titles)))
        with tasks.to_write() as catalog:
            initiatives = list(catalog.rows(InitiativeRow, back))
        # someone may have renamed one just now: theirs stays, which is said
        warnings = settle(kind, request.run_id, left) if left else ()
        warnings += tasks.tell(back, request.run_id, what.at)
        report = {"undone": kept.operation, "run_id": kept.run_id,
                  "tasks": [id_ for id_ in back if id_ not in initiatives],
                  "initiatives": initiatives, "removed": list(what.made)}  # fmt: skip
        return Outcome(report=report, warnings=warnings, artifacts=tuple(back))

    def put_links_back(self, links: Mapping[str, Any]) -> None:
        try:
            self.context.dispatch(
                "artifacts.relink", drop=[link["id"] for link in links["added"]],
                restore=links["dropped"], unsort=links["sorted"],
            )  # fmt: skip
        except HandlerError as exc:
            if exc.code == "LINK_GONE":
                raise changed_since("a link that it made is gone") from exc
            raise


class UndoRefused(WorkRead):
    """Which of some changes `work.undo` would refuse now, and why (modules only).

    For a module that takes back several in one act of the owner's, and nothing when one can't be:
    `toft_inbox.undo`. The comparison is the undo's own (`seen_beside`, `as_left`), but for a parent
    that a task was moved from, which is seen as it is put back."""

    name = "work.undo_refused"
    params_cls = RefusedParams
    hidden = True

    def on_handle(self, request: Request[RefusedParams]) -> Outcome:
        but, refused = set(request.params.but), []
        catalog = self.tasks.catalog()
        for run_id in request.params.run_ids:
            try:
                if catalog is None:
                    raise no_change()
                what = kept_change(catalog, run_id).journal
                as_left(catalog, what, seen_beside(self, catalog, what, but))
            except HandlerError as exc:
                refused.append({"run_id": run_id, "code": exc.code, "why": exc.message})
        if catalog is not None:
            catalog.close()
        return Outcome(report={"refused": refused})


class Undoable(WorkRead):
    """The changes that `work.undo` can still take back, the newest first (screens only).

    Each names the task or the initiative that it changed first, or made."""

    name = "work.undoable"
    params_cls = Params
    hidden = True

    def on_handle(self, request: Request[Params]) -> Outcome:
        catalog = self.tasks.catalog()
        if catalog is None:
            return Outcome(report={"changes": []})
        with catalog:
            kept = catalog.kept_changes()
        return Outcome(report={"changes": [_told(one) for one in kept]})


def _told(kept: ChangeRow) -> dict[str, str | None]:
    what = kept.journal
    return {
        "run_id": kept.run_id,
        "operation": kept.operation,
        "artifact": next(iter((*what.rows, *what.titles, *what.made)), None),
        "made_at": kept.made_at,
    }


def seen_beside(
    handler: WorkChange | WorkRead,
    catalog: WorkCatalog,
    what: Journal,
    but: Collection[str] = (),
) -> dict[str, dict[str, Any]]:
    """What a change is held against that is in the artifacts' catalog, which is read before this
    one is locked. Refused when a title or an initiative was changed since; the marks of what it
    made, without the links of `but`."""
    kinds: tuple[Titled[Any], ...] = (handler.tasks, handler.initiatives)
    for its in kinds:
        changed = catalog.rows(its.ROW, {*what.rows, *what.titles})
        refuse_retitled(its, its.about(changed), what.titles)
    if any(what.links.values()):
        refuse_links(handler.initiatives, (*what.links["added"], *what.links["dropped"]))
    marks = handler.tasks.marks(what.made)
    for mark in marks.values():
        mark["links"] = [link for link in mark["links"] if link not in but]
    return marks


def refuse_links(its: Titled[Any], links: Collection[Mapping[str, Any]]) -> None:
    """Refuse to undo a change of links when an initiative of one was put away since, or its
    making was undone: the one the things were linked to, or one they were taken out of."""
    ids = {initiative_in(link) for link in links}
    about = its.about(ids)
    if ids - about.keys():
        exc = changed_since("an initiative that a thing was taken out of is gone")
        exc.hint = (
            "To link it there would leave it in none, so nothing was changed. Take it out "
            "where it is now (toft work initiative-unlink), or link it where you want it."
        )
        raise exc
    for one in about.values():
        refuse_archived(one, its.words)


def refuse_retitled(
    its: Titled[Any], held: Mapping[str, Mapping[str, Any]], titles: Mapping[str, list[str]]
) -> None:
    """Refuse to undo a change of one that was put away since, that has another title by now, or
    whose old name another initiative has."""
    for id_, one in held.items():
        refuse_archived(one, its.words)
        if id_ not in titles:
            continue
        was, now = titles[id_]
        if one["name"] != now:
            raise changed_since(f"its {its.words.called} was changed again")
        if its.TYPE == INITIATIVE and any(
            other["id"] != id_ for other in its.find(False, name=was, exact=True)
        ):
            raise changed_since("another initiative has its old name now")


def kept_change(catalog: WorkCatalog, run_id: str) -> ChangeRow:
    kept = catalog.kept_change(run_id)
    if kept is None:
        raise no_change()
    return kept


def no_change() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no change to undo by that run here",
        f"The last {CHANGES_KEPT} changes made to tasks and initiatives can be undone, each "
        "once and for an hour. A link's or a tag's is undone with toft artifacts undo RUN_ID.",
    )


def as_left(
    catalog: WorkCatalog, what: Journal, marks: Mapping[str, Any]
) -> Mapping[str, Row | TaskRow]:
    """The tasks and initiatives that a change made or changed; CHANGED_SINCE when one isn't as the
    change left it, or one that it made has other `marks` than it had then."""
    rows = catalog.either({*what.rows, *what.made})
    if what.made.keys() - rows.keys():
        raise changed_since("what it made is gone")
    for row in changed_ones(catalog, what, rows, marks):
        raise worked_on(row, what.made)
    for id_, columns in what.rows.items():
        if (row := rows.get(id_)) is None:
            raise changed_since("what it changed is gone")
        for column, (_, after) in columns.items():
            if getattr(row, column) != after:
                raise changed_since(f"its {column.removesuffix('_id').replace('_', ' ')} was "
                                    "changed again")  # fmt: skip
    return rows


def take_back(catalog: WorkCatalog, what: Journal, marks: Mapping[str, Any]) -> None:
    """Put back what a change replaced; CHANGED_SINCE when anything isn't `as_left`."""
    rows = as_left(catalog, what, marks)
    for id_, columns in what.rows.items():
        row = rows[id_]
        if (parent := columns.get("parent_id", [None])[0]) is not None:
            try:
                refuse_parent(catalog, parent, id_)
            except HandlerError:
                raise changed_since("the tasks were moved again") from None
        catalog.change(row, **{column: before for column, (before, _) in columns.items()})
        before, after = what.edits.get(id_, (0, 0))
        if row.edit == after:  # nothing else changed it since
            catalog.same_again(id_, before, after + 1)
    catalog.delete(what.made)


def changed_ones[R: (Row, TaskRow)](
    catalog: WorkCatalog, what: Journal, rows: Mapping[str, R], marks: Mapping[str, Any]
) -> Iterator[R]:
    """Those of what a change made, each with what artifacts held on it then, to which anything
    was done since, here or by another door, and not undone; `rows` are there still, with those
    `marks`."""
    for id_, mark in what.made.items():
        row = rows.get(id_)
        if row is None:
            continue
        others = [sub for sub in catalog.subtasks(id_) if sub.id not in what.made]
        _, left = what.edits.get(id_, [0, 1])
        if row.edit != left or others or marks.get(id_) != mark:
            yield row


def worked_on(row: Row, made: Collection[str]) -> HandlerError:
    """CHANGED_SINCE for a change that made a task or an initiative: what was done to it since
    would go too."""
    if isinstance(row, TaskRow):
        noun, command = "task", "set-status"
        id_ = row.parent_id if row.parent_id in made else row.id
    else:
        noun, command, id_ = "initiative", "initiative-set-status", row.id
    exc = changed_since(f"the {noun} it made was changed since")
    exc.hint = (
        f"Undo would take the {noun} away with what you did to it, so nothing was changed. If it "
        f"is not to be done: toft work {command} dropped {id_}"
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
