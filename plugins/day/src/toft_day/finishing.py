"""`day.week_finish`: finish the review of a week. Refused while anything is left to decide; then it
is kept as a document (`toft_day.review_text`), and the week has its row (`toft_day.catalog`).

**It says that all is decided only when it is.** What is left is read as it finishes
(`toft_day.deciding`), whatever a page still shows. What can't be read refuses it, and so does a
read that says it left something out: a week is never finished with a part of it unknown.

**One review of a week.** One call at a time finishes a week of a level or takes that back
(`alone`), so of two windows the second finds the week finished. The document is made first and the
row after it. A call that ends between them has not finished the week, and leaves a document that
nobody has written in: the next try moves that to the trash as it makes its own (`_left_behind`).

**Both or neither**, also on the way back (`take_back`): the document goes to the trash and the row
goes, or, when somebody wrote in the document since, neither does. The notes are the draft again."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from toft.contracts import Issue
from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import LockFolder
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext, Outcome, Request, Where
from toft_day import clock
from toft_day.asked import Asked, Report, local_time
from toft_day.base import DayHandler
from toft_day.catalog import DayCatalog, WeekRow
from toft_day.deciding import Open, still_open
from toft_day.finished import DOCUMENT
from toft_day.review_text import Held, about, notes_of, text_of, title_of
from toft_day.week import closed, done, failed, how_to_decide, written
from toft_day.weeks import WEEK_HELP, Week, week_named

WAIT_S = 10.0  # how long a call waits for another one that finishes a week of the level
KIND, NOTES = "note", "notes"  # the document's kind, and the param that is typed as a draft
NOT_DECIDED = "WEEK_NOT_DECIDED"


@contextmanager
def alone(tenant: TenantContext) -> Iterator[None]:
    """Nobody else finishes a week of this level, or takes that back, until the block ends:
    WEEK_BUSY when somebody still does after `WAIT_S`."""
    folder = LockFolder.of(tenant, "day", "weeks")
    try:
        held = locks.wait_for(folder.take_gate, wait_s=WAIT_S)
    except OSError as exc:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "WEEK_LOCK_FAILED",
            f"toft can't hold the week's lock in this level's temp folder ({type(exc).__name__})",
            "Make the disk and that folder writable, then try again. What toft finds wrong: toft "
            "doctor",
        ) from None
    if held is None:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "WEEK_BUSY",
            f"another window or terminal is finishing a week here (waited {WAIT_S:g} s)",
            "See whether it did: toft day week. Then try again.",
        )
    try:
        yield
    finally:
        locks.unlock(held)


@dataclass(frozen=True, kw_only=True)
class FinishParams(Params):
    week: str = field(default="this", metadata={"help": f"Which: {WEEK_HELP}", "positional": True})
    notes: str | None = field(
        default=None,
        metadata={
            "help": "Your notes, as Markdown; they stand first in the document. Without them, what "
            "is typed as notes in the console. '' for none.",
            "piped": True,
            "unrecorded": True,
        },
    )


class FinishWeek(DayHandler):
    """Finish the review of a week, and keep it as a document: your notes, and what the week held.

    Refused while an open task has no day to come or a capture is not sorted, with how many are
    left. A week is finished once; toft day undo RUN_ID takes it back within the hour."""

    name = "day.week_finish"
    params_cls = FinishParams
    history_keys = ("week", "id", "done", "dropped", "planned", "written", "failed")

    def on_handle(self, request: Request[FinishParams]) -> Outcome:
        p = request.params
        asked = Asked(context=self.context, at=clock.now(), wide=True, own=True)
        week = week_named(p.week, asked.day)
        with alone(self.tenant):
            with DayCatalog.for_tenant(self.tenant) as catalog:
                row = catalog.week(week.monday)
            if row is not None:
                raise _finished_already(week, row)
            held = _held(asked, week)
            draft = _draft(self.context, week)
            notes = _notes_in(draft) if p.notes is None else p.notes
            kept = self.keep(asked, week, text_of(week, asked.day, notes, held))
            with DayCatalog.for_tenant(self.tenant) as catalog, catalog.transaction():
                catalog.finish_week(week.monday, kept["id"], request.run_id, clock.now())
        if draft["texts"] is not None and p.notes is None:
            # it is saved, so it is no draft any more; what was typed since then stays one
            self.context.dispatch(
                "artifacts.draft", check=False, save=self.name, of=week.name, base=draft["edit"]
            )
        report: Report = {
            "week": week.name,
            "first": str(week.monday),
            "last": str(week.sunday),
            **kept,
            "done": held.done["total"],
            "dropped": len(held.dropped),
            "planned": len(held.planned) + held.later,
            "written": held.written["total"],
            "failed": held.failed["total"],
        }
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(report=report, warnings=tuple(asked.warnings), artifacts=(kept["id"],))

    def keep(self, asked: Asked, week: Week, text: str) -> Report:
        """The document with this text; one that a call cut short left goes to the trash."""
        for id_ in _left_behind(asked, week):
            self.context.dispatch("docs.delete", doc=id_)
        made = self.context.dispatch(
            "docs.new",
            title=title_of(week), kind=KIND, text=text, description=about(week), numbered=True,
        ).report  # fmt: skip
        return {"title": made["title"], "id": made["id"]}


def _held(asked: Asked, week: Week) -> Held:
    """What the week held, once nothing of it is left to decide."""
    try:
        left = still_open(asked)
        if left.to_decide:
            raise _not_decided(week, left)
        held = Held(
            done=_part(lambda: done(asked, week), {"tasks": [], "total": 0}),
            dropped=_part(lambda: closed(asked, week, "dropped"), []),
            planned=left.soon,
            later=len(left.planned) - len(left.soon),
            written=_part(lambda: written(asked, week), {"documents": [], "total": 0, "logs": []}),
            failed=_part(lambda: failed(asked, week), {"runs": [], "total": 0}),
        )
        if asked.left_out:  # its document would lack that for good
            one = asked.left_out[0]
            raise HandlerError(
                one.category or ErrorCategory.CONFLICT, one.code, one.message, one.hint
            )
        return held
    except HandlerError as exc:
        if exc.code == NOT_DECIDED:
            raise
        said = f"week {week.name} is not finished, as not all of it is known: {exc.message}"
        raise HandlerError(exc.category, exc.code, said, exc.hint) from exc


def _part[T](read: Callable[[], T], none: T) -> T:
    """`none` in a toft that has no such module, and so has none of what it holds."""
    try:
        return read()
    except HandlerError as exc:
        if exc.code == "UNKNOWN_OPERATION":
            return none
        raise


def _left_behind(asked: Asked, week: Week) -> list[str]:
    """The document of a finish of this week that ended before the week had its row, while nobody
    wrote in it. One that somebody did is theirs."""
    found = asked.read(
        "artifacts.find", type=DOCUMENT, name=title_of(week), level=asked.own_level, limit=100
    )["artifacts"]
    return [
        str(one["id"])
        for one in found
        if one["description"] == about(week) and _is_as_made(asked.context, one["id"])
    ]


def _is_as_made(context: HandlerContext, id_: str) -> bool:
    """Whether nobody wrote in the document since it was made."""
    said = context.read("docs.show", doc=id_).report
    return said["versions"] == 1 and not said["draft"]


def _draft(context: HandlerContext, week: Week) -> Mapping[str, Any]:
    """What is typed as the week's notes, and not saved."""
    return context.read("artifacts.typed", save=FinishWeek.name, of=week.name).report


def _notes_in(draft: Mapping[str, Any]) -> str:
    return str((draft["texts"] or {}).get(NOTES, ""))


def _not_decided(week: Week, left: Open) -> HandlerError:
    many = left.to_decide
    return HandlerError(
        ErrorCategory.CONFLICT,
        NOT_DECIDED,
        f"week {week.name} can't be finished: {many:,} open "
        f"{'entry is' if many == 1 else 'entries are'} neither planned nor dropped",
        f"{how_to_decide(left)} Which they are: toft day week --parts open",
    )


def _finished_already(week: Week, row: WeekRow) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "WEEK_FINISHED",
        f"week {week.name} was finished already ({local_time(row.finished_at)})",
        f"Its review: toft docs show {row.document_id}. What became of it: toft day week "
        f"{week.name}",
    )


# -- taking it back --------------------------------------------------------------------------------


def take_back(
    context: HandlerContext, tenant: TenantContext, run_id: str
) -> tuple[Report, tuple[Issue, ...]] | None:
    """Undo the finish that the run `run_id` was: the week is open again, its document is in the
    trash, and its notes are typed again, or a warning says where they are. None when that run
    finished no week, or too long ago. CHANGED_SINCE, before anything is, when somebody wrote in
    the document since."""
    with alone(tenant):
        with DayCatalog.for_tenant(tenant) as catalog:
            row = catalog.week_by(run_id, clock.now())
        if row is None:
            return None
        id_, notes = row.document_id, ""
        state = context.read("docs.whereabouts", id=id_).report["state"]
        if state != Where.GONE:
            if state == Where.THERE and not _is_as_made(context, id_):
                raise _written_in(id_)
            notes = notes_of(context.read("docs.show", doc=id_).report["text"])
        if state == Where.THERE:
            context.dispatch("docs.delete", doc=id_)
        try:
            with DayCatalog.for_tenant(tenant) as catalog, catalog.transaction():
                catalog.open_week(row.monday)
        except HandlerError:
            if state == Where.THERE:
                context.dispatch("docs.restore", check=False, doc=id_)
            raise
        week = Week(date.fromisoformat(row.monday))
        typed = not notes or _type_again(context, week, notes)
    return {"week": week.name, "id": id_}, () if typed else (_not_typed(id_),)


def _type_again(context: HandlerContext, week: Week, notes: str) -> bool:
    """Have the notes as the draft again, unless others are typed by now: whether the draft has all
    of them."""
    now = _draft(context, week)
    if now["texts"] is not None:
        return _notes_in(now) == notes
    kept = context.dispatch(
        "artifacts.draft", check=False,
        save=FinishWeek.name, of=week.name, texts={NOTES: notes}, base=now["edit"],
    )  # fmt: skip
    return kept.ok and bool(kept.report["kept"]) and kept.report["left_out"] is None


def _not_typed(id_: str) -> Issue:
    return Issue(
        "NOTES_NOT_TYPED",
        "the review's notes are not all typed again: others are typed there by now, or they hold "
        "what looks like a password",
        f"They are in its document, which is in the trash: toft docs show {id_}",
    )


def _written_in(id_: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CHANGED_SINCE",
        "it can't be undone any more: somebody wrote in the review's document since",
        "Undo takes back the document and the week together, so nothing was changed. When that "
        f"text may go: toft docs delete {id_}, and then undo this again.",
    )


HANDLERS = (FinishWeek,)
