"""`toft runs cancel RUN_ID` (`runs.cancel`): it stops a running job from any session, records
its run `cancelled` (keeping where it ran) and refuses a run that is no running job. The job
here is what a runtime call leaves in the catalogs: its run, its grant record, and a worker
that stops when it is told to (it watches for the stop file, as toft's worker does)."""

from __future__ import annotations

from pathlib import Path

from toft.contracts import ErrorCategory
from toft.core.ids import new_id
from toft.core.processes import Liveness, liveness
from toft.core.tenant import TenantContext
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
    log = ok(s.dispatch("runs.log", run_id=running_job.run_id))  # its main is not there to keep it
    assert log["log"] is None and "cancelled" in log["note"] and "kernel" in log["note"]
    e = err(s.dispatch("runs.cancel", run_id=running_job.run_id))
    assert (e.code, e.category) == ("NOT_A_RUNNING_JOB", ErrorCategory.CONFLICT)
    assert f"toft runs show {running_job.run_id}" in e.hint and "toft sessions list" in e.hint
    assert "is cancelled" in e.message


def test_cancel_refuses_a_run_that_is_no_running_job(s):
    said = s.dispatch("probe.ok", text="hi")
    ok(said)
    e = err(s.dispatch("runs.cancel", run_id=said.run_id))
    assert (e.code, e.category) == ("NOT_A_RUNNING_JOB", ErrorCategory.CONFLICT)
    assert "toft sessions list" in e.hint and "is success" in e.message
    assert err(s.dispatch("runs.cancel", run_id=new_id())).code == "RUN_NOT_FOUND"
