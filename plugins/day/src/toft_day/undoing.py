"""`day.undo`: take back what was said of failures (`day.seen`), a tick in the plan (`day.tick`) or
the finish of a week (`day.week_finish`), once, for an hour. `day.undoable` says which there are,
for the page of a run and for Ctrl+Z in the console."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_day import clock, finishing
from toft_day.base import DayHandler
from toft_day.catalog import DayCatalog
from toft_day.seeing import Seen
from toft_day.ticking import Tick, take_back


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that did it (`undo` in what it printed), or @last-run.",
            "positional": True,
            "complete": "run",
            "offers": "day_change",
        }
    )


class Undo(DayHandler):
    """Undo a `toft day seen`, a `toft day tick` or a `toft day week-finish`, for an hour.

    Those failures show again; or the line has its box back, and the task is as it was before; or
    the week is open again, its document is in the trash, and its notes are typed again."""

    name = "day.undo"
    params_cls = UndoParams
    history_keys = ("undone", "run_id", "week", "id")

    def on_handle(self, request: Request[UndoParams]) -> Outcome:
        run_id, now = request.params.run_id.strip().upper(), clock.now()
        catalog = DayCatalog.existing(self.tenant)
        if catalog is None:
            raise _no_change()
        with catalog:
            is_week = catalog.week_by(run_id, now) is not None
        if is_week:
            back = finishing.take_back(self.context, self.tenant, run_id)
            if back is None:  # another window took it back as this one waited
                raise _no_change()
            opened, warnings = back
            report = {"undone": finishing.FinishWeek.name, "run_id": run_id, **opened}
            return Outcome(report=report, warnings=warnings, artifacts=(opened["id"],))
        with catalog:
            if (tick := catalog.tick(run_id, now)) is not None:
                take_back(self.context, catalog, tick)
                with catalog.transaction():
                    catalog.drop_tick(run_id)
                touched = tuple(one for one in (tick.document_id, tick.task_id) if one)
                return Outcome(report={"undone": Tick.name, "run_id": run_id}, artifacts=touched)
            with catalog.transaction():
                change = catalog.change(run_id, now)
                if change is None:
                    raise _no_change()
                catalog.unsee(change)
        return Outcome(report={"undone": Seen.name, "run_id": run_id})


def _no_change() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no change to take back by that run here",
        "A toft day seen, toft day tick or toft day week-finish can be undone once, for an hour. "
        "Every run: toft runs list",
    )


class Undoable(DayHandler):
    """The changes that `day.undo` can still take back, the newest first (screens only)."""

    name = "day.undoable"
    params_cls = Params
    safety_tier = "S0"
    hidden = True
    reads_only = True
    recorded = False

    def on_handle(self, request: Request[Params]) -> Outcome:
        catalog, now = DayCatalog.existing(self.tenant), clock.now()
        if catalog is None:
            return Outcome(report={"changes": []})
        with catalog:
            changes = [
                *(_told(one.run_id, one.made_at, Seen.name, None) for one in catalog.changes(now)),
                *(
                    _told(one.run_id, one.made_at, Tick.name, one.task_id or one.document_id)
                    for one in catalog.ticks(now)
                ),
                *(
                    _told(
                        str(one.run_id), one.finished_at, finishing.FinishWeek.name, one.document_id
                    )
                    for one in catalog.weeks_to_undo(now)
                ),
            ]
        changes.sort(key=lambda one: str(one["run_id"]), reverse=True)  # ids are in time's order
        return Outcome(report={"changes": changes})


def _told(run_id: str, at: str, operation: str, artifact: str | None) -> dict[str, Any]:
    return {"run_id": run_id, "operation": operation, "artifact": artifact, "made_at": at}


HANDLERS = (Undo, Undoable)
