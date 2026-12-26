"""The operations that change entries by hand. Every one runs in main, on the level's own catalogs.

**One day or every one.** A repeating entry is changed on one day (`on`), which then has what it
was given for its own, or as a whole (`every`). Neither is assumed: a change of one that repeats
without either is refused, as a series that is moved by mistake is found out by a meeting missed.
A day that was changed or removed by itself stays as it is when its series is changed, and the
answer names it (`stays`). Only the one that every one is changed from (`on` with `every`) gets what
they all get: who puts it on Friday has it on Friday, at its own time unless a new one is given.

**Two catalogs.** An entry's title and whether it was removed are its artifact's; everything else
is in the schedule catalog. An operation works out the change, does what it needs in artifacts'
catalog, and then writes every row in one transaction, only while the entry is still as it was
found (`edit`). One that stops in between is taken back (`toft_schedule.halfway`).

**What run history keeps** of a call is ids, days, times and counts. A title and a description are
the owner's words: no run, log or error message holds one."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from toft.core.days import day_text, parse_day
from toft.core.errors import ErrorCategory, HandlerError, about
from toft.core.repeats import Repeat, parse_repeat
from toft.dispatch import Outcome, Request
from toft_schedule import clock
from toft_schedule.addresses import refuse_secrets
from toft_schedule.asking import WHEN, Asks, read_clock, time_of
from toft_schedule.base import ScheduleChange
from toft_schedule.catalog import DayRow, EntryRow, NotesRow, ScheduleCatalog, timed
from toft_schedule.entries import Entries, Entry, changed_meanwhile
from toft_schedule.halfway import LinkRow, Making
from toft_schedule.occurring import (
    AHEAD,
    Occurrence,
    counted_from,
    falls_on,
    is_series,
    keys_of,
    last_of,
    occurrence,
    occurrences,
    one_there,
    rule_of,
)
from toft_schedule.params import (
    NONE,
    CreateParams,
    PutBackParams,
    RemoveParams,
    UpdateParams,
    invalid,
)
from toft_schedule.series import EVERY_MONTH, Moved, Moves, moved
from toft_schedule.telling import day_said, stays, when_of, when_said, words_of
from toft_schedule.times import Time
from toft_schedule.undo import changing, undo_id

type Report = dict[str, Any]

DESCRIPTION_MAX = 100_000  # characters: a document holds more
ABOUT = "related_to"  # the link from an entry to what it is about
ABOUT_MAX = 50
_EXACT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d", re.ASCII)


# -- what a value may be -----------------------------------------------------------------------


def checked_description(its: Entries, text: str) -> str:
    """A description as it was typed, its line ends as `\\n`."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    its.unsaid(text)
    if len(text) > DESCRIPTION_MAX:
        raise invalid(
            f"the description is over {DESCRIPTION_MAX:,} characters",
            "Keep it in a document, and link the entry to it: toft docs new TITLE.",
        )
    if "\x00" in text or any("\ud800" <= c <= "\udfff" for c in text):
        raise invalid("the description is no text", "Give it as UTF-8 text.")
    refuse_secrets(text, "description")
    return text


def checked_rule(text: str, first: date, today: date) -> Repeat:
    """The rule `text` says, with what it leaves open taken from the `first` day."""
    rule = parse_repeat(text, "repeat", today)
    if rule.until is not None and rule.until < first:
        raise invalid(
            "`repeat` ends before the first day",
            f"That is {day_text(first)}: give a later UNTIL, or leave it out.",
        )
    return rule.on(first)


def first_after(rule: Repeat, day: date) -> date:
    """The first day the rule falls on after `day`; INVALID_PARAMS when it has ended by then."""
    ahead = day + timedelta(days=AHEAD)
    found = replace(rule, count=None, until=None).between(day, day + timedelta(days=1), ahead)[0]
    if rule.until is not None and rule.until < found:
        raise invalid(
            "`repeat` ends before the first day it falls on",
            f"That is {day_text(found)}: give a later UNTIL, or leave it out.",
        )
    return found


def things(its: Entries, given: Sequence[str] | None) -> list[str]:
    """What an entry is to be about, each by its id; [] for `none`."""
    refs = [ref.strip() for ref in given or () if ref.strip()]
    if len(refs) == 1 and refs[0].casefold() == NONE:
        return []
    if len(refs) > ABOUT_MAX:
        raise invalid(f"`about` names over {ABOUT_MAX} things", "Name the few that matter.")
    its.unsaid(*refs)
    got = [its.context.dispatch("artifacts.get", id=ref).report for ref in refs]
    its.unsaid(*(str(one["name"]) for one in got))
    return list(dict.fromkeys(str(one["id"]) for one in got))


# -- which day of one that repeats -------------------------------------------------------------


@dataclass(frozen=True)
class Which:
    """The day of a series a change is about, as it was found; `one`: that day alone."""

    found: Occurrence
    one: bool


def which(
    entry: Entry, on: str | None, every: bool, here: ZoneInfo, today: date, asks: Asks | None = None
) -> Which:
    """What `on` and `every` say of `entry`; ENTRY_REPEATS when they say nothing of a series.
    `asks`: when it is to be, as every one is counted from the one before its new day."""
    row = entry.whole
    series = is_series(row, entry.days)
    if series and on is None and not every:
        near = _next(entry, here, today)
        day = "" if near is None else f" --on {near.span.first}"
        what = "repeats" if row.repeat else "is on several days"
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "ENTRY_REPEATS",
            f"that entry {what}: say whether you mean one day of it or every one",
            f"One day alone:{day or ' --on DAY'}. All of them, those before today too: --every.",
        )
    if on is not None:
        with about("on"):
            return Which(found_on(entry, on, here, today), one=series and not every)
    if series:
        with about("clock"):
            reads = (asks and read_clock(asks.clock, here)) or here
        with about("day"):
            to = parse_day(asks.day, "day", today) if asks and asks.day is not None else None
        key = counted_from(row, to, today, here, reads)
        return Which(occurrence(row, key, here), one=False)
    first = row.time.day
    changed = {day.day: day for day in entry.days if not day.gone}.get(str(first))
    return Which(occurrence(row, first, here, changed), one=False)


def _next(entry: Entry, here: ZoneInfo, today: date) -> Occurrence | None:
    """The next day of it from today on, or its first one."""
    for start, days in ((today, 400), (entry.whole.time.day, 1)):
        end = start + timedelta(days=days)
        if found := occurrences(entry.whole, entry.days, start, end, here):
            return found[0]
    return None


def found_on(entry: Entry, on: str, here: ZoneInfo, today: date) -> Occurrence:
    """The day of `entry` that `on` names: one it begins on as it is shown here, or exactly by its
    day and time in the series (`2026-12-24T14:30`). NOT_ON_THAT_DAY when it is on none."""
    row, text = entry.whole, on.strip()
    changed = {day.day: day for day in entry.days}
    if (key := exact_day(text)) is not None or text in changed:
        key = key or date.fromisoformat(text)
        if row.time.on(key).start == text and (falls_on(row, key) or str(key) in changed):
            own = changed.get(str(key))
            if own is not None and own.gone:
                raise _not_on(entry, occurrence(row, key, here).span.first, here, today)
            return occurrence(row, key, here, own)
        if text not in changed:
            raise _no_exact_day()
    day = parse_day(text, "on", today)
    begins = _begin_on(entry, day, here)
    if len(begins) == 1:
        return begins[0]
    if begins:
        # a whole day's exact name is its date alone
        if named := next((one for one in begins if one.ref == text), None):
            return named
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "ENTRY_AMBIGUOUS",
            f"it is on that day {len(begins)} times: a day of it was moved there",
            "Say which one, by its day and time in the series: "
            + " or ".join(f"--on {one.ref}" for one in begins),
        )
    raise _not_on(entry, day, here, today)


def _begin_on(entry: Entry, day: date, here: ZoneInfo) -> list[Occurrence]:
    found = occurrences(entry.whole, entry.days, day, day, here)
    return [one for one in found if one.span.first == day]


def exact_day(text: str) -> date | None:
    """The day of a day and time as a series has it (`2026-12-24T14:30`); None for other words."""
    if _EXACT.fullmatch(text) is None:
        return None
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        raise _no_exact_day() from None


def _no_exact_day() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "NOT_ON_THAT_DAY",
        "the entry has no such day and time in its series by now",
        "Read it again: toft schedule show says each day it was changed on (`on`).",
    )


def _not_on(entry: Entry, day: date, here: ZoneInfo, today: date) -> HandlerError:
    """NOT_ON_THAT_DAY, with where that day of the series went, or the next one there is."""
    row = entry.whole
    by_day = {occurrence(row, date.fromisoformat(d.day), here).span.first: d for d in entry.days}
    went = by_day.get(day)
    if went is not None and went.gone:
        hint = f"That day was removed. Bring it back: toft schedule put-back {entry.ref} {day}"
        if there := _begin_on(entry, day, here):
            hint += f". Another day of it was moved there: --on {there[0].ref}"
    elif went is not None:
        now = occurrence(row, date.fromisoformat(went.day), here, went)
        hint = f"That day's is on {when_said(now.span, today)} now: --on {now.span.first}"
    elif (near := _next(entry, here, day)) is not None:
        hint = f"It is on {when_said(near.span, today)}: --on {near.span.first}"
    else:
        hint = f"See its days: toft schedule show {entry.ref}"
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_ON_THAT_DAY",
        f"the entry does not begin on {day_said(day, today)}",
        hint,
    )


# -- the operations ----------------------------------------------------------------------------


def row_of(time: Time, repeat: Repeat | None) -> dict[str, Any]:
    """The columns of when an entry is and how it repeats."""
    text = None if repeat is None else repeat.text
    last = last_of(time, text)
    return {**timed(time), "repeat": text, "last": None if last is None else str(last)}


class Create(ScheduleChange):
    """Add an entry: a meeting, a deadline or a time block.

    toft schedule create "Grants review" --day fri --at 14:30 --length "45 min"

    A meeting lasts an hour when you don't say. With --repeat it comes back: --repeat weekly."""

    name = "schedule.create"
    params_cls = CreateParams
    history_keys = ("id", "kind", "start", "length")

    def on_handle(self, request: Request[CreateParams]) -> Outcome:
        p, its, here, today = request.params, self.entries, clock.zone(), clock.today()
        with about("title"):
            title = its.new_title(p.title, self.name)
        time = time_of(p, p.kind, None, here, today)
        with about("repeat"):
            rule = checked_rule(p.repeat, time.day, today) if p.repeat else None
        with about("description"):
            description = checked_description(its, p.description or "")
        with about("about"):
            targets = things(its, p.about)
        making = Making(its, request.run_id)
        try:
            making.begin([title])
            id_ = making.one(title)
            row = EntryRow(id=id_, kind=p.kind, free=int(p.free), description=description,
                           edit=request.run_id, **row_of(time, rule))  # fmt: skip
            if targets:  # they go with the artifact, if that is taken back
                making.relink([{"source": id_, "type": ABOUT, "target": to} for to in targets], [])
            marks = its.marks([id_])
            with its.to_write() as catalog, changing(catalog, request, making) as journal:
                catalog.add(row)
                journal.made = marks
        except BaseException:
            making.take_back()
            raise
        found = occurrence(row, time.day, here)
        report = {"id": id_, "title": title, "kind": p.kind, "free": p.free,
                  **said(found, here, today)}  # fmt: skip
        report |= {"repeats": words_of(row.repeat), **undo_id(journal, request)}
        report["notes"] += rule_notes(row)
        return Outcome(report=report, artifacts=(id_,))


def falls_alone(rule: Repeat, day: date) -> bool:
    """Whether the rule falls on `day` by itself, and not only as the first day of a series."""
    free = replace(rule, count=None, until=None)
    return bool(free.between(day - timedelta(days=1), day, day))


def rule_notes(row: EntryRow) -> list[str]:
    """What nobody expects of a rule: that the series is on its first day too, which the rule
    doesn't fall on, and on no day of a month that is too short for it."""
    if row.repeat is None:
        return []
    rule, notes = rule_of(row.repeat), []
    if not falls_alone(rule, row.time.day):
        notes.append(
            f"its first day, {day_text(row.time.day)}, is none of its rule's: it is there too"
        )
    if rule.month is None and (day := rule.month_day or 0) > EVERY_MONTH:
        nth = "31st" if day == 31 else f"{day}th"
        notes.append(f"a month with no {nth} has no day of it: for each month's last day write "
                     "FREQ=MONTHLY;BYMONTHDAY=-1")  # fmt: skip
    if (rule.month, rule.month_day) == (2, 29):
        notes.append("a year with no 29 Feb has no day of it: for each year's last day of February "
                     "write FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1")  # fmt: skip
    return notes


def said(one: Occurrence, here: ZoneInfo, today: date) -> Report:
    return {"when": when_said(one.span, today), **when_of(one.time, one.span, here)}


@dataclass(frozen=True)
class Change:
    """What a change makes of an entry: its new columns, and its changed days."""

    columns: dict[str, Any]
    days: tuple[DayRow, ...]
    shown: date  # the day in the series to tell of
    picked: date | None  # the one that was named, by its new date in the series
    goes: Moves | None = None  # where each date of the series goes, when it is moved
    notes: tuple[str, ...] = ()  # from which day every one is counted, where nobody said which
    renewed: bool = False  # it has a new rule


def told(
    row: EntryRow, days: Collection[DayRow], change: Change, here: ZoneInfo, today: date
) -> tuple[Occurrence, list[str], list[str]]:
    """What an answer tells of when every one was changed: a day of the entry that is there, what is
    to be said of it, and what `stays`. It is the day that was named, wherever it is now; else one
    as they all are, and not the next one if that was moved or removed by itself."""
    named = change.picked == change.shown
    one = one_there(row, days, change.shown, here, own=named)
    named = named and one.key == change.picked
    left = stays(row, days, here, today, but=one.key if named else None, renewed=change.renewed)
    if named and one.change is not None and one.change.time is not None and row.repeat:
        if not falls_on(row, one.key):
            return one, ["it is there by itself: the series doesn't fall on that day"], left
        others = when_said(occurrence(row, one.key, here).span, today)
        if others == when_said(one.span, today):  # it goes by another clock, to the same time
            return one, [], left
        return one, [f"it keeps a time of its own: as the others it would be {others}"], left
    gone = {day.day for day in days if day.gone}
    if one.change is None and (str(one.key) in gone or not falls_on(row, one.key)):
        return one, ["it is on no day: each one was removed by itself"], left
    return one, [], left


class Update(ScheduleChange):
    """Change an entry: its title, time, length, rule, text or what it is about.

    One that repeats needs --on DAY, for that day alone, or --every: then the days that were
    changed by themselves stay as they are, and the answer names them. The one that --on names goes
    along with the others."""

    name = "schedule.update"
    params_cls = UpdateParams
    history_keys = ("id", "changed", "one_day", "start", "length")

    def on_handle(self, request: Request[UpdateParams]) -> Outcome:
        p, its, here, today = request.params, self.entries, clock.zone(), clock.today()
        given = [name for name in ("title", "kind", "day", "at", "length", "all_day", "free",
                                   "repeat", "clock", "about", "description")
                 if getattr(p, name) is not None]  # fmt: skip
        if not given:
            raise invalid(
                "nothing to change is given",
                'Pass what is new: --day fri, --at 15:00, --length "1 h" or --title "...".',
            )
        with about("title"):
            title = None if p.title is None else its.new_title(p.title, self.name)
        with about("description"):
            text = None if p.description is None else checked_description(its, p.description)
        entry = its.to_change(p.entry, self.name, p.seen)
        at = which(entry, p.on, p.every, here, today, p)
        if at.one:
            refuse_whole(p)
            change = one_day(p, entry, at.found, title, text, here, today)
            title = None  # the day's own
        else:
            change = every_one(p, entry, at.found, text, here, today)
        with about("about"):
            wanted, dropped = links_to_change(its, entry, p.about)
        if title == entry.title:
            title = None
        making, times, row = Making(its, request.run_id), None, entry.whole
        try:
            if title is not None or wanted or dropped:  # the artifact's; put back if the rest
                making.begin(  # can't be changed
                    renaming={} if title is None else {entry.id: [title, entry.title]},
                    linking={"wanted": wanted, "dropped": dropped} if wanted or dropped else {},
                )
            if title is not None:
                times = its.rename(entry.id, title, entry.title)
            if wanted or dropped:
                making.relink(wanted, dropped)
            with its.to_write() as catalog, changing(catalog, request, making) as journal:
                still(catalog, entry)
                changed = catalog.change(row, request.run_id, **change.columns)
                changed |= catalog.set_days(row, request.run_id, entry.days, change.days)
                if change.goes is not None:
                    catalog.move_notes(row.id, moves_of(catalog.notes([row.id]), change.goes))
                if title is not None and times is not None:
                    journal.titles[entry.id] = [entry.title, title]
                    journal.at[entry.id] = times
                if making.links:
                    journal.links = making.links
                changed |= title is not None or bool(making.links)
                if changed:
                    catalog.mark(row, request.run_id)
                now, days = catalog.entry(entry.id) or row, catalog.days([entry.id])[entry.id]
        except BaseException:
            making.take_back()
            raise
        warnings = its.tell([entry.id], request.run_id) if changed else ()
        found, notes, left = told(now, days, change, here, today)
        own = found.change if at.one else None  # what every one is told of is the series'
        report = {
            "id": entry.id,
            "title": (own and own.title) or title or entry.title,
            "kind": found.kind if at.one else now.kind,
            "free": found.free if at.one else bool(now.free),
            **said(found, here, today),
            "repeats": words_of(now.repeat),
            "changed": changed,
            "one_day": at.one,
            "stays": [] if at.one else left,
            **undo_id(journal, request),
        }
        report["notes"] += change.notes
        if not at.one:
            report["notes"] += notes
            if p.repeat is not None or p.day is not None:
                report["notes"] += rule_notes(now)
        return Outcome(report=report, warnings=warnings, artifacts=(entry.id,))


def refuse_whole(p: UpdateParams) -> None:
    """What only a whole series has, and no day of it."""
    for name, what in (("repeat", "how it repeats"), ("about", "what it is about")):
        if getattr(p, name) is not None:
            with about(name):
                raise invalid(
                    f"`{name}` says {what}: that is of the whole series, not of one day",
                    "Change that for every one: --every in the place of --on.",
                )


def one_day(
    p: UpdateParams, entry: Entry, found: Occurrence, title: str | None, text: str | None,
    here: ZoneInfo, today: date,
) -> Change:  # fmt: skip
    """That day of the series with what is its own from now on. What is as the series says is not
    its own, and follows the series."""
    row, was = entry.whole, found.change or DayRow(entry=entry.id, day=str(found.key))
    title = was.title if title is None else title if title != entry.title else None
    if p.description is None:
        text = was.description
    elif text == row.description:
        text = None
    new = replace(was, title=title, description=text)
    new = with_when(p, row, new, found, here, today)
    others = tuple(day for day in entry.days if day.day != new.day)
    return Change({}, (*others, new) if new.own else others, found.key, found.key)


def with_when(
    p: UpdateParams, row: EntryRow, day: DayRow, found: Occurrence, here: ZoneInfo, today: date
) -> DayRow:
    """The changed `day` of the series `row`, with the kind and the time it was `found` with and
    what is new of both: each its own only where it isn't the series'."""
    kind, free = p.kind or found.kind, found.free if p.free is None else p.free
    time, key = time_of(p, kind, found.time, here, today), date.fromisoformat(day.day)
    # a day that the series falls on no more stands by itself, so its time is its own
    follows = time == row.time.on(key) and falls_on(row, key)
    own = _NO_TIME if follows else timed(time)
    return replace(day, kind=None if kind == row.kind else kind,
                   free=None if free == row.free else int(free), **own)  # fmt: skip


_NO_TIME: dict[str, Any] = {"start": None, "zone": None, "fold": 0, "length": None}


def every_one(
    p: UpdateParams, entry: Entry, found: Occurrence, text: str | None, here: ZoneInfo, today: date
) -> Change:
    """The whole entry with what is new. A new day is that of the one it is seen from (`found`),
    and all the others go as far. That one gets what is new too, where it was changed by itself."""
    row = entry.whole
    kind = p.kind or row.kind
    base = row.time.on(found.key)
    to = time_of(p, kind, base, here, today)
    days = tuple(as_it_was(day, row, kind, to) for day in entry.days)
    after = Moved(replace(row.time, length=to.length), rule_of_row(row), days)
    if to != base:
        typed = None if p.day is None else parse_day(p.day, "day", today)
        by = next(name for name in ("day", "clock", "at", "all_day") if name == "all_day"
                  or getattr(p, name) is not None)  # fmt: skip
        with about(by):
            after = moved(row, days, found.key, to, typed, renewed=p.repeat is not None)
    first, rule = after.first, after.rule
    if p.repeat is not None:
        with about("repeat"):
            if p.repeat.strip().casefold() in ("", NONE):
                # it is where it is seen from, on that day alone, removed there before or not
                rule, first = None, to if p.on is not None else first
                after = replace(after, days=tuple(day for day in after.days if not day.gone))
            else:
                rule = checked_rule(p.repeat, first.day, today)
                if row.repeat is not None and p.day is None and not falls_alone(rule, first.day):
                    # Fridays do not begin on a Thursday. One that did not repeat stays where it
                    # is, and repeats from there: it would be gone from its day else
                    first = first.on(first_after(rule, first.day))
    columns = {"kind": kind, **row_of(first, rule)}
    if text is not None:
        columns["description"] = text
    if p.free is not None:
        columns["free"] = int(p.free)
    days = after.days
    if p.on and found.change and any(getattr(p, name) is not None for name in _OWN):
        own = replace(found.change, day=str(to.day))
        new = as_all_get(p, replace(row, **columns), own, found, to, here, today)
        days = (*(day for day in days if day.day != new.day), *([new] if new.own else []))
    shown = first.day if p.repeat is not None else to.day
    said = p.day is not None and p.on is None and is_series(row, entry.days)
    notes = (counted_note(p, found, to, after.goes, here, today),) if said else ()
    picked = None if p.on is None else to.day
    return Change(columns, days, shown, picked, after.goes, notes, p.repeat is not None)


_OWN = (*WHEN, "kind", "free", "title", "description")  # what a day of a series may have for itself


def as_all_get(
    p: UpdateParams, row: EntryRow, day: DayRow, found: Occurrence, to: Time, here: ZoneInfo,
    today: date,
) -> DayRow:  # fmt: skip
    """The changed `day` that every one of the series `row` is changed from, with what they all get,
    as `to` has it: it was `found` with a time of its own, and keeps what is not given."""
    whole = found.time.all_day if p.all_day is p.at is None else to.all_day
    length, by = p.length, None if whole else p.clock  # whole days go by no clock
    if whole != to.all_day or (p.kind or found.kind) == "deadline":
        length = None  # hours are none of a whole day's, and a deadline has none
    if whole != found.time.all_day:  # it becomes what they are, on its day: by their clock, as long
        away = to.span(here).first - to.day
        found = replace(found, time=to.on(found.span.first - away))
    p = replace(p, length=length, clock=by)
    day = replace(day, title=day.title if p.title is None else None,
                  description=day.description if p.description is None else None)  # fmt: skip
    return with_when(p, row, day, found, here, today)


def counted_note(
    p: UpdateParams, found: Occurrence, to: Time, goes: Moves | None, here: ZoneInfo, today: date
) -> str:
    """From which day of the series the new one is counted, and what that makes of the others:
    who types `fri` for every one sees which Thursday it is the day after."""
    was, now = found.span.first, to.span(here).first
    others = "every one" if p.repeat is None else "its first one with it"
    by = (now - was).days
    if not by:
        return f"{day_said(was, today)}, and {others}, stays on its day"
    a_year = keys_of(found.row, found.key, found.key + timedelta(days=366))
    if goes is not None and len({goes(key) - key for key in a_year}) > 1:  # months differ
        return f"{day_said(was, today)} goes to {day_said(now, today)}, and every one with it"
    days = f"{abs(by)} day{'s' * (abs(by) != 1)}"
    return f"{day_said(was, today)}, and {others}, {days} {'on' if by > 0 else 'back'}"


def as_it_was(day: DayRow, row: EntryRow, kind: str, to: Time) -> DayRow:
    """A changed day of the series `row`, which gets this kind and time: one with a time or a kind
    of its own keeps both where its length would not go with its kind else. A deadline has none,
    and all else has one: that is so when the series becomes a deadline, or none any more, and
    when whole days, which any kind may have, get a time."""
    if day.gone or day.kind is None and day.time is None:
        return day
    its = day.kind or row.kind
    timed_now = row.time.all_day and not to.all_day
    if _alike(kind, row.kind) and (_alike(its, kind) or not timed_now):
        return day
    time = day.time or row.time.on(date.fromisoformat(day.day))
    return replace(day, kind=None if its == kind else its, **timed(time))


def _alike(one: str, other: str) -> bool:
    """Whether both are deadlines, or neither is."""
    return (one == "deadline") == (other == "deadline")


def moves_of(notes: Iterable[NotesRow], goes: Moves) -> dict[str, list[str]]:
    """The date by which each day's notes are known, before and after the series is moved."""
    now = {one: str(goes(date.fromisoformat(one.day))) for one in notes}
    return {one.document: [one.day, day] for one, day in now.items() if day != one.day}


def rule_of_row(row: EntryRow) -> Repeat | None:
    return None if row.repeat is None else rule_of(row.repeat)


def still(catalog: ScheduleCatalog, entry: Entry) -> None:
    """ENTRY_CHANGED when the entry is not as it was read a moment ago."""
    now = catalog.entry(entry.id)
    if now is None or now.edit != entry.whole.edit:
        raise changed_meanwhile(entry.id)


def links_to_change(
    its: Entries, entry: Entry, given: Sequence[str] | None
) -> tuple[list[dict[str, str]], list[LinkRow]]:
    """The links to make and those to take away, for the entry to be about what is `given`."""
    if given is None:
        return [], []
    about = things(its, given)
    linked = its.context.dispatch(
        "artifacts.linked", ids=[entry.id], direction="out", type=ABOUT
    ).report["links"]  # fmt: skip
    has = {
        link["id"]: LinkRow(id=link["link_id"], source_id=entry.id, type=ABOUT, target=link["id"],
                            created_at=link["created_at"], written_by=link["written_by"],
                            revision=link["revision"] or "")
        for link in linked
    }  # fmt: skip
    add = [{"source": entry.id, "type": ABOUT, "target": to} for to in about if to not in has]
    return add, [link for to, link in has.items() if to not in about]


class Remove(ScheduleChange):
    """Remove an entry, or one day of one that repeats.

    One that repeats needs --on DAY, for that day alone, or --every. A removed entry is archived:
    toft artifacts set-status ID active brings it back, also when Undo's hour is over."""

    name = "schedule.remove"
    params_cls = RemoveParams
    history_keys = ("id", "one_day", "day")

    def on_handle(self, request: Request[RemoveParams]) -> Outcome:
        p, its, here, today = request.params, self.entries, clock.zone(), clock.today()
        entry = its.to_change(p.entry, self.name, p.seen)
        at = which(entry, p.on, p.every, here, today)
        making, id_, row = Making(its, request.run_id), entry.id, entry.whole
        try:
            times = None
            if not at.one:
                making.begin(removing={id_: ["archived", "active"]})
                times = its.set_stage(id_, "archived")
            with its.to_write() as catalog, changing(catalog, request, making) as journal:
                still(catalog, entry)
                if times is not None:
                    journal.stages[id_], journal.at[id_] = ["active", "archived"], times
                    catalog.mark(row, request.run_id)
                else:
                    key = str(at.found.key)
                    others = [day for day in entry.days if day.day != key]
                    if falls_on(row, at.found.key):
                        others.append(DayRow(entry=id_, day=key, gone=1))
                    catalog.set_days(row, request.run_id, entry.days, others)
        except BaseException:
            making.take_back()
            raise
        warnings = its.tell([id_], request.run_id) if at.one else ()
        own = None if at.found.change is None else at.found.change.title
        report = {
            "id": id_,
            "title": own if at.one and own else entry.title,
            "one_day": at.one,
            "day": str(at.found.span.first),
            "when": when_said(at.found.span, today),
            "on": at.found.ref if at.one else None,
            **undo_id(journal, request),
        }
        return Outcome(report=report, warnings=warnings, artifacts=(id_,))


class PutBack(ScheduleChange):
    """Make a day of a repeating entry like the others again, that was changed or removed alone."""

    name = "schedule.put_back"
    params_cls = PutBackParams
    history_keys = ("id", "day")

    def on_handle(self, request: Request[PutBackParams]) -> Outcome:
        p, its, here, today = request.params, self.entries, clock.zone(), clock.today()
        entry = its.to_change(p.entry, self.name)
        row = entry.whole
        with about("on"):
            day = own_day(entry, p.on, here, today)
            key = date.fromisoformat(day.day)
            if not falls_on(row, key):
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "NOT_IN_SERIES",
                    "the series falls on that day no more, so there is nothing it could be like",
                    f"Remove it instead: toft schedule remove {entry.ref} --on "
                    f"{row.time.on(key).start}",
                )
        others = [one for one in entry.days if one.day != day.day]
        with its.to_write() as catalog, changing(catalog, request) as journal:
            still(catalog, entry)
            catalog.set_days(row, request.run_id, entry.days, others)
        warnings = its.tell([entry.id], request.run_id)
        found = occurrence(row, key, here)
        report = {"id": entry.id, "title": entry.title, "kind": found.kind,
                  **said(found, here, today), **undo_id(journal, request)}  # fmt: skip
        return Outcome(report=report, warnings=warnings, artifacts=(entry.id,))


def own_day(entry: Entry, on: str, here: ZoneInfo, today: date) -> DayRow:
    """The changed or removed day that `on` names: by where it was in the series, or by where it
    is now."""
    row, text = entry.whole, on.strip()
    days = {date.fromisoformat(day.day): day for day in entry.days}
    named = {row.time.on(key).start: day for key, day in days.items()}
    if text in named:
        return named[text]
    if exact_day(text) is not None:
        raise _no_exact_day()
    wanted = parse_day(text, "on", today)
    for key, day in days.items():
        if occurrence(row, key, here).span.first == wanted:
            return day
    for key, day in days.items():
        if not day.gone and occurrence(row, key, here, day).span.first == wanted:
            return day
    listed = ", ".join(sorted(named)) or "none"
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "DAY_NOT_CHANGED",
        "that day of it is as the others: it was neither changed nor removed by itself",
        f"The days that were: {listed}. toft schedule show {entry.ref} says how.",
    )


HANDLERS = (Create, Update, Remove, PutBack)
