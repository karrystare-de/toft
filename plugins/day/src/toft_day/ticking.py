"""`day.tick`: tick a line of the day's plan, and mark the task that it is about done, as one act
with one undo.

**A tick closes the task that was meant, or none.** Which one a line closes is one rule (`closes`),
for the page that says it beside the line and for the tick itself: the one task that the line links
to, while it is to do and the level's own. The page sends what it said (`closes`), and the line as
it was (`key`), so a plan or a task that changed since ticks nothing.

**Both or neither**, also on the way back: the line is ticked first, and has its box back when the
task can't be closed; an undo asks for both before it takes back the first."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import HandlerContext, Outcome, Request
from toft_day import clock
from toft_day.asked import Asked, Report
from toft_day.base import DayHandler
from toft_day.catalog import DayCatalog, TickRow

CLOSED = ("done", "dropped")
GONE = "CHANGE_NOT_FOUND"


def linked(line: Mapping[str, Any]) -> list[str]:
    """The tasks that all of a line of the plan links to, also behind what is shown of it, by their
    ids."""
    return [one["id"] for one in line["links"] if one["type"] == "task"]


def closes(line: Mapping[str, Any], tasks: Sequence[Mapping[str, Any]] | None) -> str | None:
    """The task that a tick of `line` marks done: none of a line that links to several, or that
    says more than is known of it here."""
    if tasks is None or line["more"] or line["ticked"] or len(linked(line)) != 1 or not tasks:
        return None
    (task,) = tasks
    return None if task["status"] in CLOSED or task["read_only"] else str(task["id"])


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
            "help": "What the line was as it was listed: refused when no line is that any more."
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

    One undo takes both back: toft day undo RUN_ID. A line that links to no task, or to more than
    one, is ticked alone."""

    name = "day.tick"
    params_cls = TickParams
    history_keys = ("id", "day", "line", "already", "task", "next_due")

    def on_handle(self, request: Request[TickParams]) -> Outcome:
        p = request.params
        asked = Asked(context=self.context, at=clock.now(), wide=True)
        line = self.line(asked, p)
        tasks = self.tasks(asked, linked(line))
        # a line that is ticked already may still have its task to close: that was meant too
        task = closes({**line, "ticked": False}, tasks)
        closed = [one["id"] for one in tasks if one["status"] in CLOSED]
        is_done = task is None and p.closes in closed  # by now, as was meant
        if p.closes is not None and task != (p.closes or None) and not is_done:
            raise _task_changed()
        ticked = self.context.dispatch(
            "docs.daily_tick", line=line["line"], day=p.day, key=line["key"]
        )
        line_run = None if ticked.report["already"] else ticked.run_id
        report: Report = {
            "id": ticked.report["id"], "day": ticked.report["day"], "line": ticked.report["line"],
            "task": task, "next_due": None, "subtasks_open": 0, "already": False,
        }  # fmt: skip
        task_run = None
        if task is not None:
            done = self.close(task, line_run)
            task_run = done.run_id
            (its,) = done.report["tasks"]
            report |= {"next_due": its["next_due"], "subtasks_open": its["subtasks_open"]}
            asked.warnings.extend(done.warnings)
        if line_run is None and task_run is None:
            return Outcome(report=report | {"already": True})
        with DayCatalog.for_tenant(self.tenant) as catalog, catalog.transaction():
            catalog.keep_tick(
                request.run_id, clock.now(), report["id"], line_run=line_run, task_run=task_run,
                task_id=task,
            )  # fmt: skip
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(
            report=report,
            warnings=(*ticked.warnings, *asked.warnings),
            artifacts=tuple(one for one in (report["id"], task) if one),
        )

    def line(self, asked: Asked, p: TickParams) -> Mapping[str, Any]:
        """The line as it is now: the one with the number, or the one that is what it was."""
        plan = asked.read("docs.daily_lines", day=p.day)["plan"]
        same = [one for one in plan if p.key is None or one["key"] == p.key]
        found = next((one for one in same if one["line"] == p.line), None)
        if found is None and p.key is not None and len(same) == 1:
            (found,) = same
        if found is not None and found["ticked"] is not None:
            return found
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

    def tasks(self, asked: Asked, ids: Sequence[str]) -> list[Mapping[str, Any]]:
        """What each is now. When that can't be read, nothing is ticked: it would not be known
        what a tick closes."""
        if not ids:
            return []
        found = asked.read("work.list", ids=list(ids), status="all", limit=len(ids))["tasks"]
        return list(found)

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
