"""The daily log: at each level, one document of kind daily log for each day the owner asks for one.

**A day's log is the document that `daily_logs` says**, one row a day, so there is never a second
one, whoever asks at once. It is found by its day: its title, its kind and its status are the
owner's to change, as any document's are. What each does to its day:

- renamed, of another kind, archived: it stays that day's log;
- in the trash: no log is read, stepped to or carried over from there, until it is restored. Asking
  for today's then makes another, as a document can be made under a deleted one's title; the
  deleted one, restored after that, is a document like any other;
- deleted for good, here or by another program: its day has no log, and can have one again.

A copy of it at another level is a document there: each level keeps its own logs. Only a copy of
today's, under its title, is taken as today's there, as one made by hand is (below).

**Only today's log is made, and only when it is asked for** (`docs.daily`): looking at a day
(`docs.daily_show`, `docs.daily_days`) makes nothing. A log whose making stopped halfway, or a
document of the kind that was given the day's title by hand, is taken as the day's when it is
asked for.

A day is the owner's own (`clock.today`)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Literal

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.days import DAY_HINT, parse_day
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange, DocsRead
from toft_docs.catalog import DayRow, DocsCatalog
from toft_docs.documents import Document, Documents, exists_error, restore_by, trashed_error
from toft_docs.handlers import made
from toft_docs.kinds import KINDS
from toft_docs.level_templates import templates_in
from toft_docs.making import NewDocument, make
from toft_docs.offers import seen_offer
from toft_docs.params import invalid

KIND = KINDS["daily log"]
STRIP = 8  # days that `docs.daily_days` gives
STRIP_MAX = 366
TYPED = "Write it as today, yesterday, fri (the last one), 11 Dec or 2026-12-11."
DAY: dict[str, Any] = {
    "help": "The day: today (default), yesterday, fri (the last one), 11 Dec or 2026-12-11.",
    "positional": True,
}
_YEAR = re.compile("[0-9]{4}")
_NUMBER = re.compile("[0-9]")
_MARKS = re.compile("[.,]")
_AHEAD = ("today", "tomorrow", "next week")  # what `parse_day` reads the same for a log


@dataclass(frozen=True, kw_only=True)
class ShowDayParams(Params):
    day: str = field(default="today", metadata=DAY)
    step: Literal["previous", "next"] | None = field(
        default=None,
        metadata={"help": "The nearest log before that day, or after it, over days with none."},
    )


@dataclass(frozen=True, kw_only=True)
class DaysParams(Params):
    day: str = field(default="today", metadata=DAY)
    count: int = field(
        default=STRIP,
        metadata={"help": f"How many days to look at (default {STRIP}, at most {STRIP_MAX})."},
    )

    def __post_init__(self) -> None:
        if not 1 <= self.count <= STRIP_MAX:
            raise invalid(f"`count` must be 1 to {STRIP_MAX}", f"Pass --count {STRIP}.")


def log_day(text: str, today: date) -> date:
    """The day `text` says, as `parse_day` reads it, but a log is of a day that was: `fri` is the
    last Friday (today, on one), and a date with no year the last one there was."""
    words = " ".join(_MARKS.sub(" ", text[:100]).casefold().split())  # what `parse_day` reads
    if words == "yesterday":
        return today - timedelta(days=1)
    try:
        if _YEAR.search(words) or not _NUMBER.search(words):
            day = parse_day(words, "day", today)
            weekday = words not in _AHEAD and not _NUMBER.search(words)
            return day - timedelta(days=7) if weekday else day
        try:
            day = parse_day(f"{words} {today.year}", "day", today)
        except HandlerError:  # its weekday may be last year's
            day = parse_day(f"{words} {today.year - 1}", "day", today)
        return day if day <= today else parse_day(f"{words} {today.year - 1}", "day", today)
    except HandlerError as exc:
        if exc.hint == DAY_HINT:
            exc.hint = TYPED
        raise


# -- today's -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Opened:
    """The day's log: its document, whether it was made just now, and the one in the trash that
    was the day's until then."""

    id: str
    made: bool
    instead_of: str | None = None


def open_log(documents: Documents, day: str) -> Opened:
    """The log of `day`, made when there is none that isn't in the trash."""
    with documents.to_write() as catalog:
        held = catalog.log_of(day)
    if held is not None and held.trashed_at is None:
        return Opened(held.document_id, made=False)
    new = start(documents, f"Daily log {day}")
    with documents.to_write() as catalog, catalog.transaction():
        now = catalog.log_of(day)
        if now is None or now.trashed_at is not None:
            if catalog.day_of(new.id) is not None:  # it is another day's, by hand
                raise title_taken(new.id)
            catalog.set_log(day, new.id)
            return Opened(new.id, new.made, None if now is None else now.document_id)
    if now.document_id != new.id and new.made:
        # another call made the day's log meanwhile, and it has another title by now
        documents.context.dispatch("docs.delete", doc=new.id)
    return Opened(now.document_id, made=new.made and now.document_id == new.id)


def start(documents: Documents, title: str) -> Opened:
    """A new log from the template; or the one that has the title: made by hand, or by another call
    just now, which may not have kept its day yet."""
    template = templates_in(documents)[KIND.name]
    new = NewDocument(title=title, kind=template.kind, text=template.begins(title))
    try:
        return Opened(make(documents, new), made=True)
    except HandlerError as exc:
        if exc.code != "DOCUMENT_EXISTS":
            raise
    holder = None
    for row in documents.with_title(title):
        if row["status"] == "active":
            holder = row["id"]
            found = documents.by_id(holder)
            if found is not None and found.row is not None and found.kind == KIND:
                return Opened(holder, made=False)
    raise title_taken(holder)


def title_taken(holder: str | None) -> HandlerError:
    return exists_error(
        holder,
        f"Give that one another title: toft docs rename {holder or 'TITLE'} NEW-TITLE. Then ask "
        "for today's log again.",
    )


class Daily(DocsChange):
    """Open today's daily log, made from its template the first time you ask for it."""

    name = "docs.daily"
    history_keys = ("id", "day", "made")

    def change(self, request: Request) -> Outcome:
        documents, day = self.documents, clock.today().isoformat()
        log = open_log(documents, day)
        report = {**made(documents, log.id), "day": day, "made": log.made}
        notes = []
        if log.instead_of is not None:
            notes.append(
                "The log you deleted today is still in the trash: toft docs restore "
                f"{log.instead_of} --as NEW-TITLE."
            )
        with documents.to_write() as catalog:
            row = catalog.log_of(day)
            offer, warnings = (None, ()) if row is None else seen_offer(catalog, row)
        if offer is not None and not offer.answered:
            report["offered"] = many = len(offer.lines)
            notes.append(
                f"{many} unticked line{'s' if many > 1 else ''} of your log of {offer.day} can be "
                "carried over: toft docs daily-carry (--dry-run lists them first, --leave leaves "
                "them)."
            )
        if notes:
            report["note"] = " ".join(notes)
        return Outcome(report=report, warnings=warnings, artifacts=(log.id,))


# -- the days ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Beside:
    """The nearest days before and after one that have a log."""

    previous: str | None
    next: str | None

    @staticmethod
    def of(catalog: DocsCatalog | None, day: str) -> Beside:
        if catalog is None:
            return Beside(None, None)
        before, after = (catalog.log_beside(day, after=after) for after in (False, True))
        return Beside(before.day if before else None, after.day if after else None)

    def report(self) -> dict[str, str | None]:
        return {"previous": self.previous, "next": self.next}


def no_log(day: date, beside: Beside, *, step: str | None = None) -> HandlerError:
    near = [d for d in (beside.previous, beside.next) if d is not None]
    message, today = "that day has no daily log", clock.today()
    if step is not None:
        where = "before" if step == "previous" else "after"
        message = f"no day {where} that one has a daily log"
        hint = "See which days have one: toft docs daily-days"
    elif day == today:
        hint = "Make it, from the template: toft docs daily"
    elif day > today:
        hint = "Its log is made when that day comes, from the template: toft docs daily"
    elif near:
        hint = f"The nearest days that have one: {', '.join(near)}. toft docs daily-show {near[0]}"
    else:
        hint = "No day has one yet. Start with today's: toft docs daily"
    return HandlerError(ErrorCategory.NOT_FOUND, "DAILY_LOG_NOT_FOUND", message, hint)


def no_log_today(log: DayRow | None) -> HandlerError:
    """Why nothing can be carried over into today's log: there is none, or it is in the trash."""
    if log is not None:
        return trashed_error(log.document_id)
    return no_log(clock.today(), Beside(None, None))


class ShowDay(DocsRead):
    """Show the daily log of a day, or the one before or after it; docs daily makes today's."""

    name = "docs.daily_show"
    params_cls = ShowDayParams

    def on_handle(self, request: Request[ShowDayParams]) -> Outcome:
        p, documents = request.params, self.documents
        day = log_day(p.day, clock.today())
        catalog, held, beside = documents.catalog(), None, Beside(None, None)
        if catalog is not None:
            with catalog:
                if p.step is None:
                    held = catalog.log_of(day.isoformat())
                else:
                    held = catalog.log_beside(day.isoformat(), after=p.step == "next")
                beside = Beside.of(catalog, day.isoformat() if held is None else held.day)
        if held is None:
            raise no_log(day, beside, step=p.step)
        if held.trashed_at is not None:
            raise trashed_error(held.document_id)
        shown = self.context.dispatch("docs.show", doc=held.document_id).report
        return Outcome(report={"day": held.day, **beside.report(), **shown})


class Days(DocsRead):
    """List the last days, each with its daily log, and say what there is of one of them."""

    name = "docs.daily_days"
    params_cls = DaysParams
    tables = {"days": {"day": str, "id": str}}

    def on_handle(self, request: Request[DaysParams]) -> Outcome:
        p, documents, today = request.params, self.documents, clock.today()
        day = log_day(p.day, today)
        first, last = strip(day, today, p.count)
        catalog, held, offer = documents.catalog(), None, None
        logs: Mapping[str, str] = {}
        unread: tuple[Issue, ...] = ()
        beside = Beside(None, None)
        if catalog is not None:
            with catalog:
                held = catalog.log_of(day.isoformat())
                logs = catalog.logs_between(first.isoformat(), last.isoformat())
                beside = Beside.of(catalog, day.isoformat())
                if day == today and held is not None and held.trashed_at is None:
                    offer, unread = seen_offer(catalog, held)
        log, warnings = about(documents, held)
        every = [(first + timedelta(days=n)).isoformat() for n in range(p.count)]
        report = {
            "today": today.isoformat(),
            "day": day.isoformat(),
            **log,
            **beside.report(),
            "read_only": documents.tenant.read_only or documents.tenant.archived,
            "days": [{"day": d, "id": logs.get(d)} for d in every],
            "offer": None if offer is None else offer.report(),
        }
        return Outcome(report=report, warnings=(*warnings, *unread))


def strip(day: date, today: date, count: int) -> tuple[date, date]:
    """The `count` days that end with today, when `day` is one of them; else those around it."""
    last = today
    if not today - timedelta(days=count) < day <= today:
        last = day + timedelta(days=(count - 1) // 2)
    return last - timedelta(days=count - 1), last


def about(documents: Documents, held: DayRow | None) -> tuple[dict[str, Any], tuple[Issue, ...]]:
    """What the artifacts say of a day's log. One they lost is told with a warning: it hides no
    other day."""
    said: dict[str, Any] = {"id": None, "title": None, "status": None, "restore_by": None}
    if held is None:
        return said, ()
    said["id"] = held.document_id
    try:
        found: Document | None = documents.by_id(held.document_id)
    except HandlerError as exc:
        if exc.code != "DOCUMENT_UNREGISTERED":
            raise
        return said, (Issue(exc.code, exc.message, exc.hint),)
    if found is None:  # deleted for good just now
        return {**said, "id": None}, ()
    said |= {"title": found.title, "status": found.about["status"]}
    if held.trashed_at is not None:
        said |= {"status": "trashed", "restore_by": stamp(restore_by(held.trashed_at))}
    return said, ()


HANDLERS = (Daily, ShowDay, Days)
