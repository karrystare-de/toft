"""What reads tasks: a list, one task with all there is about it, the counts of a level, and the
titles shell completion takes. Each reads what there is and makes nothing.

The work catalog filters, sorts and cuts a list, and artifacts gives the titles of what is left, so
a list costs the same however many tasks were done. Personal's are read apart from the tenant's:
whatever is wrong with its catalogs is a warning, and the tenant's own list stands."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date, timedelta
from itertools import islice
from typing import Any

from toft.contracts import Issue
from toft.core.ages import AGE, parse_age, stamp
from toft.core.days import DAY_HINT, begins, monday, parse_day
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import PREFIX, from_tenant, own_part
from toft.core.search import check_limit, folded, folded_words, holds_words
from toft.core.titled import EVERY
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkRead
from toft_work.belonging import In, gather, initiatives_of
from toft_work.catalog import CLOSED, PRIORITIES, STATUSES, ListedTask, TaskRow, Wanted
from toft_work.lateness import OWN, TOLD, late, lateness, to_chase
from toft_work.params import TASK, CountsParams, ListParams, NamesParams, TaskParams, invalid
from toft_work.repeating import rule_of
from toft_work.tasks import Tasks
from toft_work.titled import REPAIR, Titled

type Line = dict[str, Any]
LEFT = tuple(status for status in STATUSES if status not in CLOSED)  # still to do
RANGE = ".."
CLOSED_HINT = "Write an age (7d, 12h), a day (2026-12-14), or two: 2026-12-14..2026-12-20."
COMING = 3  # of the days a rule falls on, how many a task's page says
NAMES = 1_000  # the titles shell completion takes

LINE = {
    "title": str,
    "status": str,
    "due": str,
    **TOLD,
    "priority": str,
    "repeats": str,
    "waiting_for": str,
    "subtasks": int,
    "subtasks_done": int,
    "part_of": str,
    "parent_id": str,
    "initiatives": list,
    "initiative_ids": list,
    "tags": list,
    "closed_at": str,
    "level": str,
    "read_only": bool,
    "edit": int,  # grows with each change of it: what a change to many takes as `seen`
    "id": str,
}


def words_of(row: TaskRow, today: date) -> str | None:
    rule = rule_of(row, today)
    return None if rule is None else rule.words


def due_days(text: str, today: date) -> dict[str, Any]:
    """The `Wanted` fields for `--due`: late, overdue, today, week, none, a day or two days.

    `overdue` is all that was due before today, whoever has it to do; `late` alone also says of
    which statuses."""
    word = text.strip().casefold()
    match word:
        case "late":
            return late(today)
        case "overdue":
            return {"before": today - timedelta(days=1)}
        case "week":
            return {"after": today, "before": monday(today) + timedelta(days=6)}
        case "none":
            return {"dated": False}
    after, before = _days(text, "due", today)
    return {"after": after, "before": before}


def closed_days(text: str, today: date) -> dict[str, Any]:
    """The `Wanted` fields for `--closed`: an age back from now, a day or two days."""
    if AGE.fullmatch(text):
        return {"closed_since": stamp(clock.now() - parse_age(text, "closed"))}
    try:
        after, before = _days(text, "closed", today)
    except HandlerError as exc:
        if exc.hint == DAY_HINT:
            exc.hint = CLOSED_HINT
        raise
    if after is not None and after > today:  # `fri` is the next one, and so is a day of next year
        raise invalid(
            "`closed` holds days that are still to come",
            CLOSED_HINT,
        )
    return {
        "closed_since": after and stamp(begins(after)),
        "closed_before": before and stamp(begins(before + timedelta(days=1))),
    }


def _days(text: str, field: str, today: date) -> tuple[date | None, date | None]:
    """The first and the last day that `text` holds: one day, or two with `..` between them, of
    which either may be left out."""
    if RANGE not in text:
        day = parse_day(text, field, today)
        return day, day
    first, _, last = text.partition(RANGE)
    ends = [parse_day(end, field, today) if end.strip() else None for end in (first, last)]
    after, before = ends
    if after is None and before is None or (after and before and after > before):
        raise invalid(
            f"`{field}` holds no days",
            "Give the first day and then the last: 2026-12-01..2026-12-24. Either may be left out.",
        )
    return after, before


def refuse_no_level(its: Titled[Any], level: str | None) -> bool:
    """Whether the call is a tenant's; INVALID_PARAMS for the tenant level of a personal one."""
    in_tenant = from_tenant(its.tenant)
    if level == "tenant" and not in_tenant:
        noun, every = its.words.noun, its.words.every.removeprefix("toft ")
        raise invalid(
            f"a personal session has no tenant level: it reads only personal's {noun}s",
            f"Leave out `level`; a tenant's {noun}s are read in its own session "
            f"(toft --tenant NAME {every}).",
        )
    return in_tenant


class List(WorkRead):
    """List the tasks left to do, the soonest due first; filter by status, due date or priority.

    A subtask shows under its task's page, and here when you look for a date or a title, in an
    initiative it belongs to itself, or with --subtasks."""

    name = "work.list"
    params_cls = ListParams
    tables = {"tasks": LINE}

    def on_handle(self, request: Request[ListParams]) -> Outcome:
        p, tasks, today = request.params, self.tasks, clock.today()
        if p.today is not None:
            today = parse_day(p.today, "today", today)
        check_limit(p.limit)
        in_tenant = refuse_no_level(tasks, p.level)
        statuses = LEFT if p.status is None else STATUSES if p.status == "all" else (p.status,)
        days = due_days(p.due, today) if p.due is not None else {}
        of_days = days.pop("statuses", statuses)
        parent = tasks.named(p.parent) if p.parent else None
        within = self.initiatives.named(p.initiative) if p.initiative else None
        only: set[str] | None = None if p.ids is None else {id_.strip() for id_ in p.ids}
        warnings: list[Issue] = []
        if within is not None:
            gathered, left_out = gather(self.context, [within.ref])
            warnings += left_out
            belong = {one.id for one in gathered[within.ref].tasks}
            only = belong if only is None else belong & only
        its: dict[bool, list[str]] = {False: [], True: []}  # personal's too, in a tenant's
        for id_ in only or ():
            its[tasks.is_personal(id_)].append(own_part(id_).upper())
        wanted = Wanted(
            statuses=tuple(status for status in statuses if status in of_days),
            priority=p.priority,
            subtasks=p.subtasks or not (p.due is p.title is p.initiative is p.ids is None),
            parent=parent.id if parent is not None else None,
            **days,
            **(closed_days(p.closed, today) if p.closed is not None else {}),
        )
        report: dict[str, Any] = {"tasks": [], "total": 0, "lost": 0}  # `lost`: by artifacts
        for personal in (False, True) if in_tenant else (False,):
            if p.level not in (None, tasks.level(personal)):
                continue
            if parent is not None and parent.personal != personal:
                continue
            if only is not None:
                if not its[personal]:
                    continue
                wanted = replace(wanted, among=its[personal])
            try:
                level_tasks(tasks, p, wanted, personal, today, report, warnings)
            except HandlerError as exc:
                if not personal or p.level == "personal":
                    raise
                message = f"personal's tasks are left out: {exc.message}"
                warnings.append(Issue(exc.code, message, exc.hint, exc.category))
        lines = report["tasks"]
        lines.sort(key=order)  # stable: each level's are in order already
        del lines[p.limit :]
        return Outcome(report=report, warnings=tuple(warnings))


def order(line: Line) -> tuple[Any, ...]:
    """What is left to do first, the soonest due and then the most pressing first; then what was
    closed, the last one first (`catalog._ORDER`, over two levels)."""
    if line["closed_at"] is not None:
        return (1, _newest_first(line["closed_at"]))
    return (0, line["due"] is None, line["due"] or "", PRIORITIES.index(line["priority"]))


def _newest_first(at: str) -> tuple[int, ...]:
    return tuple(-ord(c) for c in at)


def level_tasks(
    tasks: Tasks,
    p: ListParams,
    wanted: Wanted,
    personal: bool,
    today: date,
    report: dict[str, Any],
    warnings: list[Issue],
) -> None:
    """Add one level's part of the list to `report`."""
    catalog = tasks.catalog(personal=personal)
    if catalog is None:
        return
    with catalog:
        if not p.put_away:
            wanted = replace(wanted, but=tasks.put_away(personal=personal))
        if p.title:
            named = tasks.find(personal, name=own_part(p.title), status="all")
            has = [own_part(one["id"]) for one in named]
            its = has if wanted.among is None else set(has).intersection(wanted.among)
            wanted = replace(wanted, among=its)
        found, total = catalog.listed(wanted, p.limit)
        report["total"] += total
    ids = {one.row.id for one in found} | {one.row.parent_id for one in found}
    about = tasks.about([id_ for id_ in ids if id_ is not None], personal=personal)
    belong = initiatives_of(tasks.context, [one["id"] for one in about.values()])
    level, read_only = tasks.level(personal), tasks.read_only(personal)
    lost = 0
    for one in found:
        if one.row.id not in about:
            lost += 1
            continue
        report["tasks"].append(
            line(one, about, today, belong) | {"level": level, "read_only": read_only}
        )
    if lost:
        report["lost"] += lost
        warnings.append(
            Issue(
                "TASK_UNREGISTERED",
                f"{lost} task(s) are left out: toft's artifacts lost them, and their titles",
                f"Bring them back into the lists: {REPAIR}",
                ErrorCategory.CONFLICT,
            )
        )


def line(
    one: ListedTask,
    about: dict[str, dict[str, Any]],
    today: date,
    belong: Mapping[str, Sequence[In]],
) -> Line:
    """A task as a list shows it, but for its level."""
    row, artifact = one.row, about[one.row.id]
    prefix = PREFIX if artifact["id"].startswith(PREFIX) else ""
    parent = about.get(row.parent_id or "")
    return {
        "title": artifact["name"],
        "status": row.status,
        "due": row.due,
        **lateness(row, today),
        "priority": row.priority,
        "repeats": words_of(row, today),
        "waiting_for": row.waiting_for,
        "subtasks": one.subtasks,
        "subtasks_done": one.subtasks_done,
        "part_of": None if parent is None else parent["name"],
        "parent_id": None if row.parent_id is None else prefix + row.parent_id,
        "initiatives": [its.name for its in belong[artifact["id"]]],
        "initiative_ids": [its.id for its in belong[artifact["id"]]],
        "tags": artifact["tags"].split(", ") if artifact["tags"] else [],
        "closed_at": row.closed_at,
        "edit": row.edit,
        "id": artifact["id"],
    }


class Show(WorkRead):
    """Show a task: what it says, its subtasks, its links both ways, and when it comes back."""

    name = "work.show"
    params_cls = TaskParams
    tables = {
        "subtasks": {"id": str, "title": str, "status": str, "due": str, "priority": str,
                     "repeats": str},
        "links": {"direction": str, "type": str, "id": str, "name": str},
        "initiatives": {"name": str, "id": str},
    }  # fmt: skip

    def on_handle(self, request: Request[TaskParams]) -> Outcome:
        tasks, today = self.tasks, clock.today()
        found = tasks.named(request.params.task)
        row = found.whole
        catalog = tasks.catalog(personal=found.personal)
        assert catalog is not None  # its row was read from it
        with catalog:
            subs = catalog.subtasks(row.id)
            before = catalog.made_by(row.id)
            after = catalog.task(row.next_id) if row.next_id else None
        near = [row.parent_id, *(one.id for one in (before, after, *subs) if one is not None)]
        about = tasks.about([i for i in near if i], personal=found.personal)

        def other(id_: str | None, one: TaskRow | None = None) -> Line | None:
            if id_ is None or id_ not in about:
                return None
            said = {"id": about[id_]["id"], "title": about[id_]["name"]}
            return said if one is None else said | {"due": one.due, "status": one.status}

        linked = self.context.dispatch("artifacts.related", id=found.ref)
        report = {
            "id": found.ref,
            "title": found.title,
            "status": row.status,
            "due": row.due,
            **lateness(row, today),
            "priority": row.priority,
            "repeat": row.repeat,
            "repeats": words_of(row, today),
            "coming": [str(day) for day in coming(row, today)],
            "waiting_for": row.waiting_for,
            "part_of": other(row.parent_id),
            "subtasks": [
                {
                    **(other(sub.id, sub) or {}),
                    "priority": sub.priority,
                    "repeats": words_of(sub, today),
                }
                for sub in subs
                if sub.id in about and about[sub.id]["status"] == "active"
            ],
            "previous": other(before.id, before) if before is not None else None,
            "next": other(after.id, after) if after is not None else None,
            "links": linked.report["links"],
            "initiatives": [
                {"id": one.id, "name": one.name, "link_id": one.link_id}
                for one in initiatives_of(self.context, [found.ref])[found.ref]
            ],
            "tags": list(found.about["tags"]),
            "closed_at": row.closed_at,
            "archived": found.about["status"] != "active",
            "level": tasks.level(found.personal),
            "read_only": tasks.read_only(found.personal),
            "created_at": found.about["created_at"],
            "updated_at": found.about["updated_at"],
            "description": row.description,
        }
        return Outcome(report=report, warnings=linked.warnings)


def coming(row: TaskRow, today: date) -> list[date]:
    """The next days a repeating task falls on after the day it is due (with no date, today)."""
    rule = rule_of(row, today)
    if rule is None:
        return []
    first = date.fromisoformat(row.due) if row.due else today
    return list(islice(rule.dates(first), 1, 1 + COMING))


class Counts(WorkRead):
    """Count the level's tasks by status, and those that are late, due today or to chase.

    By status a subtask is in no count: it is a part of its task. With a day of its own it counts
    among the late, those due today and those to chase, as `--due` lists it. A task that waits for
    somebody is to chase from its day on, and neither late nor due today."""

    name = "work.counts"
    params_cls = CountsParams

    def on_handle(self, request: Request[CountsParams]) -> Outcome:
        tasks, today, level = self.tasks, clock.today(), request.params.level
        personal = refuse_no_level(tasks, level) and level == "personal"
        catalog = tasks.catalog(personal=personal)
        none = dict.fromkeys((*STATUSES, "late", "today", "to_chase"), 0)
        if catalog is None:
            return Outcome(report=none)
        with catalog:
            every = Wanted(but=tasks.put_away(personal=personal))

            def due(**days: Any) -> int:
                return sum(catalog.count(replace(every, subtasks=True, **days)).values())

            report = catalog.count(every) | {
                "late": due(**late(today)),
                "today": due(statuses=OWN, after=today, before=today),
                "to_chase": due(**to_chase(today)),
            }
        return Outcome(report=report)


class Names(WorkRead):
    """List the titles of the tasks left to do, for completion: each once.

    From a tenant, personal's too, as personal:TITLE."""

    name = "work.names"
    params_cls = NamesParams
    hidden = True

    def on_handle(self, request: Request[NamesParams]) -> Outcome:
        tasks, typed = self.tasks, request.params.typed
        titles: dict[str, None] = {}
        for personal in (False, True) if from_tenant(tasks.tenant) else (False,):
            try:
                catalog = tasks.catalog(personal=personal)
                if catalog is None:
                    continue
                with catalog:
                    wanted = Wanted(
                        statuses=LEFT, subtasks=True, but=tasks.put_away(personal=personal)
                    )
                    left, _ = catalog.listed(wanted, EVERY)
                about = tasks.about([one.row.id for one in left], personal=personal)
            except HandlerError:
                if not personal:
                    raise
                continue  # an older personal: a list says so, completion has no place to
            for one in left:
                if (artifact := about.get(one.row.id)) is not None:
                    titles[artifact["name"]] = None
        start, words = folded(typed), folded_words(typed)
        found = [title for title in titles if holds_words(title, words)]
        found.sort(key=lambda title: not folded(title).startswith(start))
        return Outcome(report={"tasks": [{"name": t, "type": TASK} for t in found[:NAMES]]})


class Unfinished(WorkRead):
    """Tell how many of the level's own tasks have only their title, so that no list has them.

    What made one stopped halfway, as a kill does, or its row was lost: toft work doctor says which,
    and what its repair does."""

    name = "work.unfinished"
    params_cls = Params
    hidden = True

    def on_handle(self, request: Request[Params]) -> Outcome:
        tasks = self.tasks
        titled = {str(one["id"]) for one in tasks.find(False)}  # before the rows: one comes after
        if titled and (catalog := tasks.catalog()) is not None:
            with catalog:
                titled.difference_update(catalog.ids())
        return Outcome(report={"tasks": len(titled)})


HANDLERS = (List, Show, Counts, Names, Unfinished)
