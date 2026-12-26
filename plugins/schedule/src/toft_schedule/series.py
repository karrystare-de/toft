"""A series that is moved: every day of it, with those that were changed or taken out.

When one day of a series goes to another day, all go with it, as far: a meeting on Thursdays whose
24 December is put on Friday is on Fridays from its first one to its last. So its rule changes with
it, and its last day, and the dates by which its changed days are known. A day that was given a time
of its own keeps that time.

A month's days are not a week's. A new day that is typed is the day of the month from then on: the
31st put on the 28th is each 28th. Any other move takes all of them as many days on, as one that
only another clock makes does: two at night on the 1st here is the evening of a last day in New
York. Where no rule has those days the move is refused, as some would be lost."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta

from toft.core.repeats import LAST, Repeat
from toft_schedule.catalog import DayRow, EntryRow
from toft_schedule.occurring import AHEAD, rule_of
from toft_schedule.params import invalid
from toft_schedule.times import Time

A_DAY = timedelta(days=1)
EVERY_MONTH = 28  # the last day of the month that each one has

type Moves = Callable[[date], date]


@dataclass(frozen=True)
class Moved:
    """A series after its day `key` got the time `to`: its first one's time, and its rule."""

    first: Time
    rule: Repeat | None
    days: tuple[DayRow, ...]
    goes: Moves | None = None  # the date each day has now, by the one it had; None: the same


def moved(
    row: EntryRow, days: Iterable[DayRow], key: date, to: Time, typed: date | None, renewed: bool
) -> Moved:
    """The series `row` and its changed `days` when its day `key` is at `to`. `typed`: the day that
    was asked for, by the clock it was typed by. `renewed`: it gets another rule, so nothing is
    refused for the one it has."""
    rule = None if row.repeat is None else rule_of(row.repeat)
    time = row.time
    if to.day == key:
        return Moved(_first(to, key, time.day), rule, tuple(days))
    if rule is None:
        goes: Moves = _by_days(to.day - key)
        return Moved(_first(to, key, goes(time.day)), None, _keyed(days, goes), goes)
    found = _rule(rule, time.day, key, to.day, typed)
    if found is None and not renewed:
        raise invalid(
            "not all of them can go as far as that one: no repeat rule of toft's has the days they "
            "would be on",
            "Change that day alone, with --on DAY and without --every. Or say a new rule with it: "
            "--repeat monthly.",
        )
    new, goes = found or (rule, _by_days(to.day - key))
    until = None if rule.until is None or row.last is None else goes(date.fromisoformat(row.last))
    new = replace(new, until=until)
    return Moved(_first(to, key, goes(time.day)), new, _keyed(days, goes), goes)


def _first(to: Time, key: date, day: date) -> Time:
    """The time `to`, on the first day of the series."""
    return replace(to, start=f"{day}{to.start[10:]}", fold=to.fold if to.day == day else 0)


def _by_days(by: timedelta) -> Moves:
    return lambda day: day + by


def _rule(
    rule: Repeat, first: date, key: date, to: date, typed: date | None
) -> tuple[Repeat, Moves] | None:
    """`rule`, of a series from `first` on, when its day `key` is on `to`, and where each other day
    of it goes; None when no rule says that."""
    by = _by_days(to - key)
    if rule.frequency == "DAILY":
        return rule, by
    if rule.frequency == "WEEKLY":
        weekdays = sorted({(day + (to - key).days) % 7 for day in rule.weekdays})
        return replace(rule, weekdays=tuple(weekdays)), by
    # one that the rule doesn't fall on, as the first may be, would pass those that go by months
    if typed is None or not (_fits(rule, first) and _fits(rule, key)):
        far = _as_far(rule, key, to)
        return None if far is None else (far, by)
    if typed != to and max(typed.day, to.day) > EVERY_MONTH:
        return None  # by the entry's own clock it is on another day of the month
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


def _as_far(rule: Repeat, key: date, to: date) -> Repeat | None:
    """The rule by which each day from `key` on is as many days later, or earlier, as `to` is;
    None when there is none."""
    endless = replace(rule, until=None, count=None)
    days = endless.between(key - A_DAY, key, key + timedelta(days=AHEAD))
    wanted = [day + (to - key) for day in days]
    for on in (wanted[0].day, LAST) if wanted else ():
        new = replace(endless, month_day=on, month=rule.month and wanted[0].month)
        if new.between(to - A_DAY, to, to + timedelta(days=AHEAD)) == wanted:
            return replace(new, until=rule.until, count=rule.count)
    return None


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
