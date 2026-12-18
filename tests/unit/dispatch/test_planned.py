"""Inside a runtime every request carries how main planned the call (`request.planned`): the
plan's run id and time, never the runtime's own. In main there is no plan to carry."""

from __future__ import annotations

import dataclasses
from datetime import datetime, timedelta, timezone

from toft.contracts import Call, Status
from toft.core.config import ModuleConfig
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Planned, Request
from toft.dispatch._ticketrun import TicketRun


def _seen(request: Request) -> dict:
    planned = request.planned
    return {
        "run_id": request.run_id,
        "caller": request.caller,
        "planned": None if planned is None else [planned.run_id, planned.at.isoformat()],
    }


class Outer(Handler):
    """Report how it was planned, and how its child was."""

    name = "probe.outer"
    module = "probe"
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        inner = self.context.dispatch("probe.inner").report
        return Outcome(report={"outer": _seen(request), "inner": dict(inner)})


class Inner(Handler):
    """Report how it was planned."""

    name = "probe.inner"
    module = "probe"
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=_seen(request))


class Here(Handler):
    """Report how it was planned, in main."""

    name = "probe.here"
    module = "probe"
    safety_tier = "S0"
    needs_tenant = False

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=_seen(request))


PROBE = ModuleSpec("probe", ModuleConfig, (Outer, Inner, Here))
# main's local time, in a zone the runtime's clock is not in, just before midnight
PLANNED_AT = datetime(2026, 12, 18, 23, 59, 30, tzinfo=timezone(timedelta(hours=-7)))


def test_every_request_in_a_runtime_carries_the_plans_run_id_and_time(make_ticket):
    ticket = make_ticket(
        "probe.outer", children=(Call("probe", "probe.inner", {}),), caller="dataset"
    )
    ticket = dataclasses.replace(ticket, planned_at=PLANNED_AT)
    outcome = TicketRun(ticket, (PROBE,)).result().outcome
    assert outcome.status is Status.SUCCESS, outcome.errors
    planned = [ticket.run_id, "2026-12-18T23:59:30-07:00"]  # main's offset, never converted
    outer, inner = outcome.report["outer"], outcome.report["inner"]
    assert outer == {"run_id": ticket.run_id, "caller": "dataset", "planned": planned}
    assert inner["planned"] == planned and inner["caller"] == "probe"
    assert inner["run_id"] != ticket.run_id  # the child's own run, planned as the ticket's


def test_a_request_in_main_has_no_plan():
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(PROBE)
        assert d.dispatch("probe.here").report["planned"] is None


def test_planned_is_the_plans_run_and_time():
    assert Planned("R1", PLANNED_AT) == Planned(run_id="R1", at=PLANNED_AT)
