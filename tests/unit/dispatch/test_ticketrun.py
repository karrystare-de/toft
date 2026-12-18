"""A ticket run as a runtime runs it, given a ticket made by hand: the runtime trusts only
what the ticket says, binds its outside paths again, and runs it once."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from toft.contracts import Answer, Call, Status
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import OutsidePath
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.dispatch._ticketrun import TicketRun

opened: list[str] = []


@pytest.fixture(autouse=True)
def _reset():
    opened.clear()


@dataclass(frozen=True, kw_only=True)
class ReadParams(Params):
    source: OutsidePath = field(metadata={"help": "A file outside TOFT_HOME."})


class Read(Handler):
    """Read a file outside TOFT_HOME."""

    name = "probe.read"
    module = "probe"
    params_cls = ReadParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        opened.append(request.params.source.given)
        return Outcome(report={"text": request.params.source.read_text(encoding="utf-8")})


class Keep(Handler):
    """A main-side write."""

    name = "probe.keep"
    module = "probe"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - never in a runtime
        raise AssertionError("a main-side handler ran in a runtime")


class Lake(Handler):
    """Runs in main; a runtime may run it too, as a job's planned child (ADR 0004)."""

    name = "probe.lake"
    module = "probe"
    safety_tier = "S1"
    child_in_runtime = True

    def on_handle(self, request: Request) -> Outcome:
        opened.append(self.name)
        return Outcome(report={"ran": "here"})


class Calls(Handler):
    """A runtime operation that calls `probe.lake`."""

    name = "probe.calls"
    module = "probe"
    safety_tier = "S1"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=dict(self.context.dispatch("probe.lake").report))


PROBE = ModuleSpec("probe", ModuleConfig, (Read, Keep, Lake, Calls))


def test_an_outside_path_is_bound_again_in_the_runtime(make_ticket, tmp_path):
    source = tmp_path / "in.csv"
    source.write_bytes(b"a,b")
    run = TicketRun(make_ticket("probe.read", {"source": str(source)}), (PROBE,))
    outcome = run.result().outcome
    assert outcome.status is Status.SUCCESS, outcome.errors
    assert dict(outcome.report) == {"text": "a,b"} and opened == [str(source)]


def test_an_outside_path_in_another_tenants_folder_is_refused_in_the_runtime(make_ticket, create):
    """Main refuses such a path before a call runs; a ticket that carries one anyway (made
    by hand here) is refused again where the job runs, before its handler does."""
    home = create("acme", "beta")
    theirs = home / "tenants" / "beta" / "files" / "x.csv"
    theirs.parent.mkdir(parents=True, exist_ok=True)
    theirs.write_text("theirs", encoding="utf-8")
    run = TicketRun(make_ticket("probe.read", {"source": str(theirs)}), (PROBE,))
    outcome = run.result().outcome
    assert outcome.status is Status.FAILED
    assert outcome.errors[0].code == "OTHER_TENANT_PATH" and str(theirs) not in str(outcome)
    assert opened == []


def test_a_ticket_runs_once(make_ticket, tmp_path):
    source = tmp_path / "in.csv"
    source.write_text("x", encoding="utf-8")
    run = TicketRun(make_ticket("probe.read", {"source": str(source)}), (PROBE,))
    assert run.result().outcome.ok
    with pytest.raises(HandlerError) as e:
        run.result()
    assert e.value.code == "TICKET_USED" and opened == [str(source)]


@pytest.mark.parametrize("operation", ["probe.keep", "probe.nope", "other.op"])
def test_a_ticket_for_anything_but_a_runtime_operation_here_is_not_granted(make_ticket, operation):
    result = TicketRun(make_ticket(operation), (PROBE,)).result()
    (e,) = result.outcome.errors
    assert e.code == "NOT_GRANTED" and "plan()" in e.hint
    assert result.effects == () and result.child_runs == ()


def test_a_main_operation_marked_child_in_runtime_runs_here_as_a_planned_child(make_ticket):
    """Not a stand-in: the runtime runs it itself, as it runs a runtime operation's child."""
    child = Call("probe", "probe.lake", {})
    outcome = TicketRun(make_ticket("probe.calls", children=(child,)), (PROBE,)).result().outcome
    assert outcome.status is Status.SUCCESS, outcome.errors
    assert dict(outcome.report) == {"ran": "here"} and opened == ["probe.lake"]


@pytest.mark.parametrize("grant", ["none", "answer"])
def test_a_main_operation_marked_child_in_runtime_runs_only_as_a_planned_child(make_ticket, grant):
    """An answer is no grant to run it: only a planned child is."""
    answers = () if grant == "none" else (Answer(Call("probe", "probe.lake", {}), {"ran": 1}),)
    ticket = make_ticket("probe.calls", answers=answers)
    outcome = TicketRun(ticket, (PROBE,)).result().outcome
    assert outcome.status is Status.FAILED and outcome.errors[0].code == "NOT_GRANTED"
    assert opened == []
