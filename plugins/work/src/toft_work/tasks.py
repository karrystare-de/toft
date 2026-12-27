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
from toft.core.titled import EVERY, Words
from toft_work.catalog import ListedTask, TaskRow, Wanted, WorkCatalog
from toft_work.params import TASK, invalid
from toft_work.titled import REPAIR, UPGRADE, Held, Titled


@dataclass(frozen=True)
class Task(Held[TaskRow]):
    """A task, by what its artifact says of it and its row."""

    words = Words(
        code="TASK",
        a="a task",
        many="tasks",
        show="toft work show",
        every="toft work list",
        others=" (--status all for the done ones too).",
        find="toft work list --title PART",
        example='toft work create "Reply to the DBA"',
        repair=REPAIR,
        upgrade=UPGRADE,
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


class Tasks(Titled[Task]):
    """The tasks a call reaches: its level's own and, from a tenant, personal's."""

    TYPE = TASK
    HELD = Task
    ROW = TaskRow
    NAMES = ("work.names", "tasks")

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
                    one = Task(about[key], False, rows[key])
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

    def apart(self, ids: Collection[str], *, personal: bool) -> dict[str, tuple[bool, str]]:
        """Whether a task is not done or dropped yet; its status and its date."""
        return {
            id_: (not row.closed, f" ({row.status}{f', due {row.due}' if row.due else ''})")
            for id_, row in self.rows(ids, personal=personal).items()
        }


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
