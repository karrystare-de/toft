"""`day.week_finish`: finish the review of a week. Refused while anything is left to decide; then it
is kept as a document (`toft_day.review_text`), and the week has its row (`toft_day.catalog`).

**It says that all is decided only when it is.** What is left is read as it finishes
(`toft_day.deciding`), whatever a page still shows. What can't be read refuses it, and so does a
read that says it left something out: a week is never finished with a part of it unknown.

**One review of a week.** One call at a time finishes a week of a level or takes that back
(`alone`), so of two windows the second finds the week finished. The document is made first and the
row after it. When the row is refused the document goes too. A call that is killed between them has
not finished the week, and leaves its document: the next try moves that to the trash and says so,
when it is certain that it is such a one (`toft_day.left_behind`), and never one with notes that
the new review hasn't.

**Both or neither**, also on the way back (`take_back`): the document goes to the trash and the row
goes, or, when somebody wrote in the document since, neither does. The notes are the draft again."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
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
from toft_day.closed import closed
from toft_day.deciding import Open, still_open
from toft_day.left_behind import FINISH, Rest, rests
from toft_day.review_text import Held, about, notes_of, text_of, title_of
from toft_day.week import done, failed, how_to_decide, written
from toft_day.weeks import WEEK_HELP, Week, week_named

WAIT_S = 10.0  # how long a call waits for another one that finishes a week of the level
KIND, NOTES = "review", "notes"  # the document's kind, and the param that is typed as a draft
NOT_DECIDED, STAYS_A_DRAFT = "WEEK_NOT_DECIDED", "NOTES_STAY_A_DRAFT"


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

    Refused while an open task has neither a day to come nor a time block of the schedule, or a
    capture is not sorted, with how many are left. A week is finished once; toft day undo RUN_ID
    takes it back within the hour."""

    name = FINISH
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
            text = text_of(self.begun(week), week, asked.day, notes, held)
            away = self.make_way(asked, week, notes)
            kept = self.keep(week, text, request.run_id, away)
        if draft["texts"] is not None and p.notes is None:
            # it is saved, so it is no draft any more; what was typed since then stays one
            _throw_away(self.context, week, draft["edit"])
        if p.notes is not None and _notes_in(draft) not in ("", p.notes):
            asked.warnings.append(_stays_a_draft(week, request.run_id))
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

    def begun(self, week: Week) -> str:
        """What a new review of the week begins with, by the level's template."""
        said = self.context.read("docs.template_show", template=KIND, title=title_of(week))
        return str(said.report["begins"])

    def make_way(self, asked: Asked, week: Week, notes: str) -> list[str]:
        """Have what earlier finishes of this week left in the trash, and say so: the documents that
        went. One whose notes are not all in `notes` stays, and that is said too. One with no text,
        or whose delete stopped halfway, is in nobody's way: `docs.new` goes on with it."""
        went = []
        for one in rests(asked):
            if not one.is_over or one.about != about(week):
                continue
            said = self.context.read("docs.show", check=False, doc=one.id)
            if not said.ok or not _is_as_made(said.report):
                continue
            if notes_of(said.report["text"]) not in notes:
                asked.warnings.append(_stays(one))
            elif self.context.dispatch("docs.delete", check=False, doc=one.id).ok:
                asked.warnings.append(_put_away(one))
                went.append(one.id)
        return went

    def keep(self, week: Week, text: str, run_id: str, away: Sequence[str]) -> Report:
        """The document with this text, and the week's row. When either is refused there is neither,
        and what went to the trash for it (`away`) is back."""
        made: Report | None = None
        try:
            made = dict(self.context.dispatch(
                "docs.new",
                title=title_of(week), kind=KIND, text=text, description=about(week), numbered=True,
            ).report)  # fmt: skip
            with DayCatalog.for_tenant(self.tenant) as catalog, catalog.transaction():
                catalog.finish_week(week.monday, made["id"], run_id, clock.now())
        except HandlerError:
            if made is not None:
                self.context.dispatch("docs.delete", check=False, doc=made["id"])
            for id_ in away:
                self.context.dispatch("docs.restore", check=False, doc=id_)
            raise
        return {"title": made["title"], "id": made["id"]}


def _held(asked: Asked, week: Week) -> Held:
    """What the week held, once nothing of it is left to decide."""
    try:
        left = still_open(asked, week)
        if left.to_decide:
            raise _not_decided(week, left)
        held = Held(
            done=_part(lambda: done(asked, week), {"tasks": [], "total": 0}),
            dropped=_part(lambda: closed(asked, week.monday, week.sunday, "dropped"), []),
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


def _is_as_made(document: Mapping[str, Any]) -> bool:
    """Whether nobody wrote in the document since it was made; what `docs.show` says of it."""
    return document["versions"] == 1 and not document["draft"]


def _put_away(one: Rest) -> Issue:
    return Issue(
        "REVIEW_PUT_AWAY",
        f"“{one.title}” is in the trash: a finish of this week that was cut short had left it, and "
        "its notes are in this review",
        f"Bring it back: toft docs restore {one.id}",
    )


def _stays(one: Rest) -> Issue:
    return Issue(
        "REVIEW_STAYS",
        f"“{one.title}” stays: a finish of this week that was cut short left it, with notes that "
        "this review doesn't have",
        f"Read it: toft docs show {one.id}. When it may go: toft docs delete {one.id}",
    )


def _draft(context: HandlerContext, week: Week) -> Mapping[str, Any]:
    """What is typed as the week's notes, and not saved."""
    return context.read("artifacts.typed", save=FINISH, of=week.name).report


def _notes_in(draft: Mapping[str, Any]) -> str:
    return str((draft["texts"] or {}).get(NOTES, ""))


def _stays_a_draft(week: Week, run_id: str) -> Issue:
    return Issue(
        STAYS_A_DRAFT,
        f"other notes are typed for week {week.name} in the console: they are not in this review, "
        "and stay a draft",
        f"To have those in it: toft day undo {run_id}, and finish the week without --notes",
    )


def _not_decided(week: Week, left: Open) -> HandlerError:
    many, why = left.to_decide, left.not_known
    said = (
        f"week {week.name} can't be finished: {many:,} open "
        f"{'entry is' if many == 1 else 'entries are'} neither planned nor dropped"
    )
    hint = f"{how_to_decide(left)} Which they are: toft day week --parts open"
    if why is not None:
        said += f", and {why.message}"
        hint += f". For the time blocks: {why.hint}" if why.hint else ""
    return HandlerError(ErrorCategory.CONFLICT, NOT_DECIDED, said, hint)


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
    the document since. When it fails, the week is finished as it was.

    The notes are typed first: a call that is killed before the week is open has lost none, and the
    week can still be undone; one that is killed after it has done all."""
    with alone(tenant):
        with DayCatalog.for_tenant(tenant) as catalog:
            row = catalog.week_by(run_id, clock.now())
        if row is None:
            return None
        id_, notes = row.document_id, ""
        state = context.read("docs.whereabouts", ids=[id_]).report["ids"][id_]["state"]
        if state != Where.GONE:
            document = context.read("docs.show", doc=id_).report
            if state == Where.THERE and not _is_as_made(document):
                raise _written_in(id_)
            notes = notes_of(document["text"])
        week = Week(date.fromisoformat(row.monday))
        typed = _type_again(context, week, notes)
        try:
            if state == Where.THERE:
                context.dispatch("docs.delete", doc=id_)
            with DayCatalog.for_tenant(tenant) as catalog, catalog.transaction():
                catalog.open_week(row.monday)
        except HandlerError as exc:
            if typed.edit is not None:
                _throw_away(context, week, typed.edit)
            if state == Where.THERE and not _is_back(context, id_):
                raise _half_undone(exc, id_) from exc
            raise
    warnings = () if typed.lacks is None else (_not_typed(id_, typed.lacks),)
    return {"week": week.name, "id": id_}, warnings


@dataclass(frozen=True, kw_only=True)
class Typed:
    """What came of typing the notes again. `edit`: the draft that this made, to throw it away by;
    None when it made none. `lacks`: why the draft hasn't all of them; None when it has."""

    edit: int | None = None
    lacks: str | None = None


def _type_again(context: HandlerContext, week: Week, notes: str) -> Typed:
    """Have the notes as the draft again, unless others are typed by now."""
    if not notes:
        return Typed()
    try:
        now = _draft(context, week)
        if now["texts"] is not None:
            is_same = _notes_in(now) == notes
            return Typed(lacks=None if is_same else "others are typed there by now")
        kept = context.dispatch(
            "artifacts.draft",
            save=FINISH, of=week.name, texts={NOTES: notes}, base=now["edit"],
        ).report  # fmt: skip
    except HandlerError as exc:
        return Typed(lacks=exc.message)
    if not kept["kept"]:
        return Typed(lacks="others are typed there by now")
    lacks = "they hold what looks like a password" if kept["left_out"] is not None else None
    return Typed(edit=kept["edit"], lacks=lacks)


def _throw_away(context: HandlerContext, week: Week, edit: int) -> None:
    """Throw the draft of the notes away, unless it was typed on since."""
    context.dispatch("artifacts.draft", check=False, save=FINISH, of=week.name, base=edit)


def _is_back(context: HandlerContext, id_: str) -> bool:
    """Bring the document back from the trash, when it is there: whether it is in none now."""
    context.dispatch("docs.restore", check=False, doc=id_)
    said = context.read("docs.whereabouts", check=False, ids=[id_])
    return said.ok and said.report["ids"][id_]["state"] == Where.THERE


def _half_undone(why: HandlerError, id_: str) -> HandlerError:
    said = f"the week is still finished, but its document is in the trash now: {why.message}"
    hint = f"Undo it again, or bring the document back: toft docs restore {id_}"
    return HandlerError(why.category, why.code, said, hint)


def _not_typed(id_: str, why: str) -> Issue:
    return Issue(
        "NOTES_NOT_TYPED",
        f"the review's notes are not all typed again: {why}",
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
