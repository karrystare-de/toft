"""`runs.session_finished`: when the sessions module finishes a session that is gone, each run
it left `running` ends as `interrupted`, whatever process now has its pid. Only the sessions
module runs it, as a child call; it is never a run of its own."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request, RunStart
from toft.runs import MODULE as RUNS
from toft.runs.catalog import RunHistory, RunsConfig

OLD, OTHER = new_id(), new_id()
BROKEN = new_id()  # a run whose end can't be written
UNKNOWN = new_id()  # and one that `kept.closed` knows nothing of, and says so


@dataclass(frozen=True, kw_only=True)
class CallParams(Params):
    op: str = field(metadata={"help": "The operation."})
    args: dict[str, Any] = field(default_factory=dict, metadata={"help": "Its params."})


def caller(name: str) -> ModuleSpec:
    """A module `name` whose `call` child-dispatches an operation, so `caller` is real."""

    class Call(Handler):
        module = name
        params_cls = CallParams
        safety_tier = "S0"

        def on_handle(self, request: Request) -> Outcome:
            p = request.params
            res = self.context.dispatch(p.op, check=False, **p.args)
            return Outcome(res.status, res.report, res.warnings, res.errors)

    Call.name = f"{name}.call"
    return ModuleSpec(name, ModuleConfig, (Call,))


SESSIONS, PROBE = caller("sessions"), caller("probe")


ENDS: list[tuple[str, str]] = []  # what `kept.closed` was told, in order


@dataclass(frozen=True, kw_only=True)
class ClosedParams(Params):
    run: str = field(metadata={"help": "The run."})
    status: str = field(metadata={"help": "How it ended."})


class Closed(Handler):
    """Write down how a run of `kept.work` ended."""

    name = "kept.closed"
    module = "kept"
    params_cls = ClosedParams
    safety_tier = "S0"
    hidden = child_only = True

    def on_handle(self, request: Request) -> Outcome:
        p: ClosedParams = request.params
        ENDS.append((p.run, p.status))
        if p.run == BROKEN:
            raise HandlerError(ErrorCategory.EXTERNAL, "KEPT_BUSY", "no", "Try again.")
        return Outcome(warnings=(Issue("KEPT_NOTHING", p.run),) if p.run == UNKNOWN else ())


class Work(Handler):
    """A call that keeps a record of how it ended."""

    name = "kept.work"
    module = "kept"
    safety_tier = "S1"
    planned_in_main = True
    ends_with = "kept.closed"

    def on_handle(self, request: Request) -> Outcome:
        raise AssertionError("not run here")


KEPT = ModuleSpec("kept", ModuleConfig, (Work, Closed))


def started(
    history: RunHistory,
    session: str,
    parent: str | None = None,
    operation: str = "probe.call",
    **params: Any,
) -> str:
    """A run that started in `session` and never ended: its process stopped mid-call."""
    run_id = new_id()
    history.started(
        RunStart(
            run_id=run_id,
            operation=operation,
            module=operation.partition(".")[0],
            safety_tier="S0",
            caller=None if parent is None else "probe",
            parent_run_id=parent,
            tenant="acme",
            level="tenant",
            environment=None,
            session_id=session,
            params=params,
        )
    )
    return run_id


@pytest.fixture
def history(home) -> RunHistory:
    return RunHistory(TenantContext.at(home, "acme"), RunsConfig())


def dispatcher(home: Path, store: Any = None, **context: Any) -> Dispatcher:
    tenant = TenantContext.at(home, context.pop("tenant", "acme"), **context)
    d = Dispatcher(tenant, {}, store or NullRunStore())
    for spec in (RUNS, SESSIONS, PROBE, KEPT):
        d.register(spec)
    return d


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    with dispatcher(home) as d:
        yield d


def finished(d: Dispatcher, session: str, who: str = "sessions") -> ExecutionResult:
    return d.dispatch(f"{who}.call", op="runs.session_finished", args={"session": session})


def statuses(d: Dispatcher) -> dict[str, str]:
    listed = d.dispatch("runs.list", all=True).raise_for_error().report["runs"]
    return {r["run_id"]: r["status"] for r in listed}


def test_each_run_a_finished_session_left_running_is_interrupted(d, history):
    top = started(history, OLD)  # in this process: alive, so it shows as running
    child = started(history, OLD, parent=top)
    theirs = started(history, OTHER)
    assert set(statuses(d).values()) == {"running"}
    result = finished(d, OLD).raise_for_error()
    assert result.report == {"session": OLD, "interrupted": 2}
    shown = statuses(d)
    assert (shown[top], shown[child], shown[theirs]) == ("interrupted", "interrupted", "running")
    (line,) = [
        r for r in d.dispatch("runs.list").raise_for_error().report["runs"] if r["run_id"] == top
    ]
    assert line["duration"] is None
    shown = d.dispatch("runs.show", run_id=top).raise_for_error().report
    assert shown["status"] == "interrupted" and shown["finished_at"]
    assert finished(d, OLD).raise_for_error().report["interrupted"] == 0  # once


def test_an_interrupted_run_keeps_a_result_contract_like_any_run(d, history):
    top = started(history, OLD)
    finished(d, OLD).raise_for_error()
    stored = d.dispatch("runs.show", run_id=top).raise_for_error().report["result"]
    result = ExecutionResult.from_dict(stored)  # its schema version, as every run's
    assert (result.run_id, result.operation, result.status) == (top, "probe.call", Status.FAILED)
    (error,) = result.errors
    assert error.code == "INTERRUPTED" and OLD in error.message
    # it may have written: an append that is run again adds its rows twice
    assert error.hint.index("look at what it wrote") < error.hint.index("run it again")
    assert error.hint and "run it again" in error.hint.lower()


def test_a_run_that_ended_keeps_its_status(d, history, home):
    with dispatcher(home, history) as old:
        ended = old.dispatch("probe.call", op="runs.list").run_id
    finished(d, old.session_id).raise_for_error()
    assert statuses(d)[ended] == "success"


def test_an_operation_that_keeps_its_runs_ends_is_told_of_each_one_it_lost(d, history):
    """`Handler.ends_with`: main was killed, so nothing told it as the run ended."""
    ENDS.clear()
    kept = started(history, OLD, operation="kept.work")
    again = started(history, OLD, operation="kept.work")
    started(history, OLD)  # an operation that keeps nothing
    started(history, OLD, operation="gone.work")  # and one no plugin has now
    running = started(history, OLD, operation="kept.work")
    theirs = started(history, OTHER, operation="kept.work")
    args = {"session": OLD, "keep": [running]}
    done = d.dispatch("sessions.call", op="runs.session_finished", args=args).raise_for_error()
    assert done.report["interrupted"] == 4 and not done.warnings
    assert sorted(ENDS) == sorted([(kept, "interrupted"), (again, "interrupted")])
    assert theirs not in {run for run, _ in ENDS}
    finished(d, OLD).raise_for_error()
    assert [run for run, _ in ENDS] == [*[run for run, _ in ENDS[:2]], running]  # each once


def test_it_is_told_of_no_dry_run_and_what_it_warns_of_is_said(d, history, monkeypatch):
    """A dry run has no end to keep (`Planner.at_end`)."""
    ENDS.clear()
    started(history, OLD, operation="kept.work", dry_run=True)
    monkeypatch.setitem(
        globals(), "UNKNOWN", started(history, OLD, operation="kept.work", dry_run=False)
    )
    done = finished(d, OLD).raise_for_error()
    assert done.report["interrupted"] == 2 and ENDS == [(UNKNOWN, "interrupted")]
    assert [(w.code, w.message) for w in done.warnings] == [("KEPT_NOTHING", UNKNOWN)]


def test_an_end_that_can_not_be_written_is_said_and_stops_no_other(d, history, monkeypatch):
    ENDS.clear()
    monkeypatch.setitem(globals(), "BROKEN", started(history, OLD, operation="kept.work"))
    other = started(history, OLD, operation="kept.work")
    done = finished(d, OLD).raise_for_error()
    assert done.report["interrupted"] == 2
    assert {run for run, _ in ENDS} == {BROKEN, other}
    (warning,) = done.warnings
    assert warning.code == "END_NOT_RECORDED"
    assert "KEPT_BUSY" in warning.message and BROKEN in warning.message


def test_no_history_yet_is_nothing_to_end_and_makes_nothing(d, home):
    assert finished(d, OLD).raise_for_error().report["interrupted"] == 0
    assert not (home / "tenants" / "acme" / "catalogs" / "runs.sqlite").exists()


def test_only_the_sessions_module_runs_it(d, history):
    run = started(history, OLD)
    e = finished(d, OLD, who="probe").errors[0]
    assert e.code == "SESSIONS_MODULE_ONLY" and "probe" in e.message
    assert "toft sessions finish" in (e.hint or "")
    e = d.dispatch("runs.session_finished", session=OLD).errors[0]
    assert e.code == "CHILD_ONLY"
    refused = d.session_call("runs.session_finished", session=OLD).errors[0]
    assert refused.code == "CHILD_ONLY"  # not one the session runs for itself
    assert statuses(d)[run] == "running"


def test_it_is_hidden_child_only_s0_unrecorded_and_runs_in_an_archived_tenant(home, history):
    run = started(history, OLD)
    with dispatcher(home, history, archived=True) as d:
        info = {o.name: o for o in d.operations()}["runs.session_finished"]
        assert (info.hidden, info.child_only, info.safety_tier) == (True, True, "S0")
        result = finished(d, OLD)
        assert result.status is Status.SUCCESS
        recorded = d.dispatch("runs.list", all=True).raise_for_error().report["runs"]
    # the caller's run is recorded; the call it made is part of it, not a run of its own
    assert [r["operation"] for r in recorded if r["run_id"] != run] == ["sessions.call"]


def test_personal_read_from_a_tenant_session_ends_nothing(home):
    with dispatcher(home, tenant="personal", read_only=True) as d:
        e = finished(d, OLD).errors[0]
    assert e.code == "PERSONAL_READ_ONLY"
    assert not (home / "tenants" / "personal" / "catalogs" / "runs.sqlite").exists()
