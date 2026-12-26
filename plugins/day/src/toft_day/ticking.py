"""`day.tick`: tick a line of the day's plan, and mark the task that it is about done, as one act
with one undo.

**A tick closes the task that was meant, or none.** Which one a line closes is one rule
(`toft_day.plan`), for the page that says it beside the line and for the tick itself: the one task
that the line links to, while it is to do and the level's own. The page sends what it said
(`closes`), and the line as it was (`key`), so a plan or a task that changed since ticks nothing.

**Both or neither**, also on the way back: what the undo needs is kept before anything is ticked;
then the line is ticked, and has its box back when the task can't be closed; an undo asks for both
before it takes back the first."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import HandlerContext, Outcome, Request
from toft_day import clock
from toft_day.asked import Asked, Report
from toft_day.base import DayHandler
from toft_day.catalog import DayCatalog, TickRow
from toft_day.plan import CLOSED, KEY, About, Plan, closes, words

GONE = "CHANGE_NOT_FOUND"


@dataclass(frozen=True, kw_only=True)
class TickParams(Params):
    line: int = field(
        metadata={"help": "The line, by its number as toft today gives it.", "positional": True}
    )
    day: str = field(
        default="today",
        metadata={"help": "Of the log of which day: today (default), yesterday or 2026-12-11."},
    )
    key: str | None = field(
        default=None,
        metadata={
            "help": "What the line was as it was listed, as toft today gives it: the line that is "
            "that now is ticked, wherever it stands, and none when no line is.",
            "positional": True,
        },
    )
    closes: str | None = field(
        default=None,
        metadata={
            "help": "The task you expect it to mark done, by its id, or an empty text for none: "
            "refused when it is another."
        },
    )


class Tick(DayHandler):
    """Tick a line of today's plan, and mark the task that it links to done.

    Give the line and its key as toft today lists them: a number alone is the line that has it by
    now. What it prints says which line and which task that was.

    One undo takes both back: toft day undo RUN_ID. A line that links to no task, or to more than
    one, is ticked alone."""

    name = "day.tick"
    params_cls = TickParams
    history_keys = ("id", "day", "line", "already", "task", "next_due")

    def on_handle(self, request: Request[TickParams]) -> Outcome:
        p = request.params
        asked = Asked(context=self.context, at=clock.now(), wide=True)
        log, line = self.line(asked, p)
        about = self.about(asked, line, date.fromisoformat(log["day"]))
        # a line that is ticked already may still have its task to close: that was meant too
        task = closes({**line, "ticked": False}, about)
        if p.closes is not None and task != (p.closes or None):
            if p.closes not in about.closed:
                raise _task_changed()
            task = None  # it is done by now, as was meant: the next of its title is not
        with self.kept(request.run_id, log["id"], task) as catalog:
            ticked = self.context.dispatch(
                "docs.daily_tick", line=line["line"], day=p.day, key=line["key"]
            )
            line_run = None if ticked.report["already"] else ticked.run_id
            report: Report = {
                "id": ticked.report["id"], "day": ticked.report["day"],
                "line": ticked.report["line"], "text": words(line), "task": task,
                "title": next((one["title"] for one in about.tasks if one["id"] == task), None),
                "next_due": None, "subtasks_open": 0, "already": False,
            }  # fmt: skip
            task_run = None
            if task is not None:
                done = self.close(task, line_run)
                task_run = done.run_id
                (its,) = done.report["tasks"]
                report |= {"next_due": its["next_due"], "subtasks_open": its["subtasks_open"]}
                asked.warnings.extend(done.warnings)
            if line_run is None and task_run is None:
                _forget(catalog, request.run_id)
                return Outcome(report=report | {"already": True})
            self.did(catalog, request.run_id, line_run, task_run)
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(
            report=report,
            warnings=(*ticked.warnings, *asked.warnings),
            artifacts=tuple(one for one in (report["id"], task) if one),
        )

    @contextmanager
    def kept(self, run_id: str, document_id: str, task_id: str | None) -> Iterator[DayCatalog]:
        """The catalog, with what this tick is about to do kept in it for its undo: before
        anything is ticked, as what can't be taken back isn't done. A tick that fails is
        forgotten."""
        is_kept = False
        try:
            with DayCatalog.for_tenant(self.tenant) as catalog:
                with catalog.transaction():
                    catalog.keep_tick(run_id, clock.now(), document_id, task_id)
                is_kept = True
                try:
                    yield catalog
                except BaseException:
                    _forget(catalog, run_id)
                    raise
        except HandlerError as exc:
            if is_kept:
                raise
            raise _nothing_ticked(exc) from exc

    def did(
        self, catalog: DayCatalog, run_id: str, line_run: str | None, task_run: str | None
    ) -> None:
        """Keep which runs did it. When that can't be, they are taken back now, as they can't be
        later."""
        try:
            with catalog.transaction():
                catalog.tick_did(run_id, line_run=line_run, task_run=task_run)
        except HandlerError as exc:
            both = (("work.undo", task_run), ("docs.undo", line_run))
            back = [
                self.context.dispatch(of, check=False, run_id=run).ok for of, run in both if run
            ]
            if all(back):
                raise _nothing_ticked(exc) from exc
            said = f"it was ticked, and not all of it could be taken back: {exc.message}"
            raise HandlerError(exc.category, exc.code, said, exc.hint) from exc

    def line(self, asked: Asked, p: TickParams) -> tuple[Report, Mapping[str, Any]]:
        """The log, and its line as it is now: the one with the number, or the one that is what
        it was."""
        if p.key is not None and len(p.key) < KEY:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`key` has fewer than {KEY} characters, so it may be any line's",
                "Give it as it is listed beside the line: toft today log",
            )
        read = asked.read("docs.daily_lines", day=p.day)
        plan = read["plan"]
        same = [one for one in plan if p.key is None or one["key"].startswith(p.key)]
        found = next((one for one in same if one["line"] == p.line), None)
        if found is None and p.key is not None and len(same) == 1:
            (found,) = same
        if found is not None and found["ticked"] is not None:
            return read, found
        if p.key is not None:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "LINE_CHANGED",
                "the line was changed since it was listed, or is gone, so nothing was ticked",
                "Look at the plan as it is now, and tick the line there: toft today log",
            )
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "LINE_NOT_FOUND",
            f"line {p.line} is no line of the day's plan with a box to tick",
            "See the plan with its numbers: toft today log. A line further down in the log, or "
            f"another list's: toft docs daily-tick {p.line}",
        )

    def about(self, asked: Asked, line: Mapping[str, Any], day: date) -> About:
        """What the line is about now. When that can't be read, nothing is ticked: it would not be
        known what a tick closes."""
        plan = Plan.read([line], day, asked.at, asked.read)
        assert plan is not None  # `read` raises
        return plan.about(line)

    def close(self, task: str, line_run: str | None) -> Any:
        """Mark the task done. When it can't be, the line has its box back, or it is told that
        the line stays ticked: somebody wrote in it meanwhile."""
        try:
            return self.context.dispatch("work.set_status", status="done", tasks=[task])
        except HandlerError as exc:
            is_back = line_run is None or (
                self.context.dispatch("docs.undo", check=False, run_id=line_run).ok
            )
            said = (
                "nothing was ticked" if is_back else "the line is ticked, and its task is not done"
            )
            raise HandlerError(exc.category, exc.code, f"{said}: {exc.message}", exc.hint) from exc


def _forget(catalog: DayCatalog, run_id: str) -> None:
    """One that did nothing has nothing to take back; what is left of it is told as none."""
    with suppress(HandlerError), catalog.transaction():
        catalog.drop_tick(run_id)


def _nothing_ticked(exc: HandlerError) -> HandlerError:
    return HandlerError(exc.category, exc.code, f"nothing was ticked: {exc.message}", exc.hint)


def _task_changed() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TASK_CHANGED",
        "what the line is about was changed since it was listed, so nothing was ticked",
        "Look at the plan as it is now, and tick the line there: toft today log",
    )


# -- taking it back --------------------------------------------------------------------------------


def take_back(context: HandlerContext, catalog: DayCatalog, kept: TickRow) -> None:
    """Undo a tick: both halves, or CHANGED_SINCE before anything is. One half that was taken back
    by itself is as it was already."""
    task_run = kept.task_run
    if task_run is not None:
        said = context.read("work.undo_refused", run_ids=[task_run]).report["refused"]
        if said and not _is_open(context, kept):
            why = str(said[0]["why"])
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "CHANGED_SINCE",
                why if why.startswith(AGAIN) else f"{AGAIN}{why}",
                "Undo takes back the line and the task together, so nothing was changed. See the "
                f"task: toft work show {kept.task_id}",
            )
        if said:
            task_run = None
    if kept.line_run is not None:
        back = context.dispatch("docs.undo", check=False, run_id=kept.line_run)
        if not back.ok and back.errors[0].code != GONE:
            back.raise_for_error()
        with catalog.transaction():
            catalog.line_is_back(kept.run_id)
    if task_run is not None:
        try:
            context.dispatch("work.undo", run_id=task_run)
        except HandlerError as exc:
            raise HandlerError(
                exc.category,
                "UNDONE_IN_PART",
                f"the line has its box back, and the task is still done: {exc.message}",
                f"{exc.hint or ''} The rest: toft day undo {kept.run_id}".strip(),
            ) from exc


AGAIN = "it can't be undone any more: "


def _is_open(context: HandlerContext, kept: TickRow) -> bool:
    """Whether the task is to do again: its half was taken back by itself."""
    found = context.read("work.list", ids=[kept.task_id], status="all").report["tasks"]
    return bool(found) and found[0]["status"] not in CLOSED


HANDLERS = (Tick,)
