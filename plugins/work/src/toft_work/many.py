"""`work.create_for`: the first tasks of something new, for the module that makes it (a project
started from a design: `docs.start_project`), all of them or none.

Each task is `part_of` the new thing, and is put with it into the initiatives that what it comes
from belongs to. They are made as one is (`toft_work.halfway`), so a call that is killed leaves
none once `work.doctor --repair` ran.

The module names what is made by a run of its own, `change`, and that is all it needs to know after
a kill: asked again by the same `change`, `work.create_for` makes none twice and says the ids of
those it made, whatever their titles are by now, and `work.undo_for` takes them back, with the links
by which the new thing itself was put into the initiatives. What is kept for that is the ids, with
what artifacts held on each: no word of the owner's, so it lasts. It is the module's alone:
`work.undo` of that run finds nothing. A module that finds a task in its way asks `work.made_for`
which run it was made for: one that nothing was done to may be what a stopped call of its left."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from toft.core.ages import stamp
from toft.core.descriptions import checked_tags
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkChange, WorkRead
from toft_work.belonging import link_of
from toft_work.catalog import CREATE_FOR, PRIORITIES, Journal, Left, TaskRow
from toft_work.changes import checked_description
from toft_work.halfway import Making, end_stopped, end_undo
from toft_work.params import AT_ONCE, invalid
from toft_work.undo import changed_ones, changing, marks_but, worked_on

GIVEN = {"title", "description", "due", "priority", "tags"}


@dataclass(frozen=True, kw_only=True)
class CreateForParams(Params):
    thing: str = field(metadata={"help": "The id of the new thing the tasks are part of."})
    change: str = field(metadata={"help": "The run they are made for: work.undo_for takes it."})
    tasks: list[dict[str, str]] = field(
        metadata={
            "help": "Each task's title; and its description, its `due` day (2026-12-18), its "
            "priority and its tags (comma-separated), if it has them.",
            "unrecorded": True,
        }
    )
    initiatives: list[str] = field(
        default_factory=list,
        metadata={"help": "The ids of the initiatives the thing and its tasks belong to."},
    )
    dry_run: bool = field(default=False, metadata={"help": "Only say whether they would be made."})


@dataclass(frozen=True)
class New:
    """A task that is asked for, checked."""

    title: str
    description: str
    due: str | None
    priority: str
    tags: str

    def row(self, id_: str) -> TaskRow:
        return TaskRow(id=id_, description=self.description, due=self.due, priority=self.priority)


class CreateFor(WorkChange):
    """Make the first tasks of a new thing, all of them or none, once (modules only)."""

    name = CREATE_FOR
    params_cls = CreateForParams
    hidden = True
    child_only = True
    history_keys = ("thing", "made", "dry_run")

    def on_handle(self, request: Request[CreateForParams]) -> Outcome:
        p, tasks = request.params, self.tasks
        if not p.dry_run and (made := self.made_before(p)) is not None:
            return made
        if len(p.tasks) > AT_ONCE:
            raise invalid(
                f"`tasks` holds more than {AT_ONCE}", "Leave some out, and add them after."
            )
        rows = [self.checked(at, one, len(p.tasks)) for at, one in enumerate(p.tasks, 1)]
        within = [self.initiatives.to_change(one, self.name) for one in p.initiatives]
        report: dict[str, Any] = {
            "thing": p.thing, "made": len(rows), "tasks": [], "dry_run": p.dry_run,
        }  # fmt: skip
        if p.dry_run:
            return Outcome(report=report)
        making = Making(tasks, request.run_id)
        own = [link_of(one.id, p.thing) for one in within]  # the tasks' go with their artifacts
        links = making.to_relink(add=own) if own else {}
        try:
            making.begin((one.title for one in rows), change=p.change, linking=links)
            new = [one.row(making.one(one.title, one.tags)) for one in rows]
            ids = [row.id for row in new]
            add = [{"source": id_, "type": "part_of", "target": p.thing} for id_ in ids]
            add += own + [link_of(one.id, id_) for one in within for id_ in ids]
            if add:
                making.relink(add=add)
            marks = tasks.marks(ids)
            with (
                tasks.to_write() as catalog,
                changing(catalog, request, making, kept_as=p.change) as journal,
            ):
                for row in new:
                    catalog.add(row)
                journal.made = {id_: marks.get(id_) for id_ in ids}  # in their order
                its = [one for one in making.links.get("added", []) if one["source_id"] == p.thing]
                journal.links = {"added": its, "dropped": []}
        except BaseException:
            making.take_back()
            raise
        report["tasks"] = [{"id": id_} for id_ in ids]
        return Outcome(report=report, artifacts=tuple(ids))

    def made_before(self, p: CreateForParams) -> Outcome | None:
        """What an earlier call made for this `change`. What one began and did not end goes."""
        end_stopped(self.tasks, p.change)
        with self.tasks.to_write() as catalog:
            before = catalog.made_for(p.change)
        if before is None:
            return None
        report = {"thing": p.thing, "made": 0, "tasks": [{"id": id_} for id_ in before.made]}
        return Outcome(report=report | {"dry_run": False}, artifacts=tuple(before.made))

    def checked(self, at: int, one: dict[str, str], many: int) -> New:
        """What a task is to be, refused as that of one task is, with which it is."""
        try:
            if not one.keys() <= GIVEN or "title" not in one:
                raise invalid(
                    "a task is a title; it may have a description, a day, a priority and tags",
                    'Pass {"title": ..., "description": ..., "due": "2026-12-18", '
                    '"priority": "high", "tags": "oracle,urgent"}.',
                )
            return New(
                title=self.tasks.new_title(one["title"], self.name),
                description=checked_description(self.tasks, one.get("description", "")),
                due=_day(one["due"]) if one.get("due") else None,
                priority=_priority(one.get("priority") or "normal"),
                tags=",".join(checked_tags([one["tags"]])) if one.get("tags") else "",
            )
        except HandlerError as exc:
            if many > 1:
                exc.message = f"task {at} of {many}: {exc.message}"
            raise


def _day(text: str) -> str:
    """A day as its module read it: `fri` is what the owner typed, and read there."""
    try:
        return str(date.fromisoformat(text))
    except ValueError:
        raise invalid("`due` is no day", "Pass it as 2026-12-18.") from None


def _priority(text: str) -> str:
    if text not in PRIORITIES:
        raise invalid(
            "`priority` is not one that a task can have", f"Pass one of {', '.join(PRIORITIES)}."
        )
    return text


@dataclass(frozen=True, kw_only=True)
class UndoForParams(Params):
    change: str = field(metadata={"help": "The run they were made for."})
    leave_changed: bool = field(
        default=False,
        metadata={"help": "Leave those that were changed since; else one of them refuses all."},
    )
    but: list[str] = field(
        default_factory=list,
        metadata={"help": "Links that whoever asks made since, each by its id: no change of it."},
    )
    dry_run: bool = field(default=False, metadata={"help": "Only say what would go."})


class UndoFor(WorkChange):
    """Take back the tasks that were made for another module's run, once (modules only).

    Its new thing leaves the initiatives that it was put into with them. CHANGED_SINCE, with nothing
    changed, when anything was done to one of the tasks since."""

    name = "work.undo_for"
    params_cls = UndoForParams
    hidden = True
    child_only = True
    history_keys = ("change", "removed", "stay", "dry_run")

    def on_handle(self, request: Request[UndoForParams]) -> Outcome:
        p, tasks = request.params, self.tasks
        if not p.dry_run:
            end_stopped(tasks, p.change)
        with tasks.to_write() as catalog:
            what = catalog.made_for(p.change) or Journal()
        made = what.made
        marks = marks_but(tasks, made, p.but)  # another catalog's: not under this lock
        with tasks.to_write() as catalog, catalog.transaction():
            there = catalog.tasks(made)
            what = catalog.made_for(p.change) or what
            stay = [row.id for row in changed_ones(catalog, what, there, marks)]
            if stay and not p.leave_changed:
                raise worked_on(there[stay[0]], made)
            # `change`: a call after this one ends it, if this one is killed
            gone = [id_ for id_ in there if id_ not in stay]
            left = Left(gone=gone, links=what.links, change=p.change)
            if what and not p.dry_run:
                catalog.delete(left.gone)
                catalog.drop_change(p.change)
                catalog.begin(request.run_id, stamp(clock.now()), left, back=True)
        removed = [id_ for id_ in made if id_ in gone]
        report = {"change": p.change, "removed": removed, "stay": stay, "dry_run": p.dry_run}
        if not what or p.dry_run:
            return Outcome(report=report)
        # a link of the thing's that its owner took away since is no fault
        return Outcome(report=report, warnings=end_undo(tasks, request.run_id, left, again=True))


@dataclass(frozen=True, kw_only=True)
class MadeForParams(Params):
    task: str = field(metadata={"help": "The task's id."})


class MadeFor(WorkRead):
    """For which run of another module a task was made, while nothing was done to it (modules only).

    None when it was made in another way, or was changed since: then it is its owner's."""

    name = "work.made_for"
    params_cls = MadeForParams
    hidden = True
    child_only = True

    def on_handle(self, request: Request[MadeForParams]) -> Outcome:
        id_, tasks = request.params.task, self.tasks
        report: dict[str, Any] = {"task": id_, "change": None}
        catalog = tasks.catalog()
        if catalog is None:
            return Outcome(report=report)
        with catalog:
            all_ = catalog.changes("operation = ?", (CREATE_FOR,))
            its = next((one for one in all_ if id_ in one.journal.made), None)
        if its is None:
            return Outcome(report=report)
        marks = tasks.marks([id_])  # another catalog's: not while this one is read
        what = replace(its.journal, made={id_: its.journal.made[id_]})
        with tasks.to_write() as catalog:
            there = catalog.tasks([id_])
            if there and not any(changed_ones(catalog, what, there, marks)):
                report["change"] = its.run_id
        return Outcome(report=report)
