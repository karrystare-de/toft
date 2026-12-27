"""`schedule.notes`: the meeting notes of one day of an entry, a document of the kind "meeting
notes" that is titled after the entry and the day, and linked to the entry.

The schedule keeps which document it is, by the day's date in the series, so the notes are found
again when the document has another title, and when the meeting is put on another day. A document
that is gone, or in the trash, is nobody's notes any more: the next call makes new ones, and says
where the former ones are."""

from __future__ import annotations

from datetime import date

from toft.contracts import Issue
from toft.core.days import month_day
from toft.core.errors import ErrorCategory, HandlerError, about
from toft.core.titles import TITLE_MAX
from toft.dispatch import Outcome, Request
from toft_schedule import clock
from toft_schedule.base import ScheduleChange
from toft_schedule.catalog import NotesRow
from toft_schedule.changes import ABOUT, found_on
from toft_schedule.entries import Entry
from toft_schedule.occurring import Occurrence, is_series, occurrence
from toft_schedule.params import NotesParams
from toft_schedule.telling import when_said

KIND = "meeting notes"  # a kind of documents (`docs.kinds`)
EXISTS = "DOCUMENT_EXISTS"


def title_of(title: str, day: date) -> str:
    """`Grants review, 24 Dec 2026`: a long title is cut, and its day never is."""
    said = f", {month_day(day)} {day.year}"
    room = TITLE_MAX - len(said)
    return (title if len(title) <= room else f"{title[: room - 1].rstrip()}…") + said


class Notes(ScheduleChange):
    """Make the meeting notes of an entry, or say which document has them.

    They are a document titled after the entry and its day, and linked to it. Of one that repeats,
    say which day: --on "24 Dec"."""

    name = "schedule.notes"
    params_cls = NotesParams
    history_keys = ("id", "document", "made", "day")

    def on_handle(self, request: Request[NotesParams]) -> Outcome:
        p, its, today = request.params, self.entries, clock.today()
        entry = its.to_change(p.entry, self.name)
        with about("on"):
            one = self.day(entry, p.on)
        day, report = one.span.first, {"id": entry.id, "day": str(one.span.first)}
        report["when"] = when_said(one.span, today)
        had = self.had(entry, one)
        if had is not None and (title := its.written([had]).get(had)) is not None:
            report |= {"document": had, "title": title, "made": False}
            return Outcome(report=report, artifacts=(entry.id,))
        warnings = [] if had is None else self.replaced(had)
        own = None if one.change is None else one.change.title
        title = title_of(own or entry.title, day)
        its.unsaid(title)
        document, made = self.document(title, entry)
        # before it is kept as that day's: after a kill between the two, the next call does both
        warnings += self.link(document["id"], entry)
        with its.to_write() as catalog, catalog.transaction():
            catalog.keep_notes(NotesRow(document=document["id"], entry=entry.id, day=str(one.key)))
        report |= {"document": document["id"], "title": document["title"], "made": made}
        return Outcome(
            report=report, warnings=tuple(warnings), artifacts=(entry.id, document["id"])
        )

    def day(self, entry: Entry, on: str | None) -> Occurrence:
        """The day of `entry` whose notes are meant."""
        here, today, row = clock.zone(), clock.today(), entry.whole
        if on is not None:
            return found_on(entry, on, here, today)
        if is_series(row, entry.days):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "ENTRY_REPEATS",
                "that entry repeats, and each day of it has notes of its own",
                f"Say which day: --on DAY. Its days: toft schedule show {entry.ref}",
            )
        own = next((day for day in entry.days if day.day == str(row.time.day)), None)
        return occurrence(row, row.time.day, here, None if own is None or own.gone else own)

    def had(self, entry: Entry, one: Occurrence) -> str | None:
        """The document that has that day's notes, there or not."""
        with self.entries.to_write() as catalog:
            kept = {row.day: row.document for row in catalog.notes([entry.id])}
        return kept.get(str(one.key))

    def replaced(self, document: str) -> list[Issue]:
        """What is to be said of notes that are in the trash; nothing of what is gone for good."""
        back = self.entries.where(document).get("restore")
        return [] if not back else [
            Issue(
                "NOTES_REPLACED",
                "the former notes of that day are in the trash, so these are new ones",
                f"To have those too: {back}",
                ErrorCategory.CONFLICT,
            )
        ]  # fmt: skip

    def document(self, title: str, entry: Entry) -> tuple[dict[str, str], bool]:
        """A document with this title for the notes: a new one, or one of that kind that is there
        and has no other day's: a call that was stopped had just made it, or its owner did."""
        new = {"title": title, "kind": KIND}
        made = self.context.dispatch("docs.new", check=False, **new)
        if not made.ok and made.errors[0].code == EXISTS:
            if (own := self.nobodys(title)) is not None:
                return {"id": own, "title": title}, False
            made = self.context.dispatch("docs.new", check=False, **new, numbered=True)
        made.raise_for_error()
        self.entries.unsaid(str(made.report["title"]))
        return {"id": str(made.report["id"]), "title": str(made.report["title"])}, True

    def nobodys(self, title: str) -> str | None:
        """The document of that title, when it has notes and they are of no day yet."""
        level = self.entries.level(False)
        found = self.context.dispatch(
            "artifacts.find", type="document", kind=KIND, name=title, exact=True, level=level
        )
        with self.entries.to_write() as catalog:
            for one in found.report["artifacts"]:
                if catalog.notes_in(one["id"]) is None:
                    return str(one["id"])
        return None

    def link(self, document: str, entry: Entry) -> list[Issue]:
        """Link the notes to the entry. They are there already, so what fails is a warning."""
        link = {"source": document, "type": ABOUT, "target": entry.id}
        linked = self.context.dispatch("artifacts.relink", check=False, add=[link])
        return [
            Issue(
                "NOT_LINKED",
                f"the notes are made, but not linked to the entry: {issue.message}",
                f"Link them: toft artifacts link {document} {ABOUT} {entry.id}",
                issue.category,
            )
            for issue in linked.errors
        ]


HANDLERS = (Notes,)
