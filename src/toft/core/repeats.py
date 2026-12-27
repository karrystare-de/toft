"""How a task or an entry of the schedule repeats: a small part of iCalendar's `RRULE` (RFC 5545).

A rule is every day, every week on given days, every month on a day of the month (-1: its last),
or every year on a day, each with an end or none: a last day (`UNTIL`), or how many dates there
are in all (`COUNT`). `parse_repeat` reads one and refuses every other with what to write;
`Repeat` keeps it in one form (`text`), says it (`words`), and gives its dates: from the first on
(`dates`), or those of a week or a month without going through the ones before (`between`).

A date the calendar has not got is passed over, as iCalendar has it: every month on the 31st
falls on seven days a year, and every year on 29 Feb on leap years only."""

from __future__ import annotations

import calendar
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta

from toft.core.days import MONTHS, WEEKDAYS, month_day, parse_day
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean

EACH = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}
BYDAY = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")  # as `date.weekday` counts them
LAST = -1  # BYMONTHDAY: the last day of the month
COUNT_MAX = 9_999
# the parts of a rule, each with the frequency it goes with (None: any)
PARTS: Mapping[str, tuple[str, ...] | None] = {
    "FREQ": None,
    "BYDAY": ("WEEKLY",),
    "BYMONTH": ("YEARLY",),
    "BYMONTHDAY": ("MONTHLY", "YEARLY"),
    "UNTIL": None,
    "COUNT": None,
}
_TEXT_MAX = 200  # far more than the longest rule takes
_LEAP_GAP = 12  # years in which 29 February comes at least once (1896 to 1904 is the longest)
_LOOK_BACK = (7, 62, _LEAP_GAP * 366)  # days in which a week's, a month's and a year's date comes
type Refuse = Callable[..., HandlerError]  # what is wrong with the rule, and what to write
HOW = (
    "Write it as FREQ=DAILY, FREQ=WEEKLY;BYDAY=MO,TH, FREQ=MONTHLY;BYMONTHDAY=15 (-1: the last "
    "day) or FREQ=YEARLY, and end it with ;UNTIL=20270331 or ;COUNT=6 if it ends."
)


@dataclass(frozen=True, kw_only=True)
class Repeat:
    """A rule. What it leaves open (`weekdays`, `month_day`, `month`) its first date says: `on`
    writes that into it."""

    frequency: str
    weekdays: tuple[int, ...] = ()  # Monday is 0; a weekly one's
    month: int | None = None  # a yearly one's, with `month_day`
    month_day: int | None = None  # a monthly or a yearly one's; -1: the last
    until: date | None = None  # the last day it may fall on
    count: int | None = None  # how many dates it has in all, the first one too

    @property
    def text(self) -> str:
        """The rule as RRULE writes it, in one order: what is kept, and what `parse_repeat`
        reads back."""
        parts = {
            "FREQ": self.frequency,
            "BYDAY": ",".join(BYDAY[d] for d in self.weekdays),
            "BYMONTH": self.month,
            "BYMONTHDAY": self.month_day,
            "UNTIL": f"{self.until:%Y%m%d}" if self.until else None,
            "COUNT": self.count,
        }
        return ";".join(f"{name}={value}" for name, value in parts.items() if value)

    @property
    def words(self) -> str:
        """`every Mon, Thu until 31 Mar 2027`."""
        if self.until is not None:
            return f"{self._each} until {month_day(self.until)} {self.until.year}"
        if self.count is not None:
            return f"{self._each}, {self.count:,} time{'s' * (self.count != 1)}"
        return self._each

    @property
    def _each(self) -> str:
        if len(self.weekdays) == 7:
            return "every day"
        if self.weekdays == (0, 1, 2, 3, 4):
            return "every weekday"
        if self.weekdays:
            return "every " + ", ".join(WEEKDAYS[d] for d in self.weekdays)
        each = f"every {EACH[self.frequency]}"
        if self.month_day is None:
            return each
        if self.month is None:
            day = "last day" if self.month_day == LAST else _nth(self.month_day)
            return f"{each} on the {day}"
        month = MONTHS[self.month - 1]
        last = self.month_day == LAST
        return (
            f"{each} on the last day of {month}" if last else f"{each} on {self.month_day} {month}"
        )

    def on(self, first: date) -> Repeat:
        """The rule with what it leaves open taken from its first date, so that moving one date
        by hand never moves those after it."""
        if self.frequency == "WEEKLY" and not self.weekdays:
            return replace(self, weekdays=(first.weekday(),))
        if self.frequency in PARTS["BYMONTHDAY"] and self.month_day is None:
            month = first.month if self.frequency == "YEARLY" else None
            return replace(self, month=month, month_day=first.day)
        return self

    def dates(self, first: date) -> Iterator[date]:
        """Its dates from `first` on, to its end or the calendar's. `first` is always one of
        them, whatever the rule says: it was given by hand."""
        rule, left = self.on(first), self.count
        day: date | None = first
        while day is not None:
            yield day
            if left is not None and (left := left - 1) <= 0:
                return
            day = rule._after(day)
            if day is not None and self.until is not None and day > self.until:
                return

    def between(self, first: date, start: date, end: date) -> list[date]:
        """Those of its `dates(first)` from `start` to `end`, both with them, worked out from the
        days between alone: a week of a series that began ten years ago takes no longer than its
        first one. A counted rule goes through its dates once, for its `last`."""
        rule = self.on(first)
        last = rule.last(first) if self.count is not None else self.until
        found = [first] if start <= first <= end else []
        start = max(start, first + timedelta(days=1))
        end = end if last is None else min(end, last)
        if rule.frequency in ("DAILY", "WEEKLY"):
            days = map(date.fromordinal, range(start.toordinal(), end.toordinal() + 1))
            return found + [d for d in days if not rule.weekdays or d.weekday() in rule.weekdays]
        months = range(start.year * 12 + start.month - 1, end.year * 12 + end.month)
        for year, at in (divmod(month, 12) for month in months):
            if rule.month in (None, at + 1):
                day = _in_month(year, at + 1, rule.month_day)
                if day is not None and start <= day <= end:
                    found.append(day)
        return found

    def last(self, first: date) -> date | None:
        """The last of its `dates(first)`; None when it has no end."""
        if self.count is not None:
            return self.on(first)._last_counted(first, self.count - 1)
        if self.until is None:
            return None
        for back in _LOOK_BACK:
            if found := self.between(first, self.until - timedelta(days=back), self.until):
                return found[-1]
        return first

    def _last_counted(self, first: date, more: int) -> date:
        """The last date of a rule with so many `more` after `first`, or the calendar's last one,
        without going through all of them: up to 9,999 take 6 to 27 ms, and a calendar file may
        have a thousand such rules."""
        if more == 0:
            return first
        endless, end = replace(self, count=None), date(date.max.year - _LEAP_GAP, 1, 1)
        if first >= end:  # nothing is far there
            *_, day = self.dates(first)
            return day
        if self.frequency in ("DAILY", "WEEKLY"):
            weeks, at = divmod(more - 1, len(self.weekdays) or 7)
            begins, ends = first.toordinal() + 7 * weeks + 1, date.max.toordinal()
            if begins <= ends:
                week = (date.fromordinal(day) for day in (begins, min(begins + 6, ends)))
                if at < len(days := endless.between(first, *week)):
                    return days[at]
        else:
            here = endless.between(first, first + timedelta(days=1), date(first.year, 12, 31))
            plain, leap = (self._dates_in(year) for year in (2027, 2028))
            year, many = first.year, len(here)
            while more > many and year < end.year - 1:
                more, year = more - many, year + 1
                many = leap if calendar.isleap(year) else plain
            if more > many:
                more, here = more - many, endless.between(first, end, date.max)
            elif year > first.year:
                here = endless.between(first, date(year, 1, 1), date(year, 12, 31))
            if more <= len(here):
                return here[more - 1]
        return endless.between(first, end, date.max)[-1]

    def _dates_in(self, year: int) -> int:
        """How many dates a monthly or a yearly rule has in a year."""
        months = range(1, 13) if self.month is None else (self.month,)
        return sum(_in_month(year, month, self.month_day) is not None for month in months)

    def left(self, dates: int) -> Repeat:
        """The rule from its date number `dates` on (0: the first): a counted one has as many
        fewer."""
        return self if self.count is None else replace(self, count=self.count - dates)

    def _after(self, day: date) -> date | None:
        """The next date after `day`, whatever its end; None when the calendar has none."""
        if self.frequency in ("DAILY", "WEEKLY"):
            for step in range(1, 8):
                try:
                    later = day + timedelta(days=step)
                except OverflowError:
                    return None
                if not self.weekdays or later.weekday() in self.weekdays:
                    return later
            return None
        year, month = day.year, day.month
        months = 1 if self.month is None else 12
        if self.month is not None:  # its month of this year first, else those after it
            month = self.month
        for _ in range(_LEAP_GAP * 12 // months + 1):
            if year > date.max.year:
                return None
            found = _in_month(year, month, self.month_day)
            if found is not None and found > day:
                return found
            year, month = year + (month - 1 + months) // 12, (month - 1 + months) % 12 + 1
        return None


def _in_month(year: int, month: int, day: int | None) -> date | None:
    """That day of the month (-1: the last), or None when the month has no such day."""
    assert day is not None  # `Repeat.on` gave it
    last = calendar.monthrange(year, month)[1]
    if day > last:
        return None
    return date(year, month, last if day == LAST else day)


def _nth(day: int) -> str:
    endings = {1: "st", 2: "nd", 3: "rd"}
    return f"{day}{'th' if day in (11, 12, 13) else endings.get(day % 10, 'th')}"


def parse_repeat(text: str, field: str, today: date) -> Repeat:
    """The rule `text` holds, in any case: `FREQ=WEEKLY;BYDAY=MO,TH`, or its first word alone
    (`weekly`). A last day may be written as a person writes one (`UNTIL=31 Mar`), which is why
    it takes today. INVALID_PARAMS for any other; it says what to write, never what was given."""

    def refuse(what: str, hint: str = HOW) -> HandlerError:
        message = f"`{field}` {what}"
        return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)

    parts: dict[str, str] = {}
    words = text.strip()
    if not words or len(words) > _TEXT_MAX:
        raise refuse("is no repeat rule")
    for at, part in enumerate(words.split(";")):
        name, equals, value = (piece.strip().upper() for piece in part.partition("="))
        if not equals and at == 0:
            name, value = "FREQ", name
        if name == "INTERVAL":
            raise refuse(
                "has an INTERVAL",
                "toft repeats every day, week, month or year, not every second one. Leave out "
                "INTERVAL, or make a task for each.",
            )
        if name not in PARTS:
            raise refuse(
                "has a part toft has not got", f"{did_you_mean(name, PARTS)} {HOW}".strip()
            )
        if name in parts:
            raise refuse(f"has {name} twice", f"Give {name} once. {HOW}")
        parts[name] = value
    frequency = parts.get("FREQ", "")
    if frequency not in EACH:
        near = did_you_mean(frequency, EACH)
        raise refuse(
            "does not say how often" if not frequency else "says no FREQ that toft has",
            f"{near} FREQ is DAILY, WEEKLY, MONTHLY or YEARLY. {HOW}".strip(),
        )
    for name in parts:
        with_ = PARTS[name]
        if with_ is None or frequency in with_:
            continue
        if name == "BYDAY" and frequency in ("MONTHLY", "YEARLY"):
            raise refuse(
                f"has BYDAY in a {frequency} rule",
                f"Every {EACH[frequency]} falls on a day of the month (BYMONTHDAY=15, or -1 for "
                "the last), not on a weekday of it.",
            )
        raise refuse(f"has {name} in a {frequency} rule", f"{name} goes with FREQ={with_[0]}.")
    if "UNTIL" in parts and "COUNT" in parts:
        raise refuse("ends twice", "End it with UNTIL or with COUNT: one of them.")
    month, on = _numbers(parts, refuse)
    return Repeat(
        frequency=frequency,
        weekdays=_weekdays(parts, refuse),
        month=month,
        month_day=on,
        until=_until(parts, today, refuse),
        count=_count(parts, refuse),
    )


def _weekdays(parts: Mapping[str, str], refuse: Refuse) -> tuple[int, ...]:
    if "BYDAY" not in parts:
        return ()
    days = [day.strip() for day in parts["BYDAY"].split(",")]
    if not all(day in BYDAY for day in days):
        raise refuse(
            "has a BYDAY that is no weekday", f"BYDAY takes {', '.join(BYDAY)}: BYDAY=MO,TH."
        )
    return tuple(at for at, day in enumerate(BYDAY) if day in days)


def _numbers(parts: Mapping[str, str], refuse: Refuse) -> tuple[int | None, int | None]:
    """The month and the day of the month."""
    month = on = None
    if parts["FREQ"] == "YEARLY" and ("BYMONTH" in parts) != ("BYMONTHDAY" in parts):
        raise refuse(
            "says half a day of the year",
            "Give both BYMONTH=12;BYMONTHDAY=24, or neither: then its first date says it.",
        )
    if "BYMONTH" in parts:
        month = _whole(parts["BYMONTH"])
        if month is None or not 1 <= month <= 12:
            raise refuse(
                "has a BYMONTH that is no month", "BYMONTH takes a month's number, 1 to 12."
            )
    if "BYMONTHDAY" in parts:
        on = LAST if parts["BYMONTHDAY"] == str(LAST) else _whole(parts["BYMONTHDAY"])
        if on is None or on != LAST and not 1 <= on <= 31:
            raise refuse(
                "has a BYMONTHDAY that is no day of a month",
                "BYMONTHDAY takes one day: 1 to 31, or -1 for the last day of the month.",
            )
        if month is not None and on > calendar.monthrange(2028, month)[1]:  # a leap year
            raise refuse(
                "falls on no day of the year",
                f"{MONTHS[month - 1]} has no {_nth(on)}; BYMONTHDAY=-1 is its last day.",
            )
    return month, on


def _until(parts: Mapping[str, str], today: date, refuse: Refuse) -> date | None:
    if "UNTIL" not in parts:
        return None
    text = parts["UNTIL"]
    if re.fullmatch(r"[0-9]{8}", text):
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    try:
        return parse_day(text, "UNTIL", today)
    except HandlerError as exc:
        what = exc.message.replace("`UNTIL`", "").strip(": ")
        raise refuse(
            f"ends on no day: {what}", f"{exc.hint} In a rule it is UNTIL=20270331."
        ) from None


def _count(parts: Mapping[str, str], refuse: Refuse) -> int | None:
    if "COUNT" not in parts:
        return None
    count = _whole(parts["COUNT"])
    if count is None or not 1 <= count <= COUNT_MAX:
        raise refuse(
            "has a COUNT that is no number of times",
            f"Give how many times in all, 1 to {COUNT_MAX:,}: COUNT=6.",
        )
    return count


def _whole(text: str) -> int | None:
    """A whole number of up to four digits; ASCII ones only, as the CLI's are."""
    return int(text) if re.fullmatch(r"[0-9]{1,4}", text) else None
