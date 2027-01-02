"""When the owner looked at the day (`day.visit`), and that they have seen failures (`day.seen`).

**What nobody saw is never taken for seen.** `day.seen` takes the runs that stood on the page as it
was pressed, so one that failed meanwhile, or that a long list had not shown yet, stays. A visit is
of the moment that the list was read, not of when the page says so, and only a page that is looked
at says it: the console says when.

**One that was seen goes**, from the list and from every count of it, however new it is; run history
keeps it.

**After more than three days away**, the failures go back to the last visit, and stay so until each
that ended before the last three days was seen: only then is what lies behind those days done with.
When none did, or each of them ran well since and is not shown, the next visit lets go of it: there
is nothing to say "Seen" to."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.ages import parse_moment, stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import AskedBy, Params
from toft.core.personal import from_tenant
from toft.dispatch import HandlerContext, Outcome, Request
from toft_day import clock
from toft_day.asked import local_time
from toft_day.base import DayHandler
from toft_day.catalog import DayCatalog, Window, window

FAILED_RUN = "failed_run"  # what the ids of the failures that show complete as
RUNS_HELP = "The failed runs you have seen, each by its whole id, as toft today lists them."
OFFERED = 50  # failures that a question or Tab names
NAMED = 5  # ids that one message names


@dataclass(frozen=True, kw_only=True)
class SeenParams(Params):
    runs: list[str] = field(
        default_factory=list,
        metadata={
            "help": RUNS_HELP,
            "positional": True,
            "complete": FAILED_RUN,
            "ask": True,
            "asked_by": AskedBy("day.unseen", ()),  # nothing, when no failure shows
        },
    )
    back_to: str | None = field(
        default=None,
        metadata={"help": "Take also those that only a page shows that stayed open (day.show)."},
    )


class Seen(DayHandler):
    """Say that you have seen these failures, so they go from Today.

    A terminal lists them to pick from. Run history keeps them: toft runs list --status failed."""

    name = "day.seen"
    params_cls = SeenParams
    history_keys = ("seen", "since", "left")

    def on_handle(self, request: Request[SeenParams]) -> Outcome:
        now = clock.now()
        ids = list(dict.fromkeys(one.strip().upper() for one in request.params.runs))
        seen = self.window(now)
        shows = seen.reaching(request.params.back_to)
        if not ids:
            return self.of_none(seen)
        runs = self.ended(shows, ids)
        failed = {run_id for run_id, _ in runs}
        others = self.others([one for one in ids if one not in failed])
        if not runs:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "FAILURE_NOT_FOUND",
                "; ".join(one.message for one in others),
                " ".join(one.hint or "" for one in others),
            )
        with DayCatalog.for_tenant(self.tenant) as catalog:
            with catalog.transaction():
                catalog.see(request.run_id, runs, now)
                seen, has_looked = catalog.window(now), catalog.looked() is not None
            # who never opened the console has no time away: a look kept here would begin one
            if has_looked and not unseen(self.context, seen):
                # nothing that ended before the last three days is unseen, so they go from here
                with catalog.transaction():
                    catalog.look(seen.early, None)
                    seen = catalog.window(now)
        left = unseen(self.context, seen, older=False)
        report: dict[str, Any] = {"seen": len(runs), "left": left, "since": seen.since}
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(report=report, warnings=others)

    def of_none(self, seen: Window) -> Outcome:
        """The answer to one that names no run: right when none failed, and else refused."""
        if unseen(self.context, seen, older=False):
            raise HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", _NO_RUN, _SHOWN)
        since = seen.back_to or seen.since
        hint = f"Nothing failed since {local_time(since)} that is left to look at."
        report = {"seen": 0, "left": 0, "since": seen.since}
        return Outcome(report={**report, "hint": f"{hint} Every run: toft runs list"})

    def others(self, ids: Sequence[str]) -> tuple[Issue, ...]:
        """What to say of these runs, none of which is a failure that shows: that they are none, or
        that this level has no such run, as it may be another level's, which keeps its own."""
        here, there = [], []
        for one in ids:
            found = self.context.read("runs.show", check=False, run_id=one) if one else None
            (there if found is None or not found.ok else here).append(one)
        said = []
        if here:
            are = "is" if len(here) == 1 else "are"
            what = f"{_named(here)} {are} not among the failures that show"
            said.append(Issue("FAILURE_NOT_FOUND", what, _SHOWN))
        if there:
            are = "is no run" if len(there) == 1 else "are no runs"
            what = f"{_named(there)} {are} of this level"
            hint = _ELSEWHERE if from_tenant(self.tenant) else _IN_A_TENANT
            said.append(Issue("FAILURE_NOT_FOUND", what, hint))
        return tuple(said)

    def ended(self, seen: Window, ids: Sequence[str]) -> list[tuple[str, str]]:
        """Which of these runs are failures that show, or ran well since, each with when it ended:
        a page may have one of those still, or show them."""
        asks = {**seen.asks(), "but": [], "ids": list(ids), "limit": max(len(ids), 1)}
        said = self.context.read("runs.failures", **asks).report
        found = said["failures"] + said["mended_runs"]
        return [(one["run_id"], one["ended_at"] or one["started_at"]) for one in found]


_NO_RUN = "no run is named, and some failed"
_SHOWN = "See them, with their whole ids: toft today failures."
_ELSEWHERE = (
    "One of Personal's is seen there, and one of another tenant in that: "
    "toft --tenant personal day seen RUN_ID."
)
_IN_A_TENANT = "A tenant's is seen in that tenant: toft --tenant NAME day seen RUN_ID."


def _named(ids: Sequence[str]) -> str:
    more = f" and {len(ids) - NAMED} more" if len(ids) > NAMED else ""
    return ", ".join(one or "an empty id" for one in ids[:NAMED]) + more


@dataclass(frozen=True, kw_only=True)
class UnseenParams(Params):
    pass


class Unseen(DayHandler):
    """List the failures that show, each with what it is, for a question that asks for some.

    When none shows, nothing is asked."""

    name = "day.unseen"
    params_cls = UnseenParams
    safety_tier = "S0"
    hidden = True
    recorded = False
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        catalog = DayCatalog.existing(self.tenant)  # a Tab press makes none
        now = clock.now()
        if catalog is None:
            seen = window(None, (), now)
        else:
            with catalog:
                seen = catalog.window(now)
        said = self.context.read("runs.failures", **seen.asks(), limit=OFFERED)
        failures = [
            {
                "run_id": one["run_id"],
                "what": " ".join(filter(None, (one["operation"], one["about"]))),
            }
            for one in said.report["failures"]
        ]
        asks = {"help": RUNS_HELP, "required": True} if failures else None
        return Outcome(report={"failures": failures, "asks": {"runs": asks}})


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
        with DayCatalog.for_tenant(self.tenant) as catalog:
            seen = catalog.window(now)
            is_over = seen.back_to is not None and unseen(self.context, seen, check=False) == 0
            with catalog.transaction():
                is_same = catalog.window(now) == seen  # nobody took a "Seen" back meanwhile
                catalog.look(
                    stamp(at), None if is_over and is_same else catalog.window(now).back_to
                )
        return Outcome(report={"kept": True})


def unseen(
    context: HandlerContext, seen: Window, *, older: bool = True, check: bool = True
) -> int | None:
    """How many failures show, those alone that ended before the last three days when `older`; None
    when it isn't known."""
    asks = {**seen.asks(), "limit": 1} | ({"until": seen.early} if older else {})
    said = context.read("runs.failures", check=check, **asks)
    return int(said.report["total"]) if said.ok else None


HANDLERS = (Seen, Unseen, Visit)
