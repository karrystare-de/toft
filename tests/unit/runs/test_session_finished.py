"""`runs.session_finished`: when the sessions module finishes a session that is gone, each run
it left `running` ends as `interrupted`, whatever process now has its pid. Only the sessions
module runs it, as a child call; it is never a run of its own. `runs.job_unbegun` does the same
for the run of one job, which never began, for the runtimes module."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request, RunStart
from toft.runs import MODULE as RUNS
from toft.runs.catalog import RunHistory, RunsConfig

OLD, OTHER = new_id(), new_id()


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


SESSIONS, PROBE, RUNTIMES = caller("sessions"), caller("probe"), caller("runtimes")


def started(history: RunHistory, session: str, parent: str | None = None) -> str:
    """A run that started in `session` and never ended: its process stopped mid-call."""
    run_id = new_id()
    history.started(
        RunStart(
            run_id=run_id,
            operation="probe.call",
            module="probe",
            safety_tier="S0",
            caller=None if parent is None else "probe",
            parent_run_id=parent,
            tenant="acme",
            level="tenant",
            environment=None,
            session_id=session,
            params={},
        )
    )
    return run_id


@pytest.fixture
def history(home) -> RunHistory:
    return RunHistory(TenantContext.at(home, "acme"), RunsConfig())


def dispatcher(home: Path, store: Any = None, **context: Any) -> Dispatcher:
    tenant = TenantContext.at(home, context.pop("tenant", "acme"), **context)
    d = Dispatcher(tenant, {}, store or NullRunStore())
    for spec in (RUNS, SESSIONS, PROBE, RUNTIMES):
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


# -- a job that never began ---------------------------------------------------------------------


def unbegun(d: Dispatcher, run: str, who: str = "runtimes") -> ExecutionResult:
    return d.dispatch(f"{who}.call", op="runs.job_unbegun", args={"run_id": run})


def test_the_run_of_a_job_that_never_began_is_interrupted_and_says_nothing_ran(d, history):
    run, other = started(history, OLD), started(history, OLD)
    assert unbegun(d, run).raise_for_error().report == {"run_id": run, "ended": True}
    assert unbegun(d, run).raise_for_error().report["ended"] is False  # once
    assert (statuses(d)[run], statuses(d)[other]) == ("interrupted", "running")
    stored = d.dispatch("runs.show", run_id=run).raise_for_error().report["result"]
    (error,) = ExecutionResult.from_dict(stored).errors
    assert error.code == "INTERRUPTED" and "never began" in error.message
    assert stored["operation"] == "probe.call"  # as its run says
    assert "Nothing of it ran" in (error.hint or "")


def test_a_job_s_run_that_ended_stays_as_it_is(d, history, home):
    with dispatcher(home, history) as old:
        ended = old.dispatch("probe.call", op="runs.list").run_id
    assert unbegun(d, str(ended)).raise_for_error().report["ended"] is False
    assert statuses(d)[str(ended)] == "success"


def test_only_the_runtimes_module_ends_a_job_that_never_began(d, history, home):
    run = started(history, OLD)
    e = unbegun(d, run, who="probe").errors[0]
    assert e.code == "NOT_FOR_CALLER" and "toft sessions list" in (e.hint or "")
    assert d.dispatch("runs.job_unbegun", run_id=run).errors[0].code == "CHILD_ONLY"
    assert statuses(d)[run] == "running"


def test_a_job_that_never_began_makes_no_history(d, home):
    assert unbegun(d, new_id()).raise_for_error().report["ended"] is False
    assert not (home / "tenants" / "acme" / "catalogs" / "runs.sqlite").exists()


def test_a_personal_read_s_job_has_its_run_in_the_session_s_tenant(history, home):
    """A tenant session reads personal, and its next call may be such a read: it finishes the
    jobs left in its own tenant all the same, whose runs are kept there."""
    acme = TenantContext.at(home, "acme")
    run = started(history, OLD)
    with dispatcher(home, history, tenant="personal", read_only=True, temp_home=acme) as d:
        worker = {"run_id": run, "pid": 0, "process_started": "a start"}
        running = d.dispatch("runtimes.call", op="runs.job_running", args=worker)
        assert running.raise_for_error().report["running"] is True
        assert unbegun(d, run).raise_for_error().report["ended"] is True
    with dispatcher(home) as own:
        shown = own.dispatch("runs.show", run_id=run).raise_for_error().report
    assert shown["status"] == "interrupted" and shown["finished_at"]
    assert not (home / "tenants" / "personal" / "catalogs" / "runs.sqlite").exists()


def test_personal_read_from_a_tenant_session_ends_nothing(home):
    with dispatcher(home, tenant="personal", read_only=True) as d:
        e = finished(d, OLD).errors[0]
    assert e.code == "PERSONAL_READ_ONLY"
    assert not (home / "tenants" / "personal" / "catalogs" / "runs.sqlite").exists()
