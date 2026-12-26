"""The days an entry is on: those its repeat rule falls on, but for the ones that were changed or
taken out, and those that were changed, each where it was put.

A series goes by its own clock and its own days (`Time`): a meeting on Monday evenings in New York
is on Tuesday nights here. Each day of it is known by its date in the series (`Occurrence.key`),
wherever it was moved to, so a day that was changed is found again after the series changed."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from toft.core.errors import HandlerError
from toft.core.repeats import Repeat, parse_repeat
from toft_schedule.catalog import DayRow, EntryRow
from toft_schedule.times import FIRST, LAST, Span, Time

AHEAD = 366 * 9  # days in which each rule falls on a day again


@dataclass(frozen=True, kw_only=True)
class Occurrence:
    """One day of an entry: its date in the series, when it is, and what is that day's own
    (`change`; None when it is as the others)."""

    row: EntryRow
    key: date
    time: Time
    span: Span
    change: DayRow | None = None

    @property
    def kind(self) -> str:
        return (self.change and self.change.kind) or self.row.kind

    @property
    def free(self) -> bool:
        """Whether it takes no time, as a birthday."""
        own = None if self.change is None else self.change.free
        return bool(self.row.free if own is None else own)

    @property
    def description(self) -> str:
        own = None if self.change is None else self.change.description
        return self.row.description if own is None else own

    @property
    def ref(self) -> str:
        """What names it exactly, whatever it was changed to: its date in the series, with the time
        the series has by its own clock (`2026-12-24T14:30`)."""
        return self.row.time.on(self.key).start


@lru_cache(maxsize=1024)
def rule_of(text: str) -> Repeat:
    """The rule a catalog keeps; INVALID_PARAMS when it is damaged (`schedule.doctor`)."""
    return parse_repeat(text, "repeat", FIRST)


def last_of(time: Time, repeat: str | None) -> date | None:
    """The last day a series falls on, but for the changed ones; None: it has no end."""
    return time.day if repeat is None else rule_of(repeat).last(time.day)


def keys_of(row: EntryRow, start: date, end: date) -> list[date]:
    """The days from `start` to `end` that the series falls on, by its own clock."""
    first = row.time.day
    if row.repeat is None:
        return [first] if start <= first <= end else []
    rule = rule_of(row.repeat)
    if rule.count is not None and row.last is not None:  # counted once, when it was written
        rule = replace(rule, count=None, until=date.fromisoformat(row.last))
    return rule.between(first, start, end)


def is_series(row: EntryRow, days: Iterable[DayRow]) -> bool:
    """Whether it is on several days: it repeats, or a day was changed when it still did."""
    return row.repeat is not None or any(not day.gone for day in days)


def falls_on(row: EntryRow, day: date) -> bool:
    """Whether the series falls on `day`, by its own clock."""
    return bool(keys_of(row, day, day))


def occurrences(
    row: EntryRow, days: Iterable[DayRow], start: date, end: date, here: ZoneInfo
) -> list[Occurrence]:
    """Those that are on any day from `start` to `end` by the clock of `here`, the first first.
    `days`: what was changed or taken out of the series."""
    changed: Mapping[date, DayRow] = {date.fromisoformat(one.day): one for one in days}
    time = row.time
    from_ = max(start, FIRST) - timedelta(days=time.reach)
    keys = [k for k in keys_of(row, from_, min(end, LAST) + timedelta(days=2)) if k not in changed]
    found = [occurrence(row, key, here) for key in keys]
    found += [occurrence(row, key, here, day) for key, day in changed.items() if not day.gone]
    shown = (one for one in found if one.span.on(start, end))
    return sorted(shown, key=lambda one: (one.span.start.astimezone(UTC), one.key))


def counted_from(
    row: EntryRow, day: date | None, today: date, here: ZoneInfo, reads: ZoneInfo
) -> date:
    """The day of a series, by its rule, from which a change of every one is counted when nobody
    says which, whatever became of it by itself: the next one that isn't over, or its last.

    A new `day` (by the clock `reads`) is counted from the one that is on it or last before it, so
    it passes none: `thu` said on a Thursday is a week on, and is the next one of a series on
    Thursdays. When that one is over the next one is meant, if the new day is still to come."""
    far = timedelta(days=AHEAD)

    def is_over(key: date) -> bool:
        return row.time.on(key).span(here).last < today

    if day is not None:
        keys = reversed(keys_of(row, max(day, FIRST + far) - far, day + timedelta(days=2)))
        before = next((k for k in keys if row.time.on(k).span(reads).first <= day), row.time.day)
        if day < today or not is_over(before):
            return before
    begins = max(today - timedelta(days=row.time.reach), FIRST)
    keys = keys_of(row, begins, min(begins, LAST - far) + far)
    last = row.time.day if row.last is None else date.fromisoformat(row.last)
    return next((key for key in keys if not is_over(key)), last)


def one_there(
    row: EntryRow, days: Iterable[DayRow], key: date, here: ZoneInfo, own: bool
) -> Occurrence:
    """The day `key` of a series if it is there and as every one is, else the next that is, else the
    last before it, else one that was changed by itself. `own`: `key` also with a time of its own.
    With none there at all it is `key`'s, as the series would have it."""
    changed = {date.fromisoformat(one.day): one for one in days}

    def is_plain(day: date) -> bool:
        its = changed.get(day)
        return its is None or not its.gone and its.time is None

    its = changed.get(key)
    if is_plain(key) or own and its is not None and not its.gone:
        return occurrence(row, key, here, its)
    ahead, end = 60, key
    found = None
    while found is None and end < LAST:  # a few weeks say it nearly always
        end = key + timedelta(days=min(ahead, (LAST - key).days))
        found = next(filter(is_plain, keys_of(row, key + timedelta(days=1), end)), None)
        ahead *= 8
    if found is None:
        found = next(filter(is_plain, reversed(keys_of(row, row.time.day, key))), None)
    if found is None:
        there = sorted(day for day, one in changed.items() if not one.gone)
        found = next((day for day in there if day >= key), there[-1] if there else key)
    its = changed.get(found)
    return occurrence(row, found, here, None if its is None or its.gone else its)


def next_ones(
    row: EntryRow, days: Collection[DayRow], start: date, here: ZoneInfo, many: int
) -> list[Occurrence]:
    """The first `many` that are on the day `start` or later, however far ahead. A few weeks say it
    of nearly every rule; 29 February comes in eight years."""
    found: list[Occurrence] = []
    begins = min(max(start, row.time.day), LAST)
    for ahead in (60, 400, AHEAD, None):  # None: all there are, of one that has only a few left
        end = LAST if ahead is None else begins + timedelta(min(ahead, (LAST - begins).days))
        found = occurrences(row, days, start, end, here)
        if len(found) >= many:
            break
    return found[:many]


def is_over(row: EntryRow, days: Collection[DayRow], today: date, here: ZoneInfo) -> bool:
    """Whether none of it is today or later, a changed day neither. Not of one whose rule or zone
    nobody can read: nobody knows."""
    if not days and row.last is not None:
        last = date.fromisoformat(row.last) + timedelta(days=row.time.reach)
        if last < today:
            return True
    try:
        return not next_ones(row, days, today, here, 1)
    except HandlerError:
        return False


def occurrence(row: EntryRow, key: date, here: ZoneInfo, day: DayRow | None = None) -> Occurrence:
    """The one of the date `key` in the series, changed as `day` says."""
    own = None if day is None else day.time
    time = row.time.on(key) if own is None else own
    return Occurrence(row=row, key=key, time=time, span=time.span(here), change=day)
