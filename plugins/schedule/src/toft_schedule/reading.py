"""The entries of some days (`Read`): every day that one falls on, of one level at a time, with the
days that were changed, moved or taken out as they are now. This is the one place that says what is
in the schedule between two days: a list, the free hours, and what another module may know of them
(times alone) all ask it.

    read = Read(Entries(context), start, end, clock.zone())
    for one, title, ref in read.found(personal=False):  # an Occurrence, its title, its entry's id
        one.span.start, one.span.end, one.kind
    read.warnings()  # what could not be read, and so is not among them

Entries that were removed are not among them. Nothing is made or recorded."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from toft.contracts import Issue
from toft.core.days import monday, parse_day
from toft.core.errors import ErrorCategory, HandlerError
from toft_schedule.entries import REPAIR, Entries
from toft_schedule.occurring import Occurrence, is_series, occurrences
from toft_schedule.params import invalid
from toft_schedule.telling import Line, line_of
from toft_schedule.times import NO_ZONE, Span, refuse_far

LONGEST = 366  # days one list covers
RANGE = ".."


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
    notes: dict[tuple[str, str], str] = field(default_factory=dict)  # by the entry and the day
    series: set[str] = field(default_factory=set)  # the entries that are on several days

    def lines(self, personal: bool) -> Iterator[Line]:
        """One level's, each day of an entry one line."""
        found = list(self.found(personal))
        notes = {} if personal else self.its.written(set(self.notes.values()))
        for one, title, ref in found:
            document = self.notes.get((one.row.id, str(one.key)))
            yield line_of(one, title, self.here) | {
                "id": ref,
                "series": one.row.id in self.series,
                "level": self.its.level(personal),
                "read_only": self.its.read_only(personal),
                "document": document if document in notes else None,
            }

    def found(self, personal: bool) -> Iterator[tuple[Occurrence, str, str]]:
        """Each day of an entry that is on these days, with the title of the entry (one day may have
        its own: `Occurrence.change`) and its id as this level names it."""
        catalog = self.its.catalog(personal=personal)
        if catalog is None:
            return
        with catalog:
            rows = catalog.between(self.start, self.end)
            days = catalog.days([row.id for row in rows])
            if not personal:
                kept = catalog.notes([row.id for row in rows])
                self.notes = {(one.entry, one.day): one.document for one in kept}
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
                self.leaves_out(exc)
                continue
            if is_series(row, days[row.id]):
                self.series.add(row.id)
            for one in found:
                yield one, str(about[row.id]["name"]), str(about[row.id]["id"])

    def leaves_out(self, why: HandlerError) -> None:
        """Count an entry of which nobody can say when it is."""
        self.damaged += why.code == "INVALID_PARAMS"
        self.elsewhere += why.code == "ZONE_UNKNOWN"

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


def moments(span: Span) -> tuple[datetime, datetime]:
    """From when until when it is, in UTC: by two clocks nothing else is before or after."""
    return span.start.astimezone(UTC), span.end.astimezone(UTC)


def order(line: Line) -> tuple[Any, ...]:
    """By the day it is shown under, the whole days first, then by the moment: an hour that comes
    twice is in order too."""
    timed = not line["all_day"]
    ends = [datetime.fromisoformat(line[end]) for end in ("start", "end")]
    moments = [f"{end.astimezone(UTC) if timed else end:%Y-%m-%dT%H:%M}" for end in ends]
    return (line["day"], timed, *moments, line["title"])
