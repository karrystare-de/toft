"""`toft runs cancel RUN_ID` (`runs.cancel`): it stops a running job from any session, records
its run `cancelled` (keeping where it ran) and refuses a run that is no running job. The job
here is what a runtime call leaves in the catalogs: its run, its grant record, and a worker
that stops when it is told to (it watches for the stop file, as toft's worker does)."""

from __future__ import annotations

from pathlib import Path

import pytest

from toft.contracts import ErrorCategory, ExecutionResult, Status
from toft.core.ids import new_id
from toft.core.processes import Liveness, liveness
from toft.core.tenant import TenantContext
from toft.dispatch.jobs import LOG_FILE
from toft.dispatch.progress import write_said
from toft.dispatch.runlog import RunLog
from toft.dispatch.writes import WRITES_FILE, LakeWrite
from toft.runs.catalog import RunHistory, RunsConfig
from toft.sessions import jobs
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog

from .conftest import err, ok, show


def a_job(home: Path, job: JobRecord) -> JobRecord:
    with SessionsCatalog.for_tenant(TenantContext.at(home, "acme")) as catalog:
        now = catalog.job(job.ticket_id)
    assert now is not None
    return now


def test_cancel_stops_a_running_job_and_records_its_run_cancelled(home, s, running_job):
    report = ok(s.dispatch("runs.cancel", run_id=running_job.run_id))
    assert (report["run_id"], report["status"]) == (running_job.run_id, "cancelled")
    assert report["ticket_id"] == running_job.ticket_id
    assert report["stopped"] is True  # it stopped when told to, before it was ended
    assert liveness(running_job.worker) is Liveness.GONE
    assert a_job(home, running_job).status is JobStatus.CANCELLED
    shown = show(s, running_job.run_id)
    assert shown["status"] == "cancelled"
    assert shown["result"]["reason"] == "cancelled with toft runs cancel"
    placed = shown["result"]["report"]  # where it ran, as a live job's run keeps it
    assert placed == {"runtime": "etl", "installed": "dataset", "ticket_id": running_job.ticket_id}
    e = err(s.dispatch("runs.cancel", run_id=running_job.run_id))
    assert (e.code, e.category) == ("NOT_A_RUNNING_JOB", ErrorCategory.CONFLICT)
    assert f"toft runs show {running_job.run_id}" in e.hint and "toft sessions list" in e.hint
    assert "is cancelled" in e.message


def test_a_cancelled_job_keeps_what_it_wrote_though_its_kernel_is_gone(s, running_job):
    """Nobody else would keep it: main keeps a job's log, and is not there."""
    written = "read 10 rows\ncannot reach postgresql://me:hunter2@db/erp\nread 20 r"
    (Path(running_job.temp_folder) / LOG_FILE).write_text(written, encoding="utf-8", newline="\n")
    ok(s.dispatch("runs.cancel", run_id=running_job.run_id))
    log = ok(s.dispatch("runs.log", run_id=running_job.run_id))
    assert log["log"].startswith("read 10 rows\ncannot reach") and log["log"].endswith(
        "\nread 20 r"
    )
    assert "hunter2" not in log["log"]  # as any kept log is
    assert log["written"] == len(written) and log["cut"] == 0


def test_a_job_whose_worker_could_not_be_ended_is_not_told_of_yet(
    home, s, running_job, monkeypatch
):
    """So its runtime stays its own while the worker runs, and a later session tells the rest."""
    with monkeypatch.context() as patched:
        patched.setattr(jobs, "STOP_WAIT_S", 0.1)
        patched.setattr(jobs, "ask_to_stop", lambda folder: False)
        patched.setattr(jobs, "end", lambda worker: False)
        ok(s.dispatch("runs.cancel", run_id=running_job.run_id))
    assert liveness(running_job.worker) is Liveness.RUNNING
    now = a_job(home, running_job)
    assert (now.status, now.told) == (JobStatus.CANCELLED, False)


def test_a_cancelled_job_with_no_log_says_so(s, running_job):
    ok(s.dispatch("runs.cancel", run_id=running_job.run_id))
    log = ok(s.dispatch("runs.log", run_id=running_job.run_id))
    assert log["log"] is None and log["note"] == "it wrote nothing to stderr"


@pytest.mark.parametrize("first", ["main", "cancel"])
def test_the_log_a_live_main_keeps_of_a_cancelled_job_is_the_one_that_stays(
    home, s, running_job, first
):
    """It has what main wrote too. Either may record its end of the run first."""
    history = RunHistory.for_session(TenantContext.at(home, "acme"), RunsConfig())
    ended = ExecutionResult(
        run_id=running_job.run_id, operation="etl.load", status=Status.FAILED, report={}
    )
    ends = {
        "main": lambda: history.finished(ended, log=RunLog("main says\nread 10 rows\n", 23)),
        "cancel": lambda: history.cancelled(
            running_job.run_id, "asked to", worker_log=RunLog("read 10 rows\n", 13)
        ),
    }
    ends.pop(first)()
    ends.popitem()[1]()
    assert show(s, running_job.run_id)["status"] == "cancelled"
    log = ok(s.dispatch("runs.log", run_id=running_job.run_id))
    assert log["log"] == "main says\nread 10 rows\n" and log["written"] == 23


@pytest.mark.parametrize("first", ["main", "cancel"])
def test_what_both_who_tell_of_a_cancelled_run_warn_of_stands_on_it(home, s, running_job, first):
    """Whoever comes first may not know yet all that the job left in tables."""
    history = RunHistory.for_session(TenantContext.at(home, "acme"), RunsConfig())
    both, orders, items = (
        LakeWrite(table, running_job.run_id, 0).left()
        for table in ("a.both", "a.orders", "a.items")
    )
    ended = ExecutionResult(
        run_id=running_job.run_id,
        operation="etl.load",
        status=Status.FAILED,
        report={},
        warnings=(both, orders),
    )
    ends = {
        "main": lambda: history.finished(ended),
        "cancel": lambda: history.cancelled(running_job.run_id, "asked to", warnings=(both, items)),
    }
    ends.pop(first)()
    ends.popitem()[1]()
    shown = show(s, running_job.run_id)
    assert shown["status"] == "cancelled"
    said = [w["message"] for w in shown["result"]["warnings"]]
    assert sorted(said) == sorted(one.message for one in (both, orders, items))


def test_the_log_of_a_cancelled_job_ends_with_what_it_left_in_a_table(s, running_job):
    """As its main would have said it, had it been there."""
    folder = Path(running_job.temp_folder)
    (folder / LOG_FILE).write_text("read 10 rows\n", encoding="utf-8", newline="\n")
    made = [{"table": "sales.orders", "run_id": running_job.run_id, "version": 3}]
    write_said(str(folder), WRITES_FILE, {"writes": made})
    (left,) = s.dispatch("runs.cancel", run_id=running_job.run_id).warnings
    assert left.code == "COMMITTED_BEFORE_STOP" and "version 3 of sales.orders" in left.message
    log = ok(s.dispatch("runs.log", run_id=running_job.run_id))["log"]
    assert log == f"read 10 rows\ntoft: warning: {left.code}: {left.message}\n"


def test_cancel_refuses_a_run_that_is_no_running_job(s):
    said = s.dispatch("probe.ok", text="hi")
    ok(said)
    e = err(s.dispatch("runs.cancel", run_id=said.run_id))
    assert (e.code, e.category) == ("NOT_A_RUNNING_JOB", ErrorCategory.CONFLICT)
    assert "toft sessions list" in e.hint and "is success" in e.message
    assert err(s.dispatch("runs.cancel", run_id=new_id())).code == "RUN_NOT_FOUND"
