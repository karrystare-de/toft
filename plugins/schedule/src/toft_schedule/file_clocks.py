"""The clocks of a calendar file: the zone that a name in it means (`Clocks`), and one that only the
file itself describes, in a `VTIMEZONE` (`FileClock`).

A name that this computer knows is its zone: IANA's, also in a longer one, or Windows' name, which
Outlook writes. Of any other name the file says when its clock is turned. That is enough for one
event: it is a moment. A series goes on for years by that clock, so it needs a zone that has the
same time all through them; where there is none, the series is left out, and never put where it is
an hour off for half of the year.

A file may describe any number of clocks, each turned any number of times. So all of them together
are read up to `TURNS_MAX` turns, and one is held only against the zones that have its time in the
middle of each month."""

from __future__ import annotations

import calendar
import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import cache
from itertools import chain
from zoneinfo import ZoneInfo

from toft.core.repeats import BYDAY
from toft_schedule.ics import Block
from toft_schedule.zones import WINDOWS, named, names, of_file

UNTIL = 2200  # the last year a file's clock is worked out for
# of all the clocks of a file: one for each zone Windows has, turned twice a year from 1601 on as
# Exchange writes them, takes 170,000
TURNS_MAX = 200_000
_OFFSET = re.compile(r"([+-])(\d\d)(\d\d)(\d\d)?", re.ASCII)
_WALL = re.compile(r"(\d{8})T(\d{6})Z?", re.ASCII)
_NTH = re.compile(r"([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)", re.ASCII)


class Unreadable(ValueError):
    """What a file says of a clock is not read, or is none."""


class TooMany(Unreadable):
    """The clocks of a file are turned more often than any calendar's."""


@dataclass
class Room:
    """How many turns of a file's clocks may still be read."""

    left: int = TURNS_MAX

    def take(self, turns: int) -> None:
        if turns > self.left:
            self.left = 0
            raise TooMany
        self.left -= turns


def wall_time(text: str) -> datetime:
    """`20261224T143000`, by no clock."""
    if _WALL.fullmatch(text) is None:
        raise Unreadable
    try:
        return datetime.strptime(text.removesuffix("Z"), "%Y%m%dT%H%M%S")
    except ValueError:
        raise Unreadable from None


def _offset(text: str) -> timedelta:
    found = _OFFSET.fullmatch(text.strip())
    if found is None:
        raise Unreadable
    size = timedelta(hours=int(found[2]), minutes=int(found[3]), seconds=int(found[4] or 0))
    if size >= timedelta(days=1):
        raise Unreadable
    return size if found[1] == "+" else -size


@dataclass(frozen=True)
class _Turns:
    """One line of a `VTIMEZONE`: the clock is turned to `after` at each of these moments."""

    after: timedelta
    before: timedelta
    moments: tuple[datetime, ...]  # in UTC, with no zone

    @classmethod
    def of(cls, block: Block, room: Room) -> _Turns:
        try:
            first = wall_time(_word(block, "DTSTART"))
            before, after = (_offset(_word(block, f"TZOFFSET{end}")) for end in ("FROM", "TO"))
        except KeyError:
            raise Unreadable from None
        walls = {first}
        for line in block.all("RDATE"):
            dates = line.value.strip().split(",")
            room.take(len(dates))
            walls |= {wall_time(one) for one in dates}
        if len(block.all("RRULE")) > 1:
            raise Unreadable
        if (rule := block.one("RRULE")) is not None:
            walls |= set(_yearly(rule.value, first, before, room))
        return cls(after, before, tuple(wall - before for wall in sorted(walls)))


def _word(block: Block, name: str) -> str:
    return block.lines[name][0].value.strip()


def _yearly(text: str, first: datetime, before: timedelta, room: Room) -> Iterator[datetime]:
    """Each year's turn, of a rule such as `FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU`."""
    parts = dict(part.partition("=")[::2] for part in text.strip().upper().split(";") if part)
    until = UNTIL
    if (end := parts.pop("UNTIL", None)) is not None:
        until_at = wall_time(end if "T" in end else f"{end}T235959")
        until = until_at.year
    if parts.pop("WKST", "MO") not in BYDAY or parts.pop("INTERVAL", "1") != "1":
        raise Unreadable
    if parts.pop("FREQ", "") != "YEARLY" or parts.keys() - {"BYMONTH", "BYDAY", "BYMONTHDAY"}:
        raise Unreadable
    years = range(first.year, until + 1)
    if not years:
        return
    room.take(len(years))
    day_in = _day_in(parts, first)
    for year in years:
        wall = datetime.combine(day_in(year), first.time())
        if wall >= first and (end is None or wall - before <= until_at):
            yield wall


def _day_in(parts: Mapping[str, str], first: datetime) -> Callable[[int], date]:
    """The one day of a year that a rule falls on."""
    try:
        month = int(parts.get("BYMONTH", first.month))
        on = [int(day) for day in parts.get("BYMONTHDAY", "").split(",") if day]
    except ValueError:
        raise Unreadable from None
    found = _NTH.fullmatch(parts["BYDAY"]) if "BYDAY" in parts else None
    if "BYDAY" in parts and (found is None or on and found[1]) or not 1 <= month <= 12:
        raise Unreadable
    weekday = None if found is None else BYDAY.index(found[2])
    nth = int(found[1] or 0) if found is not None else 0

    def day_in(year: int) -> date:
        begins, size = calendar.monthrange(year, month)
        if nth and weekday is not None:
            days = list(range(1 + (weekday - begins) % 7, size + 1, 7))
            at = nth - 1 if nth > 0 else len(days) + nth  # no fifth in a month that has four
            days = days[at : at + 1] if at >= 0 else []
        else:
            of_month = {day if day > 0 else size + 1 + day for day in on or (first.day,)}
            if weekday is not None and not on:
                raise Unreadable  # each such weekday of the month
            days = [day for day in of_month if 1 <= day <= size
                    and weekday in (None, (begins + day - 1) % 7)]  # fmt: skip
        if len(days) != 1:
            raise Unreadable
        return date(year, month, days[0])

    return day_in


class FileClock:
    """A clock as a file's `VTIMEZONE` describes it; `Unreadable` when that is not read."""

    def __init__(self, block: Block, room: Room) -> None:
        parts = [one for one in block.blocks if one.name in ("STANDARD", "DAYLIGHT")]
        # each moment it is turned at, in UTC, with the time it had before and has after
        self.turns = sorted(
            (moment, turns.before, turns.after)
            for turns in (_Turns.of(part, room) for part in parts) for moment in turns.moments
        )  # fmt: skip
        if not self.turns:
            raise Unreadable
        self._moments = [moment for moment, _, _ in self.turns]

    def offset(self, moment: datetime) -> timedelta:
        """How far it is ahead of UTC at a moment of UTC's, which has no zone."""
        at = bisect_right(self._moments, moment)
        return self.turns[at - 1][2] if at else self.turns[0][1]

    def moment(self, wall: datetime) -> datetime:
        """The moment its clock says `wall`, in UTC: the first of the two where that comes twice,
        and what the clock was before it goes on where that hour is missing (RFC 5545, 3.3.5)."""
        offsets = {self.offset(wall + timedelta(hours=by)) for by in (-26, 26)}
        offsets |= {self.offset(wall - offset) for offset in tuple(offsets)}
        fits = [wall - offset for offset in offsets if self.offset(wall - offset) == offset]
        if fits:
            return min(fits).replace(tzinfo=UTC)
        return (wall - self.offset(wall - timedelta(hours=26))).replace(tzinfo=UTC)

    def like(self, zone: ZoneInfo, first: int, last: int) -> bool:
        """Whether `zone` has the same time all through the years from `first` to `last`."""
        begins = bisect_left(self._moments, datetime(first, 1, 1))
        ends = bisect_right(self._moments, datetime(last, 12, 31, 23, 59, 59))
        minute = timedelta(minutes=1)
        moments = chain(
            (moment for year in range(first, last + 1) for moment in _middles(year)),
            (one for turn in self._moments[begins:ends] for one in (turn - minute, turn)),
        )
        return all(
            moment.replace(tzinfo=UTC).astimezone(zone).utcoffset() == self.offset(moment)
            for moment in moments
        )


@dataclass
class Clocks:
    """What the names of zones in one calendar mean, on a computer whose zone is `here`. `room`: of
    the whole file, which may hold several calendars."""

    here: ZoneInfo
    blocks: Mapping[str, Block]
    room: Room
    own: dict[str, FileClock | None] = field(default_factory=dict)
    too_many: set[str] = field(default_factory=set)  # those that are not read for their turns
    found: dict[tuple[str, int, int], ZoneInfo | None] = field(default_factory=dict)

    @classmethod
    def of(cls, calendar: Block, here: ZoneInfo, room: Room) -> Clocks:
        blocks = {
            line.value.strip().strip('"'): block
            for block in calendar.within("VTIMEZONE") if (line := block.one("TZID")) is not None
        }  # fmt: skip
        return cls(here, blocks, room)

    def named(self, name: str) -> ZoneInfo | None:
        """The zone this computer knows by a name of the file."""
        return of_file(name)

    def described(self, name: str) -> FileClock | None:
        """The clock the file describes under that name; None when it describes none, or one that
        is not read."""
        if name not in self.own:
            block, clock = self.blocks.get(name), None
            try:
                clock = None if block is None else FileClock(block, self.room)
            except TooMany:
                self.too_many.add(name)
            except (Unreadable, OverflowError):  # a turn before the first year, or after the last
                pass
            self.own[name] = clock
        return self.own[name]

    def alike(self, name: str, first: int, last: int) -> ZoneInfo | None:
        """A zone with the time of the clock the file describes as `name`, through those years:
        this computer's own if it is one."""
        key = (name, first, last)
        if key not in self.found:
            clock = self.described(name)
            self.found[key] = None if clock is None else next(
                (zone for zone in self._near(clock, first, last) if clock.like(zone, first, last)),
                None,
            )  # fmt: skip
        return self.found[key]

    def _near(self, clock: FileClock, first: int, last: int) -> Iterator[ZoneInfo]:
        """This computer's zone, and those that have the clock's time in the middle of each month:
        nearly none, where 600 are held against it else."""
        yield self.here
        alike = [_by_time(year).get(tuple(map(clock.offset, _middles(year))), frozenset())
                 for year in range(first, last + 1)]  # fmt: skip
        if near := frozenset.intersection(*alike):
            yield from (zone for name in _likely() if name in near and (zone := named(name)))


def _middles(year: int) -> list[datetime]:
    return [datetime(year, month, 15, 12) for month in range(1, 13)]


@cache
def _by_time(year: int) -> Mapping[tuple[timedelta | None, ...], frozenset[str]]:
    """The names of the zones by how far each is ahead of UTC in the middle of each month."""
    zones: dict[tuple[timedelta | None, ...], set[str]] = {}
    moments = [moment.replace(tzinfo=UTC) for moment in _middles(year)]
    for name in names():
        if (zone := named(name)) is not None:
            its = tuple(moment.astimezone(zone).utcoffset() for moment in moments)
            zones.setdefault(its, set()).add(name)
    return {its: frozenset(of) for its, of in zones.items()}


def _likely() -> Iterator[str]:
    """The names of zones: of the best known city of each time first, then of every one."""
    yield from WINDOWS.values()
    yield from names()
