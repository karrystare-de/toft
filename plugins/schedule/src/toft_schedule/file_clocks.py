"""The clocks of a calendar file: the zone that a name in it means (`Clocks`), and one that only the
file itself describes, in a `VTIMEZONE` (`FileClock`).

A name that this computer knows is its zone: IANA's, also in a longer one, or Windows' name, which
Outlook writes. Of any other name the file says when its clock is turned. That is enough for one
event: it is a moment. A series goes on for years by that clock, so it needs a zone that has the
same time all through them; where there is none, the series is left out, and never put where it is
an hour off for half of the year."""

from __future__ import annotations

import calendar
import re
from bisect import bisect_right
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from zoneinfo import ZoneInfo

from toft.core.repeats import BYDAY
from toft_schedule.ics import Block
from toft_schedule.zones import WINDOWS, named, names, of_file

UNTIL = 2200  # the last year a file's clock is worked out for
_OFFSET = re.compile(r"([+-])(\d\d)(\d\d)(\d\d)?", re.ASCII)
_WALL = re.compile(r"(\d{8})T(\d{6})Z?", re.ASCII)
_NTH = re.compile(r"([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)", re.ASCII)


class Unreadable(ValueError):
    """What a file says of a clock is not read, or is none."""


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
    def of(cls, block: Block) -> _Turns:
        try:
            first = wall_time(_word(block, "DTSTART"))
            before, after = (_offset(_word(block, f"TZOFFSET{end}")) for end in ("FROM", "TO"))
        except KeyError:
            raise Unreadable from None
        walls = {first}
        for line in block.all("RDATE"):
            walls |= {wall_time(one) for one in line.value.strip().split(",")}
        if len(block.all("RRULE")) > 1:
            raise Unreadable
        if (rule := block.one("RRULE")) is not None:
            walls |= set(_yearly(rule.value, first, before))
        return cls(after, before, tuple(wall - before for wall in sorted(walls)))


def _word(block: Block, name: str) -> str:
    return block.lines[name][0].value.strip()


def _yearly(text: str, first: datetime, before: timedelta) -> Iterator[datetime]:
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
    for year in range(first.year, until + 1):
        day = _day(year, parts, first)
        wall = datetime.combine(day, first.time())
        if wall >= first and (end is None or wall - before <= until_at):
            yield wall


def _day(year: int, parts: Mapping[str, str], first: datetime) -> date:
    try:
        month = int(parts.get("BYMONTH", first.month))
        size = calendar.monthrange(year, month)[1]
        on = [int(day) for day in parts.get("BYMONTHDAY", "").split(",") if day]
    except (ValueError, IndexError):
        raise Unreadable from None
    days = [date(year, month, day) for day in range(1, size + 1)]
    if on:
        days = [day for day in days if day.day in on or day.day - size - 1 in on]
    elif "BYDAY" not in parts:
        days = [day for day in days if day.day == first.day]
    if "BYDAY" in parts:
        found = _NTH.fullmatch(parts["BYDAY"])
        if found is None or (on and found[1]):
            raise Unreadable
        days = [day for day in days if BYDAY[day.weekday()] == found[2]]
        nth = int(found[1] or 0)
        if nth:
            days = days[nth - 1 : nth] if nth > 0 else days[len(days) + nth :][:1]
    if len(days) != 1:
        raise Unreadable
    return days[0]


@dataclass
class FileClock:
    """A clock as a file's `VTIMEZONE` describes it; `Unreadable` when that is not read."""

    block: Block

    @cached_property
    def turns(self) -> list[tuple[datetime, timedelta, timedelta]]:
        """Each moment it is turned at, in UTC, with the time it had before and has after."""
        parts = [one for one in self.block.blocks if one.name in ("STANDARD", "DAYLIGHT")]
        found = sorted(
            (moment, turns.before, turns.after)
            for turns in map(_Turns.of, parts) for moment in turns.moments
        )  # fmt: skip
        if not found:
            raise Unreadable
        return found

    @cached_property
    def _moments(self) -> list[datetime]:
        return [moment for moment, _, _ in self.turns]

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
        minute = timedelta(minutes=1)
        moments = [datetime(year, month, 15, 12) for year in range(first, last + 1)
                   for month in range(1, 13)]  # fmt: skip
        for moment, _, _ in self.turns:
            if first <= moment.year <= last:
                moments += [moment - minute, moment]
        return all(
            moment.replace(tzinfo=UTC).astimezone(zone).utcoffset() == self.offset(moment)
            for moment in moments
        )


@dataclass
class Clocks:
    """What the names of zones in one calendar mean, on a computer whose zone is `here`."""

    here: ZoneInfo
    blocks: Mapping[str, Block]
    own: dict[str, FileClock | None] = field(default_factory=dict)
    found: dict[tuple[str, int, int], ZoneInfo | None] = field(default_factory=dict)

    @classmethod
    def of(cls, calendar: Block, here: ZoneInfo) -> Clocks:
        blocks = {
            line.value.strip().strip('"'): block
            for block in calendar.within("VTIMEZONE") if (line := block.one("TZID")) is not None
        }  # fmt: skip
        return cls(here, blocks)

    def named(self, name: str) -> ZoneInfo | None:
        """The zone this computer knows by a name of the file."""
        return of_file(name)

    def described(self, name: str) -> FileClock | None:
        """The clock the file describes under that name; None when it describes none, or one that
        is not read."""
        if name not in self.own:
            block = self.blocks.get(name)
            clock = None if block is None else FileClock(block)
            try:
                if clock is not None:
                    clock.turns  # noqa: B018 - read now, or not at all
            except Unreadable:
                clock = None
            self.own[name] = clock
        return self.own[name]

    def alike(self, name: str, first: int, last: int) -> ZoneInfo | None:
        """A zone with the time of the clock the file describes as `name`, through those years:
        this computer's own if it is one."""
        key = (name, first, last)
        if key not in self.found:
            clock = self.described(name)
            zones = (self.here, *(zone for one in _likely() if (zone := named(one))))
            self.found[key] = None if clock is None else next(
                (zone for zone in zones if clock.like(zone, first, last)), None
            )  # fmt: skip
        return self.found[key]


def _likely() -> Iterator[str]:
    """The names of zones: of the best known city of each time first, then of every one."""
    yield from WINDOWS.values()
    yield from names()
