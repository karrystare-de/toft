"""An operation planned in main that may turn out to be a job (`Handler.may_be_job`): its plan
says so (`Planner.as_job`), and the same dispatch, one run, then goes to the executor as a runtime
call does. A call that asks for no job runs in main as before."""

from __future__ import annotations

import signal
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError, Place
from toft.core.params import Params
from toft.core.tenant import RuntimeTenantContext
from toft.dispatch import (
    Dispatcher,
    Handler,
    HandlerContext,
    ModuleSpec,
    Outcome,
    Planner,
    Request,
)
from toft.dispatch.progress import write_progress
from toft.storage.handlers import TempDiscard
from toft.testing import inline_session


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = "a"


@dataclass(frozen=True, kw_only=True)
class TripParams(Params):
    name: str = "a"
    far: bool = False
    dry_run: bool = False


@dataclass(frozen=True, kw_only=True)
class EndParams(Params):
    run: str
    status: str
    name: str | None = None


def in_runtime(context: HandlerContext) -> bool:
    return isinstance(context.tenant, RuntimeTenantContext)


class _Port(Handler):
    module = "port"
    safety_tier = "S0"
    params_cls = NameParams
    done: ClassVar[list[tuple[str, Any]]] = []  # what ran, in order

    def on_handle(self, request: Request) -> Outcome:
        self.done.append((self.name, request.params))
        return Outcome(
            report={"seen": len(self.done), "in_runtime": in_runtime(self.context)},
        )


class Look(_Port):
    """A read main answers: it says something else each time it runs."""

    name = "port.look"


class Near(_Port):
    """A read in main."""

    name = "port.near"


class Far(_Port):
    """A read in a runtime."""

    name = "port.far"
    runs_in = "runtime"


class Keep(_Port):
    """A write."""

    name = "port.keep"
    safety_tier = "S1"


@dataclass(frozen=True, kw_only=True)
class MapParams(Params):
    told: Mapping[str, Any]


class Map(_Port):
    """A write whose param holds the owner's own keys."""

    name = "port.map"
    safety_tier = "S1"
    params_cls = MapParams


class Ended(_Port):
    """That a trip began, and how it ended."""

    name = "port.ended"
    params_cls = EndParams
    hidden = child_only = True

    def on_handle(self, request: Request) -> Outcome:
        self.done.append((self.name, (request.params, request.value)))
        return Outcome()


class Trip(Handler):
    """Look, read near or far, and keep. `act` is what its handler does after that."""

    name = "port.trip"
    module = "port"
    safety_tier = "S1"
    params_cls = TripParams
    planned_in_main = True
    may_be_job = True
    ends_with = "port.ended"
    act: ClassVar[Callable[[HandlerContext, Request], Any]]
    planned: ClassVar[Callable[[Planner], None] | None] = None

    @classmethod
    def plan(cls, params: TripParams, planner: Planner) -> None:
        planner.ask("port.look", name=params.name)
        planner.at_end(name=params.name)
        if params.far and planner.as_job():
            return
        planner.child("port.far" if params.far else "port.near", name=params.name)
        planner.defer("port.keep", name=params.name)
        if cls.planned is not None:
            cls.planned(planner)

    def on_handle(self, request: Request) -> Outcome:
        p, context = request.params, self.context
        looked = context.dispatch("port.look", name=p.name).report
        read = context.dispatch("port.far" if p.far else "port.near", name=p.name).report
        if not p.dry_run:
            context.dispatch("port.keep", name=p.name)
        made = type(self).act(context, request)
        return Outcome(
            report={
                "looked": looked["seen"],
                "read_in_runtime": read["in_runtime"],
                "in_runtime": in_runtime(context),
                "run": request.planned.run_id,
                "made": made,
            }
        )


class Tour(Handler):
    """A planned call that makes a trip."""

    name = "port.tour"
    module = "port"
    safety_tier = "S1"
    params_cls = NameParams
    planned_in_main = True

    @classmethod
    def plan(cls, params: NameParams, planner: Planner) -> None:
        planner.child("port.trip", name=params.name, far=True)

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("port.trip", name=request.params.name, far=True)
        return Outcome(report={"trip": dict(res.report), "trip_run": res.run_id})


PORT = ModuleSpec("port", ModuleConfig, (Look, Near, Far, Keep, Map, Ended, Trip, Tour))


@pytest.fixture
def s() -> Iterator[Any]:
    _Port.done.clear()
    Trip.planned = None
    Trip.act = staticmethod(lambda context, request: None)
    with inline_session(modules=(PORT,)) as session:
        yield session


def ran() -> list[str]:
    return [name for name, _ in _Port.done]


def told() -> list[tuple[str, str | None, Any]]:
    """What `port.ended` was told: the run's status, its param `name`, and its value."""
    given = [given for name, given in _Port.done if name == "port.ended"]
    return [(params.status, params.name, value) for params, value in given]


def refused(result: ExecutionResult, code: str) -> HandlerError:
    assert result.status is Status.FAILED and [e.code for e in result.errors] == [code], result
    return result.errors[0]


# -- where it runs --------------------------------------------------------------------------------


def test_a_call_whose_plan_says_so_runs_as_a_job_and_stays_one_run(s):
    res = s.dispatch("port.trip", far=True).raise_for_error()
    assert res.report["in_runtime"] and res.report["read_in_runtime"]
    assert res.report["run"] == res.run_id
    runs = s.dispatch("runs.list", operation="port.trip").raise_for_error().report["runs"]
    assert [run["run_id"] for run in runs] == [res.run_id]
    shown = s.dispatch("runs.show", run_id=res.run_id).raise_for_error().report
    assert "port.far" in {child["operation"] for child in shown["children"]}
    assert ran().count("port.keep") == 1  # what it deferred is applied, once, by main


def test_one_that_asks_for_no_job_runs_in_main_and_needs_no_runtime(s, monkeypatch):
    def execute(*args: Any) -> None:
        raise AssertionError("a call in main asked the executor")

    monkeypatch.setattr("toft.dispatch._inline.InlineExecutor.execute", execute)
    res = s.dispatch("port.trip").raise_for_error()
    assert not res.report["in_runtime"] and not res.report["read_in_runtime"]
    assert ran() == ["port.look", "port.ended", "port.near", "port.keep", "port.ended"]


def test_the_job_s_plan_and_the_job_go_by_what_the_first_plan_heard(s):
    """So a document that is saved again meanwhile is not read: `look` runs once, and says
    something else the next time."""
    res = s.dispatch("port.trip", far=True).raise_for_error()
    assert res.report["looked"] == 1 and ran().count("port.look") == 1


def test_the_job_s_plan_has_the_time_of_the_first(s, monkeypatch):
    """A name with `{date}` that the first plan gave is the one the job's plan grants."""
    times, plan = [], Trip.plan.__func__

    def timed(cls: type[Handler], params: TripParams, planner: Planner) -> None:
        times.append(planner.planned_at)
        plan(cls, params, planner)

    monkeypatch.setattr(Trip, "plan", classmethod(timed))
    Trip.act = staticmethod(lambda context, request: times.append(request.planned.at))
    s.dispatch("port.trip", far=True).raise_for_error()
    assert len(times) == 3 and len(set(times)) == 1


def test_its_job_may_make_no_call_its_plan_did_not_name(s):
    Trip.act = staticmethod(lambda context, request: context.dispatch("port.far", name="b"))
    refused(s.dispatch("port.trip", far=True), "NOT_GRANTED")


def test_a_job_s_plan_may_name_no_child_that_runs_in_main(s):
    Trip.planned = staticmethod(lambda planner: planner.child("port.near"))
    refused(s.dispatch("port.trip", far=True), "NOT_A_RUNTIME_OPERATION")
    s.dispatch("port.trip").raise_for_error()


def test_a_child_whose_plan_is_refused_says_so_in_a_job_and_never_runs(s, monkeypatch):
    """A plan may take a child's refusal for an answer. The job that makes the call all the same
    hears that refusal: NOT_GRANTED, of a question the child's plan never came to put, would say
    nothing of what is wrong."""

    def plan(cls: type[Handler], params: NameParams, planner: Planner) -> None:
        if params.name == "b":
            at = Place(3, 8, 5)
            raise HandlerError(
                ErrorCategory.NOT_FOUND, "NO_BOAT", "there is none", "Build one.", at=at
            )

    def planned(planner: Planner) -> None:
        with pytest.raises(HandlerError, match="NO_BOAT"):
            planner.child("port.far", name="b")

    monkeypatch.setattr(Far, "plan", classmethod(plan))
    Trip.planned = staticmethod(planned)
    Trip.act = staticmethod(lambda context, request: context.dispatch("port.far", name="b"))
    error = refused(s.dispatch("port.trip", far=True), "NO_BOAT")
    assert (error.category, error.message) == ("NOT_FOUND", "there is none")
    assert error.hint.startswith("Build one.") and error.at == Place(3, 8, 5)
    assert [given.name for name, given in _Port.done if name == "port.far"] == ["a"]


def test_a_planned_call_that_makes_it_has_it_run_as_a_job_of_its_own_run(s):
    res = s.dispatch("port.tour").raise_for_error()
    assert res.report["trip"]["in_runtime"]
    trip = s.dispatch("runs.show", run_id=res.report["trip_run"]).raise_for_error().report
    assert trip["parent_run_id"] == res.run_id


def test_where_nothing_runs_a_runtime_it_is_refused_and_its_end_is_written(tenant, store):
    _Port.done.clear()
    with Dispatcher(tenant, {}, store) as d:
        d.register(PORT)
        Trip.act, Trip.planned = staticmethod(lambda context, request: None), None
        error = refused(d.dispatch("port.trip", far=True), "NO_EXECUTOR")
        assert "port.trip" in error.message
        assert [status for status, _, _ in told()] == ["running", "failed"]


def test_explain_shows_the_job_it_would_be(s):
    def explained(**params: Any) -> dict[str, Any]:
        res = s.dispatch("runtimes.explain", operation="port.trip", params=params)
        return dict(res.raise_for_error().report)

    far = explained(far=True)
    assert (far["runs_in"], far["children"]) == ("runtime", ["port.far"])
    assert far["writes"] == ["port.ended", "port.keep"] and "features" in far
    near = explained()
    assert (near["runs_in"], near["children"]) == ("main", ["port.near"])
    assert ran() == ["port.look"] * 2


# -- how it ended ---------------------------------------------------------------------------------


def test_its_beginning_and_its_end_are_told_once_each(s):
    res = s.dispatch("port.trip", far=True, name="b").raise_for_error()
    began, ended = told()
    assert began == ("running", "b", None)
    assert ended[:2] == ("success", "b") and ended[2]["run_id"] == res.run_id
    assert ran().index("port.ended") < ran().index("port.far")
    assert ended[2]["report"]["in_runtime"]


def test_a_job_that_fails_is_told_of_with_its_error(s):
    def act(context: HandlerContext, request: Request) -> None:
        raise HandlerError(ErrorCategory.EXTERNAL, "SUNK", "it sank", "Build another.")

    Trip.act = staticmethod(act)
    refused(s.dispatch("port.trip", far=True), "SUNK")
    assert [status for status, _, _ in told()] == ["running", "failed"]
    assert told()[1][2]["errors"][0]["code"] == "SUNK"


def test_ctrl_c_waits_for_what_is_told_of_its_end_and_for_the_calls_that_makes(s, monkeypatch):
    """Broken off halfway, the end is written and what it makes of the run is not; history would
    have it cancelled, too."""
    kept = []

    def on_handle(self: Handler, request: Request) -> Outcome:
        if request.params.status != "running":
            signal.raise_signal(signal.SIGINT)
            self.context.dispatch("port.look")  # a press stops a call like it, anywhere else
            kept.append(request.params.status)
        return Outcome()

    monkeypatch.setattr(Ended, "on_handle", on_handle)
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("port.trip", far=True)
    assert kept == ["success"]
    (run,) = s.dispatch("runs.list", operation="port.trip").raise_for_error().report["runs"]
    assert run["status"] == "success"


def test_ctrl_c_after_the_job_is_done_still_tells_what_it_did(s, monkeypatch):
    """Its result is lost with the call, so what it wrote of its progress is all there is."""

    def act(context: HandlerContext, request: Request) -> None:
        write_progress(request, {"wrote": 1})

    def on_handle(self: Handler, request: Request) -> Outcome:
        signal.raise_signal(signal.SIGINT)
        return give_back(self, request)

    Trip.act = staticmethod(act)
    give_back = TempDiscard.on_handle
    with monkeypatch.context() as m:
        m.setattr(TempDiscard, "on_handle", on_handle)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("port.trip", far=True)
    assert told()[1:] == [("cancelled", "a", {"report": {"wrote": 1}})]


def test_what_a_job_reports_stands_before_what_its_progress_said(s):
    def act(context: HandlerContext, request: Request) -> str:
        write_progress(request, {"made": "half", "looked": "half"})
        return "all"

    Trip.act = staticmethod(act)
    res = s.dispatch("port.trip", far=True).raise_for_error()
    report = told()[1][2]["report"]
    assert (report["made"], report["looked"]) == ("all", res.report["looked"])


def test_a_planned_write_that_holds_a_secret_only_the_job_knew_is_made_and_kept_nowhere(s):
    """Main takes the name from its own plan. That the runtime scrubbed it says that it is one."""

    def act(context: HandlerContext, request: Request) -> None:
        context.mark_secret("late-7f")
        context.dispatch("port.keep", name="for late-7f")

    Trip.planned = staticmethod(lambda planner: planner.defer("port.keep", name="for late-7f"))
    Trip.act = staticmethod(act)
    res = s.dispatch("port.trip", far=True).raise_for_error()
    assert [p.name for name, p in _Port.done if name == "port.keep"] == ["a", "for late-7f"]
    children = s.dispatch("runs.show", run_id=res.run_id).raise_for_error().report["children"]
    kept = [
        s.dispatch("runs.show", run_id=child["run_id"]).raise_for_error().report["params"]["name"]
        for child in children
        if child["operation"] == "port.keep"
    ]
    assert sorted(kept) == ["<redacted>", "a"]


def test_a_planned_mapping_with_a_key_only_the_job_knew_is_a_secret_is_kept_nowhere(s):
    told = {"for late-7f": 1, "open": {"late-7f": 2}}

    def act(context: HandlerContext, request: Request) -> None:
        context.mark_secret("late-7f")
        context.dispatch("port.map", told=told)

    Trip.planned = staticmethod(lambda planner: planner.defer("port.map", told=told))
    Trip.act = staticmethod(act)
    res = s.dispatch("port.trip", far=True).raise_for_error()
    assert [dict(p.told) for name, p in _Port.done if name == "port.map"] == [told]
    children = s.dispatch("runs.show", run_id=res.run_id).raise_for_error().report["children"]
    (kept,) = [child for child in children if child["operation"] == "port.map"]
    params = s.dispatch("runs.show", run_id=kept["run_id"]).raise_for_error().report["params"]
    assert params == {"told": {"<redacted>": 1, "open": {"<redacted>": 2}}}


def test_a_dry_run_is_a_job_too_that_nothing_is_told_of(s):
    res = s.dispatch("port.trip", far=True, dry_run=True).raise_for_error()
    assert res.report["in_runtime"] and told() == [] and "port.keep" not in ran()


# -- what a module may declare --------------------------------------------------------------------


def test_only_a_call_that_main_plans_may_turn_out_to_be_a_job(tenant, store):
    bad = type("Bad", (Look,), {"name": "port.bad", "may_be_job": True})
    with Dispatcher(tenant, {}, store) as d, pytest.raises(HandlerError) as exc:
        d.register(ModuleSpec("port", ModuleConfig, (bad,)))
    assert exc.value.code == "INVALID_PLANNED_IN_MAIN" and "may_be_job" in str(exc.value.hint)


def test_one_that_never_said_it_may_be_a_job_is_none(s, monkeypatch):
    monkeypatch.setattr(Trip, "may_be_job", False)
    refused(s.dispatch("port.trip", far=True), "NOT_A_JOB")
