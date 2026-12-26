"""What reads the schedule: the entries of some days, one entry with all there is about it, and the
titles shell completion takes. Each reads what there is and makes nothing.

A repeating entry is there on every day it falls on, worked out for the days asked for alone, so a
week costs the same however long ago a series began. Personal's are read apart from the tenant's:
whatever is wrong with its catalogs is a warning, and the tenant's own list stands."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from toft.contracts import Issue
from toft.core.days import monday, parse_day
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import from_tenant
from toft.core.search import folded, folded_words, holds_words
from toft.dispatch import Outcome, Request
from toft_schedule import clock
from toft_schedule.addresses import addresses
from toft_schedule.base import ScheduleRead
from toft_schedule.entries import REPAIR, Entries
from toft_schedule.occurring import Occurrence, occurrence, occurrences, rule_of
from toft_schedule.params import ENTRY, EntryParams, ListParams, NamesParams, invalid
from toft_schedule.telling import Line, changed_days, line_of, when_of, when_said, words_of
from toft_schedule.times import NO_ZONE, refuse_far

NAMES = 1_000  # the titles shell completion takes
COMING = 5  # of the days a series is on next, how many its page shows
LONGEST = 366  # days one list covers
AHEAD = 366 * 9  # days in which each rule falls on a day again: 29 February comes in eight years
RANGE = ".."
LINE = {
    "day": str, "at": str, "until": str, "title": str, "kind": str, "length": str, "repeats": str,
    "changed": bool, "level": str, "on": str, "id": str,
}  # fmt: skip


def days_of(when: str, today: date) -> tuple[date, date]:
    """The first and the last day `when` says."""
    this = monday(today)
    word = " ".join(when.casefold().replace("-", " ").replace("_", " ").split())
    match word:
        case "week":
            return this, this + timedelta(days=6)
        case "next week":
            return this + timedelta(days=7), this + timedelta(days=13)
        case "month":
            return _month(today)
        case "next month":
            return _month(_month(today)[1] + timedelta(days=1))
    if RANGE not in when:
        day = parse_day(when, "when", today)
        return day, day
    first, _, last = when.partition(RANGE)
    if not first.strip() or not last.strip():
        raise invalid(
            "`when` has one end only", "Give the first day and the last: 2026-12-01..2026-12-24."
        )
    start, end = (parse_day(day, "when", today) for day in (first, last))
    for day in (start, end):
        refuse_far(day, "when")
    if start > end:
        raise invalid(
            "`when` ends before it begins",
            "Give the first day, then the last: 2026-12-01..2026-12-24.",
        )
    if (end - start).days >= LONGEST:
        raise invalid(f"`when` is over {LONGEST} days", "Ask for a year at most.")
    return start, end


def _month(day: date) -> tuple[date, date]:
    first = day.replace(day=1)
    return first, (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)


@dataclass
class Read:
    """The entries of some days, as they are read: the lines, and what was left out."""

    its: Entries
    start: date
    end: date
    here: ZoneInfo
    lost: int = 0  # their artifact is gone
    damaged: int = 0  # their rule can't be read
    elsewhere: int = 0  # this computer hasn't got the time zone they go by

    def lines(self, personal: bool) -> Iterator[Line]:
        """One level's, each day of an entry one line."""
        for one, title, ref in self.found(personal):
            yield line_of(one, title, self.here) | {
                "id": ref,
                "level": self.its.level(personal),
                "read_only": self.its.read_only(personal),
            }

    def found(self, personal: bool) -> Iterator[tuple[Occurrence, str, str]]:
        catalog = self.its.catalog(personal=personal)
        if catalog is None:
            return
        with catalog:
            rows = catalog.between(self.start, self.end)
            days = catalog.days([row.id for row in rows])
        about = self.its.about([row.id for row in rows], personal=personal)
        self.its.unsaid(*(day.title for each in days.values() for day in each if day.title))
        for row in rows:
            if row.id not in about:
                self.lost += 1
                continue
            if about[row.id]["status"] != "active":
                continue
            try:
                found = occurrences(row, days[row.id], self.start, self.end, self.here)
            except HandlerError as exc:
                self.damaged += exc.code == "INVALID_PARAMS"
                self.elsewhere += exc.code == "ZONE_UNKNOWN"
                continue
            for one in found:
                yield one, str(about[row.id]["name"]), str(about[row.id]["id"])

    def warnings(self) -> list[Issue]:
        """What was left out, and why: no entry is missing without a word."""
        said = []
        if self.lost:
            said.append(
                Issue(
                    "ENTRY_UNREGISTERED",
                    f"{self.lost} entry(s) are left out: toft's artifacts lost them, and their "
                    "titles",
                    f"Bring them back into the lists: {REPAIR}",
                    ErrorCategory.CONFLICT,
                )
            )
        if self.damaged:
            said.append(
                Issue(
                    "ENTRY_DAMAGED",
                    f"{self.damaged} entry(s) are left out: toft can't read their repeat rule",
                    f"See which, and what to do: {REPAIR.removesuffix(' --repair')}",
                    ErrorCategory.CONFLICT,
                )
            )
        if self.elsewhere:
            said.append(
                Issue(
                    "ZONE_UNKNOWN",
                    f"{self.elsewhere} entry(s) are left out: they go by the clock of a time zone "
                    "this computer hasn't got",
                    NO_ZONE,
                    ErrorCategory.RESOURCE,
                )
            )
        return said


def order(line: Line) -> tuple[Any, ...]:
    """By the day it is shown under, the whole days first, then by the moment: an hour that comes
    twice is in order too."""
    timed = not line["all_day"]
    ends = [datetime.fromisoformat(line[end]) for end in ("start", "end")]
    moments = [f"{end.astimezone(UTC) if timed else end:%Y-%m-%dT%H:%M}" for end in ends]
    return (line["day"], timed, *moments, line["title"])


class List(ScheduleRead):
    """List the entries of a week, or of the days you name, in the order they come.

    One that repeats is there on every day it falls on."""

    name = "schedule.list"
    params_cls = ListParams
    tables = {"entries": LINE}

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
        report = {"from": str(start), "to": str(end), "zone": here.key, "entries": lines,
                  "total": len(lines)}  # fmt: skip
        return Outcome(report=report, warnings=(*warnings, *read.warnings()))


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

    Of one that repeats, also the days it is on next, and those that are not as the others."""

    name = "schedule.show"
    params_cls = EntryParams
    tables = {
        "days": {"day": str, "what": str, "when": str, "title": str, "in_series": bool, "on": str},
        "links": {"direction": str, "type": str, "id": str, "name": str},
    }

    def on_handle(self, request: Request[EntryParams]) -> Outcome:
        its, here, today = self.entries, clock.zone(), clock.today()
        entry = its.named(request.params.entry)
        row = entry.whole
        changed = {day.day: day for day in entry.days}
        first = occurrence(row, row.time.day, here)
        if row.repeat is None and (own := changed.get(str(row.time.day))) and not own.gone:
            first = occurrence(row, row.time.day, here, own)
        coming = occurrences(row, entry.days, today, today + timedelta(days=AHEAD), here)
        linked = self.context.dispatch("artifacts.related", id=entry.ref)
        found = addresses(row.description)
        report = {
            "id": entry.ref,
            "title": entry.title,
            "kind": row.kind,
            "when": when_said(first.span, today),
            **when_of(first.time, first.span, here),
            "repeat": row.repeat,
            "repeats": words_of(row.repeat),
            "last": row.last if row.repeat and rule_of(row.repeat).count else None,
            "coming": [when_said(one.span, today) for one in coming[:COMING]],
            "days": changed_days(row, entry.days, here, today),
            "join": found[0] if found else None,
            "links": linked.report["links"],
            "tags": list(entry.about["tags"]),
            "imported": row.uid is not None,
            "removed": entry.about["status"] != "active",
            "level": its.level(entry.personal),
            "read_only": its.read_only(entry.personal),
            "created_at": entry.about["created_at"],
            "updated_at": entry.about["updated_at"],
            "edit": row.edit,
            "description": row.description,
        }
        return Outcome(report=report, warnings=linked.warnings)


class Names(ScheduleRead):
    """List the titles of the entries, for completion: each once, those that are not over first.

    From a tenant, personal's too, as personal:TITLE."""

    name = "schedule.names"
    params_cls = NamesParams
    hidden = True

    def on_handle(self, request: Request[NamesParams]) -> Outcome:
        its, typed, today = self.entries, request.params.typed, str(clock.today())
        titles: dict[str, bool] = {}
        for personal in (False, True) if from_tenant(its.tenant) else (False,):
            try:
                catalog = its.catalog(personal=personal)
                if catalog is None:
                    continue
                with catalog:
                    over = {row.id: row.last is not None and row.last < today
                            for row in catalog.every()}  # fmt: skip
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
