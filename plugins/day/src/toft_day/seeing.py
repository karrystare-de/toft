"""When the owner looked at the day (`day.visit`), and that they have seen failures (`day.seen`).

**What nobody saw is never taken for seen.** `day.seen` takes the runs that stood on the page as it
was pressed, so one that failed meanwhile, or that a long list had not shown yet, stays. A visit is
of the moment that the list was read, not of when the page says so, and only a page that is looked
at says it: the console says when.

**After more than three days away**, the failures go back to the last visit, and stay so until each
that ended before the last three days was seen: only then is what lies behind those days done
with."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from toft.core.ages import parse_moment, stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request
from toft_day import clock
from toft_day.catalog import ChangeRow, DayCatalog, Window


class DayHandler(Handler):
    module = "day"
    safety_tier = "S1"

    @property
    def tenant(self) -> TenantContext:
        return cast(TenantContext, self.context.tenant)  # every operation here needs one

    def window(self, now: datetime) -> Window:
        with DayCatalog.for_tenant(self.tenant) as catalog:
            return catalog.window(now)

    def ended(self, seen: Window, ids: Sequence[str]) -> list[tuple[str, str]]:
        """Which of these runs are failures that show, each with when it ended."""
        found = self.context.read(
            "runs.failures", since=seen.since, ids=list(ids), limit=max(len(ids), 1)
        ).report["failures"]
        return [(one["run_id"], one["ended_at"] or one["started_at"]) for one in found]


@dataclass(frozen=True, kw_only=True)
class SeenParams(Params):
    runs: list[str] = field(
        metadata={
            "help": "The failed runs you have seen, each by its whole id, as toft today lists "
            "them.",
            "positional": True,
            "complete": "run",
        }
    )


class Seen(DayHandler):
    """Say that you have seen these failures, so those from before the last three days go.

    What failed in the last three days shows in any case."""

    name = "day.seen"
    params_cls = SeenParams
    history_keys = ("seen", "since", "left")

    def on_handle(self, request: Request[SeenParams]) -> Outcome:
        now = clock.now()
        ids = list(dict.fromkeys(one.strip().upper() for one in request.params.runs))
        seen = self.window(now)
        runs = self.ended(seen, ids)
        if not runs:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "FAILURE_NOT_FOUND",
                "none of those runs is among the failures that show",
                "See them, with their ids: toft today --parts failures",
            )
        with DayCatalog.for_tenant(self.tenant) as catalog:
            with catalog.transaction():
                catalog.see(request.run_id, runs, now)
                seen = catalog.window(now)
            left = self.context.read(
                "runs.failures", since=seen.since, until=seen.early, but=list(seen.but), limit=1
            ).report["total"]
            if not left:
                # nothing that ended before the last three days is unseen, so they go from here
                with catalog.transaction():
                    catalog.look(seen.early, None)
                    seen = catalog.window(now)
        report: dict[str, Any] = {"seen": len(runs), "left": left, "since": seen.since}
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(report=report)


@dataclass(frozen=True, kw_only=True)
class VisitParams(Params):
    at: str = field(metadata={"help": "When the failures that show were read, a UTC timestamp."})


class Visit(DayHandler):
    """Keep when the owner looked at the day (screens only).

    `at` is when the failures that they saw were read. It is no run of theirs, and an archived
    tenant keeps nothing of it."""

    name = "day.visit"
    params_cls = VisitParams
    safety_tier = "S0"
    hidden = True
    recorded = False

    def on_handle(self, request: Request[VisitParams]) -> Outcome:
        now = clock.now()
        at = min(parse_moment(request.params.at, "at"), now)
        if self.tenant.archived or self.tenant.read_only:
            return Outcome(report={"kept": False})
        with DayCatalog.for_tenant(self.tenant) as catalog, catalog.transaction():
            catalog.look(stamp(at), catalog.window(now).back_to)
        return Outcome(report={"kept": True})


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that said it (`undo` in what toft day seen printed), or @last-run.",
            "positional": True,
            "complete": "run",
        }
    )


class Undo(DayHandler):
    """Undo a `toft day seen`, for an hour: those failures show again."""

    name = "day.undo"
    params_cls = UndoParams
    history_keys = ("undone", "run_id")

    def on_handle(self, request: Request[UndoParams]) -> Outcome:
        run_id = request.params.run_id.strip().upper()
        catalog = DayCatalog.existing(self.tenant)
        if catalog is None:
            raise _no_change()
        with catalog, catalog.transaction():
            change = catalog.change(run_id, clock.now())
            if change is None:
                raise _no_change()
            catalog.unsee(change)
        return Outcome(report={"undone": Seen.name, "run_id": run_id})


def _no_change() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no change to take back by that run here",
        "A toft day seen can be undone once, for an hour. Every run: toft runs list",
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
        catalog = DayCatalog.existing(self.tenant)
        if catalog is None:
            return Outcome(report={"changes": []})
        with catalog:
            return Outcome(report={"changes": [_told(one) for one in catalog.changes(clock.now())]})


def _told(change: ChangeRow) -> dict[str, Any]:
    return {
        "run_id": change.run_id,
        "operation": Seen.name,
        "artifact": None,
        "made_at": change.made_at,
    }


HANDLERS = (Seen, Visit, Undo, Undoable)
