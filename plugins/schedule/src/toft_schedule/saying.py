"""`schedule.read`: what is typed of when an entry is, as toft reads it: its day, its time, until
when, how it repeats, and what is on at the same time. The page says it while its owner types, so
nobody finds out by a meeting that `fri` was the next one.

It is worked out by what `schedule.create` and `schedule.update` do themselves, and changes
nothing."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, date
from typing import Any
from zoneinfo import ZoneInfo

from toft.core.errors import HandlerError, about
from toft.dispatch import Outcome, Request
from toft_schedule import clock
from toft_schedule.asking import time_of
from toft_schedule.base import ScheduleRead
from toft_schedule.catalog import DayRow, EntryRow
from toft_schedule.changes import (
    checked_rule,
    every_one,
    one_day,
    refuse_whole,
    row_of,
    rule_notes,
    which,
)
from toft_schedule.occurring import Occurrence, is_series, next_ones, occurrence
from toft_schedule.params import ReadParams, UpdateParams
from toft_schedule.reading import Read
from toft_schedule.telling import Line, stays, when_of, when_said, words_of

COMING = 3  # of the days it is on next, how many are named
BESIDE = 3  # of those at the same time


class Reading(ScheduleRead):
    """What is typed of when an entry is, as toft reads it (screens only).

    What can't be read is no error here: `wrong` says of which param, and how to write it."""

    name = "schedule.read"
    params_cls = ReadParams
    hidden = True

    def on_handle(self, request: Request[ReadParams]) -> Outcome:
        p, its, here, today = request.params, self.entries, clock.zone(), clock.today()
        entry = None if p.entry is None else its.named(p.entry)
        left: list[str] = []
        counted: tuple[str, ...] = ()
        try:
            if entry is None:
                row, whole = self.new(p, here, today), True
                days: Collection[DayRow] = ()
                one = occurrence(row, row.time.day, here)
            else:
                asks = UpdateParams(**{name: getattr(p, name) for name in _BOTH})
                at = which(entry, p.on, p.every, here, today, p)
                whole = not at.one and (p.repeat is not None or p.day is not None)
                if at.one:
                    refuse_whole(asks)
                    change = one_day(asks, entry, at.found, None, None, here, today)
                    days = change.days
                    row = entry.whole
                else:
                    change = every_one(asks, entry, at.found, None, here, today)
                    row, days = replace(entry.whole, **change.columns), change.days
                    counted = change.notes
                    left = stays(row, change.days, here, today)
                own = next((d for d in days if d.day == str(change.shown) and not d.gone), None)
                its_own = own if at.one or not is_series(entry.whole, entry.days) else None
                one = occurrence(row, change.shown, here, its_own)
        except HandlerError as exc:
            if exc.param is None:
                raise
            return Outcome(report={"wrong": {
                "param": exc.param, "message": exc.message, "hint": exc.hint,
            }})  # fmt: skip
        when = when_of(one.time, one.span, here)
        when["notes"] += counted
        if whole:
            when["notes"] += rule_notes(row)
        many = one.time.reach + COMING  # of days that last into each other, those before it too
        after = [each for each in next_ones(row, days, one.span.first, here, many)
                 if each.span.start > one.span.start][:COMING]  # fmt: skip
        return Outcome(report={
            "wrong": None,
            "when": when_said(one.span, today),
            **when,
            "repeat": row.repeat,
            "repeats": words_of(row.repeat),
            "coming": [str(each.span.first) for each in after] if row.repeat else [],
            "beside": self.beside(one, entry is not None),
            "stays": left,
        })  # fmt: skip

    def new(self, p: ReadParams, here: ZoneInfo, today: date) -> EntryRow:
        kind = p.kind or "meeting"
        time = time_of(p, kind, None, here, today)
        with about("repeat"):
            rule = checked_rule(p.repeat, time.day, today) if p.repeat else None
        return EntryRow(id="", kind=kind, free=int(bool(p.free)), edit="", **row_of(time, rule))

    def beside(self, one: Occurrence, is_known: bool) -> list[Line]:
        """What is on at the same time, personal's too: whole days and deadlines take no hour, nor
        does what is marked so."""
        if one.span.all_day or not one.time.length or one.free:
            return []
        start, end = (at.astimezone(UTC) for at in (one.span.start, one.span.end))
        its, today = self.entries, clock.today()
        read = Read(its, one.span.first, one.span.last, clock.zone())
        found: list[tuple[Any, Line]] = []
        for personal in (False, True) if its.level(False) == "tenant" else (False,):
            try:
                lines = list(read.found(personal))
            except HandlerError:  # the list beside it says why personal's can't be read
                if not personal:
                    raise
                continue
            for other, title, _ in lines:
                if is_known and not personal and other.row.id == one.row.id:
                    continue
                span = other.span
                if span.all_day or not other.time.length or other.free:
                    continue
                begins = span.start.astimezone(UTC)
                if begins < end and span.end.astimezone(UTC) > start:
                    own = None if other.change is None else other.change.title
                    said = {"title": own or title, "when": when_said(span, today),
                            "level": its.level(personal)}  # fmt: skip
                    found.append((begins, said))
        return [said for _, said in sorted(found, key=lambda each: each[0])[:BESIDE]]


_BOTH = ("entry", "on", "every", "kind", "day", "at", "length", "all_day", "free", "repeat",
         "clock")  # fmt: skip

HANDLERS = (Reading,)
