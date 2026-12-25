"""What comes after a repeating task that is done: another task, made in the same change.

**Its date** is the rule's first one after the day the task was due, and after today: a weekly task
done three weeks late comes back once, not three times, and one done early comes back after the day
it was due. Dates passed over so use up a rule's `COUNT`. With no due date the rule counts from
today. When the rule has ended, none is made.

**It takes along** the title, the tags, the priority, the rule, the description and the links from
it, but for `supersedes`, which would replace what it names again. It takes a new copy of each
subtask that was not dropped or archived, open, its date moved by as many days. What the done one
waited for, the runs that touched it and the links to it stay with it.

Its artifacts are made first and its rows are written with the `done`, in one transaction, so a
call killed between the two leaves the old task as it was (`toft_work.halfway`)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.repeats import Repeat, parse_repeat
from toft_work.catalog import TaskRow
from toft_work.halfway import Making
from toft_work.tasks import Task, Tasks
from toft_work.titled import Titled


@dataclass(frozen=True)
class Next:
    """When a repeating task comes back, or the day it is moved to, and the rule from then on."""

    due: date
    repeat: Repeat


def rule_of(row: TaskRow, today: date) -> Repeat | None:
    """The task's repeat rule; None when it has none, or one toft can't read (`work.doctor` finds
    it)."""
    if row.repeat is None:
        return None
    try:
        return parse_repeat(row.repeat, "repeat", today)
    except HandlerError:
        return None


def next_of(row: TaskRow, today: date) -> Next | None:
    """When the task comes back if it is done today; None when it doesn't repeat, when its next
    one is made already, and when its rule has ended."""
    rule = rule_of(row, today)
    if rule is None or row.next_id is not None:
        return None
    first = date.fromisoformat(row.due) if row.due else today
    for passed, day in enumerate(rule.dates(first)):
        if passed and day > today:
            return Next(day, rule.left(passed))
    return None


def first_day(rule: Repeat, from_: date) -> date:
    """The rule's first day from `from_` on, whatever its end."""
    endless = replace(rule.on(from_), until=None, count=None)
    days = endless.dates(date.fromordinal(from_.toordinal() - 1))
    next(days)  # the day before, which `dates` gives as it was given
    return next(days)


def moved_to(row: TaskRow, rule: Repeat, to: date) -> Next | None:
    """Where a repeating task goes when it is moved to `to` or the rule's first day after it; None
    when the rule has ended by then. The dates it passes over use up a rule's `COUNT`, as those of
    one that is done late do."""
    due = date.fromisoformat(row.due) if row.due else None
    if due == to:
        return Next(to, rule)
    day = first_day(rule, to)
    if rule.until is not None and day > rule.until:
        return None
    if due is None or day <= due or rule.count is None:
        return Next(day, rule)
    for passed, one in enumerate(rule.dates(due)):
        if one == day:
            return Next(day, rule.left(passed))
    return None


@dataclass(frozen=True)
class Again:
    """A task that is to be made again: its title and tags, and its row but for its ids."""

    title: str
    tags: str
    row: TaskRow


def again(tasks: Tasks, task: Task, row: TaskRow, following: Next) -> list[Again]:
    """What follows `task` once it is done: the next one, and then its subtasks. Nothing is made."""
    catalog = tasks.catalog()
    assert catalog is not None  # `row` is from it
    with catalog:
        # one whose own next is made already has gone along as that one
        subs = [s for s in catalog.subtasks(row.id) if s.status != "dropped" and not s.next_id]
    about = tasks.about([row.id, *(sub.id for sub in subs)])
    due = str(following.due)
    moved = (following.due - date.fromisoformat(row.due)).days if row.due else 0
    first = replace(_again(row), due=due, repeat=following.repeat.text)
    return [
        Again(task.title, about[row.id]["tags"] if row.id in about else "", first),
        *(
            Again(about[s.id]["name"], about[s.id]["tags"],
                  replace(_again(s), due=_moved(s.due, moved)))
            for s in subs
            # one's artifact is lost, which `work.doctor` finds, or it was archived
            if s.id in about and about[s.id]["status"] == "active"
        ),
    ]  # fmt: skip


@dataclass(frozen=True)
class Made:
    """The tasks made to follow one: their rows, not written yet, the next one's first; and what
    could not go along."""

    rows: tuple[TaskRow, ...]
    warnings: tuple[Issue, ...] = ()


def make_next(making: Making, done: str, tasks: list[Again]) -> Made:
    """The artifacts of the task that follows the one `done`, and of its subtasks, and their
    rows."""
    first, *subs = (replace(one.row, id=making.one(one.title, one.tags)) for one in tasks)
    rows = (first, *(replace(sub, parent_id=first.id) for sub in subs))
    return Made(rows, _links_along(making.its, done, first.id))


def _again(row: TaskRow) -> TaskRow:
    """The task again, open, and with no id yet."""
    return TaskRow(
        id="", parent_id=row.parent_id, due=row.due, priority=row.priority, repeat=row.repeat,
        description=row.description,
    )  # fmt: skip


def _moved(due: str | None, days: int) -> str | None:
    return None if due is None else str(date.fromisoformat(due) + timedelta(days=days))


def _links_along(tasks: Titled[Any], from_: str, to: str) -> tuple[Issue, ...]:
    """Link the next one as the done one is. A link that can't be made again (what it led to is
    gone) is a warning: the task is what matters."""
    links = tasks.context.dispatch("artifacts.related", id=from_, direction="out").report["links"]
    told = [
        tasks.context.dispatch(
            "artifacts.link", check=False, source=to, type=link["type"], target=link["id"]
        )
        for link in links
        if link["type"] != "supersedes"
    ]
    return tuple(
        Issue(e.code, f"a link did not go along to the next task: {e.message}", e.hint, e.category)
        for one in told
        for e in one.errors
    )
