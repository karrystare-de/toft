"""A series that is moved: every day of it, with those that were changed or taken out.

When one day of a series goes to another day, all go with it, as far: a meeting on Thursdays whose
24 December is put on Friday is on Fridays from its first one to its last. So its rule changes with
it, and its last day, and the dates by which its changed days are known. A day that was given a time
of its own keeps that time."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta

from toft.core.repeats import Repeat
from toft_schedule.catalog import DayRow, EntryRow
from toft_schedule.occurring import rule_of
from toft_schedule.times import Time

type Moves = Callable[[date], date]


@dataclass(frozen=True)
class Moved:
    """A series after its day `key` got the time `to`: its first one's time, and its rule."""

    first: Time
    rule: Repeat | None
    days: tuple[DayRow, ...]
    goes: Moves | None = None  # the date each day has now, by the one it had; None: the same


def moved(row: EntryRow, days: Iterable[DayRow], key: date, to: Time) -> Moved:
    """The series `row` and its changed `days` when its day `key` is at `to`."""
    rule = None if row.repeat is None else rule_of(row.repeat)
    time = row.time
    if to.day == key:
        return Moved(_first(to, key, time.day), rule, tuple(days))
    if rule is None:
        goes: Moves = _by_days(to.day - key)
        return Moved(_first(to, key, goes(time.day)), None, _keyed(days, goes), goes)
    new, goes = _rule(rule, key, to.day)
    until = None if rule.until is None or row.last is None else goes(date.fromisoformat(row.last))
    new = replace(new, until=until)
    return Moved(_first(to, key, goes(time.day)), new, _keyed(days, goes), goes)


def _first(to: Time, key: date, day: date) -> Time:
    """The time `to`, on the first day of the series."""
    return replace(to, start=f"{day}{to.start[10:]}", fold=to.fold if to.day == day else 0)


def _by_days(by: timedelta) -> Moves:
    return lambda day: day + by


def _rule(rule: Repeat, key: date, to: date) -> tuple[Repeat, Moves]:
    """`rule` when its day `key` is on `to`, and where each other day of it goes."""
    by = _by_days(to - key)
    if rule.frequency == "DAILY":
        return rule, by
    if rule.frequency == "WEEKLY":
        weekdays = sorted({(day + (to - key).days) % 7 for day in rule.weekdays})
        return replace(rule, weekdays=tuple(weekdays)), by
    if not _fits(rule, key):  # its first day, which the rule never fell on: that one alone goes
        return rule, lambda day: to if day == key else day
    months = (to.year - key.year) * 12 + to.month - key.month
    new = replace(rule, month_day=-1 if rule.month_day == -1 and _is_last(to) else to.day)
    if rule.frequency == "YEARLY":
        new = replace(new, month=to.month)
    endless = replace(new, until=None, count=None)

    def goes(day: date) -> date:
        year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
        begins, ends = date(year, month + 1, 1), _end(year, month + 1)
        found = endless.between(begins - timedelta(days=1), begins, ends)
        # one the rule doesn't fall on, or one whose month has no such day, goes as far
        return found[0] if found and _fits(rule, day) else by(day)

    return new, goes


def _fits(rule: Repeat, day: date) -> bool:
    on = _is_last(day) if rule.month_day == -1 else day.day == rule.month_day
    return on and rule.month in (None, day.month)


def _end(year: int, month: int) -> date:
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def _is_last(day: date) -> bool:
    return (day + timedelta(days=1)).month != day.month


def _keyed(days: Iterable[DayRow], goes: Moves) -> tuple[DayRow, ...]:
    """The changed days, each under the date it has in the series from now on."""
    kept: dict[date, DayRow] = {}
    for day in days:
        key = goes(date.fromisoformat(day.day))
        while key in kept:  # two months' days, where one month has not got it
            key += timedelta(days=1)
        kept[key] = replace(day, day=str(key))
    return tuple(kept.values())
