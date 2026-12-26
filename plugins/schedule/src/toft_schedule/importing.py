"""`schedule.import`: the events of a calendar file (`.ics`) as entries, once and by hand.

toft keeps no tie to the calendar a file came from. An event that is here already, by its `UID`, is
left as it is, also when the file says another time: then the answer says what the file has, and so
it does for an event that the file calls off. Nothing of the file is passed over in silence: each
event is added, or here already, or left out with the reason."""

from __future__ import annotations

import hashlib
import io
from abc import abstractmethod
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

from toft.contracts import Issue
from toft.core.days import parse_day
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import OutsidePath
from toft.dispatch import Outcome, Request
from toft_schedule import clock
from toft_schedule.addresses import addresses
from toft_schedule.base import ScheduleChange
from toft_schedule.catalog import DayRow, EntryRow, timed
from toft_schedule.configs import ScheduleConfig
from toft_schedule.events import ChangedDay, Found, LeftOut, Read, read
from toft_schedule.halfway import Making, busy
from toft_schedule.ics import calendars
from toft_schedule.occurring import is_over
from toft_schedule.params import ImportParams, ImportSentParams, invalid
from toft_schedule.telling import day_said, when_of, when_said, words_of
from toft_schedule.undo import changing, undo_id

type Line = dict[str, Any]

CHUNK = 1024 * 1024  # of a file that is sent
SAYS = 3  # of the days a file has otherwise, how many are named
ADDED = {
    "title": str, "kind": str, "when": str, "repeats": str, "changed_days": int, "notes": list,
    "join": str, "key": str, "id": str,
}  # fmt: skip


def key_of(uid: str) -> str:
    """What names an event of a file in a call (`leave_out`): its `UID` is long, and another
    program's."""
    return hashlib.sha256(uid.encode()).hexdigest()[:10]


def row_of(one: Found, id_: str, edit: str) -> EntryRow:
    return EntryRow(id=id_, kind=one.kind, repeat=one.repeat, last=one.last, edit=edit,
                    description=one.description, uid=one.uid, **timed(one.time))  # fmt: skip


def days_of(entry: str, days: Iterable[ChangedDay]) -> list[DayRow]:
    return [
        DayRow(entry=entry, day=str(one.day), gone=int(one.gone), title=one.title, kind=one.kind,
               description=one.description, **({} if one.time is None else timed(one.time)))
        for one in days
    ]  # fmt: skip


class Importing(ScheduleChange):
    """What a calendar file's events go through, wherever its bytes come from (`data`)."""

    history_keys = ("events", "new", "already", "out", "earlier", "dry_run")
    tables = {
        "added": ADDED,
        "here": {"title": str, "when": str, "repeats": str, "file": str, "id": str},
        "left_out": {"title": str, "when": str, "why": str},
    }

    @abstractmethod
    def data(self, request: Request[Any]) -> bytes: ...

    @property
    def most(self) -> int:
        """How large a file may be, in bytes."""
        config = self.context.config
        assert isinstance(config, ScheduleConfig)
        return config.max_file_bytes

    def too_large(self) -> HandlerError:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "FILE_TOO_LARGE",
            f"`file` is larger than {self.most:,} bytes",
            "Export a shorter time of the calendar, or raise `max_file_bytes` in the config of "
            "`schedule`.",
        )

    def on_handle(self, request: Request[Any]) -> Outcome:
        p, its, here, today = request.params, self.entries, clock.zone(), clock.today()
        since = None if p.since is None else parse_day(p.since, "since", today)
        data = self.data(request)
        seen = hashlib.sha256(data).hexdigest()[:16]
        if p.seen is not None and p.seen != seen:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "FILE_CHANGED",
                "`file` is not as it was when you looked at it, so nothing was added",
                "Look at it again: toft schedule import FILE --dry-run.",
            )
        found = read(calendars(data), here)
        # none of these words belongs into the run history
        its.unsaid(*(one.title for one in (*found.events, *found.out)))
        known = self.known(found)
        new = [one for one in found.events if one.uid not in known]
        news = [one for one in new if since is None or still_on(one, since, here)]
        keys = {key_of(one.uid) for one in news}
        if unknown := set(p.leave_out or ()) - keys:
            raise invalid(
                f"`leave_out` names {len(unknown)} event(s) that the file would not add",
                "Give each by its `key`: toft schedule import FILE --dry-run.",
            )
        to_add = [one for one in news if key_of(one.uid) not in (p.leave_out or ())]
        ids, undo = ({}, {}) if p.dry_run or not to_add else self.add(request, to_add)
        added = [line_of(one, ids.get(one.uid), here, today) for one in to_add]
        same = here_already(found, known, here, today)
        out = [out_of(one, here, today) for one in found.out if one.uid not in known]
        report = {
            "dry_run": p.dry_run,
            "events": len(found.events) + len(found.out),
            "new": len(added),
            "already": len(same),
            "out": len(out),
            "earlier": len(new) - len(news),
            "added": added,
            "here": same,
            "left_out": out,
            "not_kept": not_kept(found),
            "notes": "\n".join(noted(added, same, out)) or None,
            "zone": here.key,
            "seen": seen,
            **undo,
        }
        return Outcome(report=report, artifacts=tuple(ids.values()), warnings=told(same, out))

    def known(self, found: Read) -> dict[str, Known]:
        """Of the file's events, those that are here, by their `UID`."""
        its = self.entries
        catalog = its.catalog()
        if catalog is None:
            return {}
        with catalog:
            rows = catalog.of_events([one.uid for one in (*found.events, *found.out) if one.uid])
            days = catalog.days([row.id for row in rows.values()])
        about = its.about([row.id for row in rows.values()])
        return {uid: Known(row, days[row.id], about.get(row.id)) for uid, row in rows.items()}

    def add(
        self, request: Request[ImportParams], found: Sequence[Found]
    ) -> tuple[dict[str, str], dict[str, str]]:
        """The id of each new entry, by its `UID`, and what undoes them all."""
        its = self.entries
        making = Making(its, request.run_id)
        try:
            titles = [one.title for one in found]
            making.begin(titles)
            ids = dict(zip((one.uid for one in found), making.all(titles), strict=True))
            marks = its.marks(list(ids.values()))
            with its.to_write() as catalog, changing(catalog, request, making) as journal:
                if catalog.of_events(ids):
                    raise busy()  # the same file is imported in another window
                for one in found:
                    row = row_of(one, ids[one.uid], request.run_id)
                    catalog.add(row, days_of(row.id, one.days))
                journal.made = marks
        except BaseException:
            making.take_back()
            raise
        return ids, undo_id(journal, request)


class Import(Importing):
    """Add the events of a calendar file (.ics) to the schedule, once: toft syncs with nothing.

    toft schedule import invitation.ics --dry-run says what it would add. An event that is here
    already stays as it is here. One that toft can't keep as it is, such as one that repeats every
    second week, is left out, and the answer says why. Alarms and guests are not kept."""

    name = "schedule.import"
    params_cls = ImportParams

    def data(self, request: Request[ImportParams]) -> bytes:
        file: OutsidePath = request.params.file
        try:
            if not file.is_file():
                raise HandlerError(
                    ErrorCategory.NOT_FOUND,
                    "FILE_NOT_FOUND",
                    "`file` names no file",
                    "Check the path; a relative one is taken from the folder you run toft in.",
                )
            with file.open("rb", shared=True) as opened:
                data = bytes(opened.read(self.most + 1))
        except OSError as exc:  # its text names the file
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "FILE_NOT_READ",
                f"could not read `file` ({type(exc).__name__})",
                "Check that you can read it: a file another program holds open can refuse it.",
            ) from None
        if len(data) > self.most:
            raise self.too_large()
        return data


def still_on(one: Found, since: date, here: ZoneInfo) -> bool:
    """Whether any of it is on the day `since` or later."""
    return not is_over(row_of(one, "", ""), days_of("", one.days), since, here)


class Known:
    """An event of the file that is here: its row, its changed days, and its artifact."""

    def __init__(
        self, row: EntryRow, days: Collection[DayRow], about: Mapping[str, Any] | None
    ) -> None:
        self.row, self.days, self.about = row, days, about

    @property
    def title(self) -> str:
        return "" if self.about is None else str(self.about["name"])

    @property
    def removed(self) -> bool:
        return self.about is not None and self.about["status"] != "active"


def line_of(one: Found, id_: str | None, here: ZoneInfo, today: date) -> Line:
    span = one.time.span(here)
    when = when_of(one.time, span, here)
    return {
        "title": one.title,
        "kind": one.kind,
        "when": when_said(span, today),
        "repeats": words_of(one.repeat),
        "changed_days": len(one.days),
        "notes": [*when.pop("notes"), *one.notes],
        "join": next(iter(addresses(one.description)), None),
        "key": key_of(one.uid),
        "id": id_,
        **when,
    }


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
    theirs = {day.day: day for day in days_of(its.row.id, one.days)}
    ours = {day.day: day for day in its.days}
    other = [day for day in sorted({*theirs, *ours}) if theirs.get(day) != ours.get(day)]
    if other:
        named = ", ".join(day_said(date.fromisoformat(day), today) for day in other[:SAYS])
        more = f" and {len(other) - SAYS} more" if len(other) > SAYS else ""
        says.append(f"the file has {named}{more} otherwise")
    if one.title != its.title:
        says.append(f"the file calls it “{one.title}”")
    if one.description != its.row.description:
        there, here_at = (addresses(text)[:1] for text in (one.description, its.row.description))
        is_moved = there and there != here_at
        says.append(f"the file has another {'address to join it at' if is_moved else 'text'}")
    return says


def out_of(one: LeftOut, here: ZoneInfo, today: date) -> Line:
    when = None if one.time is None else when_said(one.time.span(here), today)
    return {"title": one.title, "when": when, "why": one.why}


def not_kept(found: Read) -> str | None:
    """What of the file no entry has."""
    counted = ((found.alarms, "alarm"), (found.guests, "guest"))
    said = [f"{n:,} {what}{'s' * (n != 1)}" for n, what in counted if n]
    return " and ".join(said) or None


def noted(added: Iterable[Line], same: Iterable[Line], out: Iterable[Line]) -> Iterator[str]:
    """All there is to know of one event or another, a line each: a table in a terminal cuts what
    is longer than its column."""
    for line in added:
        if line["notes"]:
            yield f"{line['title']} ({line['when']}): {'; '.join(line['notes'])}"
    for line in same:
        if line["differs"]:
            yield f"{line['title']} ({line['when']}) is here already, and {line['file']}"
    for line in out:
        when = f" ({line['when']})" if line["when"] else ""
        yield f"{line['title']}{when} is left out: {line['why']}"


def told(same: Sequence[Line], out: Sequence[Line]) -> tuple[Issue, ...]:
    said = []
    if differ := sum(line["differs"] for line in same):
        said.append(Issue(
            "EVENTS_DIFFER",
            f"{differ} event(s) of the file are here already, and not as the file has them: they "
            "stay as they are here",
            "See `notes`, and change here what is to be as in the file.",
            ErrorCategory.CONFLICT,
        ))  # fmt: skip
    if out:
        said.append(Issue(
            "EVENTS_LEFT_OUT",
            f"{len(out)} event(s) of the file are left out",
            "See `notes` for why. Add what you need by hand: toft schedule create TITLE --day "
            "DAY --at TIME.",
            ErrorCategory.UNSUPPORTED,
        ))  # fmt: skip
    return tuple(said)


class ImportSent(Importing):
    """Add the events of a calendar file that a page sends (screens only).

    `schedule.import` does the same with one on the disk."""

    name = "schedule.import_sent"
    params_cls = ImportSentParams
    hidden = True
    value_required = (
        "Pass the file's bytes as the value: value=b'...'. Or what they are read from "
        "(read(size), b'' at the end), with `bytes`, how many there are."
    )

    def data(self, request: Request[ImportSentParams]) -> bytes:
        given, size = request.value, request.params.bytes
        self.entries.unsaid(request.params.name)
        if isinstance(given, bytes | bytearray | memoryview):
            given, size = io.BytesIO(given), len(given)
        if size is None or size < 0 or not callable(getattr(given, "read", None)):
            raise invalid("the value is no bytes, nor anything they are read from",
                          self.value_required)  # fmt: skip
        if size > self.most:
            raise self.too_large()
        parts, left = list[bytes](), size + 1  # one more would be another file than was said
        while left > 0 and (part := given.read(min(left, CHUNK))):
            parts.append(bytes(part))
            left -= len(part)
        if left != 1:
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "FILE_NOT_WHOLE",
                f"the file did not come whole: {size + 1 - left:,} of {size:,} bytes",
                "Nothing was added. Send it again.",
            )
        return b"".join(parts)


HANDLERS = (Import, ImportSent)
