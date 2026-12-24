"""Carrying lines of the last daily log over into today's (`toft_docs.offers`: which ones).

The picked lines go to the end of today's plan, as one new version of today's log. The earlier log
stays what it was that day: nothing in it is ticked, marked or taken away.

**Nobody's text is lost, and nobody is asked about it.** A page or an editor may have a text of
today's log that was made before the lines came. The lines are put into it too as it is written
(`toft_docs.meanwhile`), for a day, so it is not refused and they are not dropped. With an undo they
are taken out of it.

`docs.undo` takes the lines out again, for an hour: each that is still as it was put there. What was
typed since stays."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange
from toft_docs.catalog import CarriedRow, DocsCatalog, DocumentRow, VersionRow
from toft_docs.checklist import Put, picked, put_in, take_out
from toft_docs.daily import no_log_today
from toft_docs.meanwhile import lines_of
from toft_docs.offers import LINE, Offer, line_of, offer_for, seen_offer
from toft_docs.params import invalid
from toft_docs.writing import checked_text, revise

UNDO_FOR = timedelta(hours=1)  # as for the changes of tasks and artifacts
KEPT_FOR = timedelta(days=1)  # for a text made before: an editor may stay open all day
LIST = "List them: toft docs daily-carry --dry-run"


@dataclass(frozen=True, kw_only=True)
class CarryParams(Params):
    lines: tuple[int, ...] | None = field(
        default=None,
        metadata={
            "help": "The lines to carry over, by the numbers that --dry-run gives (default: all).",
            "positional": True,
        },
    )
    leave: bool = field(
        default=False, metadata={"help": "Carry none over, and have none offered again today."}
    )
    of: str | None = field(
        default=None,
        metadata={
            "help": "Which text the lines are numbered in, as `of` gives it: refused when that "
            "log was changed since."
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "List what would be carried over, and change nothing."}
    )

    def __post_init__(self) -> None:
        if self.leave and (self.lines is not None or self.dry_run):
            raise invalid("`leave` goes with neither `lines` nor `dry_run`", "Pass one of them.")
        if self.lines == ():
            raise invalid("no line is given", "Pick one or more, or pass --leave.")


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that carried the lines over: its whole id (`undo` in its report, or "
            "toft runs list).",
            "positional": True,
            "complete": "run",
        }
    )


class Carry(DocsChange):
    """Carry unticked checklist lines of your last daily log over into today's plan."""

    name = "docs.daily_carry"
    params_cls = CarryParams
    history_keys = ("id", "day", "from", "carried", "left", "version", "dry_run")
    tables = {"lines": LINE}

    def change(self, request: Request[CarryParams]) -> Outcome:
        p, documents, day = request.params, self.documents, clock.today().isoformat()
        with documents.to_write() as catalog:
            log = catalog.log_of(day)
            if log is None or log.trashed_at is not None:
                raise no_log_today(log)
            offer, unread = seen_offer(catalog, log) if p.leave else (offer_for(catalog, log), ())
            if p.of is not None and (offer is None or offer.key != p.of):
                raise offer_changed()
            if offer is None:
                if p.lines is not None:
                    raise not_offered("No line of it is left to carry over")
                if p.leave:
                    catalog.set_answered(log.document_id, True)
                return Outcome(report=nothing(log.document_id, day, p.dry_run), warnings=unread)
            chosen = [] if p.leave else chosen_of(offer, p.lines)
            report: dict[str, Any] = {
                "id": log.document_id,
                "day": day,
                "from": offer.day,
                "carried": len(chosen),
                "left": len(offer.lines) - len(chosen),
                "lines": [line_of(one) for one in offer.lines if one.line in chosen],
                "dry_run": p.dry_run,
            }
            if p.dry_run:
                return Outcome(report=report)
            if p.leave:
                catalog.set_answered(log.document_id, True)
                return Outcome(report=report, artifacts=(log.document_id,))
            most = self.settings.max_text_bytes
            version, edit = carry(
                catalog, log.document_id, picked(offer.source.text, chosen), request.run_id, most
            )
        report |= {"version": version.version, "edit": edit}
        if request.caller is None:
            report["undo"] = request.run_id
        warnings = documents.tell(log.document_id)
        return Outcome(report=report, warnings=warnings, artifacts=(log.document_id,))


def nothing(id_: str, day: str, dry_run: bool) -> dict[str, Any]:
    return {
        "id": id_,
        "day": day,
        "from": None,
        "carried": 0,
        "left": 0,
        "lines": [],
        "dry_run": dry_run,
        "note": "nothing to carry over: the last log has no unticked line that today's hasn't",
    }


def not_offered(which: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "LINE_NOT_OFFERED",
        "the last daily log has no unticked line with that number",
        f"{which}. {LIST}",
    )


def offer_changed() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "OFFER_CHANGED",
        "the lines to carry over were changed since they were listed, so none was carried over",
        LIST,
    )


def chosen_of(offer: Offer, lines: tuple[int, ...] | None) -> set[int]:
    offered = {one.line for one in offer.lines}
    if lines is None:
        return offered
    if not offered.issuperset(lines):
        raise not_offered(f"It is the log of {offer.day}")
    return set(lines)


def carry(
    catalog: DocsCatalog, id_: str, chunks: list[str], run_id: str, most: int
) -> tuple[VersionRow, int]:
    """Put the lines into the document, and keep where they went; its version and edit then."""
    put, edit = Put("", 0, ""), 0

    def change(text: str) -> str:
        nonlocal put
        put = put_in(text, chunks)
        return checked_text(put.text, most)

    def also(row: DocumentRow, is_new: bool) -> None:
        nonlocal edit
        edit, now = row.edit, clock.now()
        catalog.forget_carried(stamp(now - KEPT_FOR))
        if is_new:
            catalog.keep_carried(
                CarriedRow(
                    document_id=id_, edit=edit, run_id=run_id, undoes=None, version=row.latest,
                    at=put.at, length=len(put.added), made_at=stamp(now),
                )
            )  # fmt: skip
        catalog.set_answered(id_, True)

    return revise(catalog, id_, change, also), edit


class Undo(DocsChange):
    """Take lines that were carried over into a daily log out of it again, within the hour."""

    name = "docs.undo"
    params_cls = UndoParams
    history_keys = ("undone", "run_id", "id", "removed", "stay", "version")

    def change(self, request: Request[UndoParams]) -> Outcome:
        documents, run_id = self.documents, request.params.run_id.strip().upper()
        with documents.to_write() as catalog:
            row = catalog.carried_by(run_id)
            if row is None or row.made_at <= stamp(clock.now() - UNDO_FOR):
                raise no_change()
            removed, stay, version, edit = take_back(catalog, row, request.run_id)
        report: dict[str, Any] = {
            "undone": Carry.name,
            "run_id": run_id,
            "id": row.document_id,
            "removed": removed,
            "stay": stay,
            "version": version.version,
            "edit": edit,
        }
        if stay:
            report["note"] = f"{stay} of the lines stay: they were changed since"
        warnings = documents.tell(row.document_id)
        return Outcome(report=report, warnings=warnings, artifacts=(row.document_id,))


def take_back(
    catalog: DocsCatalog, row: CarriedRow, run_id: str
) -> tuple[int, int, VersionRow, int]:
    """Take the lines out of the document again; how many went, how many stay, and its version and
    edit then."""
    lines, removed, stay, edit = lines_of(catalog, row), 0, 0, 0

    def change(text: str) -> str:
        nonlocal removed, stay
        out, removed, stay = take_out(text, row.at, lines)
        if not removed:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "CHANGED_SINCE",
                "it can't be undone any more: the lines were changed since, or are gone",
                f"Change the log as you want it now: toft docs edit {row.document_id}",
            )
        return out

    def also(now: DocumentRow, is_new: bool) -> None:
        nonlocal edit
        edit = now.edit
        catalog.keep_carried(
            CarriedRow(
                document_id=row.document_id, edit=now.edit, run_id=run_id, undoes=row.run_id,
                version=row.version, at=row.at, length=row.length, made_at=stamp(clock.now()),
            )
        )  # fmt: skip
        catalog.set_answered(row.document_id, False)

    version = revise(catalog, row.document_id, change, also)
    return removed, stay, version, edit


def no_change() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no lines to take back by that run here",
        "What docs daily-carry did can be undone once, for an hour. An earlier text of a document "
        "comes back with toft docs save DOC --from-version N.",
    )


HANDLERS = (Carry, Undo)
