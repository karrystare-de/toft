"""What comes after a repeating task that is done: another task, made in the same change.

**Its date** is the rule's first one after the day the task was due, and after today: a weekly task
done three weeks late comes back once, not three times, and one done early comes back after the day
it was due. Dates passed over so use up a rule's `COUNT`. With no due date the rule counts from
today. When the rule has ended, none is made.

**It takes along** the title, the tags, the priority, the rule, the description and the links from
it, but for `supersedes`, which would replace what it names again. It takes a new copy of each
subtask that was not dropped or archived, open, its date moved by as many days. What the done one
waited for, the runs that touched it and the links to it stay with it.

Its artifacts are made first and its rows are written with the `done`, in one transaction. A call
killed between the two leaves the old task as it was, and artifacts with no row, which
`work.doctor` finds."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.repeats import Repeat, parse_repeat
from toft_work.catalog import TaskRow
from toft_work.tasks import Task, Tasks


@dataclass(frozen=True)
class Next:
    """When a repeating task comes back, and the rule from then on."""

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


@dataclass(frozen=True)
class Made:
    """The tasks made to follow one: their rows, not written yet, the next one's first; and what
    could not go along."""

    rows: tuple[TaskRow, ...]
    warnings: tuple[Issue, ...] = ()

    @property
    def ids(self) -> list[str]:
        return [row.id for row in self.rows]


@dataclass
class Making:
    """The artifacts of the tasks a change makes, removed again if it is not made after all."""

    tasks: Tasks
    ids: list[str] = field(default_factory=list)

    def one(self, title: str, tags: str = "") -> str:
        id_ = self.tasks.register(title, tags)
        self.ids.append(id_)
        return id_

    def take_back(self) -> None:
        ids, self.ids = self.ids, []
        self.tasks.unregister(ids)


def make_next(making: Making, task: Task, row: TaskRow, following: Next) -> Made:
    """The artifacts of the task that follows `task`, and of its subtasks, and their rows."""
    tasks = making.tasks
    catalog = tasks.catalog()
    assert catalog is not None  # `row` is from it
    with catalog:
        # one whose own next is made already has gone along as that one
        subs = [s for s in catalog.subtasks(row.id) if s.status != "dropped" and not s.next_id]
    about = tasks.about([row.id, *(sub.id for sub in subs)])
    due = str(following.due)
    moved = (following.due - date.fromisoformat(row.due)).days if row.due else 0
    made = [
        replace(
            _again(row, making.one(task.title, about[row.id]["tags"] if row.id in about else "")),
            due=due,
            repeat=following.repeat.text,
        )
    ]
    for sub in subs:
        # its artifact is lost, which `work.doctor` finds, or it was archived
        if sub.id not in about or about[sub.id]["status"] != "active":
            continue
        id_ = making.one(about[sub.id]["name"], about[sub.id]["tags"])
        later = replace(_again(sub, id_), parent_id=made[0].id)
        made.append(replace(later, due=_moved(sub.due, moved)))
    return Made(tuple(made), _links_along(tasks, row.id, made[0].id))


def _again(row: TaskRow, id_: str) -> TaskRow:
    """The task again under a new id, open."""
    return TaskRow(
        id=id_, parent_id=row.parent_id, due=row.due, priority=row.priority, repeat=row.repeat,
        description=row.description,
    )  # fmt: skip


def _moved(due: str | None, days: int) -> str | None:
    if due is None:
        return None
    try:
        return str(date.fromordinal(date.fromisoformat(due).toordinal() + days))
    except (ValueError, OverflowError):  # past the calendar's end
        return due


def _links_along(tasks: Tasks, from_: str, to: str) -> tuple[Issue, ...]:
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
