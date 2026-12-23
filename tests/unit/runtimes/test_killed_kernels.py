"""A kernel killed as its worker starts leaves nothing (ticket 110): no process, no temp scope,
and its run `interrupted`; and one killed while its job runs leaves the job to the notebook's
next session, which lists it. Each kernel is a real process with a whole session of its own and
a real worker (`kernels.Kernel`), killed without warning at a step it halts at.

`tests/unit/storage/test_procs.py` kills main at every step of the start itself."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.processes import Liveness, liveness, start_or_empty
from toft.runs import handlers as runs_handlers
from toft.session import Session
from toft.sessions.catalog import SessionsCatalog
from toft.testing import ok, tenant_command

from .executor_helpers import WAIT_S
from .kernels import SLOW_WORKER, Kernel, session
from .test_collected_files import NOTHING, codes, jobs, left_in_temp, let_go, run_of, tenant, until

STARTS: dict[str, tuple[str, dict[str, Any]]] = {
    "job": ("echo.wait", {"name": "w1"}),
    # a job that ends with main: a deferred write of it holds a secret
    "tied": ("echo.wait", {"name": "w1", "token": "MRKtied-5ecret-110"}),
    "cursor": ("echo.fetch_many", {"n": 9, "batch": 2, "size": 2}),
}


def the_run(s: Session, operation: str) -> dict[str, Any]:
    """The one run of `operation`, as history shows it."""
    runs = ok(s.dispatch("runs.list")).report["runs"]
    (run,) = [r for r in runs if r["operation"] == operation]
    return dict(ok(s.dispatch("runs.show", run_id=run["run_id"])).report)


@pytest.mark.parametrize(
    ("kind", "step"),
    [
        ("job", "unrecorded"),
        ("job", "unsent"),
        ("job", "half"),
        ("tied", "unsent"),
        ("cursor", "unsent"),
        ("cursor", "half"),
    ],
)
def test_a_kernel_killed_as_its_worker_starts_leaves_nothing(kind, step, create, process_watch):
    create("acme")
    operation, params = STARTS[kind]
    kernel = Kernel(process_watch, operation, halts=step, **params)
    workers = kernel.workers()
    assert len(left_in_temp()[0]) == 1  # its temp scope
    kernel.kill()
    assert all([w.gone_within(WAIT_S) for w in workers])
    with session() as s:
        run = the_run(s, operation)
        assert run["status"] == "interrupted"
        assert left_in_temp() == NOTHING and jobs() == []
        assert ok(s.dispatch("artifacts.find", type="echo")).report["artifacts"] == []


def test_a_job_that_never_began_says_so(create, process_watch, capfd):
    """Its record was written and its ticket never sent, so nothing of it ran: the session
    that finds it says that, and never that the job was lost."""
    create("acme")
    kernel = Kernel(process_watch, "echo.wait", halts="unsent", name="w1")
    workers = kernel.workers()
    kernel.kill()
    assert all([w.gone_within(WAIT_S) for w in workers])
    capfd.readouterr()
    with session() as s:
        run = the_run(s, "echo.wait")
    assert codes(run) == ["INTERRUPTED"] and run["finished_at"]
    (error,) = run["result"]["errors"]
    assert "never began" in error["message"] and "Run it again" in error["hint"]
    said = capfd.readouterr().err
    assert "echo.wait" in said and "interrupted" in said and run["run_id"] in said


def test_a_job_whose_worker_dies_after_it_began_is_lost(create, process_watch):
    """Its worker had the ticket, so it may have done something outside toft before it was
    ended: that is JOB_LOST, never a run that didn't begin."""
    create("acme")
    with session() as s:
        ok(s.dispatch("storage.create", scope="raw", classification="internal"))
    kernel = Kernel(process_watch, "echo.stage", to_scope="raw", to_name="a", seconds=WAIT_S)
    (job,) = until(half_way_there, "the job never got half way")
    worker = process_watch(job.pid)
    kernel.kill()
    worker.end()
    until(lambda: liveness(job.worker) is Liveness.GONE, "the worker never ended")
    with session() as s:
        run = run_of(s, job)
        assert (run["status"], codes(run)) == ("failed", ["JOB_LOST"])
        assert left_in_temp() == NOTHING


def test_a_slow_worker_is_not_taken_for_a_dead_one(create, process_watch):
    """Its Python takes as long as it likes to start (a virus scanner, a loaded machine), its
    main slow, then gone: no session that opens meanwhile ends it, takes its temp scope or
    ends its run. Once it runs it finds no ticket and ends itself."""
    create("acme")
    kernel = Kernel(process_watch, "echo.wait", halts="unsent", worker=SLOW_WORKER, name="w1")
    workers = kernel.workers()
    (job,) = jobs()

    def untouched(s: Session) -> None:
        assert the_run(s, "echo.wait")["status"] == "running"
        assert Path(job.temp_folder).is_dir()
        assert [j.ticket_id for j in jobs()] == [job.ticket_id]
        assert liveness(job.worker) is Liveness.RUNNING

    with session() as s:
        untouched(s)
    kernel.kill()
    with session() as s:
        untouched(s)
        (Path(job.temp_folder) / "begin").touch()
        assert all([w.gone_within(WAIT_S) for w in workers])
        assert the_run(s, "echo.wait")["status"] == "interrupted"
        assert left_in_temp() == NOTHING


def test_a_run_that_can_t_be_ended_now_is_ended_by_the_next_session(
    create, process_watch, monkeypatch
):
    """The run history can't be written as the session finds the job (a full disk): the job
    waits, so its run isn't left without the result that says nothing ran."""
    create("acme")
    kernel = Kernel(process_watch, "echo.wait", halts="unsent", name="w1")
    workers = kernel.workers()
    kernel.kill()
    assert all([w.gone_within(WAIT_S) for w in workers])

    def full(*args: object) -> bool:
        raise HandlerError(ErrorCategory.RESOURCE, "DISK_FULL", "the disk is full")

    with monkeypatch.context() as patch:
        patch.setattr(runs_handlers, "end_unbegun", full)
        with session() as s:
            assert not the_run(s, "echo.wait")["result"] and len(jobs()) == 1
    with session() as s:
        (error,) = the_run(s, "echo.wait")["result"]["errors"]
        assert error["code"] == "INTERRUPTED" and "never began" in error["message"]
        assert jobs() == [] and left_in_temp() == NOTHING


def test_the_worker_of_another_home_is_left_alone(
    create, process_watch, monkeypatch, tmp_path_factory
):
    """What a killed kernel left is told by its own records, never by what a process looks
    like: one of another `TOFT_HOME` runs the same worker, at the same step of its start, and
    goes on. (A live session's of this home: the test above, and `test_collected_files`.)"""
    here = os.environ["TOFT_HOME"]
    monkeypatch.setenv("TOFT_HOME", str(tmp_path_factory.mktemp("another_home")))
    create("acme")
    others = Kernel(process_watch, "echo.wait", halts="unsent", name="w1").workers()
    (theirs,) = jobs()
    monkeypatch.setenv("TOFT_HOME", here)
    create("acme")
    kernel = Kernel(process_watch, "echo.wait", halts="unsent", name="w1")
    workers = kernel.workers()
    kernel.kill()
    assert all([w.gone_within(WAIT_S) for w in workers])
    with session() as s:
        assert the_run(s, "echo.wait")["status"] == "interrupted"
        assert jobs() == [] and left_in_temp() == NOTHING
    assert not any(w.gone_within(0) for w in others)
    assert Path(theirs.temp_folder).is_dir()


def another_program(started: str) -> int:
    """The pid of a process that is not one that `started` then. macOS tells a start by the
    second: one of the same second would look the same, so the next is taken."""
    while True:
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
        if start_or_empty(other.pid) not in ("", started):
            return other.pid
        other.kill()
        other.wait(timeout=WAIT_S)


def test_a_process_that_has_the_worker_s_pid_now_is_left_alone(create, process_watch):
    """Windows gives a pid out again within seconds. A process that has the pid of a worker that
    is gone, and not its start time, is another program's: the job is finished without it."""
    create("acme")
    kernel = Kernel(process_watch, "echo.wait", halts="unsent", name="w1")
    workers = kernel.workers()
    kernel.kill()
    assert all([w.gone_within(WAIT_S) for w in workers])
    (job,) = jobs()
    pid = another_program(job.process_started)
    others = process_watch(pid)
    with SessionsCatalog.for_tenant(tenant()) as catalog:
        sql = "UPDATE jobs SET pid = ? WHERE ticket_id = ?"
        catalog.execute(sql, (pid, job.ticket_id))
    with session() as s:
        assert the_run(s, "echo.wait")["status"] == "interrupted"
        assert jobs() == [] and left_in_temp() == NOTHING
    assert not others.gone_within(0)


def half_way_there() -> list[Any]:
    """The `echo.stage` job that has staged its files and waits to be let go."""
    return [j for j in jobs() if (Path(j.temp_folder) / "ready").exists()]


def test_a_notebook_s_next_session_lists_the_jobs_that_still_run(
    create, process_watch, monkeypatch
):
    """The kernel restarted: `toft.init()` carries on from its session and takes its job over,
    so the job is the new session's to list until it ends."""
    monkeypatch.setenv("JPY_SESSION_NAME", "work/orders.ipynb")
    create("acme")
    with session() as s:
        ok(s.dispatch("storage.create", scope="raw", classification="internal"))
    kernel = Kernel(process_watch, "echo.stage", to_scope="raw", to_name="a", seconds=WAIT_S)
    (job,) = until(half_way_there, "the job never got half way")
    process_watch(job.pid)
    kernel.kill()
    with session() as s:
        assert s.resumed == job.session
        assert s.current().jobs == (job.run_id,)
        rows = ok(s.dispatch("sessions.list")).report["sessions"]
        running = {"run_id": job.run_id, "operation": "echo.stage", "worker": "running"}
        assert {r["token"]: r["jobs"] for r in rows if r["jobs"]} == {s.token: [running]}
        let_go(job)
        assert run_of(s, job)["status"] == "success"
        assert s.current().jobs == ()


@pytest.mark.parametrize("kind", ["job", "tied"])
def test_a_job_that_never_began_waits_in_an_archived_tenant_too(kind, create, process_watch):
    """Its run is told as any other's once the tenant is back: nothing of it ran."""
    create("acme")
    operation, params = STARTS[kind]
    kernel = Kernel(process_watch, operation, halts="unsent", **params)
    workers = kernel.workers()
    kernel.kill()
    assert all([w.gone_within(WAIT_S) for w in workers])
    tenant_command("tenant.archive", name="acme", warns=["JOBS_WAIT"])
    with session() as archived:
        assert the_run(archived, operation)["result"] is None
        assert len(jobs()) == len(left_in_temp()[0]) == 1
    tenant_command("tenant.unarchive", name="acme")
    with session() as s:
        assert codes(the_run(s, operation)) == ["INTERRUPTED"]
        assert left_in_temp() == NOTHING and jobs() == []
