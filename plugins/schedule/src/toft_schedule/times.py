"""When an entry is (`Time`), and when that is by this computer's clock (`Span`).

A time is kept as a clock says it, with the zone of that clock: `2026-12-24T14:30` in
`Europe/Oslo`, for so many minutes. So a meeting at ten stays at ten when the clocks change, and
one that goes by New York's clock is where New York's clock puts it. A length is real time: eight
hours from ten in the evening end at seven when the clocks go forward that night. Whole days have
no zone: 24 December is 24 December everywhere.

A clock has not got every time, and has some twice:

- **an hour that is missing**, when the clocks go forward: `parse_at`'s caller refuses it (it was
  typed for one day). A day of a series, or an event of a file, is shown an hour later, as the
  clock went, and says so (`Span.moved`). iCalendar would leave such a day out of the series
  (RFC 5545, 3.3.10): then a meeting would be missing and nobody be told;
- **an hour that comes twice**, when they go back: the first of the two, and it says so
  (`Span.twice`). `fold` keeps the second one of a file that says which."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Literal, Self
from zoneinfo import ZoneInfo

from toft.core.days import day_text
from toft.core.errors import ErrorCategory, HandlerError
from toft_schedule.zones import named

DAY = 1440  # minutes
LONGEST = 366  # days one entry lasts at most
SHORTEST = 5  # minutes: a meeting of 1 is an hour that was typed without its h
FIRST, LAST = date(1900, 1, 1), date(2999, 12, 31)  # the days an entry may begin on

_AT = re.compile(r"([01]?\d|2[0-3])(?:[:.]([0-5]\d))?|([01]?\d|2[0-3])([0-5]\d)", re.ASCII)
_HOURS = re.compile(r"(\d{1,4}) ?(?:h|hours?)(?: ?([0-5]?\d) ?(?:m|min|minutes?)?)?", re.ASCII)
_HALF = re.compile(r"(\d{1,4})[.,]5 ?(?:h|hours?)", re.ASCII)
_CLOCK = re.compile(r"(\d{1,4}):([0-5]\d)", re.ASCII)
_MINUTES = re.compile(r"(\d{1,6}) ?(?:m|min|minutes?)?", re.ASCII)
_DAYS = re.compile(r"(\d{1,4}) ?(d|days?)?", re.ASCII)

type Turn = Literal["forward", "back"]


# -- what is typed -------------------------------------------------------------------------------


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def _words(text: str) -> str:
    return " ".join(text[:40].casefold().split())


def parse_at(text: str, field: str) -> str:
    """The time of day `text` says, as `14:30`; INVALID_PARAMS for anything else."""
    found = _AT.fullmatch(_words(text))
    if found is None:
        raise _invalid(
            f"`{field}` is no time of day",
            "Write it as 14:30: a day goes from 00:00 to 23:59.",
        )
    hour, minute = found[1] or found[3], found[2] or found[4] or "00"
    return f"{int(hour):02}:{minute}"


def parse_length(text: str, field: str, *, all_day: bool) -> int:
    """How long `text` says, in minutes, or `all_day` in days; INVALID_PARAMS for anything else."""
    words = _words(text)
    if all_day:
        days = _DAYS.fullmatch(words)
        if days is None or int(days[1]) < 1:
            raise _invalid(
                f"`{field}` is no number of days",
                "An all-day entry lasts whole days: write 1 day or 2 days.",
            )
        return _not_too_long(int(days[1]), DAY, field)
    if (days := _DAYS.fullmatch(words)) and days[2]:
        raise _invalid(
            f"`{field}` is a number of days, and the entry has a time",
            f"Whole days have no time: pass --all-day. For a length in hours: {int(days[1]) * 24} "
            "h.",
        )
    minutes = _minutes(words)
    if minutes is None:
        raise _invalid(f"`{field}` is no length", "Write it as 45 min, 1 h 30 or 1:30.")
    if minutes < SHORTEST:
        meant = f"For {minutes} hours write {minutes} h. " if minutes else ""
        raise _invalid(
            f"`{field}`: an entry with a length lasts at least {SHORTEST} min",
            f"{meant}A moment with no length is a deadline: --kind deadline.",
        )
    return _not_too_long(minutes, 1, field)


def _minutes(words: str) -> int | None:
    if found := _MINUTES.fullmatch(words):
        return int(found[1])
    if found := _HOURS.fullmatch(words) or _CLOCK.fullmatch(words):
        return int(found[1]) * 60 + int(found[2] or 0)
    if found := _HALF.fullmatch(words):
        return int(found[1]) * 60 + 30
    return None


def _not_too_long(length: int, minutes: int, field: str) -> int:
    if length * minutes > LONGEST * DAY:
        raise _invalid(
            f"`{field}`: an entry lasts at most {LONGEST} days",
            "Make one that repeats, or two entries.",
        )
    return length


def length_text(length: int, *, all_day: bool) -> str:
    """A length as a person says it: `1 h 30`, `45 min`, `3 days`."""
    if all_day:
        return "1 day" if length == 1 else f"{length} days"
    hours, minutes = divmod(length, 60)
    if not hours:
        return f"{minutes} min"
    return f"{hours} h" + (f" {minutes:02}" if minutes else "")


# -- a time ------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Span:
    """A time by this computer's clock: from `start` until `end` (for whole days the midnight that
    begins them and the one that ends them), and the days it is on. `moved`: its own clock hasn't
    got the hour that day, so it is an hour later; `twice`: the hour comes twice, and it is one of
    the two; `turn`: the clocks here change while it lasts."""

    start: datetime
    end: datetime
    first: date
    last: date
    all_day: bool = False
    moved: bool = False
    twice: bool = False
    turn: Turn | None = None

    def on(self, start: date, end: date) -> bool:
        """Whether it is on any day from `start` to `end`."""
        return self.first <= end and self.last >= start


@dataclass(frozen=True, kw_only=True)
class Time:
    """When an entry is: from `start` (`2026-12-24T14:30`, by the clock of `zone`) for `length`
    minutes, or from the day `start` for `length` whole days, which have no zone."""

    start: str
    length: int
    zone: str | None
    fold: int = 0  # 1: the second of an hour that comes twice

    @property
    def all_day(self) -> bool:
        return self.zone is None

    @property
    def day(self) -> date:
        return date.fromisoformat(self.start[:10])

    @property
    def at(self) -> str | None:
        """The time of day it begins, by its own clock; None for whole days."""
        return None if self.all_day else self.start[11:]

    @property
    def reach(self) -> int:
        """The most days there are from its first one to its last, by any clock."""
        return self.length if self.all_day else self.length // DAY + 3  # two clocks: 26 h apart

    def on(self, day: date) -> Self:
        """The same time on another day of its series: only the first day of one says which of an
        hour's two it is."""
        if day == self.day:
            return self
        return replace(self, start=f"{day}{self.start[10:]}", fold=0)

    def span(self, here: ZoneInfo) -> Span:
        """When that is by the clock of `here`."""
        if self.zone is None:
            midnight = datetime.min.time()
            until = self.day + timedelta(days=self.length)
            return Span(
                start=datetime.combine(self.day, midnight, here),
                end=datetime.combine(until, midnight, here),
                first=self.day, last=until - timedelta(days=1), all_day=True,
            )  # fmt: skip
        wall = datetime.fromisoformat(self.start).replace(tzinfo=zone_of(self.zone))
        early, late = (_offset(wall.replace(fold=fold)) for fold in (0, 1))
        # in the hour that is missing, what the clock was before it puts the time after it (fold 0:
        # only one of an hour that comes twice has a 1)
        moment = wall.replace(fold=self.fold).astimezone(UTC)
        start = moment.astimezone(here)
        end = (moment + timedelta(minutes=self.length)).astimezone(here)
        last = end - timedelta(microseconds=1) if self.length else end
        turned = _offset(end) - _offset(start)
        return Span(
            start=start, end=end, first=start.date(), last=last.date(),
            moved=early < late, twice=early > late,
            turn=None if not turned else "forward" if turned > timedelta(0) else "back",
        )  # fmt: skip


@dataclass(frozen=True, kw_only=True)
class ClockChange:
    """What a day's clock has not got (`forward`: from 02:00 to 03:00 there is nothing), or has
    twice (`back`: from 02:00 to 03:00, and again)."""

    day: date
    turn: Turn
    begins: str
    ends: str


def clock_changes(here: ZoneInfo, start: date, end: date) -> list[ClockChange]:
    """When the clocks of `here` change on a day from `start` to `end`: a page that draws the hours
    of a day has to know which it hasn't got."""
    step, minute = timedelta(hours=12), timedelta(minutes=1)
    at = datetime.combine(start, datetime.min.time(), UTC) - 2 * step
    until, found = datetime.combine(end, datetime.min.time(), UTC) + 4 * step, []
    while at < until:
        before, after = (_offset(moment.astimezone(here)) for moment in (at, at + step))
        if before != after:
            low, high = at, at + step
            while high - low > minute:
                middle = low + (high - low) // 2
                if _offset(middle.astimezone(here)) == before:
                    low = middle
                else:
                    high = middle
            turned = high.replace(second=0, microsecond=0, tzinfo=None)
            first, last = sorted((turned + before, turned + after))
            if start <= first.date() <= end:
                ends = f"{last:%H:%M}" if last.date() == first.date() else "24:00"
                turn: Turn = "forward" if after > before else "back"
                found.append(
                    ClockChange(day=first.date(), turn=turn, begins=f"{first:%H:%M}", ends=ends)
                )
        at += step
    return found


def _offset(at: datetime) -> timedelta:
    offset = at.utcoffset()
    assert offset is not None  # each has a zone
    return offset


NO_ZONE = (
    "Bring its time zones up to date (uv pip install --upgrade tzdata, or the system's package "
    "tzdata). toft doesn't guess: an entry at a wrong time is worse than none."
)


def zone_of(name: str) -> ZoneInfo:
    """The zone a catalog names; ZONE_UNKNOWN when this computer hasn't got it."""
    zone = named(name)
    if zone is None:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "ZONE_UNKNOWN",
            f"an entry goes by the clock of {name}, and this computer has no such time zone",
            NO_ZONE,
        )
    return zone


def refuse_missing(time: Time, field: str) -> None:
    """INVALID_PARAMS for a time that was typed for a day whose clock hasn't got it."""
    if time.zone is None or not time.span(zone := zone_of(time.zone)).moved:
        return
    there = time.span(zone).start
    raise _invalid(
        f"`{field}`: there is no {time.at} on {day_text(time.day)}",
        f"The clocks go forward over it that day. Give {there:%H:%M}, or another day.",
    )


def refuse_far(day: date, field: str) -> None:
    """INVALID_PARAMS for a day no calendar of a person's has: a typing mistake."""
    if not FIRST <= day <= LAST:
        raise _invalid(
            f"`{field}` is not between {FIRST.year} and {LAST.year}",
            "Correct the year: 2026-12-24.",
        )
