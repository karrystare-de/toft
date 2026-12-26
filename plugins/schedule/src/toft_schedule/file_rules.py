"""A repeat rule of a calendar file, as the schedule keeps one, or why it can't.

toft has a small part of iCalendar's rules (`toft.core.repeats`). A rule is taken when one of toft's
has the same days, whatever it was written as. Any other is not taken, never the nearest one: a
meeting every second week would stand in every week."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime

from toft.core.days import WEEKDAYS
from toft.core.repeats import BYDAY, COUNT_MAX, EACH, LAST, Repeat

_NTH = re.compile(r"([+-]?\d{1,2})(MO|TU|WE|TH|FR|SA|SU)", re.ASCII)
_WHOLE = re.compile(r"\+?(\d{1,6})", re.ASCII)
_ORDINALS = {1: "first", 2: "2nd", 3: "3rd", -1: "last", -2: "last but one"}


class NotKept(Exception):
    """Why an event, or a part of one, can't be kept as the schedule keeps things."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


def rule_in(text: str, first: datetime | date) -> tuple[Repeat, str | None]:
    """The rule of a series that begins at `first`, by its own clock, but for its last day; and what
    the file says that is (`UNTIL`), as it says it. `NotKept` when toft has no such rule."""
    parts = _parts(text)
    until = parts.pop("UNTIL", None)
    count = _count(parts.pop("COUNT", None))
    if until is not None and count is not None:
        raise NotKept("has a repeat rule that ends twice, by a day and by a number of times")
    frequency = parts.pop("FREQ", "")
    if frequency not in EACH:
        raise NotKept(
            f"repeats by the {frequency.removesuffix('LY').lower()}"
            if frequency in ("HOURLY", "MINUTELY", "SECONDLY")
            else "has a repeat rule that doesn't say how often"
        )
    every = _every(parts.pop("INTERVAL", "1"))
    if every != 1:
        raise NotKept(f"repeats every {_nth(every)} {EACH[frequency]}; toft repeats every one")
    parts.pop("WKST", None)  # it counts only for every second week
    _same_time(parts, first)
    rule = _dates(frequency, parts, first)
    if count is not None:
        rule = Repeat(
            frequency=rule.frequency, weekdays=rule.weekdays, month=rule.month,
            month_day=rule.month_day, count=count,
        )  # fmt: skip
    return rule, until


def _parts(text: str) -> dict[str, str]:
    parts: dict[str, str] = {}
    for part in text.strip().upper().split(";"):
        if not part:
            continue
        name, equals, value = (piece.strip() for piece in part.partition("="))
        if not equals or not value or name in parts:
            raise NotKept("has a repeat rule that can't be read")
        parts[name] = value
    return parts


def _count(text: str | None) -> int | None:
    if text is None:
        return None
    count = _whole(text)
    if count is None or not 1 <= count <= COUNT_MAX:
        raise NotKept("has a repeat rule with a number of times that can't be read")
    return count


def _every(text: str) -> int:
    every = _whole(text)
    if not every:
        raise NotKept("has a repeat rule that can't be read")
    return every


def _whole(text: str) -> int | None:
    found = _WHOLE.fullmatch(text)
    return None if found is None else int(found[1])


def _nth(number: int) -> str:
    return {2: "second", 3: "third", 4: "fourth"}.get(number, f"{number}th")


def _same_time(parts: dict[str, str], first: datetime | date) -> None:
    """Take out the parts that only say the time of day which the series has."""
    for name, unit in (("BYHOUR", "hour"), ("BYMINUTE", "minute"), ("BYSECOND", "second")):
        value = parts.pop(name, None)
        if value is not None and _whole(value) != getattr(first, unit, None):
            raise NotKept("repeats at several times of a day, or at another than it begins at")


def _dates(frequency: str, parts: Mapping[str, str], first: date) -> Repeat:
    """What days it falls on: by what a part of the rule says, or by its first day."""
    given = parts.keys()
    if other := given - {"BYDAY", "BYMONTH", "BYMONTHDAY"}:
        raise NotKept(f"repeats by a rule toft has not got ({_said(sorted(other))})")
    if frequency in ("DAILY", "WEEKLY") and given <= {"BYDAY"}:
        weekdays = _weekdays(parts["BYDAY"], frequency) if given else ()
        if weekdays:  # every day, but only on Mondays: every Monday
            return Repeat(frequency="WEEKLY", weekdays=weekdays)
        return Repeat(frequency=frequency).on(first)
    if frequency == "MONTHLY" and given <= {"BYMONTHDAY"}:
        return Repeat(frequency=frequency, month_day=_month_day(parts, first))
    if frequency == "YEARLY" and (not given or "BYMONTH" in given and "BYDAY" not in given):
        month = _whole(parts.get("BYMONTH", str(first.month)))
        if month is None or not 1 <= month <= 12:
            raise NotKept("repeats in several months of a year; toft repeats in one, or in all")
        return Repeat(frequency=frequency, month=month, month_day=_month_day(parts, first))
    if "BYDAY" in given:
        raise NotKept(f"repeats on {_nth_weekday(parts['BYDAY'], frequency)}")
    raise NotKept(f"repeats by a rule toft has not got ({_said(sorted(given))} of a "
                  f"{EACH[frequency]})")  # fmt: skip


def _said(names: list[str]) -> str:
    known = {"BYSETPOS", "BYWEEKNO", "BYYEARDAY", "BYDAY", "BYMONTH", "BYMONTHDAY"}
    return ", ".join(name if name in known else "a part of its own" for name in names)


def _weekdays(text: str, frequency: str) -> tuple[int, ...]:
    days = [day.strip() for day in text.split(",")]
    if any(day not in BYDAY for day in days):
        if all(day in BYDAY or _NTH.fullmatch(day) for day in days):  # a number means nothing here
            raise NotKept(f"has a repeat rule that no {EACH[frequency]} has")
        raise NotKept("has a repeat rule that can't be read")
    return tuple(at for at, day in enumerate(BYDAY) if day in days)


def _month_day(parts: Mapping[str, str], first: date) -> int:
    text = parts.get("BYMONTHDAY")
    if text is None:
        return first.day
    if "," in text:
        raise NotKept("repeats on several days of a month; toft repeats on one of them")
    if text == str(LAST):
        return LAST
    day = _whole(text)
    if day is None or not 1 <= day <= 31:
        raise NotKept("repeats on a day counted from the end of the month; toft has only its last")
    return day


def _nth_weekday(text: str, frequency: str) -> str:
    """`the 2nd Tue of the month; toft repeats a month by its date`."""
    found = _NTH.fullmatch(text)
    of = EACH[frequency]
    if found is None:
        return f"weekdays of a {of}; toft repeats a {of} by its date"
    nth = _ORDINALS.get(int(found[1]), f"{found[1]}th")
    return (
        f"the {nth} {WEEKDAYS[BYDAY.index(found[2])]} of the {of}; toft repeats a {of} by its date"
    )
