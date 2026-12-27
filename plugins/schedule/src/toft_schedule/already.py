"""What of a calendar file is here already, and what the file has otherwise.

toft keeps no tie to a calendar, so what is here stays as it is, and the answer says what the file
has. That goes for one day of a series too: a mail about a meeting that is moved once, or called
off once, holds that day alone, by the name of its series (`UID`, `RECURRENCE-ID`). It is no
meeting of its own: when the series is here, the answer says how that day is here and in the file,
with the call that makes it so. When that day came first, its series is added without it."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from toft_schedule.addresses import join_in
from toft_schedule.catalog import DayRow, EntryRow, timed
from toft_schedule.events import ChangedDay, Found, LeftOut, Read, no_day_left
from toft_schedule.occurring import Occurrence, falls_on, occurrence
from toft_schedule.telling import day_said, when_said, words_of
from toft_schedule.times import Time, length_text, zone_of

type Line = dict[str, Any]

SAYS = 3  # of the days a file has otherwise, how many are named


@dataclass(frozen=True)
class Known:
    """An event of the file that is here: its row, its changed days, and its artifact."""

    row: EntryRow
    days: Collection[DayRow]
    about: Mapping[str, Any] | None

    @property
    def title(self) -> str:
        return "" if self.about is None else str(self.about["name"])

    @property
    def removed(self) -> bool:
        return self.about is not None and self.about["status"] != "active"


def days_of(entry: str, days: Iterable[ChangedDay]) -> list[DayRow]:
    return [
        DayRow(entry=entry, day=str(one.day), gone=int(one.gone), title=one.title, kind=one.kind,
               free=None if one.free is None else int(one.free), description=one.description,
               **({} if one.time is None else timed(one.time)))
        for one in days
    ]  # fmt: skip


def here_already(
    found: Read, known: Mapping[str, Known], here: ZoneInfo, today: date
) -> list[Line]:
    """Those that are here, each with what the file has otherwise."""
    said = []
    for one in (*found.events, *found.out):
        if (its := known.get(one.uid)) is None:
            continue
        says = other_in_file(one, its, here, today)
        if its.removed:
            back = f"toft artifacts set-status {its.row.id} active brings it back"
            says = [f"you removed it here, so it stays away: {back}", *says]
        said.append(
            {
                "title": its.title,
                "when": when_said(its.row.time.span(here), today),
                "repeats": words_of(its.row.repeat),
                "file": "; ".join(says) or None,
                "id": its.row.id,
                "removed": its.removed,
                "differs": bool(says),
            }
        )
    return said


def other_in_file(one: Found | LeftOut, its: Known, here: ZoneInfo, today: date) -> list[str]:
    """What the file has otherwise than the entry that is here."""
    if isinstance(one, LeftOut):
        if one.cancelled:
            remove = "" if its.removed else f": toft schedule remove {its.row.id} takes it away"
            return [f"it is cancelled in the file, and still here{remove}" if not its.removed
                    else "it is cancelled in the file"]  # fmt: skip
        return [f"the file has it otherwise, which toft can't keep: it {one.why}"]
    says = []
    if (one.time, one.repeat) != (its.row.time, its.row.repeat):
        when = when_said(one.time.span(here), today)
        words = words_of(one.repeat) or ("once" if its.row.repeat else None)
        says.append(f"the file says {when}" + (f", {words}" if words else ""))
    if one.free != its.row.free:
        says.append(f"it takes {'no' if one.free else 'its'} time in the file")
    theirs = {day.day: day for day in days_of(its.row.id, one.days)}
    ours = {day.day: day for day in its.days}
    other = [day for day in sorted({*theirs, *ours}) if theirs.get(day) != ours.get(day)]
    if other:
        named = ", ".join(day_said(date.fromisoformat(day), today) for day in other[:SAYS])
        more = f" and {len(other) - SAYS} more" if len(other) > SAYS else ""
        says.append(f"the file has {named}{more} otherwise")
    return says + _other_words(one, its.title, its.row.description)


def _other_words(one: Found, title: str, description: str) -> list[str]:
    says = []
    if one.title != title:
        says.append(f"the file calls it “{one.title}”")
    if one.description != description:
        there, here_at = (join_in(text) for text in (one.description, description))
        is_moved = there and there != here_at
        says.append(f"the file has another {'address to join it at' if is_moved else 'text'}")
    return says


# -- one day of a series, by itself ----------------------------------------------------------------


def day_in(row: EntryRow, name: str, here: ZoneInfo) -> date | None:
    """The date in the series `row` of the day that a file calls `name`: a date, or a moment by
    UTC. None for a name that can't be read."""
    try:
        if len(name) == 8:
            return datetime.strptime(name, "%Y%m%d").date()
        at = datetime.strptime(name, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None
    return at.astimezone(here if row.time.zone is None else zone_of(row.time.zone)).date()


def day_of_series(one: Found | LeftOut, series: Known, here: ZoneInfo, today: date) -> LeftOut:
    """One day that a file has by itself, of a `series` that is here: why it is none by itself, how
    it is in the file and here, and the call that makes the one the other."""
    its, row = f"is one day of “{series.title}”, which", series.row

    def out(why: str) -> LeftOut:
        return LeftOut(uid=one.uid, title=one.title, why=f"{its} {why}", time=one.time)

    if series.removed:
        return out(f"you removed here: toft artifacts set-status {row.id} active brings it back")
    cancelled = isinstance(one, LeftOut) and one.cancelled
    if isinstance(one, LeftOut) and not cancelled:
        return out(f"is here, and {one.why}")
    if (key := day_in(row, one.day, here)) is None:
        return out("is here, and which day can't be read")
    change = {day.day: day for day in series.days}.get(str(key))
    day = day_said(occurrence(row, key, here).span.first, today)
    if change is None and not falls_on(row, key):
        add = "" if isinstance(one, LeftOut) else (
            ". To have it here by itself: toft schedule create TITLE"
            f"{_flags(one, None, here)}")  # fmt: skip
        return out(f"is here, and not on {day}{add}")
    ref, gone = row.time.on(key).start, change is not None and bool(change.gone)
    if isinstance(one, LeftOut):
        remove = f"still here: toft schedule remove {row.id} --on {ref}"
        return out(f"is here: {day} is cancelled in the file, and "
                   f"{'was removed here too' if gone else remove}")  # fmt: skip
    there = _when_on(one.time, day, here, today)
    if gone:
        return out(f"is here: {day} is {there} in the file, and was removed here: toft schedule "
                   f"put-back {row.id} {ref} brings it back")  # fmt: skip
    now = occurrence(row, key, here, change)
    title = (change and change.title) or series.title
    words = "".join(f"; {said}" for said in _other_words(one, title, now.description))
    call = f"toft schedule update {row.id} --on {ref}{_flags(one, now, here)}"
    if one.time.span(here) == now.span:
        if one.free == now.free:
            return out(f"is here, and has {day} so already{words}")
        takes = "no time in the file, and does" if one.free else "its time in the file, and none"
        return out(f"is here: {day} takes {takes} here: {call}{words}")
    return out(f"is here: {day} is {there} in the file and {_when_on(now.time, day, here, today)} "
               f"here: {call}{words}")  # fmt: skip


def _when_on(time: Time, day: str, here: ZoneInfo, today: date) -> str:
    """When it is, without the `day` that was said already."""
    return when_said(time.span(here), today).removeprefix(day).lstrip(", ")


def _flags(one: Found, now: Occurrence | None, here: ZoneInfo) -> str:
    """What a call says to put an entry that is `now` (None: a new one) where the file has it. Its
    title is never in it: the words of a file belong into no command."""
    time = one.time
    to, was = time.span(here), None if now is None else now.span
    flags = []
    if now is None or bool(time.length) != bool(now.time.length):
        if not time.length:
            flags.append("--kind deadline")
        elif now is not None:
            flags.append("--kind meeting")
    if was is None or to.first != was.first:
        flags.append(f"--day {to.first}")
    if to.all_day != (was is not None and was.all_day):
        flags.append("--all-day" if to.all_day else "--no-all-day")
    if not to.all_day and (was is None or was.all_day or f"{to.start:%H%M}" != f"{was.start:%H%M}"):
        flags.append(f"--at {to.start:%H:%M}")
    same = now is not None and (now.time.length, was and was.all_day) == (time.length, to.all_day)
    if time.length and not same:
        flags.append(f'--length "{length_text(time.length, all_day=to.all_day)}"')
    if one.free != (now is not None and now.free):
        flags.append("--free" if one.free else "--no-free")
    return "".join(f" {flag}" for flag in flags)


def without_those_here(
    one: Found, alone: Sequence[tuple[str, Known]], its: Known | None, here: ZoneInfo, today: date
) -> Found | LeftOut:
    """The series `one` of a file without its days that are here by themselves (`alone`, each by the
    file's name for it), so none is there twice. `its`: the series, when that is here too: then it
    goes without those that it is without."""
    row = EntryRow(id="", kind=one.kind, repeat=one.repeat, last=one.last, edit="",
                   **timed(one.time))  # fmt: skip
    days = {day.day: day for day in one.days}
    ours = {day.day for day in (() if its is None else its.days) if day.gone}
    notes, named = [], []
    for name, single in alone:
        key = day_in(row, name, here)
        if key is None or its is not None and str(key) not in ours:
            continue
        change = days.get(key)
        if change is None and not falls_on(row, key):
            continue
        days[key] = ChangedDay(day=key, gone=True)
        named.append(day := day_said(occurrence(row, key, here).span.first, today))
        if single.removed:
            notes.append(f"you removed {day} here, so the series is without that day")
            continue
        note = f"{day} is here by itself, so the series is without that day"
        time = (change and change.time) or one.time.on(key)
        if change is not None and change.gone:
            note += (", and it is cancelled in the file: toft schedule remove "
                     f"{single.row.id} takes it away")  # fmt: skip
        elif time.span(here) != single.row.time.span(here):
            note += f", and the file has it {when_said(time.span(here), today)}"
        notes.append(note)
    if not named:
        return one
    left = tuple(days[day] for day in sorted(days))
    if no_day_left(one.repeat, one.time.day, left):
        why = f"has no day but {', '.join(named)}, which is here by itself"
        return LeftOut(uid=one.uid, title=one.title, time=one.time, why=why)
    return replace(one, days=left, notes=(*notes, *one.notes))
