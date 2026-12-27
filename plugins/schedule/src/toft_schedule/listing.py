"""What reads the schedule: the entries of some days with the tasks that are due then, one entry or
one day of it with all there is about it, and the titles shell completion takes. Each reads what
there is and makes nothing.

A repeating entry is there on every day it falls on, worked out for the days asked for alone, so a
week costs the same however long ago a series began. Personal's are read apart from the tenant's:
whatever is wrong with its catalogs is a warning, and the tenant's own list stands."""

from __future__ import annotations

from datetime import date
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError, about
from toft.core.personal import from_tenant
from toft.core.search import folded, folded_words, holds_words
from toft.dispatch import HandlerContext, Outcome, Request
from toft_schedule import clock
from toft_schedule.addresses import join_in
from toft_schedule.base import ScheduleRead
from toft_schedule.changes import found_on
from toft_schedule.entries import Entries, Entry
from toft_schedule.occurring import Occurrence, is_over, is_series, next_ones, occurrence, rule_of
from toft_schedule.params import ENTRY, ListParams, NamesParams, ShowParams, invalid
from toft_schedule.reading import RANGE, Read, days_of, order
from toft_schedule.telling import Line, changed_days, when_of, when_said, words_of
from toft_schedule.times import clock_changes

TASKS = 1_000  # that are due in the days of one list
NAMES = 1_000  # the titles shell completion takes
COMING = 5  # of the days a series is on next, how many its page shows
LINE = {
    "day": str, "at": str, "until": str, "title": str, "kind": str, "length": str, "repeats": str,
    "free": bool, "changed": bool, "level": str, "on": str, "id": str,
}  # fmt: skip
DUE = {"due": str, "title": str, "status": str, "priority": str, "level": str, "id": str}


class List(ScheduleRead):
    """List the entries of a week, or of the days you name, in the order they come.

    One that repeats is there on every day it falls on. The open tasks that are due then are listed
    beside them: they are no entries, and move when their due date does."""

    name = "schedule.list"
    params_cls = ListParams
    tables = {"entries": LINE, "tasks": DUE}

    def on_handle(self, request: Request[ListParams]) -> Outcome:
        p, its, here = request.params, self.entries, clock.zone()
        in_tenant = refuse_no_level(its, p.level)
        start, end = days_of(p.when, clock.today())
        read = Read(its, start, end, here)
        lines, warnings = list[Line](), list[Issue]()
        for personal in (False, True) if in_tenant else (False,):
            if p.level not in (None, its.level(personal)):
                continue
            try:
                lines += read.lines(personal)
            except HandlerError as exc:
                if not personal or p.level == "personal":
                    raise
                message = f"personal's entries are left out: {exc.message}"
                warnings.append(Issue(exc.code, message, exc.hint, exc.category))
        words = folded_words(p.title or "")
        lines = [line for line in lines if p.kind in (None, line["kind"])
                 and holds_words(line["title"], words)]  # fmt: skip
        lines.sort(key=order)
        tasks, left_out = self.due(start, end, p) if p.tasks and not p.kind else ([], [])
        report = {
            "from": str(start), "to": str(end), "zone": here.key,
            "now": clock.now().astimezone(here).isoformat(timespec="minutes"), "entries": lines,
            "total": len(lines), "tasks": tasks,
            "clock_changes": [
                {"day": str(one.day), "turn": one.turn, "from": one.begins, "until": one.ends}
                for one in clock_changes(here, start, end)
            ],
        }  # fmt: skip
        return Outcome(report=report, warnings=(*warnings, *read.warnings(), *left_out))

    def due(self, start: date, end: date, p: ListParams) -> tuple[list[Line], list[Issue]]:
        """The tasks to do that are due on those days, as `work` has them now."""
        return due_tasks(self.context, f"{start}{RANGE}{end}", title=p.title, level=p.level)


def due_tasks(context: HandlerContext, due: str, **params: Any) -> tuple[list[Line], list[Issue]]:
    """The tasks to do that are `due` then. A list of the schedule stands without them, and says
    so."""
    asked = context.dispatch("work.list", check=False, due=due, limit=TASKS, **params)
    if not asked.ok:
        issue = asked.errors[0]
        if issue.code == "UNKNOWN_OPERATION":  # toft without that plugin has no tasks
            return [], []
        message = f"the tasks that are due are left out: {issue.message}"
        return [], [Issue(issue.code, message, issue.hint, issue.category)]
    warnings = list(asked.warnings)
    if (more := asked.report["total"] - len(asked.report["tasks"])) > 0:
        warnings.append(
            Issue(
                "TASKS_LEFT_OUT",
                f"{more:,} of the tasks that are due are left out",
                "See them all: toft work list --due week, or fewer days here.",
                ErrorCategory.RESOURCE,
            )
        )
    return list(asked.report["tasks"]), warnings


def refuse_no_level(its: Entries, level: str | None) -> bool:
    """Whether the call is a tenant's; INVALID_PARAMS for the tenant level of a personal one."""
    in_tenant = from_tenant(its.tenant)
    if level == "tenant" and not in_tenant:
        raise invalid(
            "a personal session has no tenant level: it reads only personal's entries",
            "Leave out `level`; a tenant's entries are read in its own session "
            "(toft --tenant NAME schedule list).",
        )
    return in_tenant


class Show(ScheduleRead):
    """Show an entry: when it is, how it repeats, its text and its links both ways.

    Of one that repeats, also the days it is on next, and those that are not as the others. With
    --on, what one day of it has, which may have a title, a time and a text of its own."""

    name = "schedule.show"
    params_cls = ShowParams
    tables = {
        "days": {"day": str, "what": str, "when": str, "title": str, "in_series": bool, "on": str},
        "links": {"direction": str, "type": str, "id": str, "name": str},
    }

    def on_handle(self, request: Request[ShowParams]) -> Outcome:
        p, its, here, today = request.params, self.entries, clock.zone(), clock.today()
        entry = its.named(p.entry)
        row = entry.whole
        changed = {day.day: day for day in entry.days}
        first = occurrence(row, row.time.day, here)
        if p.on is not None:
            with about("on"):
                first = found_on(entry, p.on, here, today)
        elif row.repeat is None and (own := changed.get(str(row.time.day))) and not own.gone:
            first = occurrence(row, row.time.day, here, own)
        is_one = p.on is not None
        text = first.description if is_one else row.description
        coming = next_ones(row, entry.days, today, here, COMING)
        ahead = {"on": coming[0].ref, "day": str(coming[0].span.first)} if coming else None
        linked = self.context.dispatch("artifacts.related", id=entry.ref)
        report = {
            "id": entry.ref,
            "title": (is_one and first.change and first.change.title) or entry.title,
            "kind": first.kind if is_one else row.kind,
            "free": first.free if is_one else bool(row.free),
            "on": first.ref if is_one else None,
            "changed": is_one and first.change is not None,
            "when": when_said(first.span, today),
            **when_of(first.time, first.span, here),
            "repeat": row.repeat,
            "repeats": words_of(row.repeat),
            "series": is_series(row, entry.days),
            "last": row.last if row.repeat and rule_of(row.repeat).count else None,
            "coming": [when_said(one.span, today) for one in coming],
            "next": ahead if row.repeat else None,
            "days": changed_days(row, entry.days, here, today),
            "join": join_in(text),
            "document": self.notes_of(entry, first),
            "links": linked.report["links"],
            "tags": list(entry.about["tags"]),
            "imported": row.uid is not None,
            "removed": entry.about["status"] != "active",
            "level": its.level(entry.personal),
            "read_only": its.read_only(entry.personal),
            "created_at": entry.about["created_at"],
            "updated_at": entry.about["updated_at"],
            "edit": row.edit,
            "description": text,
        }
        return Outcome(report=report, warnings=linked.warnings)

    def notes_of(self, entry: Entry, one: Occurrence) -> str | None:
        """The document that has the meeting notes of that day."""
        catalog = None if entry.personal else self.entries.catalog()
        if catalog is None:
            return None
        with catalog:
            kept = {row.day: row.document for row in catalog.notes([entry.id])}
        document = kept.get(str(one.key))
        return document if document and document in self.entries.written([document]) else None


class Names(ScheduleRead):
    """List the titles of the entries, for completion: each once, those that are not over first.

    From a tenant, personal's too, as personal:TITLE."""

    name = "schedule.names"
    params_cls = NamesParams
    hidden = True

    def on_handle(self, request: Request[NamesParams]) -> Outcome:
        its, typed, today, zone = self.entries, request.params.typed, clock.today(), clock.zone()
        titles: dict[str, bool] = {}
        for personal in (False, True) if from_tenant(its.tenant) else (False,):
            try:
                catalog = its.catalog(personal=personal)
                if catalog is None:
                    continue
                with catalog:
                    rows = catalog.every()
                    days = catalog.days([row.id for row in rows])
                over = {row.id: is_over(row, days[row.id], today, zone) for row in rows}
                here = its.find(personal, status="active")
            except HandlerError:
                if not personal:
                    raise
                continue  # an older personal: a list says so, completion has no place to
            its.unsaid(*(one["name"] for one in here))
            for one in here:
                past = over.get(one["id"].rpartition(":")[2], True)
                titles[one["name"]] = titles.get(one["name"], True) and past
        start, words = folded(typed), folded_words(typed)
        found = [title for title in titles if holds_words(title, words)]
        found.sort(key=lambda title: (not folded(title).startswith(start), titles[title]))
        return Outcome(report={"entries": [{"name": t, "type": ENTRY} for t in found[:NAMES]]})


HANDLERS = (List, Show, Names)
