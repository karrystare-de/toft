"""`toft runs cancel RUN_ID` (`runs.cancel`): it stops a running job from any session, records
its run `cancelled` (keeping where it ran) and refuses a run that is no running job. The job
here is what a runtime call leaves in the catalogs: its run, its grant record, and a worker
that stops when it is told to (it watches for the stop file, as toft's worker does)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from toft.contracts import ErrorCategory
from toft.core.ids import new_id
from toft.core.processes import Liveness, ProcessIdentity, liveness, started_at
from toft.core.tenant import TenantContext
from toft.dispatch import RunStart
from toft.dispatch.jobs import STOP_FILE
from toft.runs.catalog import RunHistory, RunsConfig
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog

from ..conftest import job_record
from .conftest import err, ok, show

# a job's worker, as far as a cancel sees one: it ends once the stop file is in its folder
STOPS_WHEN_TOLD = (
    "import pathlib, sys, time\n"
    "stop = pathlib.Path(sys.argv[1]) / sys.argv[2]\n"
    "while not stop.exists():\n"
    "    time.sleep(0.05)\n"
)


@pytest.fixture
def running_job(home, s, tmp_path, process_watch) -> JobRecord:
    """A job of `s`'s that runs (its worker waits to be told to stop), its run `running`."""
    temp = tmp_path / "t-job"
    temp.mkdir()
    worker = subprocess.Popen([sys.executable, "-c", STOPS_WHEN_TOLD, str(temp), STOP_FILE])
    process_watch(worker.pid)
    started = started_at(worker.pid)
    assert started is not None
    acme = TenantContext.at(home, "acme")
    job = job_record(
        temp=temp,
        worker=ProcessIdentity(worker.pid, started),
        session=str(s.token),
        started_by=str(s.token),
        runtime="etl",
        installed="dataset",
    )
    RunHistory(acme, RunsConfig()).started(
        RunStart(
            run_id=job.run_id,
            operation=job.operation,
            module="echo",
            safety_tier="S1",
            caller=None,
            parent_run_id=None,
            tenant="acme",
            level="tenant",
            environment=None,
            session_id=str(s.token),
            params={},
        )
    )
    with SessionsCatalog.for_tenant(acme) as catalog:
        catalog.job_started(job)
    return job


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


def test_cancel_refuses_a_run_that_is_no_running_job(s):
    said = s.dispatch("probe.ok", text="hi")
    ok(said)
    e = err(s.dispatch("runs.cancel", run_id=said.run_id))
    assert (e.code, e.category) == ("NOT_A_RUNNING_JOB", ErrorCategory.CONFLICT)
    assert "toft sessions list" in e.hint and "is success" in e.message
    assert err(s.dispatch("runs.cancel", run_id=new_id())).code == "RUN_NOT_FOUND"
