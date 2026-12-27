"""An entry in the words and the fields of a report."""

from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, date
from typing import Any
from zoneinfo import ZoneInfo

from toft.core.days import WEEKDAYS, day_text, month_day
from toft_schedule.addresses import join_in
from toft_schedule.catalog import DayRow, EntryRow
from toft_schedule.occurring import Occurrence, falls_on, occurrence, rule_of
from toft_schedule.times import Span, Time, length_text, zone_of
from toft_schedule.zones import alike

type Line = dict[str, Any]


def day_said(day: date, today: date) -> str:
    """`Thu 24 Dec`, with its year when that is not this one."""
    if day.year != today.year:
        return day_text(day)
    return f"{WEEKDAYS[day.weekday()]} {month_day(day)}"


def when_said(span: Span, today: date) -> str:
    """`Thu 24 Dec 14:30-15:15`, `Thu 24 Dec, all day`, or from one day to another."""
    first = day_said(span.first, today)
    if span.all_day:
        if span.first == span.last:
            return f"{first}, all day"
        return f"{first} to {day_said(span.last, today)}"
    start, end = f"{span.start:%H:%M}", f"{span.end:%H:%M}"
    if span.start.astimezone(UTC) == span.end.astimezone(UTC):  # not by the clock alone, which
        return f"{first} {start}"  # says 02:30 again an hour later when the clocks go back
    if span.first == span.last:  # also until midnight
        return f"{first} {start}-{end}"
    return f"{first} {start} to {day_said(span.end.date(), today)} {end}"


def notes_of(time: Time, span: Span) -> list[str]:
    """What the clocks do to it, in sentences: nothing on nearly every day."""
    said = []
    if span.moved:
        said.append(
            f"there is no {time.at} on {day_text(time.day)}, as the clocks go forward over it: "
            f"it is an hour later"
        )
    if span.twice:
        which = "second" if time.fold else "first"
        said.append(
            f"{time.at} comes twice on {day_text(time.day)}, as the clocks go back: this is the "
            f"{which} one"
        )
    if span.turn is not None and not span.all_day:
        said.append(f"the clocks go {span.turn} while it lasts: it ends at {span.end:%H:%M}")
    return said


def clock_of(time: Time, here: ZoneInfo) -> str | None:
    """The clock it goes by, when that has another time than this computer's at some time of its
    year: a zone's name alone tells nobody anything."""
    if time.zone is None or alike(zone_of(time.zone), here, time.day.year):
        return None
    return time.zone


def words_of(repeat: str | None) -> str | None:
    return None if repeat is None else rule_of(repeat).words


def when_of(time: Time, span: Span, here: ZoneInfo) -> Line:
    """When it is, for a person (`day`, `at`, `until`) and for a program (`start`, `end`)."""
    timed = not span.all_day
    return {
        "day": str(span.first),
        "at": f"{span.start:%H:%M}" if timed else None,
        "until": f"{span.end:%H:%M}" if timed and time.length else None,
        "last_day": str(span.last),
        "all_day": span.all_day,
        "length": length_text(time.length, all_day=span.all_day) if time.length else None,
        "minutes": time.length if timed else None,
        "start": span.start.isoformat(timespec="minutes") if timed else str(span.first),
        "end": span.end.isoformat(timespec="minutes") if timed else str(span.last),
        "clock": clock_of(time, here),
        "clock_at": time.at if clock_of(time, here) else None,
        "notes": notes_of(time, span),
    }


def line_of(one: Occurrence, title: str, here: ZoneInfo) -> Line:
    """One day of an entry as a list shows it, but for its level."""
    own = None if one.change is None else one.change.title
    when = when_of(one.time, one.span, here)
    first = {name: when.pop(name) for name in ("day", "at", "until")}
    return {
        **first,  # what a person reads comes first: a terminal cuts the rest
        "title": title if own is None else own,
        "kind": one.kind,
        "length": when.pop("length"),
        "repeats": words_of(one.row.repeat),
        "free": one.free,
        "changed": one.change is not None,
        "on": one.ref,
        **when,
        "join": join_in(one.description),
        "edit": one.row.edit,
    }


def changed_days(
    row: EntryRow, days: Collection[DayRow], here: ZoneInfo, today: date
) -> list[Line]:
    """The days of a series that are not as the others, each with where it is now. It is there also
    when the series falls on it no more (not `in_series`)."""
    said = []
    for day in days:
        key = date.fromisoformat(day.day)
        one = occurrence(row, key, here, None if day.gone else day)
        said.append(
            {
                "on": one.ref,
                "day": str(one.span.first),
                "what": "removed" if day.gone else "changed",
                "when": when_said(one.span, today),
                "title": day.title,
                "in_series": falls_on(row, key),
            }
        )
    return said


def stays(
    row: EntryRow, days: Collection[DayRow], here: ZoneInfo, today: date, *,
    but: date | None = None, renewed: bool = False,
) -> list[str]:  # fmt: skip
    """What a change of a whole series left as it is, in words: the days with a time of their own,
    and those the series falls on no more, `but` for one that is told of by itself. With a new rule
    (`renewed`) also those to come that were taken out, as nobody looks for a hole in what was just
    made. Nobody finds out by a meeting that is missed."""
    said = []
    for day in days:
        key = date.fromisoformat(day.day)
        if key == but:
            continue
        fits = falls_on(row, key)
        if not day.gone and day.time is None and fits:
            continue
        one = occurrence(row, key, here, None if day.gone else day)
        when = when_said(one.span, today)
        if day.gone and fits:
            if renewed and one.span.last >= today:
                said.append(f"{when} was removed by itself, and stays away")
        elif day.gone:
            said.append(f"{when} was removed, and the series falls on that day no more")
        elif fits:
            said.append(f"{when} was changed by itself, and stays there")
        else:
            said.append(
                f"{when} was changed by itself, and stays, a day the series falls on no more"
            )
    return said
