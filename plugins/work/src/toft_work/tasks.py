"""A task as a call names it: by its id, by its title in any case, or with `personal:` before
either, from a tenant, for one of personal's (to read only).

A title is no key: a task that repeats has the same one each time, and any two may. A title names
the task that has it alone, or alone among those not done or dropped; else TASK_AMBIGUOUS lists
them with their ids. What a task has of its artifact is `toft_work.titled`'s."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.personal import PREFIX, own_part
from toft.core.titles import checked_title, closest
from toft_work.catalog import ListedTask, TaskRow, Wanted, WorkCatalog
from toft_work.params import TASK, invalid
from toft_work.titled import EVERY, Held, Titled, Words

EXAMPLE = 'toft work create "Reply to the DBA"'
SHOWN = 10  # of the tasks a title names, how many a hint lists


@dataclass(frozen=True)
class Task(Held[TaskRow]):
    """A task, by what its artifact says of it and its row."""

    words = Words(
        "TASK", "a task", "title", "toft work show", "toft work list", "toft work list --title PART"
    )


@dataclass(frozen=True)
class LeftAlone:
    """A task that a change to many leaves as it is: why, in a few words; and its title and its row
    as it is now, while it has them."""

    id: str
    title: str | None
    why: str
    row: TaskRow | None = None


ARCHIVED = "archived meanwhile"
GONE = "gone"  # making it was undone
_LEFT = {"TASK_ARCHIVED": ARCHIVED, "TASK_NOT_FOUND": GONE}


class Tasks(Titled[TaskRow]):
    """The tasks a call reaches: its level's own and, from a tenant, personal's."""

    TYPE = TASK
    HELD = Task
    ROW = TaskRow

    def new_title(self, title: str, operation: str) -> str:
        """`checked_title` of what `operation` was given, kept out of run history: from a tenant,
        `personal:TITLE` is PERSONAL_READ_ONLY, as it is where a task is named."""
        self.refuse_personal(title, operation)
        title = checked_title(title, "title", EXAMPLE)
        self.unsaid(title)
        return title

    def to_change(self, task: str, operation: str) -> Task:
        """The task `task` names, whole and active, for `operation` to change: PERSONAL_READ_ONLY
        for one of personal's, before anything is looked up."""
        self.refuse_personal(task, operation)
        return self.named(task).to_change

    def all_to_change(
        self, tasks: Sequence[str], operation: str, seen: Collection[str] = ()
    ) -> tuple[list[Task], list[LeftAlone]]:
        """Each task `tasks` names, once, for `operation` to change. One that can't be named or
        changed refuses them all, and its message says which of them it is; but one whose id is in
        `seen` was there a moment ago: when it is gone or archived by now, it is left. A key of
        `seen` that is the id of none of them is refused: else nobody would hear that it says
        nothing."""
        for task in tasks:
            self.refuse_personal(task, operation)
        ids = [own_part(task) for task in tasks if is_id(own_part(task))]
        rows, about = self.rows(ids), self.about(ids)
        found: dict[str, Task] = {}
        left: dict[str, LeftAlone] = {}
        for at, task in enumerate(tasks, 1):
            key = own_part(task)
            try:
                if key in rows and key in about:  # so many ids take one read, not one each
                    one = Task(about[key], rows[key], personal=False)
                else:
                    one = self.named(task)
                found.setdefault(one.id, one.to_change)
            except HandlerError as exc:
                if is_id(key) and key in seen and exc.code in _LEFT:
                    title = str(about[key]["name"]) if key in about else None
                    left[key] = LeftAlone(key, title, _LEFT[exc.code], rows.get(key))
                    continue
                if len(tasks) > 1:
                    exc.message = f"task {at} of {len(tasks)}: {exc.message}"
                raise
        if any(key not in found and key not in left for key in seen):
            raise invalid(
                "`seen` has a key that is the id of no task in `tasks`",
                "Give it the `id` and the `edit` that the list has: toft --json work list",
            )
        return list(found.values()), list(left.values())

    def each(self, refs: Collection[str]) -> tuple[dict[str, ListedTask], tuple[Issue, ...]]:
        """The tasks of `refs` (ids as the call's level names them), by those, with how many
        subtasks each has. A tenant's initiative may have one of personal's: when personal's
        can't be read, a warning says so."""
        found: dict[str, ListedTask] = {}
        warnings: list[Issue] = []
        for personal, before in ((False, ""), (True, PREFIX)):
            ids = [own_part(ref) for ref in refs if ref.startswith(PREFIX) == personal]
            if not ids:
                continue
            try:
                catalog = self.catalog(personal=personal)
                if catalog is None:
                    continue
                with catalog:
                    away = self.put_away(personal=personal)
                    listed, _ = catalog.listed(Wanted(subtasks=True, among=ids, but=away), EVERY)
            except HandlerError as exc:
                if not personal:
                    raise
                message = f"personal's tasks are left out: {exc.message}"
                warnings.append(Issue(exc.code, message, exc.hint, exc.category))
                continue
            found |= {before + one.row.id: one for one in listed}
        return found, tuple(warnings)

    def parts(self, refs: Collection[str]) -> dict[str, list[str]]:
        """The subtasks of `refs`, ids as the call's level names them: they go one level deep.
        Those of personal's are left out when it can't be read: who reads its tasks says so."""
        found: dict[str, list[str]] = {}
        for personal, before in ((False, ""), (True, PREFIX)):
            ids = [own_part(ref) for ref in refs if self.is_personal(ref) == personal]
            if not ids:
                continue
            try:
                catalog = self.catalog(personal=personal)
                if catalog is None:
                    continue
                with catalog:
                    parts = catalog.parts(ids)
            except HandlerError:
                if not personal:
                    raise
                continue
            for parent, id_ in parts:
                found.setdefault(before + parent, []).append(before + id_)
        return found

    def titles(self, refs: Collection[str]) -> dict[str, str]:
        """The titles of `refs`, by them; without those whose artifact was lost."""
        found = {}
        for personal in (False, True):
            ids = [own_part(ref) for ref in refs if self.is_personal(ref) == personal]
            found |= {one["id"]: one["name"] for one in self.about(ids, personal=personal).values()}
        return found

    def named(self, task: str) -> Task:
        """The task `task` names."""
        personal, key = self.is_personal(task), own_part(task)
        if is_id(key) and (found := self.by_id(key, personal=personal)) is not None:
            return found
        self.unsaid(task, key)
        found = self.by_id(self.titled(key, personal=personal), personal=personal)
        if found is None:  # it went between the two reads
            raise self.not_found(key, personal=personal)
        return found

    def titled(self, title: str, *, personal: bool) -> str:
        """The id of the task `title` names; TASK_AMBIGUOUS, with each one's id, status and date,
        when it names several."""
        with_title = self.find(personal, name=title, exact=True, status="all")
        here = [one for one in with_title if one["status"] == "active"] or with_title
        if not here:
            raise self.not_found(title, personal=personal)
        rows = self.rows([own_part(one["id"]) for one in here], personal=personal)
        left = [i for i, row in rows.items() if not row.closed]
        ids = left if len(left) == 1 else [own_part(one["id"]) for one in here]
        if len(ids) == 1:
            return ids[0]
        listed = []
        for id_ in sorted(ids, key=lambda i: i in left, reverse=True)[:SHOWN]:
            row = rows.get(id_)
            says = "" if row is None else f" ({row.status}{f', due {row.due}' if row.due else ''})"
            listed.append((PREFIX if personal else "") + id_ + says)
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "TASK_AMBIGUOUS",
            f"{len(ids)} tasks have that title",
            f"Pass the id of the one you mean: {', '.join(listed)}",
        )

    def not_found(self, title: str, *, personal: bool) -> HandlerError:
        """TASK_NOT_FOUND, with the closest title there is at that level."""
        listed = self.context.dispatch("work.names", check=False).report.get("tasks", ())
        titles = [r["name"] for r in listed]
        level = [t for t in titles if t.startswith(PREFIX) == personal]
        near = closest(title, level)
        if not near and not personal:  # is it one of personal's?
            near = closest(title, [t for t in titles if t.startswith(PREFIX)])
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "TASK_NOT_FOUND",
            "no task has that title or id",
            f"{near} List them: toft work list (--status all for the done ones too).".lstrip(),
        )

    def put_away(self, *, personal: bool = False) -> set[str]:
        """The tasks no list shows: archived with `toft artifacts set-status`, or superseded."""
        away = [
            one for status in ("archived", "superseded")
            for one in self.find(personal, status=status)
        ]  # fmt: skip
        return {own_part(one["id"]) for one in away}


def gone() -> HandlerError:
    """A task that was there when the call began: making it was undone meanwhile."""
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "TASK_NOT_FOUND",
        "the task is gone: making it was just undone",
        "List what there is: toft work list",
    )


def subtask_depth(why: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "SUBTASK_DEPTH", why, hint)


def refuse_parent(catalog: WorkCatalog, parent: str, child: str | None = None) -> None:
    """SUBTASK_DEPTH when `parent` can't have `child` (a new task: None) as a subtask, as they
    are now: subtasks go one level deep."""
    row = catalog.task(parent)
    if row is None:  # undone just now
        raise gone()
    if row.parent_id is not None:
        raise subtask_depth(
            "a subtask has no subtasks of its own",
            f"Subtasks go one level deep: pass the task it is part of, --parent {row.parent_id}",
        )
    if child is not None and parent == child:
        raise subtask_depth("a task is no subtask of itself", "Pass another task's id.")
    if child is not None and catalog.subtasks(child):
        raise subtask_depth(
            "a task with subtasks can't be a subtask itself",
            f"Subtasks go one level deep: move its own first, toft work list --parent {child}",
        )
