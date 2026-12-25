"""How a project is started from a design (`docs.start_project`), step by step, in four catalogs:

1. the project (`storage.create`);
2. its link to the design, `implements`;
3. the design's stage, `building`, unless it stands further or the owner keeps it;
4. the tasks (`work.create_for`): all of them, with their links, or none;
5. the project's context package (`storage.context`). It can be written at any time, so when it
   can't be now, that is a warning.

No transaction covers them, so the docs catalog says first what is to be made (`starts_catalog`),
and after each step how far it is. So nothing is left halfway for good:

- **a step that fails, or Ctrl-C,** takes back what was made, the last thing first, and the project
  goes to the trash: the design's stage and links are as before, and there is no task;
- **a kill** leaves the record. Each step finds what it made before, so the same call goes on from
  there, and so does `docs.doctor --repair`. What was being taken back is taken back whole;
- **Undo** takes a start back in the same way, for an hour, while its tasks and the design's stage
  are as it left them."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field, replace
from datetime import timedelta
from functools import partial
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft_docs import clock
from toft_docs.catalog import DocsCatalog
from toft_docs.documents import MAKING_S, Document, Documents, trashed_error
from toft_docs.kinds import STAGE
from toft_docs.starts_catalog import Plan, StartRow
from toft_docs.titles import set_stage

# what a design of a template is built as; the owner says it for any other (a decision record)
BUILT_AS = {
    "system": "component",
    "data pipeline": "component",
    "api": "component",
    "data model": "library",
}
IMPLEMENTS = "implements"
CHANGED_SINCE = "CHANGED_SINCE"  # work's word too, on its tasks
SECOND = len("2026-12-24T09:30:00")
BUILDING = "building"
QUESTIONS_OPEN = "QUESTIONS_OPEN"  # what a move ahead warns of, and what are tasks by then
TAKEN = ("SCOPE_EXISTS", "SCOPE_NESTED")


def is_stopped(row: StartRow) -> bool:
    """Whether the run that was at it was killed: no step of one takes so long."""
    return row.held_at < stamp(clock.now() - timedelta(seconds=MAKING_S))


def stopped_at(catalog: DocsCatalog, id_: str) -> str | None:
    """The name of the project whose start from the design `id_` stopped halfway."""
    row = catalog.open_start(id_)
    return row.plan.name if row is not None and is_stopped(row) else None


def running() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "START_RUNNING",
        "a project is being started from this design already",
        "Wait for that to end, then see the design: toft docs design-show. If it was stopped, "
        "the same call goes on with it after a minute.",
    )


@dataclass
class Starting:
    """A start that the run `by` is at."""

    documents: Documents
    row: StartRow
    by: str
    resumed: bool = False
    task_ids: list[str] = field(default_factory=list)  # of the plan's tasks, in their order
    nothing_made: bool = False  # someone else has the name just now: what has it is theirs

    @property
    def plan(self) -> Plan:
        return self.row.plan

    def hold(self, state: str = "making", **found: Any) -> None:
        """Say how far it is, which every step begins and ends with. START_TAKEN_OVER when another
        run took this one for a killed one: that one goes on, and this one does nothing more."""
        plan = replace(self.plan, **found)
        with self.documents.to_write() as catalog, catalog.transaction():
            mine = catalog.hold_start(self.row.run_id, self.by, stamp(clock.now()), state, plan)
        if not mine:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "START_TAKEN_OVER",
                "it took so long that another call took this one for stopped, and went on with it",
                f"See what there is: toft storage list, and toft docs design-show "
                f"{self.row.document_id}",
            )
        self.row = replace(self.row, state=state, plan=plan)

    def finish(self) -> tuple[Issue, ...]:
        """Make what is not made yet; the warnings. What fails takes all of it back."""
        try:
            warnings = self.project()
            self.link()
            warnings += self.move()
            self.tasks()
            warnings += self.package()
            self.hold("made")
        except HandlerError as exc:
            if exc.code != "START_TAKEN_OVER":
                self.back_after(exc)
            raise
        except BaseException:
            with contextlib.suppress(HandlerError):  # the doctor ends it
                self.take_back()
            raise
        return warnings

    def back_after(self, error: HandlerError) -> None:
        try:
            self.take_back()
        except HandlerError:
            error.hint = (
                f"{error.hint or ''} What it had made could not all be taken back: "
                f"{self.documents.repair} does the rest."
            ).lstrip()

    # -- the steps -----------------------------------------------------------------------------

    def project(self) -> tuple[Issue, ...]:
        if self.plan.project_id is not None:
            return ()
        id_, warnings = self.made_before() if self.resumed else None, ()
        if id_ is None:
            try:
                made = self.documents.context.dispatch(
                    "storage.create", scope=self.plan.name, kind="project",
                    project={"kind": self.plan.kind},
                )  # fmt: skip
            except HandlerError as exc:
                self.nothing_made = exc.code in TAKEN
                raise
            id_, warnings = str(made.report["id"]), made.warnings
        self.hold(project_id=id_)
        return warnings

    def made_before(self) -> str | None:
        """The id of the project this start made before it was stopped, before it could say so."""
        found = self.documents.context.dispatch("storage.show", scope=self.plan.name, check=False)
        if not found.ok or found.report["kind"] != "project":
            return None
        # storage keeps the second; the name was free when this start began
        mine = found.report["created_at"][:SECOND] >= self.row.begun_at[:SECOND]
        return str(found.report["id"]) if mine else None

    def link(self) -> None:
        end = {"source": self.plan.project_id, "type": IMPLEMENTS, "target": self.row.document_id}
        self.documents.context.dispatch("artifacts.relink", add=[end])  # nothing when it is there
        self.hold()

    def move(self) -> tuple[Issue, ...]:
        """Move the design. Its open questions are the project's tasks, so only the checklist is
        left to warn of."""
        if not self.plan.moves or self.design().about["stage"] == BUILDING:
            return ()
        warnings = set_stage(self.documents, self.design(), BUILDING)
        self.hold()
        return tuple(one for one in warnings if one.code != QUESTIONS_OPEN)

    def tasks(self) -> None:
        if self.resumed and self.made_tasks():
            return
        if not (self.plan.tasks or self.plan.initiatives):
            return
        made = self.documents.context.dispatch(
            "work.create_for", thing=self.plan.project_id, change=self.row.run_id,
            tasks=[{k: one[k] for k in ("title", "description")} for one in self.plan.tasks],
            initiatives=list(self.plan.initiatives),
        )  # fmt: skip
        self.task_ids = [one["id"] for one in made.report["tasks"]]
        self.hold()

    def made_tasks(self) -> bool:
        """Whether the tasks were made before it was stopped: they are all there, or none is.
        TASK_UNFINISHED while they are half made, which is work's to put right first."""
        its = self.linked_tasks()
        for id_ in its[:1]:
            self.documents.context.dispatch("work.show", task=id_)
        self.task_ids = its
        return bool(its)

    def has_tasks(self) -> bool:
        """Whether a task of it is there still, and is no leftover of one that work took back."""
        show = partial(self.documents.context.dispatch, "work.show", check=False)
        return any(show(task=id_).ok for id_ in self.linked_tasks())

    def linked_tasks(self) -> list[str]:
        titles = [one["title"] for one in self.plan.tasks]
        self.documents.unsaid(*titles)
        links = self.documents.context.dispatch(
            "artifacts.linked", ids=[self.plan.project_id], direction="in", type="part_of"
        ).report["links"]
        # ids are in the order they were made in; the owner may have added one of the same title
        its = (one for one in links if one["end_type"] == "task" and one["name"] in titles)
        return sorted(one["id"] for one in its)[: len(titles)]

    def package(self) -> tuple[Issue, ...]:
        done = self.documents.context.dispatch("storage.context", scope=self.plan.name, check=False)
        if done.ok:  # a warning may name a copy, which has the title it was made of
            self.documents.unsaid(*(one["path"].split("/", 2)[2] for one in done.report["files"]))
            return done.warnings
        again = f"Write it with toft storage context {self.plan.name}"
        return tuple(
            Issue(
                "CONTEXT_NOT_WRITTEN",
                f"the project is made, but not its context package: {one.message}",
                f"{again}. {one.hint or ''}".rstrip(),
                one.category,
            )
            for one in done.errors
        )

    # -- and back ------------------------------------------------------------------------------

    def design(self) -> Document:
        found = self.documents.named(self.row.document_id)
        if found.trashed:
            raise trashed_error(found.id)
        return found

    def refuse_changed(self) -> None:
        """CHANGED_SINCE when Undo would take away what was done since: the stage. The tasks are
        work's to look at."""
        if self.plan.moves and self.design().about["stage"] != BUILDING:
            raise self.stays("the design's stage was changed since")

    def stays(self, why: str) -> HandlerError:
        return HandlerError(
            ErrorCategory.CONFLICT,
            CHANGED_SINCE,
            f"it can't be undone any more: {why}",
            "Nothing was changed. If the project is not wanted, delete it: toft storage trash "
            f"{self.plan.name}",
        )

    def undo(self) -> None:
        """Take back one that was made. When its tasks can't be any more, all of it stays: they come
        first, so nothing is taken back by then."""
        try:
            self.take_back("undoing")
        except HandlerError as exc:
            if exc.code == CHANGED_SINCE:
                self.hold("made")
            raise

    def take_back(self, state: str = "back") -> None:
        """Take back what was made, the last thing first. Each part of it finds nothing to do when
        it was done before."""
        self.hold(state)
        self.back()
        with self.documents.to_write() as catalog:
            with catalog.transaction():
                catalog.forget_start(self.row.run_id)
            catalog.empty_log()

    def back(self) -> None:
        dispatch = self.documents.context.dispatch
        gone = dispatch("work.undo", run_id=self.row.run_id, check=False)
        if not gone.ok:
            if gone.errors[0].code != "CHANGE_NOT_FOUND":
                gone.raise_for_error()
            if self.row.state == "undoing" and self.has_tasks():
                raise self.stays("its tasks were made more than an hour ago")
        design = self.design()
        if self.plan.moves and design.about["stage"] == BUILDING:
            set_stage(self.documents, design, self.plan.stage_was or stages(design)[0])
        id_ = self.plan.project_id or (None if self.nothing_made else self.made_before())
        if id_ is None:
            return
        links = dispatch("artifacts.linked", ids=[id_], direction="out", type=IMPLEMENTS)
        drop = [x["link_id"] for x in links.report["links"] if x["id"] == self.row.document_id]
        if drop:
            dispatch("artifacts.relink", drop=drop)
        name = self.name_now(id_)
        if name is not None:
            dispatch("storage.trash", scope=name)

    def name_now(self, id_: str) -> str | None:
        """What the project is called, which may have been changed; None when it is gone."""
        about = self.documents.context.dispatch("artifacts.get", id=id_, check=False)
        names = [self.plan.name, *([str(about.report["name"])] if about.ok else [])]
        for name in dict.fromkeys(names):
            found = self.documents.context.dispatch("storage.show", scope=name, check=False)
            if found.ok and found.report["id"] == id_:
                return name
        return None


def stages(design: Document) -> tuple[str, ...]:
    """The stages a design goes through, in order."""
    field = design.kind.field(STAGE)
    assert field is not None  # every design has one
    return field.choices


def take_over(starting: Starting) -> Starting:
    """Go on with a start in the place of the run that was at it."""
    row, at = starting.row, stamp(clock.now())
    with starting.documents.to_write() as catalog, catalog.transaction():
        if not catalog.take_over_start(row.run_id, row.held_by, starting.by, at):
            raise running()  # another call is at it by now
    return replace(starting, row=replace(row, held_by=starting.by, held_at=at))


def put_right(starting: Starting) -> None:
    """End a start that was stopped: go on with it, or with taking it back."""
    starting = take_over(starting)
    match starting.row.state:
        case "making":
            starting.finish()
        case "back":
            starting.take_back()
        case _:
            try:
                starting.undo()
            except HandlerError as exc:
                if exc.code != CHANGED_SINCE:  # else it stays as it was made: an end too
                    raise


def undo(documents: Documents, row: StartRow, by: str) -> dict[str, Any]:
    """Take back a start that was made; CHANGED_SINCE, with nothing changed, when a task of it, or
    the design's stage, was changed since."""
    starting = Starting(documents, row, row.held_by)
    starting.refuse_changed()
    take_over(replace(starting, by=by)).undo()
    return {
        "undone": "docs.start_project",
        "run_id": row.run_id,
        "id": row.document_id,
        "project": row.plan.name,
        "tasks": len(row.plan.tasks),
        "note": f"the project {row.plan.name} is in the trash: toft storage trash-list",
    }
