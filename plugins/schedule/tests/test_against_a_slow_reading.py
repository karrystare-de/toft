"""Made-up series, held against a second reading of the same rules that shares nothing with toft's:
it goes a day at a time and asks RFC 5545's own words of each, and it finds the moment of a time by
trying every offset the zone has around it. Slow, and too plain to be wrong in the same way.

The same comparison was made once over 9,000 series with the packages `icalendar` and
`recurring-ical-events` too (pull request 203)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from toft_schedule.catalog import EntryRow, timed
from toft_schedule.events import read
from toft_schedule.ics import calendars
from toft_schedule.importing import days_of
from toft_schedule.occurring import occurrences

from .files import calendar, event

ZONES = [
    "Europe/Oslo", "America/New_York", "Australia/Lord_Howe", "Asia/Kolkata", "Europe/Dublin",
    "Africa/Cairo", "America/Sao_Paulo", "America/St_Johns", "Pacific/Auckland",
    "Africa/Casablanca", "America/Havana", "Pacific/Chatham",
]  # fmt: skip
WEEKDAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
A_DAY = timedelta(days=1)


def moment(wall: datetime, zone: ZoneInfo) -> datetime:
    """The first moment a clock says `wall`; in an hour it hasn't got, by the clock before it."""
    around = datetime(wall.year, wall.month, wall.day, tzinfo=UTC) - 2 * A_DAY
    offsets = {(around + timedelta(hours=6 * n)).astimezone(zone).utcoffset() for n in range(20)}
    fits = [at for offset in offsets if offset is not None
            and (at := (wall - offset).replace(tzinfo=UTC)).astimezone(zone).replace(tzinfo=None)
            == wall]  # fmt: skip
    if fits:
        return min(fits)
    before = (wall - A_DAY).replace(tzinfo=zone).utcoffset()
    assert before is not None
    return (wall - before).replace(tzinfo=UTC)


@dataclass
class Series:
    zone: str
    wall: datetime  # of its first one
    often: str
    weekdays: list[str] = field(default_factory=list)
    last_of_month: bool = False
    count: int | None = None
    until: datetime | None = None  # in UTC
    minutes: int = 60
    gone: list[date] = field(default_factory=list)
    moved: dict[date, datetime] = field(default_factory=dict)

    def on(self, day: date) -> datetime:
        return datetime.combine(day, self.wall.time())

    def falls_on(self, day: date) -> bool:
        first = self.wall.date()
        match self.often:
            case "DAILY":
                return not self.weekdays or WEEKDAYS[day.weekday()] in self.weekdays
            case "WEEKLY":
                return WEEKDAYS[day.weekday()] in (self.weekdays or [WEEKDAYS[first.weekday()]])
            case "MONTHLY":
                return (day + A_DAY).day == 1 if self.last_of_month else day.day == first.day
        return (day.month, day.day) == (first.month, first.day)

    def days(self) -> list[date]:
        """Each day it falls on, for six years."""
        days, first, zone = [], self.wall.date(), ZoneInfo(self.zone)
        for n in range(6 * 366):
            day = first + n * A_DAY
            if n and not self.falls_on(day):
                continue
            if self.until is not None and moment(self.on(day), zone) > self.until:
                break
            days.append(day)
            if len(days) == self.count:
                break
        return days

    def text(self) -> str:
        start = f"DTSTART;TZID={self.zone}:{{:%Y%m%dT%H%M%S}}\nDURATION:PT{self.minutes}M"
        rule = [f"FREQ={self.often}"]
        rule += [f"BYDAY={','.join(self.weekdays)}"] if self.weekdays else []
        rule += ["BYMONTHDAY=-1"] if self.last_of_month else []
        rule += [f"COUNT={self.count}"] if self.count else []
        rule += [f"UNTIL={self.until:%Y%m%dT%H%M%SZ}"] if self.until else []
        lines = [start.format(self.wall), f"RRULE:{';'.join(rule)}"]
        lines += [f"EXDATE;TZID={self.zone}:{self.on(day):%Y%m%dT%H%M%S}" for day in self.gone]
        zone = ZoneInfo(self.zone)
        of_days = [f"RECURRENCE-ID:{moment(self.on(day), zone):%Y%m%dT%H%M%SZ}\n{start.format(at)}"
                   for day, at in self.moved.items()]  # fmt: skip
        return calendar(*(event(one) for one in ("\n".join(lines), *of_days)))


def made_up(rnd: random.Random) -> Series:
    zone = rnd.choice(ZONES)
    first = date(2020, 1, 1) + rnd.randrange(8 * 365) * A_DAY
    if rnd.random() < 0.3:  # the last day of a month
        first = first.replace(day=28) + 4 * A_DAY
        first -= first.day * A_DAY
    hour = rnd.choice([0, 1, 2, 3]) if rnd.random() < 0.6 else rnd.randrange(24)
    wall = datetime(first.year, first.month, first.day, hour, rnd.choice([0, 15, 30]))
    one = Series(zone, wall, rnd.choice(["DAILY", "WEEKLY", "WEEKLY", "MONTHLY", "YEARLY"]))
    if one.often in ("DAILY", "WEEKLY") and rnd.random() < 0.5:
        some = {WEEKDAYS[first.weekday()], *rnd.sample(WEEKDAYS, 2)}
        one.weekdays = sorted(some, key=WEEKDAYS.index)
    one.last_of_month = one.often == "MONTHLY" and (first + A_DAY).day == 1 and rnd.random() < 0.7
    one.minutes = rnd.choice([0, 15, 60, 90, 600, 2000])
    if (ends := rnd.random()) < 0.3:
        one.count = rnd.randrange(1, 40)
    elif ends < 0.7:
        day = first + rnd.randrange(700) * A_DAY
        off = timedelta(seconds=rnd.choice([0, -1, 1, 3600, -3600, 40_000, -40_000]))
        starts = moment(wall, ZoneInfo(zone))
        one.until = max(moment(one.on(day), ZoneInfo(zone)) + off, starts)
    days = one.days()[:30]
    taken = rnd.sample(days, min(len(days) - 1, rnd.randrange(5)))
    one.gone = taken[::2]
    one.moved = {day: one.on(day) + timedelta(hours=rnd.randrange(-30, 200)) for day in taken[1::2]}
    return one


@pytest.mark.parametrize("seed", range(4))
def test_toft_puts_each_of_a_series_where_the_rules_do(seed):
    rnd = random.Random(seed)
    shown = 0
    for _ in range(80):
        one, here = made_up(rnd), ZoneInfo(rnd.choice(ZONES))
        got = read(calendars(one.text().encode()), here)
        assert got.out == [], one
        (entry,) = got.events
        row = EntryRow(id="x", kind=entry.kind, repeat=entry.repeat, last=entry.last,
                       description="", uid="x", edit="x", **timed(entry.time))  # fmt: skip
        start = one.wall.date() + rnd.choice([0, -20, 40, 300]) * A_DAY
        end = start + rnd.choice([0, 6, 40, 400]) * A_DAY
        toft = {
            (at.span.start.astimezone(UTC), at.span.end.astimezone(UTC))
            for at in occurrences(row, days_of("x", entry.days), start, end, here)
        }
        zone, lasts = ZoneInfo(one.zone), timedelta(minutes=one.minutes)
        starts = [
            moment(one.moved.get(day, one.on(day)), zone) for day in one.days()
            if day not in one.gone
        ]  # fmt: skip
        begins, over = (moment(datetime.combine(day, datetime.min.time()), here)
                        for day in (start, end + A_DAY))  # fmt: skip
        rules = {
            (at, at + lasts) for at in starts
            if at < over and (at + lasts > begins or at == begins)
        }  # fmt: skip
        assert toft == rules, (one, here, start, end)
        shown += len(rules)
    assert shown > 300
