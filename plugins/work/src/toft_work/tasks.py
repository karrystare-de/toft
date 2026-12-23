"""A task as a call names it: by its id, by its title in any case, or with `personal:` before
either, from a tenant, for one of personal's (to read only).

A title is no key: a task that repeats has the same one each time, and any two may. A title names
the task that has it alone, or alone among those not done or dropped; else TASK_AMBIGUOUS lists
them with their ids.

A task's artifact and its row in the work catalog are brought together here and nowhere else. An
error never says a title in its message, and what a title is given to (another module's operation,
a hint) is marked first, so run history keeps none (`Tasks.unsaid`)."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.personal import (
    PREFIX,
    from_tenant,
    level_catalog,
    own_part,
    personal_part,
    refuse_change,
)
from toft.core.tenant import TenantContext
from toft.core.titles import checked_title, closest, of_title
from toft.dispatch import HandlerContext
from toft_work import clock
from toft_work.catalog import TaskRow, WorkCatalog
from toft_work.params import TASK

UPGRADE = "toft --tenant personal work list"
REPAIR = "toft work doctor --repair"
EXAMPLE = 'toft work create "Reply to the DBA"'
MAKING_S = 60  # far more than making a task takes
EVERY = 2**31  # as a limit of artifacts, all there are: a limit never changes what a name means
SHOWN = 10  # of the tasks a title names, how many a hint lists


@dataclass(frozen=True)
class Task:
    """A task: what its artifact says of it (`name`, `status`, `tags`), its row in the work
    catalog (None: a change to it stopped halfway), and whether it is one of personal's, read from a
    tenant."""

    about: Mapping[str, Any]
    row: TaskRow | None
    personal: bool

    @property
    def ref(self) -> str:
        """Its id, as the call's level names it."""
        return str(self.about["id"])

    @property
    def id(self) -> str:
        """Its id at its own level."""
        return own_part(self.ref)

    @property
    def title(self) -> str:
        return str(self.about["name"])

    @property
    def whole(self) -> TaskRow:
        """Its row; TASK_UNFINISHED when it has none: a change stopped halfway, or it was lost."""
        if self.row is None:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "TASK_UNFINISHED",
                "that task has only its title: a change to it stopped halfway",
                f"Put it right: {REPAIR} (toft work doctor says first what it does).",
            )
        return self.row

    @property
    def to_change(self) -> Task:
        """Itself, refused before anything is worked out when it takes no change."""
        self.whole  # noqa: B018 - refused when it has no row
        refuse_archived(self.about)
        return self


def refuse_archived(about: Mapping[str, Any]) -> None:
    """TASK_ARCHIVED for a task its owner put away, which no list shows: a change of it would be
    seen by nobody."""
    if about["status"] != "active":
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "TASK_ARCHIVED",
            f"the task {about['id']} is {about['status']}, so it takes no change",
            f"Make it active again first: toft artifacts set-status {about['id']} active",
        )


class Tasks:
    """The tasks a call of `context` reaches: its level's own and, from a tenant, personal's."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context
        assert isinstance(context.tenant, TenantContext)  # every work operation needs one
        self.tenant: TenantContext = context.tenant

    # -- the catalog -------------------------------------------------------------------------

    def catalog(self, *, personal: bool = False) -> WorkCatalog | None:
        """The level's catalog, or personal's read-only; None when it has none yet. The caller
        closes it."""
        return level_catalog(WorkCatalog, self.tenant, UPGRADE, personal=personal)

    def to_write(self) -> WorkCatalog:
        """The level's own catalog, made when it is missing. The caller closes it."""
        return WorkCatalog.for_tenant(self.tenant)

    def rows(self, ids: Collection[str], *, personal: bool = False) -> dict[str, TaskRow]:
        catalog = self.catalog(personal=personal)
        if catalog is None:
            return {}
        with catalog:
            return catalog.tasks(ids)

    # -- which task ----------------------------------------------------------------------------

    def unsaid(self, *words: str) -> None:
        """Keep each of the owner's words out of this call's run history and log."""
        for text in words:
            self.context.mark_secret(text)

    def is_personal(self, task: str) -> bool:
        return personal_part(task) is not None and from_tenant(self.tenant)

    def new_title(self, title: str, operation: str) -> str:
        """`checked_title` of what `operation` was given, kept out of run history: from a tenant,
        `personal:TITLE` is PERSONAL_READ_ONLY, as it is where a task is named."""
        refuse_change(self.is_personal(title.strip()), operation)
        title = checked_title(title, "title", EXAMPLE)
        self.unsaid(title)
        return title

    def to_change(self, task: str, operation: str) -> Task:
        """The task `task` names, whole and active, for `operation` to change: PERSONAL_READ_ONLY
        for one of personal's, before anything is looked up."""
        refuse_change(self.is_personal(task), operation)
        return self.named(task).to_change

    def all_to_change(self, tasks: Sequence[str], operation: str) -> list[Task]:
        """Each task `tasks` names, once, for `operation` to change. One that can't be named or
        changed refuses them all, and its message says which of them it is."""
        for task in tasks:
            refuse_change(self.is_personal(task), operation)
        ids = [own_part(task) for task in tasks if is_id(own_part(task))]
        rows, about = self.rows(ids), self.about(ids)
        found: dict[str, Task] = {}
        for at, task in enumerate(tasks, 1):
            key = own_part(task)
            try:
                if key in rows and key in about:  # so many ids take one read, not one each
                    one = Task(about[key], rows[key], personal=False)
                else:
                    one = self.named(task)
                found.setdefault(one.id, one.to_change)
            except HandlerError as exc:
                if len(tasks) > 1:
                    exc.message = f"task {at} of {len(tasks)}: {exc.message}"
                raise
        return list(found.values())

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

    def by_id(self, id_: str, *, personal: bool = False) -> Task | None:
        """The task with the id `id_`, or None when no artifact has it."""
        ref = PREFIX + id_ if personal else id_
        got = self.context.dispatch("artifacts.get", check=False, id=ref)
        row = self.rows([id_], personal=personal).get(id_)
        if not got.ok:
            if got.errors[0].code != "ARTIFACT_NOT_FOUND":
                got.raise_for_error()
            if row is not None:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "TASK_UNREGISTERED",
                    "that task is here, but toft's artifacts lost it, and its title with it",
                    f"Bring it back into the lists: {REPAIR}",
                )
            return None
        about = got.report
        if own_part(str(about["id"])) != id_:
            return None  # it named another one, by the first part of its name
        if about["type"] != TASK:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NOT_A_TASK",
                f"that id is a {about['type']}'s, not a task's",
                "Find the task: toft work list --title PART",
            )
        self.unsaid(str(about["name"]))
        return Task(about, row, personal)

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
        self.unsaid(*(own_part(t) for t in titles if near and f"`{t}`" in near))
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "TASK_NOT_FOUND",
            "no task has that title or id",
            f"{near} List them: toft work list (--status all for the done ones too).".lstrip(),
        )

    # -- what artifacts keep of them -------------------------------------------------------------

    def find(self, personal: bool, **params: Any) -> list[dict[str, Any]]:
        """The tasks' artifacts of one level that `artifacts.find` finds, their titles kept out of
        run history."""
        if "name" in params:
            self.unsaid(params["name"])
            if personal:
                params["name"] = PREFIX + params["name"]
        level = "personal" if personal or not from_tenant(self.tenant) else "tenant"
        found = self.context.dispatch(
            "artifacts.find", type=TASK, level=level, limit=EVERY, **params
        )
        return list(found.report["artifacts"])

    def about(self, ids: Collection[str], *, personal: bool = False) -> dict[str, dict[str, Any]]:
        """What the artifacts of `ids` say (their title in `name`), by their id."""
        if not ids:
            return {}
        rows = self.find(personal, ids=list(ids), status="all")
        self.unsaid(*(own_part(one["name"]) for one in rows))
        return {own_part(one["id"]): one for one in rows}

    def marks(self, ids: Collection[str]) -> dict[str, dict[str, Any]]:
        """What tells whether anyone did anything to each of `ids` by another door than this
        module's: a tag, a link, a description, a pin (`artifacts.marks`)."""
        if not ids:
            return {}
        found = self.context.dispatch("artifacts.marks", ids=list(ids)).report["artifacts"]
        return {one["id"]: dict(one) for one in found}

    def put_away(self, *, personal: bool = False) -> set[str]:
        """The tasks no list shows: archived with `toft artifacts set-status`, or superseded."""
        away = [
            one for status in ("archived", "superseded")
            for one in self.find(personal, status=status)
        ]  # fmt: skip
        return {own_part(one["id"]) for one in away}

    def register(self, title: str, tags: str = "") -> str:
        """Make a task's artifact; its id. Its row is written after it, so a task in the work
        catalog always has its title (`toft_work.halfway`: one that gets no further)."""
        self.unsaid(title)
        try:
            made = self.context.dispatch(
                "artifacts.register", type=TASK, name=title, tags=[tags] if tags else None
            )
        except HandlerError as exc:
            raise of_title(exc) from None
        return str(made.report["id"])

    def rename(self, id_: str, title: str, was: str) -> None:
        """Give the task that has the title `was` another. TASK_RENAMED when someone else did
        meanwhile: theirs stays."""
        self.unsaid(title, was)
        try:
            self.context.dispatch("artifacts.rename", id=id_, name=title, expected=was)
        except HandlerError as exc:
            if exc.code != "ARTIFACT_RENAMED":
                raise of_title(exc) from None
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "TASK_RENAMED",
                "someone else gave the task another title meanwhile, so it keeps that one",
                f"See the title it has: toft work show {id_}",
            ) from None

    def unregister(self, ids: Iterable[str]) -> list[Issue]:
        """Remove the artifacts of tasks that have no row (any more); why one can't be."""
        gone = [self.context.dispatch("artifacts.remove", check=False, id=id_) for id_ in ids]
        return [
            Issue(e.code, f"a task that was taken away still has its title: {e.message}",
                  f"Take that away too: {REPAIR}", e.category)
            for one in gone for e in one.errors
        ]  # fmt: skip

    def tell(self, ids: Sequence[str]) -> tuple[Issue, ...]:
        """Say that the tasks changed, so each is the first of a list by its last change. They
        are changed already: a failure is a warning."""
        if not ids:
            return ()
        told = self.context.dispatch("artifacts.touch", check=False, ids=list(ids))
        return tuple(
            Issue(e.code, f"it is changed, but lists show its old time: {e.message}", e.hint,
                  e.category)
            for e in told.errors
        )  # fmt: skip


def left_halfway(created_at: str) -> bool:
    """Whether a task with no row yet, made then, was left so: one that another process is making
    has its row within the second."""
    return created_at < stamp(clock.now() - timedelta(seconds=MAKING_S))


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
