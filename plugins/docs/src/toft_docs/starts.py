"""How a project is started from a design (`docs.start_project`), step by step, in four catalogs:

1. the project (`storage.create`);
2. its link to the design, `implements`;
3. the design's stage, `building`, unless it stands further or the owner keeps it;
4. the tasks (`work.create_for`): all of them, with their links, or none;
5. the project's context package (`storage.context`). It can be written at any time, so when it
   can't be now, that is a warning.

No transaction covers them, so the docs catalog says first what is to be made, and after each step
what was (`starts_catalog`). **What a start made is known by its id alone**: the project's is chosen
before it is made, and work says the tasks' by the start's run, so each step can be asked for again
and makes nothing twice. No name, title or time tells: the owner may have given it to another thing.

**Going on.** After a kill the same call goes on, and so does `docs.doctor --repair`. What the owner
did since wins: a stage they moved stays, and so does an archived design.

**Taking back** (`take_back`) is Undo, and what the first call does with what it made when a step
fails or Ctrl-C ends it. What an earlier call made is not taken back because a later one fails: it
stays, and the refusal says what is there, how to go on, and how to take it back.

- It looks at everything first (`look`): the design, its stage, each task, each file of the project.
  When the owner changed any of it, nothing is taken back, and the refusal says what it was.
- Then the project goes to the trash, first, as a program that has its folder open can still refuse
  that: then nothing was changed. The tasks, the link and the stage are toft's own to take back.
- So once the project is gone, the rest follows, by the next call when this one is killed. What the
  owner changed in between stays, and that is said."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError, add_hint
from toft.core.personal import linked_personal
from toft.core.processes import Liveness, ProcessIdentity, liveness, own_start
from toft.core.titled import MAKING_S
from toft_docs import clock
from toft_docs.documents import Document, Documents, trashed_error
from toft_docs.kinds import STAGE
from toft_docs.starts_catalog import Made, Plan, StartRow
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
TAKEN_OVER = "START_TAKEN_OVER"
BUILDING = "building"
QUESTIONS_OPEN = "QUESTIONS_OPEN"  # what a move ahead warns of, and what are tasks by then
SHOWN = 3  # files of the owner's that a refusal names

_at_work: set[str] = set()  # the runs of this process that are at a start just now


# -- whether anyone is at it -------------------------------------------------------------------


@contextmanager
def at_work(run_id: str) -> Iterator[None]:
    _at_work.add(run_id)
    try:
        yield
    finally:
        _at_work.discard(run_id)


def is_stopped(row: StartRow) -> bool:
    """Whether the run that was at it is over. Its process is gone, whatever the clock says; or it
    is this process, which knows its runs. Of any other one that still runs, such as a console's,
    the clock tells: no step takes a minute, and one from a time to come was before the clock was
    put back."""
    alive = liveness(ProcessIdentity(row.pid, row.process))
    if alive is Liveness.GONE:
        return True
    if alive is Liveness.RUNNING and row.pid == os.getpid():
        return row.held_by not in _at_work
    return abs(clock.now() - datetime.fromisoformat(row.held_at)) > timedelta(seconds=MAKING_S)


def can_be_undone(row: StartRow, after: str) -> bool:
    """Whether `docs.undo` takes it back now: one that was made since `after`, or that stopped
    halfway, at whatever time."""
    return row.held_at > after if row.state == "made" else is_stopped(row)


def running() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "START_RUNNING",
        "a project is being started from this design already",
        "Wait for that to end, then see the design: toft docs design-show. If it was stopped, "
        "the same call goes on with it after a minute.",
    )


def unfinished_start(documents: Documents, row: StartRow | None) -> dict[str, Any] | None:
    """A start that stopped halfway, as the design's page shows it: what of it is there, and whether
    the next call takes that `back`: it was being taken back, or its project was taken away."""
    if row is None or not is_stopped(row):
        return None
    its = Starting(documents, row, row.held_by)
    return {
        "project": row.plan.name,
        "run_id": row.run_id,
        "back": row.is_back or its.is_gone(its.there()),
        "made": made_words(row),
    }


def made_words(row: StartRow) -> list[str]:
    """What a start made and has still, in words: what it says is there."""
    made, plan = row.made, row.plan
    many = len(made.task_ids or ())
    said = [
        (made.project and not made.trashed, f"the project {plan.name}"),
        (made.link and not made.trashed, "its link to the design"),
        (made.stage == "moved", f"the design at {BUILDING}"),
        (many > 0, f"{many} task{'' if many == 1 else 's'}"),
    ]
    return [words for there, words in said if there]


@dataclass
class Starting:
    """A start that the run `by` is at."""

    documents: Documents
    row: StartRow
    by: str
    resumed: bool = False  # another call began it
    stays: list[str] = field(default_factory=list)  # what is not taken back, and why
    why: str = ""  # what its owner changed since, so that none of it is taken back
    over: bool = False  # nothing of it is kept any more: it was taken back

    @property
    def plan(self) -> Plan:
        return self.row.plan

    @property
    def made(self) -> Made:
        return self.row.made

    def hold(self, state: str = "making", at: str | None = None, **made: Any) -> None:
        """Say how far it is, which every step ends with. START_TAKEN_OVER when another run took
        this one for a stopped one: that one goes on, and this one does nothing more."""
        row = replace(
            self.row, state=state, held_at=at or stamp(clock.now()), made=replace(self.made, **made)
        )
        with self.documents.to_write() as catalog, catalog.transaction():
            mine = catalog.hold_start(row)
        if not mine:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                TAKEN_OVER,
                "it took so long that another call took this one for stopped, and went on with it",
                f"See what there is: toft storage list, and toft docs design-show "
                f"{self.row.document_id}",
            )
        self.row = row

    def forget(self) -> None:
        with self.documents.to_write() as catalog:
            with catalog.transaction():
                catalog.forget_start(self.row.run_id)
            catalog.empty_log()
        self.over = True

    def there(self) -> dict[str, Any]:
        """The project as it is now, whatever it is called (`storage.since_made`)."""
        found = self.documents.context.dispatch("storage.since_made", id=self.plan.project_id)
        return dict(found.report)

    def is_gone(self, found: dict[str, Any]) -> bool:
        """Whether the project was made, and its owner took it away since."""
        return not found["there"] and (self.made.project or found["trashed"])

    def words(self) -> str:
        """What there is of it, in words: also what a kill left no word of. When that can't be asked
        now, what was written down."""
        try:
            found, tasks = self.there(), self.documents.context.dispatch(
                "work.undo_for", change=self.row.run_id, leave_changed=True, dry_run=True
            ).report  # fmt: skip
        except HandlerError:
            return ", ".join(made_words(self.row)) or "nothing that is written down"
        made = replace(
            self.made, project=found["there"], trashed=not found["there"],
            task_ids=(*tasks["removed"], *tasks["stay"]),
        )  # fmt: skip
        return ", ".join(made_words(replace(self.row, made=made))) or "nothing of it"

    def design(self) -> Document:
        found = self.documents.named(self.row.document_id)
        if found.trashed:
            raise trashed_error(found.id)
        return found

    # -- making it -----------------------------------------------------------------------------

    def finish(self) -> tuple[Issue, ...]:
        """Make what is not made yet; the warnings. When a step fails, the call that began the start
        takes all of it back, and a later one leaves it as it is by then."""
        try:
            warnings = self.project()
            self.link()
            warnings += self.move()
            warnings += self.tasks()
            warnings += self.package()
            self.hold("made")
        except HandlerError as exc:
            if exc.code != TAKEN_OVER:
                self.failed(exc)
            raise
        except BaseException:
            if not self.resumed:
                with suppress(HandlerError):  # what can't be taken back now, the next call does
                    self.take_back("back")
            raise
        return warnings

    def failed(self, error: HandlerError) -> None:
        """Take back what this call made, or say what is there."""
        try:
            nothing = not self.made.project and not self.there()["there"]  # another has the name
            if nothing or not self.resumed:
                self.take_back("back")
                return
        except HandlerError as exc:
            if exc.code == TAKEN_OVER:
                return
        add_hint(error, self.how_to_go_on())

    def how_to_go_on(self) -> str:
        design, run = self.row.document_id, self.row.run_id
        there = self.words()
        if self.row.is_back:
            return (
                f"What it had made could not all be taken back: {there}. The rest goes with "
                f"toft docs undo {run}"
            )
        return (
            f"What was made stays: {there}. Go on with it: toft docs start-project {design}. Or "
            f"take it back: toft docs undo {run}"
        )

    def project(self) -> tuple[Issue, ...]:
        if self.made.project:
            return ()
        made = self.documents.context.dispatch(
            "storage.create", scope=self.plan.name, kind="project",
            project={"kind": self.plan.kind}, id=self.plan.project_id,
        )  # fmt: skip
        self.hold(project=True)
        return made.warnings

    def link(self) -> None:
        if self.made.link:
            return
        end = {"source": self.plan.project_id, "type": IMPLEMENTS, "target": self.row.document_id}
        self.documents.context.dispatch("artifacts.relink", add=[end])  # nothing when it is there
        self.hold(link=True)

    def move(self) -> tuple[Issue, ...]:
        """Move the design, unless its owner did since. Its open questions are the project's tasks,
        so only the checklist is left to warn of."""
        if not self.plan.moves or self.made.stage in ("moved", "kept"):
            return ()
        design = self.design()
        stage, warnings = design.about["stage"], tuple[Issue, ...]()
        if self.made.stage == "asked" and stage == BUILDING:
            self.hold(stage="moved")  # it was killed right after
        elif stage != self.plan.stage_was or design.about["status"] != "active":
            self.hold(stage="kept")
            warnings = (stage_kept(stage),)
        else:
            self.hold(stage="asked")
            moved = set_stage(self.documents, design, BUILDING)
            self.hold(stage="moved")
            warnings = tuple(one for one in moved if one.code != QUESTIONS_OPEN)
        return warnings

    def tasks(self) -> tuple[Issue, ...]:
        if self.made.task_ids is not None:
            return ()
        ids, warnings = (), tuple[Issue, ...]()
        if self.plan.tasks or self.plan.initiatives:
            its = still_active(self.documents, self.plan.initiatives)
            made = self.documents.context.dispatch(
                "work.create_for", thing=self.plan.project_id, change=self.row.run_id,
                tasks=[{k: one[k] for k in ("title", "description")} for one in self.plan.tasks],
                initiatives=its,
            )  # fmt: skip
            ids = tuple(one["id"] for one in made.report["tasks"])
            if len(its) < len(self.plan.initiatives):
                warnings = (initiatives_left(len(self.plan.initiatives) - len(its)),)
        self.hold(task_ids=ids)
        return warnings

    def package(self) -> tuple[Issue, ...]:
        if self.made.package:
            return ()
        name = self.there()["name"] or self.plan.name
        linked = {one["id"] for one in personal_of(self.documents, self.row.document_id)}
        bring = [id_ for id_ in self.plan.bring if id_ in linked]
        done = self.documents.context.dispatch(
            "storage.context", scope=name, bring=bring, check=False
        )
        if done.ok:
            self.hold(package=True)
            gone = len(self.plan.bring) - len(bring)
            return (*done.warnings, *([not_linked(gone, name)] if gone else []))
        again = f"Write it with toft storage context {name}"
        return tuple(
            Issue(
                NO_PACKAGE,
                f"the project is made, but not its context package: {one.message}",
                f"{again}. {one.hint or ''}".rstrip(),
                one.category,
            )
            for one in done.errors
        )

    # -- and back ------------------------------------------------------------------------------

    def look(self, found: dict[str, Any]) -> None:
        """Refuse to take back what its owner changed since, before any of it is: the design's
        stage, a task, or the project (`found`: as it is now)."""
        stage = self.design().about["stage"]
        moved = self.made.stage == "moved" or (
            self.made.stage == "asked" and stage != self.plan.stage_was
        )
        if moved and stage != BUILDING:
            raise self.changed("the design's stage was changed since")
        dispatch = self.documents.context.dispatch
        tasks = dispatch("work.undo_for", change=self.row.run_id, dry_run=True, check=False)
        if not tasks.ok:
            if tasks.errors[0].code == CHANGED_SINCE:
                raise self.changed("a task that it made was changed since")
            tasks.raise_for_error()
        if not found["there"]:
            return
        yours = found["yours"]
        if yours:
            few = ", ".join(yours[:SHOWN])
            more = f" and {len(yours) - SHOWN} more" if len(yours) > SHOWN else ""
            raise self.changed(f"its folder holds what toft did not write ({few}{more})")
        if found["status"] != "open":
            raise self.changed(f"the project was marked {found['status']} since")
        dispatch("storage.trash", scope=found["name"], dry_run=True)

    def changed(self, why: str) -> HandlerError:
        self.why = why
        name = self.there()["name"] or self.plan.name
        return HandlerError(
            ErrorCategory.CONFLICT,
            CHANGED_SINCE,
            f"starting the project {name} can't be undone any more: {why}",
            "Nothing was changed. If the project is not wanted, delete it yourself: toft storage "
            f"trash {name}",
        )

    def take_back(self, state: str) -> None:
        """Take back what was made. Refused, and nothing is changed, when its owner changed any of
        it since. Once the project is gone the rest goes too, but what they changed: `stays` says
        what that is. When Undo is asked for and the owner took the project away, the rest is looked
        at first."""
        was, found = self.row, self.there()
        if found["there"] or (state == "undoing" and not was.is_back):
            self.look(found)
        self.hold(state)
        if found["there"]:
            try:
                self.documents.context.dispatch("storage.trash", scope=found["name"])
            except HandlerError:
                if state == "undoing":  # nothing was changed, and its hour is no longer for it
                    self.hold(was.state, at=was.held_at)
                raise
            self.hold(state, trashed=True)
        elif not self.is_gone(found):
            self.unmade()
        self.rest()
        self.forget()

    def unmade(self) -> None:
        """Take away the files of a project whose making was killed: no scope has them."""
        name = self.plan.name
        its = {"scope": name, "id": self.plan.project_id}
        if self.documents.context.dispatch("storage.clear_begun", **its).report["stays"]:
            self.stays.append(f"the folder {name} stays: it holds what toft did not write")

    def rest(self) -> None:
        """What goes after the project: its tasks, with the initiatives it was put into, its link to
        the design, and the stage. Each part finds nothing to do when it was done before."""
        dispatch = self.documents.context.dispatch
        tasks = dispatch("work.undo_for", change=self.row.run_id, leave_changed=True)
        if tasks.warnings:  # what it could not take away now goes when it is asked again
            why = tasks.warnings[0]
            raise HandlerError(why.category, why.code, why.message, why.hint)
        if left := len(tasks.report["stay"]):
            self.stays.append(f"{left} task{' stays' if left == 1 else 's stay'}: changed since")
        links = dispatch(
            "artifacts.linked", ids=[self.plan.project_id], direction="out", type=IMPLEMENTS
        ).report["links"]
        drop = [one["link_id"] for one in links if one["id"] == self.row.document_id]
        if drop:
            dispatch("artifacts.relink", drop=drop)
        self.stage_back()

    def stage_back(self) -> None:
        design = self.documents.named(self.row.document_id)
        if self.made.stage not in ("asked", "moved") or design.about["stage"] != BUILDING:
            return
        others = self.documents.context.dispatch(
            "artifacts.linked", ids=[design.id], direction="in", type=IMPLEMENTS
        ).report["links"]
        if any(one["status"] == "active" for one in others):
            self.stays.append(f"the design stays at {BUILDING}: another project implements it")
        elif design.trashed:
            self.stays.append(f"the design is in the trash, so its stage stays {BUILDING}")
        else:
            set_stage(self.documents, design, self.plan.stage_was or stages(design)[0])

    # -- the end of one that was stopped -------------------------------------------------------

    def ended_back(self) -> tuple[Issue, ...]:
        """Take back one that stopped as it was taken back, or whose project is gone. When its owner
        changed any of it since, it is at its end as it stands. What is said of that."""
        try:
            self.take_back(self.row.state if self.row.is_back else "back")
        except HandlerError as exc:
            if exc.code not in (CHANGED_SINCE, "DOCUMENT_TRASHED"):
                raise
            return (self.ended(self.why or exc.message),)
        return tuple(left(self.plan.name, why) for why in self.stays)

    def ended(self, why: str) -> Issue:
        """End it as it stands."""
        there = self.words()
        self.hold("made")
        return left(self.plan.name, f"{why}. There is {there}")


NO_PACKAGE = "CONTEXT_NOT_WRITTEN"


def left(project: str, why: str, hint: str = "") -> Issue:
    return Issue(
        "START_LEFT",
        f"starting the project {project} stopped halfway, and is over now: {why}",
        hint
        or f"What is there is yours. If the project is not wanted: toft storage trash {project}",
        ErrorCategory.CONFLICT,
    )


def stage_kept(stage: str | None) -> Issue:
    return Issue(
        "STAGE_KEPT",
        f"the design stays at {(stage or 'no stage').replace('_', ' ')}, where it was moved since",
        f"Move it if it is to be at {BUILDING}: toft artifacts set-stage DESIGN {BUILDING}",
        ErrorCategory.CONFLICT,
    )


def not_linked(many: int, project: str) -> Issue:
    return Issue(
        "PERSONAL_NOT_LINKED",
        f"{many} of personal's that you picked for the project {project} "
        f"{'is' if many == 1 else 'are'} not copied: not linked to the design any more, or put "
        "away since",
        f"Link it to the project, and bring it: toft storage context {project} --bring NAME",
        ErrorCategory.CONFLICT,
    )


def initiatives_left(many: int) -> Issue:
    return Issue(
        "INITIATIVE_LEFT_OUT",
        f"the project is not in {many} initiative{'' if many == 1 else 's'} that the design was in "
        "when this was asked for: archived since, or the design is not in it any more",
        "Put it in one: toft work initiative-link INITIATIVE PROJECT",
        ErrorCategory.CONFLICT,
    )


def personal_of(documents: Documents, id_: str) -> list[dict[str, str]]:
    """What of personal's is linked to a tenant's design, and can be copied for its project."""
    found = documents.context.dispatch("artifacts.linked", ids=[id_]).report["links"]
    among = linked_personal(found)
    documents.unsaid(*(one["title"] for one in among))
    return among


def still_active(documents: Documents, initiatives: tuple[str, ...]) -> list[str]:
    """Those of `initiatives` that take a new thing: an archived one takes none."""
    if not initiatives:
        return []
    get = documents.context.dispatch
    found = [(id_, get("artifacts.get", id=id_, check=False)) for id_ in initiatives]
    return [id_ for id_, one in found if one.ok and one.report["status"] == "active"]


def stages(design: Document) -> tuple[str, ...]:
    """The stages a design goes through, in order."""
    field = design.kind.field(STAGE)
    assert field is not None  # every design has one
    return field.choices


# -- the calls that end one --------------------------------------------------------------------


def new_row(run_id: str, id_: str, plan: Plan) -> StartRow:
    return StartRow(
        run_id=run_id, document_id=id_, state="making", held_by=run_id,
        held_at=stamp(clock.now()), pid=os.getpid(), process=own_start(), plan=plan,
    )  # fmt: skip


def take_over(starting: Starting) -> Starting:
    """Go on with a start in the place of the run that was at it. One that is made keeps its
    time: its hour for Undo is no longer for being asked."""
    row = starting.row
    at = row.held_at if row.state == "made" else stamp(clock.now())
    mine = replace(row, held_by=starting.by, held_at=at, pid=os.getpid(), process=own_start())
    with starting.documents.to_write() as catalog, catalog.transaction():
        if not catalog.take_over_start(row, mine):
            raise running()  # another call is at it by now
    return replace(starting, row=mine)


def put_right(starting: Starting) -> tuple[Issue, ...]:
    """End a start that was stopped: go on with it, or with taking it back. What can't be ended so,
    as its owner changed it since, is at its end as it stands; what is said of that."""
    with at_work(starting.by):
        starting = take_over(starting)
        if starting.row.is_back or starting.is_gone(starting.there()):
            return starting.ended_back()
        if starting.documents.named(starting.row.document_id).trashed:
            return (starting.ended("the design is in the trash"),)
        try:
            return starting.finish()
        except HandlerError as exc:
            if not starting.over:
                raise
            id_ = starting.row.document_id
            again = f"{exc.hint or ''} Start it again: toft docs start-project {id_}".strip()
            return (left(starting.plan.name, f"no project was made, as {exc.message}", again),)


def undo(documents: Documents, row: StartRow, by: str) -> dict[str, Any]:
    """Take back a start, also one that stopped halfway. CHANGED_SINCE, with nothing changed, when
    its owner changed since what it made. One that was taken back halfway is ended."""
    if row.state != "made" and not is_stopped(row):
        raise running()
    with at_work(by):
        starting = take_over(Starting(documents, row, by, resumed=True))
        found = starting.there()
        starting.take_back("undoing")
    name, many = found["name"] or row.plan.name, len(row.made.task_ids or ())
    put = f"the project {name} is in the trash: toft storage trash-list"
    notes = [*([put] if found["there"] or found["trashed"] else []), *starting.stays]
    return {
        "undone": "docs.start_project",
        "run_id": row.run_id,
        "id": row.document_id,
        "project": name,
        "tasks": many,
        "stays": starting.stays,
        "note": "; ".join(notes),
    }
