"""A ticket run as a runtime runs it, given a ticket made by hand: the runtime trusts only
what the ticket says, binds its outside paths from what main found while planning (never
against a home of its own), and runs it once."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from unittest.mock import ANY

import pyarrow as pa
import pytest

from toft.contracts import Answer, Call, PlannedOutside, Status
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import MAX_NESTING, Params
from toft.core.scoped_paths import OutsidePath
from toft.dispatch import (
    FetchConfig,
    FetchHandler,
    Handler,
    HandlerContext,
    ModuleSpec,
    Outcome,
    Request,
)
from toft.dispatch._ticketrun import TicketRun
from toft.testing import clock_at

from .conftest import planned_outside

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


@dataclass(frozen=True, kw_only=True)
class StopParams(Params):
    escape: Literal["interrupt", "exit", "shutdown"] = field(
        metadata={
            "help": "What escapes: KeyboardInterrupt or SystemExit from the source's cleanup, "
            "or KeyboardInterrupt from the handler's shutdown."
        }
    )


class Stopping(FetchHandler):
    """Rows 0 to 3, one per batch; then what `escape` names escapes."""

    module = "stop"
    source_cls = StopParams
    interrupt_shutdown = False

    def batches(self, params: StopParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        try:
            for row in range(4):
                yield pa.RecordBatch.from_pydict({"id": [row]})
        finally:
            if params.escape == "shutdown":
                self.interrupt_shutdown = True
            else:
                raise KeyboardInterrupt if params.escape == "interrupt" else SystemExit(3)

    def on_shutdown(self) -> None:
        if self.interrupt_shutdown:
            raise KeyboardInterrupt


STOP = ModuleSpec("stop", FetchConfig, Stopping.verbs())


def _read(make_ticket, source: Path, *outside: PlannedOutside) -> TicketRun:
    return TicketRun(make_ticket("probe.read", {"source": str(source)}, outside=outside), (PROBE,))


def test_an_outside_path_is_bound_again_in_the_runtime(make_ticket, tmp_path):
    source = tmp_path / "in.csv"
    source.write_bytes(b"a,b")
    outcome = _read(make_ticket, source, planned_outside(source)).result().outcome
    assert outcome.status is Status.SUCCESS, outcome.errors
    assert dict(outcome.report) == {"text": "a,b"} and opened == [str(source)]


def test_an_outside_path_main_did_not_check_is_refused_in_the_runtime(make_ticket, create):
    """Main refuses another tenant's file before a call runs, and sends what it found of each
    path it checked. A ticket that carries a path without that (made by hand here) is refused
    where the job runs, before its handler does: a runtime has no TOFT_HOME to check it by."""
    home = create("acme", "beta")
    theirs = home / "tenants" / "beta" / "files" / "x.csv"
    theirs.parent.mkdir(parents=True, exist_ok=True)
    theirs.write_text("theirs", encoding="utf-8")
    outcome = _read(make_ticket, theirs).result().outcome
    assert outcome.status is Status.FAILED
    assert outcome.errors[0].code == "OUTSIDE_PATH_NOT_PLANNED" and str(theirs) not in str(outcome)
    assert opened == []


def test_a_file_swapped_in_after_planning_is_refused_in_the_runtime(make_ticket, tmp_path):
    source = tmp_path / "in.csv"
    source.write_text("mine", encoding="utf-8")
    planned = planned_outside(source)
    other = tmp_path / "other.csv"
    other.write_text("someone else's", encoding="utf-8")
    os.replace(other, source)  # the same name, another file
    outcome = _read(make_ticket, source, planned).result().outcome
    assert outcome.status is Status.FAILED
    assert outcome.errors[0].code == "PATH_OUTSIDE_GIVEN" and opened == []


def test_a_ticket_runs_once(make_ticket, tmp_path):
    source = tmp_path / "in.csv"
    source.write_text("x", encoding="utf-8")
    run = _read(make_ticket, source, planned_outside(source))
    assert run.result().outcome.ok
    with pytest.raises(HandlerError) as e:
        run.result()
    assert e.value.code == "TICKET_USED" and opened == [str(source)]


@dataclass(frozen=True, kw_only=True)
class HoldParams(Params):
    data: list[Any] = field(default_factory=list)


class Hold(Handler):
    """A runtime operation that takes any list."""

    name = "hold.take"
    module = "hold"
    params_cls = HoldParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        opened.append(self.name)
        return Outcome()


def test_a_ticket_with_a_value_nested_too_deep_is_refused_before_its_handler_runs(make_ticket):
    """Main refuses such a value before it plans a ticket, and a ticket of one too deep for
    JSON to read is INVALID_CONTRACT; one that JSON reads (made by hand here) is refused
    where the job runs as main refuses it, before anything walks it."""
    data: list[Any] = []
    for _ in range(MAX_NESTING):
        data = [data]
    hold = ModuleSpec("hold", ModuleConfig, (Hold,))
    outcome = TicketRun(make_ticket("hold.take", {"data": data}), (hold,)).result().outcome
    (e,) = outcome.errors
    assert outcome.status is Status.FAILED and e.code == "INVALID_PARAMS"
    assert e.message == f"HoldParams: `data`: lists or mappings nested deeper than {MAX_NESTING}"
    assert opened == []
    assert TicketRun(make_ticket("hold.take", {"data": data[0]}), (hold,)).result().outcome.ok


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


def test_a_child_s_run_is_recorded_by_toft_s_one_clock(make_ticket):
    """Its end too, which the Dispatcher leaves to the one that records it."""
    ticket = make_ticket("probe.calls", children=(Call("probe", "probe.lake", {}),))
    at = datetime(2031, 5, 6, 9, tzinfo=UTC)
    with clock_at(at):
        (run,) = TicketRun(ticket, (PROBE,)).result().child_runs
    assert run["started_at"] == run["finished_at"] == at.isoformat()


@pytest.mark.parametrize("grant", ["none", "answer"])
def test_a_main_operation_marked_child_in_runtime_runs_only_as_a_planned_child(make_ticket, grant):
    """An answer is no grant to run it: only a planned child is."""
    answers = () if grant == "none" else (Answer(Call("probe", "probe.lake", {}), {"ran": 1}),)
    ticket = make_ticket("probe.calls", answers=answers)
    outcome = TicketRun(ticket, (PROBE,)).result().outcome
    assert outcome.status is Status.FAILED and outcome.errors[0].code == "NOT_GRANTED"
    assert opened == []


@pytest.mark.parametrize(
    ("operation", "cursor"),
    [("stop.fetch_many", True), ("stop.fetch_all", False), ("probe.read", False),
     ("probe.keep", False), ("probe.nope", False)],
)  # fmt: skip
def test_a_ticket_run_says_whether_its_call_opens_a_cursor(make_ticket, operation, cursor):
    """Only a runtime operation that returns a cursor (fetch_many) opens one; a main-side
    operation, which runs as a stand-in here, or an unknown one opens none."""
    assert TicketRun(make_ticket(operation), (PROBE, STOP)).opens_cursor is cursor


@pytest.mark.parametrize(
    ("escape", "raised"),
    [("interrupt", KeyboardInterrupt), ("exit", SystemExit), ("shutdown", KeyboardInterrupt)],
)
def test_a_cursor_whose_cleanup_escapes_is_closed_once_with_its_rows_then_raises_it(
    make_ticket, escape, raised
):
    """Not an Exception, so neither the source's close nor the Dispatcher's catches it: the
    cursor is closed all the same, failed naming the type only, with its rows and batches;
    then it is raised (in main, Ctrl-C stays Ctrl-C), and a second close gives that same
    envelope."""
    run = TicketRun(make_ticket("stop.fetch_many", {"size": 1, "escape": escape}), (STOP,))
    run.batch()
    run.batch()
    with pytest.raises(raised):
        run.close()
    final = run.close()
    (error,) = final.outcome.errors
    assert error.code == "UNEXPECTED_ERROR" and raised.__name__ in error.message
    assert dict(final.outcome.metrics) == {"rows": 2, "batches": 2, "seconds": ANY}
    assert run.close() is final
