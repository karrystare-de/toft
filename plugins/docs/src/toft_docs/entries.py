"""An entry of the day's log: what just happened, with the time in front (`toft log "Called Anna"`).

It goes to the end of today's Log section, as a version of its own, and today's log is made when
there is none. As with the lines that are carried over (`toft_docs.carrying`), **nobody's text is
lost and nobody is asked**: what is typed in the log meanwhile stays, and a text that was made
before the entry came gets it too as it is written (`toft_docs.meanwhile`). `docs.undo` takes that
entry out again and no other, for an hour, while it is as it was put there.

The day and the time are of one moment, by this computer's clock: at midnight an entry has the day
that its time is of."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.ages import stamp
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange
from toft_docs.carrying import KEPT_FOR
from toft_docs.catalog import CarriedRow, Current, DocsCatalog, DocumentRow, VersionRow
from toft_docs.checklist import Put, put_entry
from toft_docs.daily import open_log
from toft_docs.params import invalid
from toft_docs.writing import checked_text, revise


@dataclass(frozen=True, kw_only=True)
class LineParams(Params):
    text: str = field(
        metadata={
            "help": 'What just happened, in double quotes: "Restarted the slot". The time is put '
            "in front. Of several lines, the others go under the first.",
            "positional": True,
            "unrecorded": True,
            "piped": True,
        }
    )


class DailyLine(DocsChange):
    """Add a line to the end of today's log, with the time in front; the log is made if need be."""

    name = "docs.daily_line"
    params_cls = LineParams
    history_keys = ("id", "day", "at", "made", "version")

    def change(self, request: Request[LineParams]) -> Outcome:
        documents, moment = self.documents, clock.now().astimezone()
        day, at = moment.date().isoformat(), f"{moment:%H:%M}"
        entry = checked_text(entry_of(request.params.text, at), self.settings.max_text_bytes)
        log = open_log(documents, day)
        with documents.to_write() as catalog:
            version, edit = write_in(
                catalog, log.id, entry, request.run_id, self.settings.max_text_bytes
            )
        found = documents.by_id(log.id)
        report = {
            "id": log.id,
            "title": "" if found is None else found.title,
            "day": day,
            "at": at,
            "added": True,  # the line; `made` is the log
            "made": log.made,
            "version": version.version,
            "edit": edit,
        }
        if request.caller is None:
            report["undo"] = request.run_id
        warnings = documents.tell(log.id)
        return Outcome(report=report, warnings=warnings, artifacts=(log.id,))


def entry_of(text: str, at: str) -> str:
    """The text as a point of a list, with the time in front. INVALID_PARAMS when it says
    nothing."""
    lines = [line.rstrip() for line in text.strip().splitlines()]
    if not lines:
        raise invalid(
            "`text` says nothing", 'Say what just happened: toft log "Restarted the slot"'
        )
    return "\n".join([f"- {at} {lines[0]}", *(f"  {line}" if line else "" for line in lines[1:])])


def write_in(
    catalog: DocsCatalog, id_: str, entry: str, run_id: str, most: int
) -> tuple[VersionRow, int]:
    """Put the entry into the document, and keep where it went; its version and edit then."""
    put, edit = Put("", 0, ""), 0

    def change(now: Current) -> str:
        nonlocal put
        put = put_entry(now.text, entry)
        return checked_text(put.text, most)

    def also(row: DocumentRow, is_new: bool) -> None:
        nonlocal edit
        edit, now = row.edit, clock.now()
        catalog.forget_carried(stamp(now - KEPT_FOR))
        catalog.keep_carried(
            CarriedRow(
                document_id=id_, edit=edit, run_id=run_id, undoes=None, version=row.latest,
                at=put.at, length=len(put.added), made_at=stamp(now),
            )
        )  # fmt: skip

    version = revise(catalog, id_, change, also)
    assert version is not None  # there is a text to write, always
    return version, edit


HANDLERS = (DailyLine,)
