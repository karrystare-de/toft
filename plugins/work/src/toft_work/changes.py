"""The operations that change tasks. Every one runs in main, on the level's own catalogs.

**Two catalogs.** A task's title is its artifact's; everything else is in the work catalog. A new
task's artifact is made first, then its row, so a row always has a title. An operation never calls
another module while it holds the work catalog's lock: it works out the change, makes what it needs
elsewhere, and then writes every row in one transaction, only while each task is still as it was
found (`edit`); else it works the change out again. One that stops in between is taken back
(`toft_work.halfway`).

**What run history keeps** of a call is ids, statuses, dates and counts. A title, a description and
what a task waits for are the owner's words: no run, log or error message holds one."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.days import day_text, parse_day
from toft.core.descriptions import checked_tags, refuse_secret
from toft.core.errors import ErrorCategory, HandlerError, about
from toft.core.repeats import Repeat, parse_repeat
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkChange, WorkRead
from toft_work.belonging import link_of
from toft_work.catalog import CLOSED, TaskRow
from toft_work.halfway import Making
from toft_work.initiative_params import refuse_changed
from toft_work.lines import Line, lines_after, read_line, read_on
from toft_work.params import (
    CLEARED,
    AddParams,
    CreateParams,
    StatusParams,
    UpdateParams,
    invalid,
)
from toft_work.repeating import Made, Next, again, first_day, make_next, next_of, rule_of
from toft_work.several import Report, Several, Step, still, told
from toft_work.tasks import LeftAlone, Task, Tasks, gone, refuse_parent
from toft_work.undo import changing, undo_id

WAITING_MAX = 200
DESCRIPTION_MAX = 100_000  # characters: a document holds more


# -- what a value may be -----------------------------------------------------------------------


def checked_waiting(tasks: Tasks, text: str) -> str | None:
    """What a task waits for: one line, or None for ''."""
    text = unicodedata.normalize("NFC", text).strip()
    tasks.unsaid(text)
    if len(text) > WAITING_MAX or not text.isprintable():
        raise invalid(
            f"`waiting_for` must be one line of at most {WAITING_MAX} characters",
            "Say who or what, and since when; the rest goes in the description.",
        )
    refuse_secret(text, "waiting_for")
    return text or None


def checked_description(tasks: Tasks, text: str) -> str:
    """A description as it was typed, its line ends as `\\n`."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    tasks.unsaid(text)
    if len(text) > DESCRIPTION_MAX:
        raise invalid(
            f"the description is over {DESCRIPTION_MAX:,} characters",
            "Keep it in a document, and link the task to it: toft docs new TITLE.",
        )
    if "\x00" in text or any("\ud800" <= c <= "\udfff" for c in text):
        raise invalid("the description is no text", "Give it as UTF-8 text.")
    refuse_secret(text, "description")
    return text


def scheduled(
    today: date, due: date | None, repeat: str | None
) -> tuple[date | None, Repeat | None]:
    """The due date and the rule of a task that is given `repeat`: the rule with what it leaves
    open taken from the date, and without one the first day the rule falls on, today or later."""
    if repeat is None:
        return due, None
    rule = parse_repeat(repeat, "repeat", today)
    if due is None:
        due = first_day(rule, today)
    if rule.until is not None and rule.until < due:
        raise invalid(
            "`repeat` ends before the task is due",
            f"It is due {day_text(due)}: give a later UNTIL, or leave it out.",
        )
    return due, rule.on(due)


def refuse_after_end(due: date, rule: Repeat | None) -> None:
    """INVALID_PARAMS for a due date after the last day of the rule the task has already."""
    if rule is not None and rule.until is not None and rule.until < due:
        raise invalid(
            "`due` is after the last day the task repeats on",
            f"That is {day_text(rule.until)}: give an earlier day, or another rule with --repeat.",
        )


# -- the operations ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Asked:
    """A task that is asked for: what it says, and what it is part of (as it was typed)."""

    title: str
    due: date | None
    priority: str
    rule: Repeat | None = None
    description: str = ""
    tags: Sequence[str] = ()
    parent: str | None = None
    initiative: str | None = None
    unsorted: bool = False  # it waits in the inbox


class MakesTask(WorkChange):
    """What makes one task from what a call says of it."""

    history_keys = ("id", "due", "priority")

    def make(self, request: Request[Any], asked: Asked) -> tuple[str, Report]:
        """Make the task; its id, and what is said of it."""
        tasks = self.tasks
        parent = within = None
        with about("title"):
            title = tasks.new_title(asked.title, self.name)
        with about("parent"):
            if asked.parent:
                parent = tasks.to_change(asked.parent, self.name)
        with about("initiative"):
            if asked.initiative:
                within = self.initiatives.to_change(asked.initiative, self.name)
        making = Making(tasks, request.run_id)
        try:
            if parent is not None:  # before anything is made
                with about("parent"), tasks.to_write() as catalog:
                    refuse_parent(catalog, parent.id)
            making.begin([title])
            row = TaskRow(
                id=making.one(title, ",".join(asked.tags), unsorted=asked.unsorted),
                parent_id=parent.id if parent is not None else None,
                due=None if asked.due is None else str(asked.due),
                priority=asked.priority,
                repeat=None if asked.rule is None else asked.rule.text,
                description=asked.description,
            )
            if within is not None:  # it goes with the artifact, if that is taken back
                self.context.dispatch("artifacts.relink", add=[link_of(within.id, row.id)])
            marks = tasks.marks([row.id])
            with tasks.to_write() as catalog, changing(catalog, request, making) as journal:
                if parent is not None:
                    refuse_parent(catalog, parent.id)
                catalog.add(row)
                journal.made = marks
        except BaseException:
            making.take_back()
            raise
        return row.id, {
            "id": row.id,
            "title": title,
            "status": row.status,
            "due": row.due,
            "priority": row.priority,
            "repeats": None if asked.rule is None else asked.rule.words,
            "part_of": None if parent is None else parent.title,
            "initiative": None if within is None else within.title,
            **undo_id(journal, request),
        }


class Create(MakesTask):
    """Add a task: what is to be done, and if you like by when and how it repeats."""

    name = "work.create"
    params_cls = CreateParams

    def on_handle(self, request: Request[CreateParams]) -> Outcome:
        p, today = request.params, clock.today()
        with about("due"):
            due = parse_day(p.due, "due", today) if p.due else None
        with about("repeat"):
            due, rule = scheduled(today, due, p.repeat or None)
        with about("description"):
            description = checked_description(self.tasks, p.description or "")
        with about("tags"):
            tags = checked_tags(p.tags) if p.tags else []
        id_, report = self.make(
            request,
            Asked(p.title, due, p.priority, rule, description, tags, p.parent, p.initiative),
        )
        if tags:
            report["tags"] = tags
        return Outcome(report=report, artifacts=(id_,))


class Add(MakesTask):
    """Add a task in one line, with a day, a priority and tags at its end if you like.

    toft work add "Ask the DBA fri !high #oracle" makes the task `Ask the DBA`, due on Friday. Those
    words are read at the end only, in any order; one that may belong to the title stays there."""

    name = "work.add"
    params_cls = AddParams

    def on_handle(self, request: Request[AddParams]) -> Outcome:
        p = request.params
        asked, line = in_line(self.tasks, p)
        id_, report = self.make(request, asked)
        report |= {"tags": list(asked.tags), "read": [asdict(one) for one in line.read]}
        warnings = _no_task(lines_after(p.line), id_)
        return Outcome(report=report, warnings=warnings, artifacts=(id_,))


def in_line(tasks: Tasks, p: AddParams) -> tuple[Asked, Line]:
    """The task that a line asks for, and how the line was read; refused for what no task holds."""
    line = read_line(p.line, read_on(p), p.keep)
    day, priority = line.of("day"), line.of("priority")
    tags = [*(p.tags or ()), *line.of("tag")]
    with about("tags"):
        tags = checked_tags(tags) if tags else []
    due = date.fromisoformat(day[0]) if day else None
    with about("description"):
        description = checked_description(tasks, p.description or "")
    asked = Asked(
        line.title, due, priority[0] if priority else "normal", description=description,
        tags=tags, parent=p.parent, initiative=p.initiative, unsorted=p.unsorted,
    )  # fmt: skip
    return asked, line


class AddRefused(WorkRead):
    """Why `work.add` would refuse a line and what else is said of the task (modules only).

    For a module that is to make many, and looks at each before the first: `toft_inbox.sorting`."""

    name = "work.add_refused"
    params_cls = AddParams
    hidden = True

    def on_handle(self, request: Request[AddParams]) -> Outcome:
        try:
            asked, _ = in_line(self.tasks, request.params)
            with about("title"):
                self.tasks.new_title(asked.title, Add.name)
        except HandlerError as exc:
            return Outcome(report={"code": exc.code, "why": exc.message})
        return Outcome(report={"code": None, "why": None})


def _no_task(lines: int, id_: str) -> tuple[Issue, ...]:
    """That this many lines after the first are in no task; not what they say."""
    if not lines:
        return ()
    more = "1 more line is" if lines == 1 else f"{lines} more lines are"
    hint = f'Add each by itself, or keep them with it: toft work update {id_} --description "..."'
    return (Issue("LINES_LEFT", f"only the first line was added: {more} in no task", hint),)


@dataclass(frozen=True, kw_only=True)
class Move(Step):
    """What a status change does to one task, with the next one it makes."""

    following: Next | None
    subtasks_open: int


class SetStatus(Several[StatusParams, Move]):
    """Set the status of one task or of several, all of them or none.

    A repeating task that is done makes its next one, once. --dry-run says what would change."""

    name = "work.set_status"
    params_cls = StatusParams
    history_keys = ("status", "changed", "unchanged", "left", "made", "dry_run")
    tables = {
        "tasks": {
            "id": str, "title": str, "was": str, "status": str, "changes": bool, "why": str,
            "next_id": str, "next_due": str, "subtasks_open": int,
        }
    }  # fmt: skip
    WHAT = "status"

    def begin(self, p: StatusParams) -> None:
        self.waiting_for = None
        if p.waiting_for is not None:
            if p.status != "waiting":
                raise invalid(
                    f"`waiting_for` goes with waiting, not with {p.status}",
                    "Leave it out, or set the status to waiting.",
                )
            self.waiting_for = checked_waiting(self.tasks, p.waiting_for)

    def steps(
        self, p: StatusParams, found: Sequence[tuple[Task, TaskRow]]
    ) -> list[Move | LeftAlone]:
        subs: dict[str, list[TaskRow]] = {}
        if p.status in CLOSED:
            with self.tasks.to_write() as catalog:
                subs = {task.id: catalog.subtasks(task.id) for task, _ in found}
        open_ = {id_: {sub.id for sub in each if not sub.closed} for id_, each in subs.items()}
        away = self.tasks.put_away() if any(open_.values()) else set()
        today = clock.today()
        moves: list[Move | LeftAlone] = []
        for task, row in found:
            new: dict[str, Any] = {"status": p.status}
            if row.status != p.status:
                new["waiting_for"] = None
                new["closed_at"] = stamp(clock.now()) if p.status in CLOSED else None
            if p.waiting_for is not None:
                new["waiting_for"] = self.waiting_for
            done = p.status == "done" and row.status != "done"
            following = next_of(row, today) if done else None
            left = len(open_.get(task.id, set()) - away)
            moves.append(Move(task=task, row=row, new=new, following=following, subtasks_open=left))
        return moves

    def write(
        self, request: Request[StatusParams], steps: list[Move], left: list[LeftAlone]
    ) -> Outcome:
        """Make the change, with every next task it makes, or nothing."""
        tasks, making = self.tasks, Making(self.tasks, request.run_id)
        to_make = {
            move.task.id: again(tasks, move.task, move.row, move.following)
            for move in steps
            if move.following is not None
        }
        made: dict[str, Made] = {}
        try:
            if to_make:
                making.begin(one.title for each in to_make.values() for one in each)
            for id_, each in to_make.items():
                made[id_] = make_next(making, id_, each)
            marks = tasks.marks(making.ids)
            with tasks.to_write() as catalog, changing(catalog, request, making) as journal:
                still(catalog, {move.task.id: move.row for move in steps})
                journal.made = marks
                for move in steps:
                    new = dict(move.new)
                    if (after := made.get(move.task.id)) is not None:
                        for row in after.rows:
                            catalog.add(row)
                        new["next_id"] = after.rows[0].id
                    catalog.change(move.row, **new)
        except BaseException:
            making.take_back()
            raise
        found = [move.task.id for move in steps]
        changed = [move.task.id for move in steps if move.changes]
        warnings = tuple(w for after in made.values() for w in after.warnings)
        report = self.report(request.params, steps, left) | undo_id(journal, request)
        for one in report["tasks"]:
            if one["id"] in made:
                one["next_id"] = made[one["id"]].rows[0].id
        # those it changed, and when it changed none those it named: `@last` is one of them still
        touched = (*(changed or found), *(a.rows[0].id for a in made.values()))
        warnings += told(left) + tasks.tell(changed, request.run_id)
        return Outcome(report=report, warnings=warnings, artifacts=touched)

    def line(self, step: Move) -> Report:
        following = step.following
        return super().line(step) | {
            "next_id": None,
            "next_due": None if following is None else str(following.due),
            "subtasks_open": step.subtasks_open,
        }

    def report(self, p: StatusParams, steps: Sequence[Move], left: Sequence[LeftAlone]) -> Report:
        report: Report = {
            "status": p.status,
            "made": sum(move.following is not None for move in steps),
            **super().report(p, steps, left),
        }
        if p.status == "waiting" and p.waiting_for is None and len(steps) == 1:
            row = steps[0].row
            if row.status != "waiting" or row.waiting_for is None:
                report["note"] = (
                    "it does not say what it waits for: toft work update "
                    f'{steps[0].task.id} --waiting-for "the DBA team"'
                )
        elif p.status == "dropped" and any(m.row.repeat and not m.row.next_id for m in steps):
            report["note"] = "a repeating task that is dropped does not come back"
        elif p.status in CLOSED and (still_open := sum(move.subtasks_open for move in steps)):
            report["note"] = f"{still_open} subtask(s) still open: toft work list --subtasks"
        return report


class Update(WorkChange):
    """Change what a task says: its title, date, priority, rule, description or parent."""

    name = "work.update"
    params_cls = UpdateParams
    history_keys = ("id", "changed", "only_name", "due", "priority")

    def on_handle(self, request: Request[UpdateParams]) -> Outcome:
        p, tasks = request.params, self.tasks
        given = {
            name for name in ("title", "due", "priority", "repeat", "waiting_for", "description",
                              "parent") if getattr(p, name) is not None
        }  # fmt: skip
        if not given:
            raise invalid(
                "nothing to change is given",
                'Pass what is new, e.g. --due fri, --priority high or --title "...".',
            )
        title = tasks.new_title(p.title, self.name) if p.title is not None else None
        found = tasks.to_change(p.task, self.name)
        parent = None
        if p.parent is not None and p.parent not in CLEARED:
            parent = tasks.to_change(p.parent, self.name)
        if title == found.title:
            title = None
        titled = [] if p.title is None else [found.id]
        making, at = Making(tasks, request.run_id, titled), None
        try:
            if title is not None:  # the artifact's; put back if the rest can't be changed
                making.begin(renaming={found.id: [title, found.title]})
                at = making.rename(found.id, title, found.title)
            row, report = self.changed(request, making, found, parent, title, at)
        except BaseException:
            making.take_back()
            raise
        warnings = tasks.tell([found.id], request.run_id) if report["changed"] else ()
        rule = rule_of(row, clock.today())
        report = {
            "id": found.id,
            "title": title or found.title,
            "status": row.status,
            "due": row.due,
            "priority": row.priority,
            "repeats": None if rule is None else rule.words,
            "waiting_for": row.waiting_for,
            **report,
        }
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))

    def changed(
        self,
        request: Request[UpdateParams],
        making: Making,
        found: Task,
        parent: Task | None,
        title: str | None,
        at: list[str] | None,
    ) -> tuple[TaskRow, Report]:
        """Change the row; it as it is then, and what is said of the change. `at`: when its artifact
        was last changed before it got the `title`, and then."""
        with self.tasks.to_write() as catalog, changing(catalog, request, making) as journal:
            row = catalog.task(found.id)
            if row is None:  # undone just now
                raise gone()
            new = self.columns(request.params, row)
            if request.params.parent is not None:
                if parent is not None:
                    refuse_parent(catalog, parent.id, found.id)
                new["parent_id"] = None if parent is None else parent.id
            changed = catalog.change(row, **new)
            # what each had: a page typed it over what it showed, which may be older than that
            had = {"title": found.title, "due": row.due, "waiting_for": row.waiting_for}
            was = {
                name: old for name, old in had.items() if getattr(request.params, name) is not None
            }
            if title is not None and at is not None:
                journal.titles[found.id], journal.at[found.id] = [found.title, title], at
            now = catalog.task(found.id)
        assert now is not None  # it was just changed
        report = {
            "changed": changed or title is not None,
            "only_name": title is not None and not changed,  # no work on it (`toft_work.moved`)
            **({"was": was} if was else {}),
            **undo_id(journal, request),
        }
        return now, report

    def columns(self, p: UpdateParams, row: TaskRow) -> dict[str, Any]:
        """The task's new columns, but for its parent."""
        today, new = clock.today(), dict[str, Any]()
        due = date.fromisoformat(row.due) if row.due else None
        if p.due is not None:
            due = None if p.due.strip().casefold() in CLEARED else parse_day(p.due, "due", today)
            new["due"] = None if due is None else str(due)
            if due is not None and p.repeat is None:
                refuse_after_end(due, rule_of(row, today))
        if p.repeat is not None:
            if p.repeat.strip().casefold() in CLEARED:
                new["repeat"] = None
            else:
                due, rule = scheduled(today, due, p.repeat)
                assert rule is not None
                new |= {"due": str(due), "repeat": rule.text}
        if p.priority is not None:
            new["priority"] = p.priority
        if p.description is not None:
            refuse_changed("description", "DESCRIPTION_CHANGED", p.was, row.description)
            new["description"] = checked_description(self.tasks, p.description)
        if p.waiting_for is not None:
            if row.status != "waiting":
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "TASK_NOT_WAITING",
                    f"that task is {row.status.replace('_', ' ')}, so it waits for nothing",
                    f'Set both: toft work set-status waiting {row.id} --waiting-for "..."',
                )
            new["waiting_for"] = checked_waiting(self.tasks, p.waiting_for)
        return new


HANDLERS = (Add, AddRefused, Create, SetStatus, Update)
