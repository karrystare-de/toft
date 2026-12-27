"""What reads initiatives: a list, one with all that belongs to it, the counts of a level, and
what other places ask: the names shell completion takes, the initiatives a thing belongs to, and
the things of one initiative. Each reads what there is and makes nothing.

What belongs to an initiative and when it moved last are read for all of a list at once
(`toft_work.belonging`, `toft_work.moved`), so a list of fifty is three reads of other modules,
not three for each."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PREFIX, from_tenant, own_part
from toft.core.search import check_limit, folded, folded_words, holds_words
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkRead
from toft_work.belonging import RUN, Gathered, Thing, gather, initiatives_of
from toft_work.catalog import INITIATIVE_STATUSES, PRIORITIES, InitiativeRow, ListedTask
from toft_work.initiative_params import (
    INITIATIVE,
    BelongingParams,
    CountsParams,
    InitiativeParams,
    ListParams,
    NamesParams,
    OfParams,
)
from toft_work.initiatives import Initiatives
from toft_work.lateness import TOLD, is_late, is_to_chase, lateness
from toft_work.listing import NAMES, refuse_no_level
from toft_work.moved import MOVES, Move, moves, quiet
from toft_work.params import TASK
from toft_work.titled import REPAIR, key_of

type Line = dict[str, Any]

LINE = {
    "name": str,
    "goal": str,
    "status": str,
    "moved_at": str,
    "moved": str,
    "quiet_days": int,
    "quiet": bool,
    "next": str,
    "next_id": str,
    "next_status": str,
    "next_due": str,
    "next_late": bool,
    "next_to_chase": bool,
    "waiting_for": str,
    "tasks_open": int,
    "tasks_waiting": int,
    "tasks_late": int,
    "things": int,
    "start": str,
    "end": str,
    "closed_at": str,
    "archived": bool,
    "level": str,
    "read_only": bool,
    "id": str,
}


@dataclass(frozen=True)
class Listed:
    """An initiative of a list: its row, what its artifact says, and its level."""

    row: InitiativeRow
    about: Mapping[str, Any]
    personal: bool

    @property
    def ref(self) -> str:
        return (PREFIX if self.personal else "") + self.row.id

    @property
    def archived(self) -> bool:
        return self.about["status"] != "active"


def of_level(
    its: Initiatives, personal: bool, status: str | None = None
) -> tuple[list[Listed], int]:
    """A level's initiatives, and how many have no artifact any more."""
    catalog = its.catalog(personal=personal)
    if catalog is None:
        return [], 0
    with catalog:
        rows = catalog.initiatives(status)
    about = {own_part(one["id"]): one for one in its.find(personal, status="all")} if rows else {}
    its.unsaid(*(own_part(one["name"]) for one in about.values()))
    found = [Listed(row, about[row.id], personal) for row in rows if row.id in about]
    return found, len(rows) - len(found)


def counted(found: Collection[Listed]) -> dict[str, int]:
    """How many have each status; those put away are counted apart."""
    here = Counter(one.row.status for one in found if not one.archived)
    archived = sum(one.archived for one in found)
    return {status: here[status] for status in INITIATIVE_STATUSES} | {"archived": archived}


def soonest(tasks: Mapping[str, ListedTask], of: Collection[str]) -> list[str]:
    """Those `of` its tasks that are to do, what comes next first: what waits is last, then by
    day and priority."""

    def order(id_: str) -> tuple[Any, ...]:
        row = tasks[id_].row
        return (
            row.status == "waiting", row.due is None, row.due or "", PRIORITIES.index(row.priority),
            row.id,
        )  # fmt: skip

    return sorted((id_ for id_ in of if id_ in tasks and not tasks[id_].row.closed), key=order)


class List(WorkRead):
    """List the initiatives with when each moved last and what comes next in it.

    From a tenant, personal's too. One that is done stays here until it is archived."""

    name = "work.initiatives"
    params_cls = ListParams
    tables = {"initiatives": LINE}

    def on_handle(self, request: Request[ListParams]) -> Outcome:
        p, its = request.params, self.initiatives
        check_limit(p.limit)
        in_tenant = refuse_no_level(its, p.level)
        found: list[Listed] = []
        warnings: list[Issue] = []
        counts: dict[str, int] = dict.fromkeys((*INITIATIVE_STATUSES, "archived"), 0)
        for personal in (False, True) if in_tenant else (False,):
            if p.level not in (None, its.level(personal)):
                continue
            try:
                every, lost = of_level(its, personal)
            except HandlerError as exc:
                if not personal or p.level == "personal":
                    raise
                message = f"personal's initiatives are left out: {exc.message}"
                warnings.append(Issue(exc.code, message, exc.hint, exc.category))
                continue
            if lost:
                warnings.append(unregistered(lost))
            for status, n in counted(every).items():
                counts[status] += n
            found += every
        its.unsaid(p.name or "")
        words = folded_words(p.name or "")
        found = [
            one
            for one in found
            if p.status in (None, one.row.status)
            and (p.archived or not one.archived)
            and holds_words(one.about["name"], words)
        ]
        lines, more = self.lines(found)
        report = {"initiatives": lines[: p.limit], "total": len(lines), "counts": counts}
        return Outcome(report=report, warnings=(*warnings, *more))

    def lines(self, found: Sequence[Listed]) -> tuple[list[Line], tuple[Issue, ...]]:
        """Each as a list shows it: by status, and in each the one that moved last first."""
        its = self.initiatives
        gathered, warnings = gather(self.context, [one.ref for one in found])
        last, unread = moves(self.context, self.tasks, gathered)
        its_tasks = {task.id for each in gathered.values() for task in each.tasks}
        tasks, more = self.tasks.each(its_tasks)
        warnings += (*unread, *more)
        lines = [self.line(its, one, gathered[one.ref], last[one.ref], tasks) for one in found]
        lines.sort(key=lambda line: line["moved_at"], reverse=True)
        lines.sort(key=lambda line: INITIATIVE_STATUSES.index(line["status"]))  # stable
        return lines, warnings

    @staticmethod
    def line(
        its: Initiatives,
        one: Listed,
        gathered: Gathered,
        last: Sequence[Move],
        tasks: Mapping[str, ListedTask],
    ) -> Line:
        today, row, names = clock.today(), one.row, {task.id: task.name for task in gathered.tasks}
        left = [(id_, tasks[id_].row) for id_ in soonest(tasks, names)]
        next_id, first = left[0] if left else (None, None)
        return {
            "name": one.about["name"],
            "goal": row.goal,
            "status": row.status,
            **moved_last(one, last),
            "next": names[next_id] if next_id else None,
            "next_id": next_id,
            "next_status": first.status if first else None,
            "next_due": first.due if first else None,
            "next_late": is_late(first, today) if first else False,
            "next_to_chase": is_to_chase(first, today) if first else False,
            "waiting_for": first.waiting_for if first else None,
            "tasks_open": len(left),
            "tasks_waiting": sum(task.status == "waiting" for _, task in left),
            "tasks_late": sum(is_late(task, today) for _, task in left),
            "things": len(gathered.things),
            "start": row.start,
            "end": row.end,
            "closed_at": row.closed_at,
            "archived": one.archived,
            "level": its.level(one.personal),
            "read_only": its.read_only(one.personal),
            "id": one.ref,
        }


def moved_last(one: Listed, last: Sequence[Move]) -> Line:
    """When it moved last and what that was."""
    move = last[0]
    since = quiet(move.at, one.row.status if not one.archived else "")
    return {"moved_at": move.at, "moved": move.what, "quiet_days": since.days, "quiet": since.long}


def unregistered(lost: int) -> Issue:
    return Issue(
        "INITIATIVE_UNREGISTERED",
        f"{lost} initiative(s) are left out: toft's artifacts lost them, and their names",
        f"Bring them back into the lists: {REPAIR}",
        ErrorCategory.CONFLICT,
    )


class Show(WorkRead):
    """Show an initiative: its goal, what comes next, what moved, and all that belongs to it."""

    name = "work.initiative_show"
    params_cls = InitiativeParams
    tables = {
        "tasks": {
            "title": str, "status": str, "due": str, **TOLD, "priority": str,
            "waiting_for": str, "subtasks": int, "subtasks_done": int, "closed_at": str,
            "link_id": str, "id": str,
        },
        "things": {
            "type": str, "kind": str, "name": str, "status": str, "stage": str, "link_id": str,
            "id": str,
        },
        "runs": {
            "operation": str, "about": str, "status": str, "started_at": str, "link_id": str,
            "run_id": str,
        },
        "moves": {"at": str, "what": str, "run_id": str},
    }  # fmt: skip

    def on_handle(self, request: Request[InitiativeParams]) -> Outcome:
        its = self.initiatives
        found = its.named(request.params.initiative)
        row = found.whole
        gathered, warnings = gather(self.context, [found.ref])
        mine = gathered[found.ref]
        moved, unread = moves(self.context, self.tasks, gathered, MOVES)
        last = moved[found.ref]
        runs, unread_too = self.run_lines(mine.of("run"))
        tasks, more = self.task_lines(mine)
        left = [task for task in tasks if task["closed_at"] is None]
        one = Listed(row, found.about, found.personal)
        report = {
            "id": found.ref,
            "name": found.title,
            "goal": row.goal,
            "status": row.status,
            "start": row.start,
            "end": row.end,
            "closed_at": row.closed_at,
            "archived": one.archived,
            **moved_last(one, last),
            "tasks_open": len(left),
            "tasks_waiting": sum(task["status"] == "waiting" for task in left),
            "tasks_late": sum(task["late"] for task in left),
            "tags": list(found.about["tags"]),
            "level": its.level(found.personal),
            "read_only": its.read_only(found.personal),
            "created_at": found.about["created_at"],
            "updated_at": found.about["updated_at"],
            "linked_otherwise": mine.otherwise,
            "tasks": tasks,
            "things": [
                {
                    "type": thing.type,
                    "kind": thing.kind,
                    "name": thing.name,
                    "status": thing.status,
                    "stage": thing.stage,
                    "link_id": thing.link_id,
                    "id": thing.id,
                }
                for thing in mine.things
                if thing.type not in (TASK, "run")
            ],
            "runs": runs,
            "moves": [{"at": move.at, "what": move.what, "run_id": move.run_id} for move in last],
        }
        both = dict.fromkeys((*unread, *unread_too))  # one history, asked twice
        return Outcome(report=report, warnings=(*warnings, *both, *more))

    def task_lines(self, gathered: Gathered) -> tuple[list[Line], tuple[Issue, ...]]:
        """Its tasks: those to do, what comes next first, then the others, the last closed first."""
        named = {thing.id: thing for thing in gathered.tasks}
        by_id, warnings = self.tasks.each(named)
        ended = [id_ for id_ in by_id if by_id[id_].row.closed]
        ended.sort(key=lambda id_: by_id[id_].row.closed_at or "", reverse=True)
        today = clock.today()
        return [
            {
                "title": named[id_].name,
                "status": by_id[id_].row.status,
                "due": by_id[id_].row.due,
                **lateness(by_id[id_].row, today),
                "priority": by_id[id_].row.priority,
                "waiting_for": by_id[id_].row.waiting_for,
                "subtasks": by_id[id_].subtasks,
                "subtasks_done": by_id[id_].subtasks_done,
                "closed_at": by_id[id_].row.closed_at,
                "link_id": named[id_].link_id,
                "id": named[id_].id,
            }
            for id_ in (*soonest(by_id, named), *ended)
        ], warnings

    def run_lines(self, runs: Sequence[Thing]) -> tuple[list[Line], tuple[Issue, ...]]:
        """The runs that are linked to it, the last first."""
        if not runs:
            return [], ()
        links = {run.id.replace(RUN, "", 1): run.link_id for run in runs}
        said = self.context.dispatch("runs.named", ids=list(links))
        lines = [
            {
                "operation": one["operation"],
                "about": one["about"],
                "status": one["status"],
                "started_at": one["started_at"],
                "link_id": links[one["run_id"]],
                "run_id": one["run_id"],
            }
            for one in said.report["runs"]
        ]
        lines.sort(key=lambda line: own_part(line["run_id"]), reverse=True)
        return lines, said.warnings


class Counts(WorkRead):
    """Count the level's initiatives by status, and those put away."""

    name = "work.initiative_counts"
    params_cls = CountsParams

    def on_handle(self, request: Request[CountsParams]) -> Outcome:
        its, level = self.initiatives, request.params.level
        personal = refuse_no_level(its, level) and level == "personal"
        found, _ = of_level(its, personal)
        return Outcome(report=counted(found))


class Names(WorkRead):
    """List the names of the initiatives that are not put away, for completion and pickers.

    Those that go on come first. From a tenant, personal's too, as personal:NAME."""

    name = "work.initiative_names"
    params_cls = NamesParams
    hidden = True

    def on_handle(self, request: Request[NamesParams]) -> Outcome:
        its, words = self.initiatives, folded_words(request.params.typed)
        names: list[Line] = []
        for personal in (False, True) if from_tenant(its.tenant) else (False,):
            try:
                found, _ = of_level(its, personal)
            except HandlerError:
                if not personal:
                    raise
                continue  # an older personal: a list says so, completion has no place to
            names += [
                {
                    "name": one.about["name"],
                    "type": INITIATIVE,
                    "status": one.row.status,
                    "level": its.level(personal),
                    "id": one.ref,
                }
                for one in sorted(
                    found, key=lambda one: (one.row.closed, key_of(one.about["name"]))
                )
                if not one.archived and holds_words(one.about["name"], words)
            ]
        start = folded(request.params.typed)
        names.sort(key=lambda one: not folded(one["name"]).startswith(start))
        return Outcome(report={"initiatives": names[:NAMES]})


class Of(WorkRead):
    """Say which initiatives each of some things belongs to, by whole ids (modules and pages)."""

    name = "work.initiatives_of"
    params_cls = OfParams
    hidden = True

    def on_handle(self, request: Request[OfParams]) -> Outcome:
        found = initiatives_of(self.context, request.params.things)
        report = {
            "things": [
                {
                    "id": id_,
                    "initiatives": [
                        {"id": one.id, "name": one.name, "link_id": one.link_id} for one in each
                    ],
                }
                for id_, each in found.items()
            ]
        }
        return Outcome(report=report)


class Things(WorkRead):
    """List what belongs to an initiative, by id: what a list of another module filters by."""

    name = "work.initiative_things"
    params_cls = BelongingParams
    hidden = True

    def on_handle(self, request: Request[BelongingParams]) -> Outcome:
        p = request.params
        found = self.initiatives.named(p.initiative)
        gathered, warnings = gather(self.context, [found.ref])
        things = [
            {"id": thing.id, "type": thing.type}
            for thing in gathered[found.ref].things
            if p.type in (None, thing.type)
        ]
        report = {"id": found.ref, "name": found.title, "things": things}
        return Outcome(report=report, warnings=warnings)


HANDLERS = (List, Show, Counts, Names, Of, Things)
