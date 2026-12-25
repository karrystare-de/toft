"""One change to many tasks at once: a status (`toft_work.changes`), a day or a priority.

It is one run and one undo, whatever became of each task. Two rules say what that is:

- **Named by hand**, all of them change or none: one that can't be named or changed refuses the
  call, which says which one it is.
- **Picked from a list**, the caller says with `seen` how it saw each (its `edit` there). One that
  changed since, or was put away, is left as it is and told, and the rest goes through: what a
  person decided on a Monday's task is not done to one that is due on Friday by now.

A task that is done or dropped gets no day and no priority. A repeating one that is given a day with
others goes to **its rule's** first day from then on: the Friday report that is moved to Monday
stays a Friday one. It is one task that is late, not each it would have been, so the days passed
over use a counted rule up, as when it is done late (`toft_work.repeating`). To give one task a day
its rule has not, change it alone (`work.update`)."""

from __future__ import annotations

from abc import abstractmethod
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from toft.contracts import Issue
from toft.core.days import parse_day
from toft.core.errors import ErrorCategory
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkChange
from toft_work.catalog import TaskRow, WorkCatalog
from toft_work.halfway import busy
from toft_work.params import AT_ONCE, CLEARED, DueParams, PriorityParams, StatusParams, invalid
from toft_work.repeating import moved_to, rule_of
from toft_work.tasks import GONE, LeftAlone, Task, gone
from toft_work.undo import changing, undo_id

type Report = dict[str, Any]
type SeveralParams = StatusParams | DueParams | PriorityParams

TRIES = 5  # how often a change is worked out again when someone else made one meanwhile
CHANGED = "changed meanwhile"
ENDS = "with a rule that ends before then"


class Stale(Exception):
    """A task was changed since the change to it was worked out."""


def still(catalog: WorkCatalog, rows: Mapping[str, TaskRow]) -> None:
    """Refuse with `Stale` unless each task is as it was found. Call it in the transaction."""
    now = catalog.tasks(rows)
    if any(id_ not in now or now[id_].edit != row.edit for id_, row in rows.items()):
        raise Stale


@dataclass(frozen=True, kw_only=True)
class Step:
    """What a change does to one task: its new columns; it is so already when none is new."""

    task: Task
    row: TaskRow
    new: Mapping[str, Any] = field(default_factory=dict)

    @property
    def changes(self) -> bool:
        return any(getattr(self.row, column) != value for column, value in self.new.items())


class Several[P: SeveralParams, S: Step](WorkChange):
    """Base of a change to many tasks: it is worked out on what they are, and written while they
    still are, else worked out again."""

    WHAT: str  # the column it sets, and its name in the report

    @abstractmethod
    def steps(self, p: P, found: Sequence[tuple[Task, TaskRow]]) -> list[S | LeftAlone]:
        """What the change does to each task that is `found`, as it is now."""

    @abstractmethod
    def write(self, request: Request[P], steps: list[S], left: list[LeftAlone]) -> Outcome:
        """Make the change. `Stale` when a task is not as it was."""

    def on_handle(self, request: Request[P]) -> Outcome:
        p, tasks = request.params, self.tasks
        if not 0 < len(p.tasks) <= AT_ONCE:
            raise invalid(
                f"`tasks` takes 1 to {AT_ONCE} tasks", "Pass the id of each: toft work list"
            )
        self.begin(p)
        named, put_away = tasks.all_to_change(p.tasks, self.name, p.seen)
        for _ in range(TRIES):
            with tasks.to_write() as catalog:
                rows = catalog.tasks([task.id for task in named])
            left, found = list(put_away), []
            for task in named:
                row = rows.get(task.id)
                if row is None:  # undone just now
                    if task.id not in p.seen:
                        raise gone()
                    left.append(LeftAlone(task.id, task.title, GONE))
                elif p.seen.get(task.id, row.edit) != row.edit:
                    left.append(LeftAlone(task.id, task.title, CHANGED, row))
                else:
                    found.append((task, row))
            worked_out = self.steps(p, found)
            steps = [one for one in worked_out if not isinstance(one, LeftAlone)]
            left += [one for one in worked_out if isinstance(one, LeftAlone)]
            if p.dry_run:
                return Outcome(report=self.report(p, steps, left), warnings=told(left))
            try:
                return self.write(request, steps, left)
            except Stale:
                continue
        raise busy(tasks.words)

    def begin(self, p: P) -> None:
        """Refuse what was given before any task is looked up."""

    def report(self, p: P, steps: Sequence[S], left: Sequence[LeftAlone]) -> Report:
        changed = sum(step.changes for step in steps)
        lines = {step.task.id: self.line(step) for step in steps}
        lines |= {one.id: self.as_it_is(one) for one in left}
        return {
            "changed": changed,
            "unchanged": len(steps) - changed,
            "left": len(left),
            "dry_run": p.dry_run,
            "tasks": list(lines.values()),
        }

    def as_it_is(self, one: LeftAlone) -> Report:
        """What is said of a task that is left."""
        now = None if one.row is None else getattr(one.row, self.WHAT)
        said = {"id": one.id, "title": one.title, "was": now, self.WHAT: now}
        return {**dict.fromkeys(self.tables["tasks"]), **said, "changes": False, "why": one.why}

    def line(self, step: S) -> Report:
        """What is said of a task that is found as it was."""
        return {
            "id": step.task.id,
            "title": step.task.title,
            "was": getattr(step.row, self.WHAT),
            self.WHAT: step.new[self.WHAT],
            "changes": step.changes,
            "why": None,
        }


def told(left: Sequence[LeftAlone]) -> tuple[Issue, ...]:
    """That some were left as they are, and why; not which, as a title is the owner's."""
    if not left:
        return ()
    whys = Counter(one.why for one in left)
    why = ", ".join(f"{n} {why}" for why, n in whys.items()) if len(whys) > 1 else left[0].why
    many = (
        "1 task was left as it is" if len(left) == 1 else f"{len(left)} tasks were left as they are"
    )
    hint = "See them as they are now: toft work list --status all"
    return (Issue("TASKS_LEFT", f"{many}: {why}", hint, ErrorCategory.CONFLICT),)


class SetColumn[P: DueParams | PriorityParams](Several[P, Step]):
    """Base of a change that is one in the tasks' own rows alone."""

    def write(self, request: Request[P], steps: list[Step], left: list[LeftAlone]) -> Outcome:
        tasks = self.tasks
        with tasks.to_write() as catalog, changing(catalog, request) as journal:
            still(catalog, {step.task.id: step.row for step in steps})
            for step in steps:
                catalog.change(step.row, **step.new)
        changed = [step.task.id for step in steps if step.changes]
        report = self.report(request.params, steps, left) | undo_id(journal, request)
        touched = tuple(changed or (step.task.id for step in steps))
        warnings = told(left) + tasks.tell(changed, request.run_id)
        return Outcome(report=report, warnings=warnings, artifacts=touched)


class SetDue(SetColumn[DueParams]):
    """Give many tasks one day, or none, in one change.

    A repeating task goes to its rule's first day from then on; one that is done or dropped is
    left as it is, which is said. --dry-run says what would change."""

    name = "work.set_due"
    params_cls = DueParams
    history_keys = ("due", "changed", "unchanged", "left", "dry_run")
    tables = {
        "tasks": {"id": str, "title": str, "was": str, "due": str, "repeats": str,
                  "changes": bool, "why": str}
    }  # fmt: skip
    WHAT = "due"

    def begin(self, p: DueParams) -> None:
        self.day = asked_day(p)

    def steps(self, p: DueParams, found: Sequence[tuple[Task, TaskRow]]) -> list[Step | LeftAlone]:
        return [self.step(task, row) for task, row in found]

    def step(self, task: Task, row: TaskRow) -> Step | LeftAlone:
        if row.closed:
            return LeftAlone(task.id, task.title, row.status, row)
        rule = rule_of(row, clock.today())
        if self.day is None or rule is None:
            day = None if self.day is None else str(self.day)
            return Step(task=task, row=row, new={"due": day})
        if (to := moved_to(row, rule, self.day)) is None:
            return LeftAlone(task.id, task.title, ENDS, row)
        new = {"due": str(to.due)}
        if to.repeat != rule:
            new["repeat"] = to.repeat.text
        return Step(task=task, row=row, new=new)

    def report(self, p: DueParams, steps: Sequence[Step], left: Sequence[LeftAlone]) -> Report:
        return {
            "due": None if self.day is None else str(self.day),
            **super().report(p, steps, left),
        }

    def line(self, step: Step) -> Report:
        rule = rule_of(replace(step.row, **step.new), clock.today())
        return super().line(step) | {"repeats": None if rule is None else rule.words}


def asked_day(p: DueParams) -> date | None:
    """The day asked for; None for `none`."""
    return None if p.due.strip().casefold() in CLEARED else parse_day(p.due, "due", clock.today())


class SetPriority(SetColumn[PriorityParams]):
    """Give many tasks one priority in one change.

    One that is done or dropped is left as it is, which is said. --dry-run says what would
    change."""

    name = "work.set_priority"
    params_cls = PriorityParams
    history_keys = ("priority", "changed", "unchanged", "left", "dry_run")
    tables = {
        "tasks": {"id": str, "title": str, "was": str, "priority": str, "changes": bool,
                  "why": str}
    }  # fmt: skip
    WHAT = "priority"

    def steps(
        self, p: PriorityParams, found: Sequence[tuple[Task, TaskRow]]
    ) -> list[Step | LeftAlone]:
        return [
            LeftAlone(task.id, task.title, row.status, row)
            if row.closed
            else Step(task=task, row=row, new={"priority": p.priority})
            for task, row in found
        ]

    def report(self, p: PriorityParams, steps: Sequence[Step], left: Sequence[LeftAlone]) -> Report:
        return {"priority": p.priority, **super().report(p, steps, left)}


HANDLERS = (SetDue, SetPriority)
