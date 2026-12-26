"""When a call puts an entry: what it says of the day, the time and the length, on top of when the
entry is now. Every value has one reading, and a time that a day hasn't got is refused.

A day and a time are read by this computer's clock, or by the one that `clock` names. An entry that
goes by another zone's clock goes on by it when its time is changed here: ten o'clock typed here is
four in the morning in New York, and the series repeats at that hour there. `clock` changes that:
with `here`, it goes by this computer's from now on."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Protocol
from zoneinfo import ZoneInfo

from toft.core.days import parse_day
from toft.core.errors import about, did_you_mean
from toft_schedule.params import HERE, invalid
from toft_schedule.times import (
    Span,
    Time,
    parse_at,
    parse_length,
    refuse_far,
    refuse_missing,
    zone_of,
)
from toft_schedule.zones import named, names

USUAL = 60  # minutes: how long a meeting is when nobody says
WHEN = ("day", "at", "length", "all_day", "clock")


class Asks(Protocol):
    """What a call says of when it is."""

    day: str | None
    at: str | None
    length: str | None
    all_day: bool | None
    clock: str | None


def read_clock(name: str | None, here: ZoneInfo) -> ZoneInfo | None:
    """The zone `clock` names; INVALID_PARAMS with the closest one."""
    if name is None:
        return None
    if name.strip().casefold() == HERE:
        return here
    zone = named(name.strip())
    if zone is None:
        near = did_you_mean(name.strip(), names())
        raise invalid(
            "`clock` is no time zone toft knows",
            f"{near} Name it as IANA does, America/New_York, or here for this computer's.".lstrip(),
        )
    return zone


def time_of(p: Asks, kind: str, was: Time | None, here: ZoneInfo, today: date) -> Time:
    """When an entry of this `kind` is that `was` then (None: a new one), as `p` says."""
    deadline = kind == "deadline"
    if was is not None and not _asks(p, was, deadline):
        return was
    with about("clock"):
        clock = read_clock(p.clock, here)
    keeps = zone_of(was.zone) if was is not None and was.zone is not None else here
    reads, goes_by = clock or here, clock or keeps
    shown = None if was is None else was.span(reads)
    whole = _whole(p, was, deadline)
    with about("day"):
        day = shown.first if shown is not None else None
        if p.day is not None:
            day = parse_day(p.day, "day", today)
        if day is None:
            raise invalid("missing required parameter `day`", "Give the day: 24 Dec or fri.")
        refuse_far(day, "day")
    if whole:
        if clock is not None:
            with about("clock"):
                raise invalid("`clock` goes with a time, and whole days have none", "Leave it out.")
        return Time(start=str(day), length=_days(p, was, shown, deadline), zone=None)
    length = _minutes(p, was, deadline)
    if was is not None and was.at is not None and p.day is p.at is clock is None:
        return replace(was, length=length)
    with about("at"):
        if p.at is not None:
            at = parse_at(p.at, "at")
        elif was is not None and was.zone == reads.key and was.at is not None:
            at = was.at  # also where its day hasn't got that hour, and is shown at another
        elif shown is not None and not shown.all_day:
            at = f"{shown.start:%H:%M}"
        else:
            raise invalid(
                "missing required parameter `at`",
                "Give the time it starts, --at 14:30, or --all-day for whole days.",
            )
        start = f"{day}T{at}"
        if shown is not None and start == f"{shown.start:%Y-%m-%dT%H:%M}":  # the same moment
            fold = shown.start.fold
        else:
            fold = 0
        read = Time(start=start, length=length, zone=reads.key, fold=fold)
        refuse_missing(read, "at")
    if goes_by.key == reads.key:
        return read
    there = read.span(goes_by).start
    return Time(start=f"{there:%Y-%m-%dT%H:%M}", length=length, zone=goes_by.key, fold=there.fold)


def _asks(p: Asks, was: Time, deadline: bool) -> bool:
    """Whether anything changes when it is: also that a deadline becomes a meeting, or a meeting a
    deadline."""
    if any(getattr(p, name) is not None for name in WHEN):
        return True
    return deadline != (was.length == 0) if not was.all_day else deadline and was.length > 1


def _whole(p: Asks, was: Time | None, deadline: bool) -> bool:
    """Whether it lasts whole days."""
    if p.all_day:
        if p.at is not None:
            with about("at"):
                raise invalid(
                    "`at` gives a time, and an all-day entry has none", "Pass one of the two."
                )
        return True
    if p.at is not None or p.all_day is False and was is not None:
        return False
    return was.all_day if was is not None else deadline


def _days(p: Asks, was: Time | None, shown: Span | None, deadline: bool) -> int:
    if deadline:
        _refuse_length(p)
        return 1
    if p.length is not None:
        with about("length"):
            return parse_length(p.length, "length", all_day=True)
    if was is not None and was.all_day:
        return was.length
    return 1 if shown is None else (shown.last - shown.first).days + 1


def _minutes(p: Asks, was: Time | None, deadline: bool) -> int:
    if deadline:
        _refuse_length(p)
        return 0
    if p.length is not None:
        with about("length"):
            return parse_length(p.length, "length", all_day=False)
    return was.length if was is not None and not was.all_day and was.length else USUAL


def _refuse_length(p: Asks) -> None:
    if p.length is not None:
        with about("length"):
            raise invalid(
                "`length`: a deadline has none, it is a day or a moment",
                "Leave it out, or make it a time_block or a meeting with --kind.",
            )
