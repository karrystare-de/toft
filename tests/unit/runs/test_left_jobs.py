"""A job that goes on though the call which started it is over, as its main was killed: a saved
query's load after its kernel was restarted."""

from __future__ import annotations

import pytest

from toft.contracts import ErrorCategory, ExecutionResult, Issue, Status
from toft.runs.catalog import RunCatalog, RunHistory, RunsConfig

from .conftest import err, ok, runs, show

LONG_AGO = "2020-01-01T00:00:00+00:00"
GONE = 2**30  # the pid of no process


def change(s, run_id: str, **columns) -> None:
    with RunCatalog.for_tenant(s.context) as cat, cat.transaction():
        sets = ", ".join(f"{name} = ?" for name in columns)
        cat.execute(f"UPDATE runs SET {sets} WHERE id = ?", (*columns.values(), run_id))


@pytest.fixture
def load(s, running_job) -> str:
    """The run of a call that waits for `running_job`, its own child."""
    run_id = s.dispatch("probe.ok").run_id
    change(s, run_id, status="running", finished_at=None, result_json=None)
    change(s, running_job.run_id, parent_run_id=run_id)
    return run_id


def ended(s, run_id: str, code: str) -> None:
    """Record that run `run_id` failed with `code`, as its main does."""
    error = Issue(code, "no", "Do this.", category=ErrorCategory.EXTERNAL)
    result = ExecutionResult(
        run_id=run_id, operation="probe.ok", status=Status.FAILED, errors=(error,)
    )
    RunHistory(s.context, RunsConfig()).finished(result)


def going(s, **params) -> list[str]:
    return [run["run_id"] for run in runs(s, status="running", **params)]


def counted(s, **params) -> int:
    counts = ok(s.dispatch("runs.counts", status="running", **params))["counts"]
    return next(one["runs"] for one in counts if one["filter"] == "total")


def failures(s) -> dict:
    return ok(s.read("runs.failures", since=LONG_AGO))


def test_it_is_listed_by_itself_once_its_call_is_over(s, running_job, load):
    """What to wait for before an update of toft, and what Today says that runs."""
    assert going(s) == [load] and counted(s) == 1  # its call waits for it, and is there
    change(s, load, pid=GONE)
    assert going(s) == [running_job.run_id] and counted(s) == 1
    assert sorted(going(s, all=True)) == [running_job.run_id] and counted(s, all=True) == 1
    listed = {run["run_id"]: run["status"] for run in runs(s)}
    assert listed == {running_job.run_id: "running", load: "interrupted"}
    module = running_job.operation.partition(".")[0]
    assert going(s, module=module) == [running_job.run_id] and counted(s, module=module) == 1
    for other in ({"module": "vault"}, {"operation": "vault.add"}):
        assert going(s, **other) == [] and counted(s, **other) == 0
    ok(s.dispatch("runs.cancel", run_id=running_job.run_id))
    assert going(s) == [] and counted(s) == 0
    assert running_job.run_id not in {run["run_id"] for run in runs(s)}  # a part, as any child


def test_its_call_is_no_failure_until_the_job_ended_and_then_says_how(s, running_job, load):
    change(s, load, pid=GONE)
    assert failures(s)["failures"] == [] and failures(s)["total"] == 0
    change(s, running_job.run_id, status="success", finished_at="2026-12-30T08:00:00+00:00")
    change(s, running_job.run_id, runtime="etl")
    (run,) = failures(s)["failures"]
    assert (run["run_id"], run["status"]) == (load, "interrupted")
    assert f"{running_job.operation}, success" in run["error"]
    assert f"toft runs show {running_job.run_id}" in run["error"]
    last = s.dispatch("probe.ok").run_id  # one that it started after that, and that died with it
    change(s, last, parent_run_id=load, runtime="etl", status="running", finished_at=None, pid=GONE)
    (run,) = failures(s)["failures"]
    assert "has ended" not in (run["error"] or "")


def test_its_call_is_no_failure_once_the_job_was_cancelled(s, running_job, load):
    """Somebody did that. Its call has nobody left who could end it, so it stays interrupted."""
    change(s, load, pid=GONE)
    change(s, running_job.run_id, runtime="etl")
    ok(s.dispatch("runs.cancel", run_id=running_job.run_id))
    assert show(s, load)["status"] == "interrupted"
    found = failures(s)
    assert (found["failures"], found["total"], found["left_out"]) == ([], 0, 0)
    last = s.dispatch("probe.ok").run_id  # it had gone on: an earlier cancel says nothing of that
    change(s, last, parent_run_id=load, runtime="etl")
    (run,) = failures(s)["failures"]
    assert run["run_id"] == load and "probe.ok, success" in run["error"]


def test_what_a_call_did_in_main_is_no_job_of_it(s):
    """The step of a pipeline, say: it says nothing of what was still to come."""
    call, step = (s.dispatch("probe.ok").run_id for _ in range(2))
    change(s, call, status="running", finished_at=None, result_json=None, pid=GONE)
    change(s, step, parent_run_id=call)
    (run,) = failures(s)["failures"]
    assert run["run_id"] == call and "has ended" not in (run["error"] or "")


def test_a_cancel_of_its_call_names_the_job(s, running_job, load):
    """It is the run that `runs list` shows."""
    for pid in (None, GONE):  # its call goes on, and is over
        if pid is not None:
            change(s, load, pid=pid)
        error = err(s.dispatch("runs.cancel", run_id=load))
        assert (error.code, error.category) == ("NOT_A_RUNNING_JOB", ErrorCategory.CONFLICT)
        assert running_job.operation in error.message
        assert error.hint == f"Cancel that one: toft runs cancel {running_job.run_id}"
    ok(s.dispatch("runs.cancel", run_id=running_job.run_id))
    assert running_job.run_id not in err(s.dispatch("runs.cancel", run_id=load)).hint


def test_a_cancel_of_a_call_names_no_part_of_it_that_is_no_job(s):
    """That one's own refusal would send back to the call."""
    call, part = (s.dispatch("probe.ok").run_id for _ in range(2))
    change(s, call, status="running", finished_at=None, result_json=None)
    change(s, part, status="running", finished_at=None, parent_run_id=call)
    error = err(s.dispatch("runs.cancel", run_id=call))
    assert error.code == "NOT_A_RUNNING_JOB" and part not in error.message + error.hint


@pytest.mark.parametrize(
    ("code", "ends"), [("JOB_CANCELLED", "cancelled"), ("RUNTIME_DIED", "failed")]
)
def test_its_call_is_cancelled_with_it(s, running_job, load, code, ends):
    """Somebody did that: it is nothing to look at in the morning."""
    change(s, running_job.run_id, runtime="etl")
    ended(s, load, code)
    shown = show(s, load)
    assert shown["status"] == ends
    assert shown["result"]["errors"][0]["code"] == code
    change(s, running_job.run_id, status=ends, finished_at="2026-12-30T08:00:00+00:00")
    # one that failed says itself why
    assert [run["error"] for run in failures(s)["failures"]] == ["no"] * (ends == "failed")


def test_a_job_whose_main_was_first_to_say_that_it_was_cancelled_keeps_what_the_cancel_says(
    s, running_job
):
    """Where it ran, that is: its main knows only that it was."""
    ended(s, running_job.run_id, "JOB_CANCELLED")
    ok(s.dispatch("runs.cancel", run_id=running_job.run_id))
    shown = show(s, running_job.run_id)
    assert shown["status"] == "cancelled" and shown["result"]["report"]["runtime"] == "etl"
