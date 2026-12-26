"""The events of a calendar file, as entries of the schedule: what each is, when, how it repeats and
which of its days are not as the others; or why it can't be one.

Each event is known by its `UID`, so a file that is imported again adds nothing twice. A series and
its changed days are several events of one `UID`, and so are the versions of one that was changed:
the last version counts.

What can't be told for certain is never guessed at quietly. An event is left out, with the reason,
or it is taken with a note that says how it was read."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from itertools import count
from zoneinfo import ZoneInfo

from toft.core.days import day_text
from toft.core.descriptions import refuse_secret
from toft.core.errors import HandlerError
from toft.core.personal import PREFIX
from toft.core.repeats import Repeat
from toft.core.titles import TITLE_MAX
from toft_schedule import clock
from toft_schedule.addresses import addresses, refuse_secrets
from toft_schedule.file_clocks import TURNS_MAX, Clocks, Room, Unreadable, wall_time
from toft_schedule.file_rules import NotKept, rule_in
from toft_schedule.ics import Block, Line
from toft_schedule.occurring import last_of, rule_of
from toft_schedule.times import DAY, FIRST, LAST, LONGEST, Time, zone_of
from toft_schedule.zones import steady

NO_TITLE = "No title"
AND_THOSE_AFTER = "was changed from one of its days on, and not that day alone"
A_DAY = timedelta(days=1)
TEXT_MAX = 100_000  # characters of a description
PLACE_MAX = 2000  # of a place, which comes first: its text is still there after a long one
UID_MAX = 200  # of an event's own name; a longer one is known by its digest
_DATE = re.compile(r"\d{8}", re.ASCII)
_FOREVER = re.compile(r"[3-9]\d{7}(T\d{6}Z?)?", re.ASCII)  # how some write a rule without an end
_LASTS = re.compile(
    r"([+-])?P(?:(\d{1,4})W)?(?:(\d{1,5})D)?(?:T(?:(\d{1,5})H)?(?:(\d{1,6})M)?(?:(\d{1,8})S)?)?",
    re.ASCII,
)
# where an address to join by is written, by those that keep it apart from the text
_JOIN = ("CONFERENCE", "X-GOOGLE-CONFERENCE", "X-MICROSOFT-SKYPETEAMSMEETINGURL")
_OUTLOOKS = ("FREE", "WORKINGELSEWHERE", "TENTATIVE", "BUSY", "OOF")  # what one shows a time as
_NOT_AN_INVITATION = {
    "REPLY": "is a guest's answer to an invitation, and no invitation",
    "COUNTER": "proposes another time, and changes none",
    "DECLINECOUNTER": "answers a proposal of another time, and changes none",
    "REFRESH": "asks for an invitation again, and is none",
}
OTHERS = {"VTODO": "task", "VJOURNAL": "journal entry", "VFREEBUSY": "list of busy times"}


@dataclass(frozen=True, kw_only=True)
class ChangedDay:
    """A day of a series that is not as the others: taken out (`gone`), or with what is its own."""

    day: date
    gone: bool = False
    title: str | None = None
    kind: str | None = None
    time: Time | None = None
    free: bool | None = None
    description: str | None = None


@dataclass(frozen=True, kw_only=True)
class Found:
    """An event that can be an entry."""

    uid: str
    title: str
    kind: str
    time: Time
    free: bool = False  # it takes no time, by the file
    repeat: str | None = None
    description: str = ""
    days: tuple[ChangedDay, ...] = ()
    notes: tuple[str, ...] = ()
    series: str = ""  # of one day of a series that the file has not got: what names that series
    day: str = ""  # and which day of it: a date, or its moment by UTC, as iCalendar writes them

    @property
    def last(self) -> str | None:
        last = last_of(self.time, self.repeat)
        return None if last is None else str(last)


@dataclass(frozen=True, kw_only=True)
class LeftOut:
    """An event that is none, or can't be one, and `why`, in words that go on from "it". `time`:
    when it was to be, if that is read; `cancelled`: the file calls it off."""

    uid: str
    title: str
    why: str
    time: Time | None = None
    cancelled: bool = False
    series: str = ""
    day: str = ""


@dataclass
class Read:
    """What a file holds."""

    events: list[Found] = field(default_factory=list)
    out: list[LeftOut] = field(default_factory=list)
    alarms: int = 0
    guests: int = 0


@dataclass(frozen=True)
class _Event:
    """An event as the file has it, with the calendar it is in and its place in the file."""

    block: Block
    clocks: Clocks
    method: str
    zone: str | None  # the zone the whole calendar is in, by its own name for it
    at: int

    @property
    def uid(self) -> str:
        line = self.block.one("UID")
        return "" if line is None else line.value.strip()

    @property
    def version(self) -> tuple[int, str, int]:
        sequence = self.block.word("SEQUENCE")
        number = int(sequence) if sequence.isascii() and sequence.isdigit() else 0
        return number, self.block.word("DTSTAMP"), self.at

    @property
    def all_day(self) -> bool:
        """Whether it lasts whole days though it is written with times, as Exchange does."""
        if self.block.word("X-MICROSOFT-CDO-ALLDAYEVENT") != "TRUE":
            return False
        ends = [
            line.value.strip() for name in ("DTSTART", "DTEND") for line in self.block.all(name)
        ]
        return all(end.endswith("T000000") for end in ends)

    @property
    def cancelled(self) -> bool:
        return self.method == "CANCEL" or self.block.word("STATUS") == "CANCELLED"


def read(files: Iterable[Block], here: ZoneInfo) -> Read:
    """The events of a file's calendars, for a computer whose zone is `here`."""
    found, places, room = Read(), count(), Room()
    of_uid: dict[str, list[_Event]] = {}
    for calendar in files:
        clocks = Clocks.of(calendar, here, room)
        method = calendar.word("METHOD")
        zone = calendar.one("X-WR-TIMEZONE")
        for block in calendar.blocks:
            if block.name in OTHERS:
                found.out.append(_other(block))
            if block.name != "VEVENT":
                continue
            event = _Event(block, clocks, method, zone and zone.text.strip(), next(places))
            found.alarms += len(block.within("VALARM"))
            found.guests += len(block.all("ATTENDEE"))
            # one with no name of its own is itself alone
            of_uid.setdefault(event.uid or f"\n{_digest(block)}", []).append(event)
    for uid, events in of_uid.items():
        _of_one(uid.removeprefix("\n"), events, found)
    return found


def _other(block: Block) -> LeftOut:
    return LeftOut(uid="", title=_title(block)[0], why=f"is a {OTHERS[block.name]}, and no event")


def _digest(block: Block) -> str:
    """What an event without a `UID` is known by: all that says what it is and when."""
    names = ("SUMMARY", "DTSTART", "DTEND", "DURATION", "RRULE", "RECURRENCE-ID")
    said = "\n".join(f"{line.name}{line.params}{line.value}" for name in names
                     for line in block.all(name))  # fmt: skip
    return "digest:" + hashlib.sha256(said.encode("utf-8", "surrogatepass")).hexdigest()


def _known_by(uid: str, day: str = "") -> str:
    """What the catalog keeps for the event `uid`, or for the one `day` of a series the file has not
    got: that begins with what it keeps for the series."""
    if len(uid) > UID_MAX or not uid.isprintable():
        uid = "digest:" + hashlib.sha256(uid.encode("utf-8", "surrogatepass")).hexdigest()
    return f"{uid}\n{day}" if day else uid


# -- the events of one name -----------------------------------------------------------------------


def _of_one(uid: str, events: list[_Event], found: Read) -> None:
    whole = [event for event in events if event.block.one("RECURRENCE-ID") is None]
    of_days = [event for event in events if event.block.one("RECURRENCE-ID") is not None]
    if whole:
        event = max(whole, key=lambda one: one.version)
        found.out += _former(event, [one for one in whole if one is not event])
        _one(uid, event, of_days, found)
        return
    of_day: dict[str, _Event] = {}
    for event in sorted(of_days, key=lambda one: one.version):
        of_day[_day_name(event)] = event
    for day, event in of_day.items():
        _one(uid, event, [], found, day)


def _day_name(event: _Event) -> str:
    """Which day of its series an event is: the same name, whatever clock the file writes it by."""
    line = event.block.one("RECURRENCE-ID")
    assert line is not None
    try:
        at = _moment(event, line, "a changed day")
    except NotKept:  # it says itself what is wrong with it, or is known by what it says
        return hashlib.sha256(line.value.encode("utf-8", "surrogatepass")).hexdigest()[:16]
    return f"{at.wall:%Y%m%d}" if at.day else f"{_to_utc(event, at):%Y%m%dT%H%M%SZ}"


def _former(now: _Event, others: list[_Event]) -> Iterator[LeftOut]:
    """Those of the same name that say another time or title: an older version, or another event
    that a careless program gave the same name."""
    says = {_digest(now.block)}
    for event in sorted(others, key=lambda one: one.at):
        if (digest := _digest(event.block)) in says:
            continue
        says.add(digest)
        try:
            when = _time(event, _start(event), event.block.one("RRULE") is not None).time
        except (NotKept, HandlerError):
            when = None
        yield LeftOut(
            uid="", title=_title(event.block)[0], time=when,
            why="has the same UID as another event of the file, which is the later version",
        )  # fmt: skip


def _one(uid: str, event: _Event, of_days: list[_Event], found: Read, day: str = "") -> None:
    known, (title, _) = _known_by(uid, day), _title(event.block)
    of = {"series": _known_by(uid) if day else "", "day": day}
    time = None
    try:
        if event.method in _NOT_AN_INVITATION:
            raise NotKept(_NOT_AN_INVITATION[event.method])
        start = _start(event)
        series = event.block.one("RRULE") is not None
        timed = _time(event, start, series)
        time = timed.time
        if event.cancelled:
            found.out.append(LeftOut(uid=known, title=title, why="is cancelled in the file",
                                     time=time, cancelled=True, **of))  # fmt: skip
            return
        if day and any("RANGE" in line.params for line in event.block.all("RECURRENCE-ID")):
            raise NotKept(AND_THOSE_AFTER)
        entry = _entry(known, event, start, timed, of_days)
        if day:
            entry = replace(entry, **of, notes=(
                "it is one day of a series, and the file has only this day", *entry.notes,
            ))  # fmt: skip
        found.events.append(entry)
    except NotKept as exc:
        changed = len(of_days)
        also = f" ({changed} of its days were changed by themselves)" if changed else ""
        found.out.append(LeftOut(uid=known, title=title, why=exc.why + also, time=time,
                                 cancelled=event.cancelled, **of))  # fmt: skip


# -- when it is -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Moment:
    """A `DTSTART`, or another time of a file: a date, or what a clock says. `zone`: that clock's,
    None when the file names none; `clock`: the file's own name of one that only it describes."""

    wall: datetime
    day: bool = False  # a date, with no time
    zone: ZoneInfo | None = None
    clock: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class _Timed:
    time: Time
    notes: tuple[str, ...] = ()


def _start(event: _Event) -> _Moment:
    line = event.block.one("DTSTART")
    if line is None:
        raise NotKept("has no start time")
    return _moment(event, line, "its start")


def _moment(event: _Event, line: Line, what: str, text: str | None = None) -> _Moment:
    """What a line says; `text`: one of its values, of a line that has several."""
    at = _said(event, line, what, text)
    if not FIRST <= at.wall.date() <= LAST:
        raise NotKept(f"has {what} outside the years {FIRST.year} to {LAST.year}")
    return at


def _said(event: _Event, line: Line, what: str, text: str | None) -> _Moment:
    text = (line.value if text is None else text).strip()
    whole = event.all_day and line.name in ("DTSTART", "DTEND")
    if whole or line.params.get("VALUE", "").upper() == "DATE" or _DATE.fullmatch(text):
        try:
            return _Moment(datetime.strptime(text[:8], "%Y%m%d"), day=True)
        except ValueError:
            raise NotKept(f"has {what} on a day that can't be read") from None
    try:
        wall = wall_time(text)
    except Unreadable:
        raise NotKept(f"has {what} at a time that can't be read") from None
    if text.endswith("Z"):
        return _Moment(wall, zone=zone_of("UTC"))
    name = line.params.get("TZID", "").strip()
    if name:
        return _by_clock(event, wall, name, what)
    # no zone at all: by the clock of the calendar if it says one, else of whoever looks at it
    zone = None if not event.zone else event.clocks.named(event.zone)
    if zone is None:
        note = "the file names no time zone for it: its time is taken as this computer's"
        return _Moment(wall, zone=event.clocks.here, note=note)
    note = (
        f"the file names no time zone for it: its time is taken as that of its calendar, {zone.key}"
    )
    return _Moment(wall, zone=zone, note=None if zone.key == event.clocks.here.key else note)


def _by_clock(event: _Event, wall: datetime, name: str, what: str) -> _Moment:
    zone, own = event.clocks.named(name), event.clocks.described(name)
    if zone is not None:
        note = None
        if own is not None and (says := own.moment(wall)) != _utc(wall, zone):
            there = says.astimezone(zone)
            note = (f"the file says itself when that clock is turned, and by that it is at "
                    f"{there:%H:%M}: toft goes by {zone.key}")  # fmt: skip
        return _Moment(wall, zone=zone, note=note)
    if own is None:
        raise NotKept(f"has {what} by the clock “{name[:60]}”, which " + (
            f"isn't read: the file turns its clocks more than {TURNS_MAX:,} times, and no calendar "
            "does" if name in event.clocks.too_many
            else "this computer doesn't know and the file doesn't describe"
        ))  # fmt: skip
    return _Moment(wall, clock=name)


def _utc(wall: datetime, zone: ZoneInfo) -> datetime:
    """The moment that is, as RFC 5545 has it: the first of an hour that comes twice."""
    return wall.replace(tzinfo=zone, fold=0).astimezone(UTC)


def _to_utc(event: _Event, at: _Moment) -> datetime:
    if at.zone is not None:
        return _utc(at.wall, at.zone)
    assert at.clock is not None
    own = event.clocks.described(at.clock)
    assert own is not None
    return own.moment(at.wall)


def _time(event: _Event, start: _Moment, series: bool, by: ZoneInfo | None = None) -> _Timed:
    """When the event is. A moment is by its own clock, or by the clock `by` of its series, or this
    computer's, when it is by UTC or by one that only the file knows; a series is always by its
    own."""
    notes = [] if start.note is None else [start.note]
    if start.day:
        return _Timed(Time(start=str(start.wall.date()), length=_days(event, start), zone=None),
                      tuple(notes))  # fmt: skip
    length = _minutes(event, start)
    zone, moment = start.zone, _to_utc(event, start)
    if series and zone is None:
        assert start.clock is not None
        zone = event.clocks.alike(start.clock, *_years(event, start))
        if zone is None:
            raise NotKept(
                f"repeats by the clock “{start.clock[:60]}”, which only the file describes: no "
                "time zone this computer knows has the same time"
            )
        notes.append(f"the file's own clock “{start.clock[:60]}” keeps the time of {zone.key}: it "
                     "goes by that")  # fmt: skip
    year = max(start.wall.year, clock.today().year)
    if series and zone and zone.key == "UTC" and not steady(event.clocks.here, year):
        notes.append(
            "the file repeats it by UTC, so here it moves by an hour when the clocks change"
        )
    if zone is None or (zone.key == "UTC" and not series):
        there = moment.astimezone(by or event.clocks.here)
        zone = by or event.clocks.here
        wall, fold = there.replace(tzinfo=None), there.fold
    else:
        wall, fold = start.wall, 0
    # seconds are nobody's: a start is cut to its minute, and an end that has some goes to the next
    return _Timed(
        Time(start=f"{wall:%Y-%m-%dT%H:%M}", length=length, zone=zone.key, fold=fold),
        tuple(notes),
    )


def _years(event: _Event, start: _Moment) -> tuple[int, int]:
    """The years through which a zone has to have the time of a clock the file describes: the last
    five of a series, or those up to three from now."""
    line = event.block.one("RRULE")
    ends = re.search(r"UNTIL=(\d{4})", line.value, re.IGNORECASE) if line is not None else None
    year = start.wall.year
    last = max(year, clock.today().year) + 3
    last = min(last, max(year, int(ends[1]))) if ends is not None else last
    return max(year, last - 4), last


def _days(event: _Event, start: _Moment) -> int:
    """How many whole days an event with no time lasts."""
    end, lasts = event.block.one("DTEND"), event.block.one("DURATION")
    days = 1
    if end is not None:
        until = _moment(event, end, "its end")
        days = (until.wall.date() - start.wall.date()).days + (
            not until.day and until.wall.time() != datetime.min.time()
        )
    elif lasts is not None:
        whole, rest = _duration(lasts)
        days = whole + (rest > timedelta(0))
    if days < 0:
        raise NotKept("ends before it begins")
    return _not_too_long(max(days, 1), 1)


def _minutes(event: _Event, start: _Moment) -> int:
    """How long an event with a time lasts, in real minutes; 0: it is a moment."""
    end, lasts = event.block.one("DTEND"), event.block.one("DURATION")
    if end is None and lasts is None:
        return 0
    begins = _to_utc(event, start)
    if end is not None:
        until = _moment(event, end, "its end")
        if until.day:
            raise NotKept("begins at a time and ends on a day without one")
        ends = _to_utc(event, until)
    else:
        assert lasts is not None
        days, rest = _duration(lasts)  # a day of a duration is until the same time by the clock
        later = replace(start, wall=start.wall + timedelta(days=days))
        ends = _to_utc(event, later) + rest
    if ends < begins:
        raise NotKept("ends before it begins")
    begins = begins.replace(second=0)
    minutes = -((begins - ends) // timedelta(minutes=1)) if ends > begins else 0
    return _not_too_long(minutes, DAY)


def _duration(line: Line) -> tuple[int, timedelta]:
    found = _LASTS.fullmatch(line.value.strip().upper())
    if found is None or not any(found.groups()[1:]):
        raise NotKept("has a length that can't be read")
    if found[1] == "-":
        raise NotKept("ends before it begins")
    weeks, days, hours, minutes, seconds = (int(part or 0) for part in found.groups()[1:])
    return weeks * 7 + days, timedelta(hours=hours, minutes=minutes, seconds=seconds)


def _not_too_long(length: int, a_day: int) -> int:
    if length > LONGEST * a_day:
        raise NotKept(f"lasts longer than {LONGEST} days")
    return length


# -- the entry ------------------------------------------------------------------------------------


def _entry(uid: str, event: _Event, start: _Moment, timed: _Timed, of_days: list[_Event]) -> Found:
    block = event.block
    damaged = [name for name in ("DTSTART", "DTEND", "DURATION", "RRULE", "RDATE", "EXDATE")
               for line in block.unread if line.upper().startswith(name)]  # fmt: skip
    if damaged:
        raise NotKept(f"has a line {damaged[0]} that can't be read")
    for name, more in (("DTSTART", "starts"), ("RRULE", "repeat rules")):
        if len(block.all(name)) > 1:
            raise NotKept(f"has several {more}")
    title, notes = _title(block)
    text, said = _description(block)
    notes = [*timed.notes, *notes, *said]
    if block.word("STATUS") == "TENTATIVE":
        notes.append("it is tentative in the file")
    time, line = timed.time, block.one("RRULE")
    kind = "time_block" if time.all_day else "meeting" if time.length else "deadline"
    repeat, days = None, tuple[ChangedDay, ...]()
    if block.one("RDATE") is not None:
        raise NotKept(
            "is on more days, which the file names one by one; toft repeats only by a rule"
        )
    if block.one("EXRULE") is not None:
        raise NotKept("has a rule for the days it doesn't fall on")
    if line is not None:
        rule, more = _rule(event, line, start, time)
        repeat, notes = rule.text, [*notes, *more]
    found = Found(uid=uid, title=title, kind=kind, time=time, free=_free(block, time),
                  repeat=repeat, description=text, notes=tuple(notes))  # fmt: skip
    taken = any(line.value.strip() for line in block.all("EXDATE"))
    if (of_days or taken) and repeat is None:
        raise NotKept("has days that are changed or taken out, and doesn't repeat")
    if of_days or taken:
        days, more = _changed_days(found, event, of_days)
        notes += more
    return replace(found, days=days, notes=tuple(dict.fromkeys(notes)))


def _rule(event: _Event, line: Line, start: _Moment, time: Time) -> tuple[Repeat, list[str]]:
    """The rule by the series' own clock, with its last day, and what there is to say of it."""
    first = start.wall if not start.day else start.wall.date()
    rule, until = rule_in(line.value, first)
    if until is not None and _FOREVER.fullmatch(until):
        until, rule = None, replace(rule, until=None)
    certain = True
    if until is not None:
        last, certain = _until(event, until, time)
        rule = replace(rule, until=last)
    try:
        rule = rule_of(rule.text)  # as the catalog will read it
    except HandlerError:
        raise NotKept("has a repeat rule that falls on no day") from None
    notes = []
    if until is not None and _DATE.fullmatch(until) and not time.all_day:
        assert rule.until is not None
        if rule.between(time.day, rule.until, rule.until):
            notes.append(f"its rule ends on {day_text(rule.until)} and gives no time: that day is "
                         "taken as its last one")  # fmt: skip
    alone = replace(rule, count=None, until=None)
    if not certain and rule.until is not None:
        near = alone.between(time.day, rule.until - A_DAY, rule.until + A_DAY)
        if near not in ([], [rule.until]):
            notes.append(f"its rule ends at a time by UTC, and its days have none: "
                         f"{day_text(rule.until)} is taken as its last one")  # fmt: skip
    if not alone.between(time.day - A_DAY, time.day, time.day):
        if rule.count is not None:
            raise NotKept("begins on a day that its repeat rule doesn't fall on, and the file "
                          "doesn't say whether that is one of its times")  # fmt: skip
        notes.append(f"its first day, {day_text(time.day)}, is none of its rule's: it is there too")
    lasts = event.block.one("DURATION")
    if lasts is not None and not time.all_day and _duration(lasts)[0]:
        notes.append("it lasts as many hours each time, also when the clocks change")
    return rule, notes


def _until(event: _Event, text: str, time: Time) -> tuple[date, bool]:
    """The last day of a series: the last one it may begin on before what `UNTIL` says, or at it;
    and whether that is certain."""
    end, certain = _moment(event, Line("UNTIL", {}, text), "an end of its repeats"), True
    if end.day or time.zone is None and not text.endswith("Z"):
        last = end.wall.date()
    elif time.zone is None:
        last, certain = _whole_until(event, end.wall)
    else:
        zone = zone_of(time.zone)
        # by UTC as the standard has it, or by the series' own clock
        until = _utc(end.wall, zone) if not text.endswith("Z") else end.wall.replace(tzinfo=UTC)
        last = until.astimezone(zone).date() + A_DAY
        while _utc(datetime.fromisoformat(time.on(last).start), zone) > until:
            last -= A_DAY
    if last < time.day:
        raise NotKept("ends before it begins: its repeat rule ends before its first day")
    return last, certain


def _whole_until(event: _Event, at: datetime) -> tuple[date, bool]:
    """The last day of a series of whole days whose rule ends at a time of UTC's, and whether that
    is certain. Exchange means the midnight of the last day by the clock it writes the days with.
    With no such clock, one that begins or ends a day of UTC's means that day; any other is read by
    the calendar's clock, or this computer's."""
    line = event.block.one("DTSTART")
    name = "" if line is None else line.params.get("TZID", "").strip()
    if name:
        zone, own = event.clocks.named(name), event.clocks.described(name)
        if zone is None and own is not None:
            return (at + own.offset(at)).date(), True
    else:
        if f"{at:%H%M%S}" in ("000000", "235959"):
            return at.date(), True
        zone = event.clocks.named(event.zone) if event.zone else None
        zone = zone or event.clocks.here
    if zone is None:
        return at.date(), False
    there = at.replace(tzinfo=UTC).astimezone(zone).date()
    return there, bool(name) or there == at.date()


def _changed_days(
    found: Found, event: _Event, of_days: list[_Event]
) -> tuple[tuple[ChangedDay, ...], list[str]]:
    """The days the file takes out of a series, and those it has otherwise."""
    days: dict[date, ChangedDay] = {}
    notes: list[str] = []
    for line in event.block.all("EXDATE"):
        for text in filter(None, (one.strip() for one in line.value.split(","))):
            day, exact = _key(event, line, text, found.time)
            if not exact:
                notes.append(f"the file takes out {day_text(day)} by another time than the series "
                             "has: that day is taken out")  # fmt: skip
            days[day] = ChangedDay(day=day, gone=True)
    changed: dict[date, _Event] = {}
    for one in sorted(of_days, key=lambda one: one.version):
        line = one.block.one("RECURRENCE-ID")
        assert line is not None
        if "RANGE" in line.params:
            raise NotKept(AND_THOSE_AFTER)
        changed[_key(one, line, line.value, found.time)[0]] = one
    for day, one in changed.items():
        try:
            days[day], said = _changed_day(found, one, day)
            notes += [f"{day_text(day)}: {note}" for note in said if note not in found.notes]
        except NotKept as exc:
            raise NotKept(f"has {day_text(day)} changed by itself, which {exc.why}") from None
    assert found.repeat is not None
    rule = rule_of(found.repeat)
    if no_day_left(found.repeat, found.time.day, days.values()):
        raise NotKept("has every one of its days taken out")
    gone = {day for day, one in days.items() if one.gone}
    off = [day for day in days.keys() - gone if not rule.between(found.time.day, day, day)]
    notes += [f"{day_text(day)} is none of its rule's days: it is there too" for day in sorted(off)]
    return tuple(days[day] for day in sorted(days)), notes


def no_day_left(repeat: str | None, first: date, days: Collection[ChangedDay]) -> bool:
    """Whether a series has no day but those that are taken out of it."""
    gone = {one.day for one in days if one.gone}
    dates = [first] if repeat is None else rule_of(repeat).dates(first)
    return len(gone) == len(days) and all(day in gone for day in dates)


def _key(event: _Event, line: Line, text: str, time: Time) -> tuple[date, bool]:
    """Which day of the series a line means, by the series' own clock, and whether at the time the
    series has."""
    at = _moment(event, line, "a changed day", text)
    if time.zone is None and not at.day and at.zone is not None and at.zone.key == "UTC":
        raise NotKept("lasts whole days, and has one of them changed that is named by a time")
    if at.day or time.zone is None:
        return at.wall.date(), True
    there = _to_utc(event, at).astimezone(zone_of(time.zone))
    if at.zone is not None and at.zone.key == time.zone:
        there = at.wall.replace(tzinfo=at.zone)  # also in an hour that is missing that day
    on = time.on(there.date())
    return there.date(), on.start == f"{there:%Y-%m-%dT%H:%M}" or on.span(zone_of(time.zone)).moved


def _changed_day(found: Found, event: _Event, day: date) -> tuple[ChangedDay, list[str]]:
    """What is that day's own, and what there is to say of it: what is as the series has it stays
    with the series."""
    if event.cancelled:
        return ChangedDay(day=day, gone=True), []
    by = None if found.time.zone is None else zone_of(found.time.zone)
    timed = _time(event, _start(event), False, by)
    time, (title, of_title), (text, of_text) = (
        timed.time, _title(event.block), _description(event.block),
    )  # fmt: skip
    kind = "time_block" if time.all_day else "meeting" if time.length else "deadline"
    free = _free(event.block, time)
    changed = ChangedDay(
        day=day,
        title=None if title == found.title else title,
        kind=None if kind == found.kind else kind,
        time=None if time == found.time.on(day) else time,
        free=None if free == found.free else free,
        description=None if text == found.description else text,
    )
    return changed, [*timed.notes, *of_title, *of_text]


def _free(block: Block, time: Time) -> bool:
    """Whether it takes no time, as a birthday, a holiday and most whole days: a mark of the file's.
    Outlook has a word of its own, which says more than the standard's; who works elsewhere that day
    works. One with no length takes none, marked or not."""
    said = block.word("X-MICROSOFT-CDO-BUSYSTATUS")
    if said not in _OUTLOOKS:
        said = "FREE" if block.word("TRANSP") == "TRANSPARENT" else "BUSY"
    return bool(time.length) and said in ("FREE", "WORKINGELSEWHERE")


# -- what it says ---------------------------------------------------------------------------------


def _title(block: Block) -> tuple[str, list[str]]:
    line = block.one("SUMMARY")
    title = " ".join("".join(c if c.isprintable() else " " for c in _text(line)).split())
    title = title[: 10 * TITLE_MAX]  # more than is kept of any
    while title.startswith((PREFIX, "@")):  # it would name something else in toft
        title = title.removeprefix(PREFIX).removeprefix("@").lstrip()
    if not title:
        return NO_TITLE, []
    try:
        refuse_secret(title, "title")
    except HandlerError:
        return NO_TITLE, ["its title holds what looks like a password, so it isn't kept"]
    if len(title) > TITLE_MAX:
        return title[: TITLE_MAX - 1].rstrip() + "…", ["its title was cut"]
    return title, []


# Ends of a line that a text may have; and what no one sees in one, though it may hide a part of it
# or turn it around: control and direction marks. A tab stays, and so do the joiners that letters
# need.
_ENDS = re.compile("\r\n|[\r\v\f\x85\u2028\u2029]")
_MARKS = re.compile(
    "[\x00-\x08\x0e-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u206f\ufeff\ufff9-\ufffb]"
)


def _text(line: Line | None) -> str:
    """What a line says, no longer than a description may be: it is cut before anything looks
    through it, as a file may have megabytes in one line."""
    if line is None:
        return ""
    return _MARKS.sub("", _ENDS.sub("\n", unicodedata.normalize("NFC", line.text[:TEXT_MAX])))


def _description(block: Block) -> tuple[str, list[str]]:
    """Its text: the address it is joined at first, where it is, and what it says."""
    said = _text(block.one("DESCRIPTION")).strip()
    where = " ".join(_text(block.one("LOCATION")).split())
    parts = [f"Where: {where[:PLACE_MAX]}"] if where else []
    parts += [said] if said else []
    known = addresses("\n".join(parts))
    joins = [address for name in _JOIN for line in block.all(name) for address in
             addresses(line.value[:TEXT_MAX])]  # fmt: skip
    if joins and joins[0] not in known[:1]:
        parts.insert(0, joins[0])
    page = addresses(_text(block.one("URL")))
    if page and page[0] not in (*known, *joins):
        parts.append(page[0])
    text, notes = "\n\n".join(parts), []
    if block.unread:
        notes.append("a part of its text can't be read, and isn't kept")
    line = block.one("DESCRIPTION")
    if len(text) > TEXT_MAX or len(where) > PLACE_MAX or line and len(line.text) > TEXT_MAX:
        text, notes = text[:TEXT_MAX], [*notes, "its text was cut"]
    try:
        refuse_secrets(text, "description")
    except HandlerError:
        kept = [address for address in (*joins, *known) if not _is_secret(address)]
        return (kept[0] if kept else ""), [
            *notes, "its text holds what looks like a password, so only its first address is kept"
            if kept else "its text holds what looks like a password, so it isn't kept",
        ]  # fmt: skip
    return text, notes


def _is_secret(address: str) -> bool:
    try:
        refuse_secrets(address, "description")
    except HandlerError:
        return True
    return False
