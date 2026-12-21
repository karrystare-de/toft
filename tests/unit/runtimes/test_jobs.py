"""Jobs: one-shot runtime calls, which outlive the kernel that started them (the design,
"Sessions"). Main writes each job's grant record as it starts and takes its end once; a
session finishes a job whose main is gone (`runtimes.collect`), from the result its worker
kept; `toft runs cancel` stops one. A cursor is no job. Real workers where a process must
run (`spawns.mode = "real"`); a job whose main is gone is made here, as such a main leaves
it: its grant record, its run and the result file."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import Call, DeferredGrant, Effect, RuntimeResult, Ticket
from toft.core import processes
from toft.core.ids import new_id
from toft.core.processes import ProcessIdentity
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, RunStart
from toft.dispatch.channel import result_payload
from toft.dispatch.jobs import LOG_FILE, job_grants, write_result
from toft.dispatch.values import temp_scope
from toft.runs.catalog import RunHistory, RunsConfig
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog
from toft.vault.handlers import AddParams

from .conftest import acme, err, ok
from .executor_helpers import WAIT_S, after, result_of, shown, with_effects

GRANT = Call("echo", "artifacts.register", {"type": "echo", "name": "kept"})


def running_jobs() -> list[JobRecord]:
    catalog = SessionsCatalog.existing(acme())
    if catalog is None:
        return []
    with catalog:
        return catalog.running_jobs()


def a_job(ticket_id: str) -> JobRecord:
    with SessionsCatalog.for_tenant(acme()) as catalog:
        found = catalog.job(ticket_id)
    assert found is not None
    return found


def wait_for_a_running_job() -> JobRecord:
    deadline = time.monotonic() + WAIT_S
    while not (jobs := running_jobs()):
        assert time.monotonic() < deadline, "no job started"
        time.sleep(0.05)
    (job,) = jobs
    return job


def in_a_thread(d: Dispatcher, operation: str, **params: Any) -> tuple[threading.Thread, dict]:
    """Dispatch on a thread of its own, as a kernel would while the test looks on."""
    box: dict[str, Any] = {}
    thread = threading.Thread(target=lambda: box.update(res=d.dispatch(operation, **params)))
    thread.start()
    return thread, box


def found(d: Dispatcher) -> list[str]:
    return sorted(a["name"] for a in ok(d.dispatch("artifacts.find", type="echo"))["artifacts"])


# -- the grant record, live ------------------------------------------------------------------


def test_a_job_writes_its_grant_record_as_it_starts_and_its_end_once(make_d, d, spawns, capfd):
    d.session_call("sessions.open").raise_for_error()
    ok(d.dispatch("echo.say", text="first"))  # the runtime is made
    spawns.mode = "real"
    thread, box = in_a_thread(d, "echo.wait", name="w1", say="job says hi", seconds=3)
    job = wait_for_a_running_job()
    assert (job.operation, job.session, job.started_by) == ("echo.wait", *[d.session_id] * 2)
    assert job.pid == spawns.started[-1].pid and job.process_started
    assert processes.liveness(job.worker) is processes.Liveness.RUNNING
    assert processes.liveness(job.main) is processes.Liveness.RUNNING  # main is this process
    if sys.platform == "win32":
        assert job.job_object and job.job_object.startswith("toft-job-")
    else:
        assert job.job_object is None
    grants = json.loads(job.grants)
    assert [g["call"]["operation"] for g in grants["deferred"]] == ["artifacts.register"]
    called = grants["deferred"][0]["call"]["params"]
    assert (called["type"], called["name"]) == ("echo", "w1")
    assert not job.ends_with_main and Path(job.temp_folder).is_dir()  # it outlives main
    for path in Path(toft_home()).rglob("*"):  # no file holds the ticket, mid-job either
        # a lock file, and SQLite's shared-memory index (no rows; Windows locks it while
        # another connection is open), hold nothing written
        if path.is_file() and path.suffix != ".lock" and not path.name.endswith("-shm"):
            assert b'"plugin_versions"' not in path.read_bytes(), path
    # its session lists it, running; another session sees it too
    listed = ok(make_d().dispatch("sessions.list"))["sessions"]
    (mine,) = [s for s in listed if s["token"] == d.session_id]
    assert mine["jobs"] == [{"run_id": job.run_id, "operation": "echo.wait", "worker": "running"}]
    thread.join(WAIT_S)
    res = box["res"]
    assert ok(res)["effects"][0]["name"] == "w1" and res.run_id == job.run_id
    assert a_job(job.ticket_id).status is JobStatus.DONE
    assert running_jobs() == []
    assert "job says hi" in capfd.readouterr().err  # followed live, from its log
    logged = ok(d.dispatch("runs.log", run_id=res.run_id))["log"]
    assert "job says hi" in logged
    assert found(d) == ["w1"]
    after()


def test_a_job_whose_deferred_write_holds_a_secret_keeps_none_and_ends_with_main(d):
    """A deferred write whose params hold a secret (a value the call met as one, or a field
    its operation keeps secret) is never kept for a later session: the job ends with main
    (the owner's call), and its record keeps no deferred write at all. One with none keeps
    them all, and outlives main."""
    marker = "jg-5ecret-marker-77"
    ticket = Ticket(
        ticket_id=new_id(),
        toft_version="0",
        tenant="acme",
        run_id=new_id(),
        operation="vault.add",
        params={},
        deferred=(
            DeferredGrant(Call("echo", "artifacts.register", {"type": "echo", "name": marker})),
            DeferredGrant(
                Call("echo", "vault.add", {"name": "x", "platform": "echo", "secret": "other"})
            ),
            DeferredGrant(GRANT),
        ),
        temp="t",
        planned_at=datetime.now(UTC),
    )
    params = AddParams(name="erp", platform="echo", secret=marker)
    for deferred in ticket.deferred[:2]:  # a value met as secret; a secret field
        one = dataclasses.replace(ticket, deferred=(deferred, DeferredGrant(GRANT)))
        granted = job_grants(one, params, d.handler_for)
        assert granted.ends_with_main and json.loads(granted.text)["deferred"] == []
        assert marker not in granted.text and "other" not in granted.text
    free = job_grants(
        dataclasses.replace(ticket, deferred=(DeferredGrant(GRANT),)), params, d.handler_for
    )
    assert not free.ends_with_main
    assert [g["call"] for g in json.loads(free.text)["deferred"]] == [GRANT.to_dict()]


def test_a_job_whose_deferred_write_holds_a_secret_closes_with_its_kernel(d, spawns):
    """Its worker is started as a cursor's is (it ends with main: `--ends-with-main`, and on
    Windows a job object that kills on close), its record says so and keeps none of its
    deferred writes; while main lives it runs to its end and main takes its result, as for
    any job."""
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "real"
    marker = "MRKtied-5ecret-31"
    thread, box = in_a_thread(d, "echo.wait", name="w1", token=marker, seconds=2)
    job = wait_for_a_running_job()
    assert job.ends_with_main and json.loads(job.grants)["deferred"] == []
    assert marker not in job.grants
    assert spawns.jobs[-1] is False and "--ends-with-main" in spawns.argv[-1]
    assert processes.liveness(job.worker) is processes.Liveness.RUNNING
    thread.join(WAIT_S)
    assert box["res"].run_id == job.run_id
    assert a_job(job.ticket_id).status is JobStatus.DONE
    assert processes.liveness(job.worker) is processes.Liveness.GONE
    after()


def test_a_job_that_ends_with_main_anyway_says_so_as_it_starts(d, spawns, capfd):
    """Main runs in a job object that lets nothing break away (a launcher's, an IDE's): the
    job's worker ends with main. The run says so from its start, never as a quiet loss
    later."""
    ok(d.dispatch("echo.say", text="first"))
    capfd.readouterr()
    spawns.ends_with_main = True  # what env_spawn reports of such a worker (`procs`)
    res = d.dispatch("echo.say", text="hi")
    assert ok(res)["text"] == "hi"
    (warning,) = [w for w in res.warnings if w.code == "JOB_ENDS_WITH_MAIN"]
    assert "break away" in warning.message and warning.hint
    assert "JOB_ENDS_WITH_MAIN" in capfd.readouterr().err  # said as it starts
    kept = shown(d, res.run_id)["result"]["warnings"]
    assert [w["code"] for w in kept] == ["JOB_ENDS_WITH_MAIN"]
    after()


def test_a_failed_job_is_ended_and_its_worker_gone(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = "real", "raise SystemExit(5)"  # this code, not the worker
    res = d.dispatch("echo.say", text="hi")
    err(res, "RUNTIME_CRASHED")
    with SessionsCatalog.for_tenant(acme()) as catalog:
        job = catalog.job_of_run(res.run_id)
    assert job is not None and job.status is JobStatus.LOST
    assert processes.liveness(job.worker) is processes.Liveness.GONE
    after()


# -- cancel ----------------------------------------------------------------------------------


def test_runs_cancel_stops_a_running_job_from_another_session(make_d, d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "real"
    thread, box = in_a_thread(d, "echo.wait", name="never", seconds=WAIT_S)
    job = wait_for_a_running_job()
    other = make_d()
    report = ok(other.dispatch("runs.cancel", run_id=job.run_id))
    assert (report["run_id"], report["status"]) == (job.run_id, "cancelled")
    assert report["ticket_id"] == job.ticket_id
    assert processes.liveness(job.worker) is processes.Liveness.GONE
    thread.join(WAIT_S)
    assert not thread.is_alive()
    e = err(box["res"], "JOB_CANCELLED")
    assert f"toft runs log {job.run_id}" in e.hint
    assert shown(other, job.run_id)["status"] == "cancelled"  # the call's end kept it
    assert a_job(job.ticket_id).status is JobStatus.CANCELLED
    assert found(other) == []  # nothing it would have written was applied
    e = err(other.dispatch("runs.cancel", run_id=job.run_id), "NOT_A_RUNNING_JOB")
    assert "toft runs show" in e.hint
    after()


def test_runs_cancel_refuses_a_run_that_is_no_running_job(d):
    said = d.dispatch("echo.say", text="hi")
    ok(said)
    e = err(d.dispatch("runs.cancel", run_id=said.run_id), "NOT_A_RUNNING_JOB")
    assert "toft sessions list" in e.hint and "is success" in e.message
    err(d.dispatch("runs.cancel", run_id=new_id()), "RUN_NOT_FOUND")


def test_a_cursor_is_no_job_and_cannot_be_cancelled(d):
    res = d.dispatch("echo.fetch_many", n=8, batch=2, size=2)
    cursor = ok(res)["cursor"]
    with SessionsCatalog.for_tenant(acme()) as catalog:
        assert catalog.job_of_run(cursor) is None  # no grant record: it closes with its kernel
    e = err(d.dispatch("runs.cancel", run_id=cursor), "NOT_A_RUNNING_JOB")
    assert "a cursor closes with its session" in e.hint
    ok(d.close_cursor(cursor))
    del res
    after()


# -- a job whose main is gone ----------------------------------------------------------------


@pytest.fixture
def gone() -> ProcessIdentity:
    """A process that ran and is gone: what a killed main, or an ended worker, is."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(WAIT_S)
    return ProcessIdentity(proc.pid, "a start long gone")


def orphan(
    d: Dispatcher,
    gone: ProcessIdentity,
    folder: Path,
    *,
    effects: tuple[Effect, ...] | None = None,
    ticket_id: str | None = None,
    kept: bool = True,
    ends_with_main: bool = False,
) -> JobRecord:
    """What a main killed mid-job leaves when the job then ends: its grant record (worker
    and main both gone), its run `running`, and in its temp folder the result its worker
    kept (`kept`), asking for `effects` (default: one under its one grant)."""
    folder.mkdir(parents=True, exist_ok=True)
    ticket = Ticket(
        ticket_id=new_id(),
        toft_version="0",
        tenant="acme",
        runtime="default",
        run_id=new_id(),
        operation="echo.register",
        params={"name": "kept"},
        deferred=(DeferredGrant(GRANT),),
        temp=str(folder),
        planned_at=datetime.now(UTC),
    )
    RunHistory(acme(), RunsConfig()).started(
        RunStart(
            run_id=ticket.run_id,
            operation=ticket.operation,
            module="echo",
            safety_tier="S1",
            caller=None,
            parent_run_id=None,
            tenant="acme",
            level="tenant",
            environment=None,
            session_id=str(d.session_id),
            params={"name": "kept"},
        )
    )
    grants = {
        "version": 1,
        "caller": None,
        "planned_at": ticket.planned_at.isoformat(),
        "deferred": [DeferredGrant(GRANT).to_dict()],
    }
    job = JobRecord(
        ticket_id=ticket.ticket_id,
        run_id=ticket.run_id,
        operation=ticket.operation,
        session="a-killed-kernel",
        started_by="a-killed-kernel",
        runtime="default",
        temp_scope="t-of-the-job",
        temp_folder=str(folder),
        grants=json.dumps(grants),
        ends_with_main=ends_with_main,
        pid=gone.pid,
        process_started=gone.started,
        job_object=None,
        main_pid=gone.pid,
        main_started=gone.started,
        status=JobStatus.RUNNING,
        started_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    with SessionsCatalog.for_tenant(acme()) as catalog:
        catalog.job_started(job)
    (folder / LOG_FILE).write_text("the job said this\n", encoding="utf-8")
    if kept:
        result = with_effects(result_of(ticket, {"name": "kept"}), ticket)
        result = RuntimeResult(
            ticket_id=ticket_id or ticket.ticket_id,
            outcome=result.outcome,
            effects=result.effects if effects is None else effects,
        )
        write_result(temp_scope(str(folder), writable=True), result_payload(result))
    return job


def collect(d: Dispatcher) -> list[dict[str, Any]]:
    return ok(d.session_call("runtimes.collect"))["collected"]


def test_a_session_finishes_a_job_whose_main_is_gone_once(make_d, d, gone, tmp_path):
    job = orphan(d, gone, tmp_path / "job")
    first, second = make_d(), make_d()
    assert collect(first) == [{"run_id": job.run_id, "status": "success"}]
    assert collect(second) == []  # two sessions: its effects apply once
    assert collect(first) == []
    assert found(first) == ["kept"]
    run = shown(first, job.run_id)
    assert run["status"] == "success"
    assert [c["operation"] for c in run["children"]] == ["artifacts.register"]  # its effect
    assert a_job(job.ticket_id).status is JobStatus.DONE
    assert "the job said this" in ok(first.dispatch("runs.log", run_id=job.run_id))["log"]


def test_a_kept_result_for_another_ticket_applies_nothing(make_d, d, gone, tmp_path):
    job = orphan(d, gone, tmp_path / "job", effects=(Effect(GRANT),), ticket_id=new_id())
    assert collect(make_d()) == [{"run_id": job.run_id, "status": "failed"}]
    run = shown(d, job.run_id)
    assert run["status"] == "failed"
    assert run["result"]["errors"][0]["code"] == "TICKET_MISMATCH"
    assert found(d) == []


def test_an_effect_with_no_free_grant_is_never_applied(make_d, d, gone, tmp_path):
    sneaked = Call("echo", "artifacts.register", {"type": "echo", "name": "sneaked"})
    job = orphan(d, gone, tmp_path / "job", effects=(Effect(GRANT), Effect(GRANT), Effect(sneaked)))
    (collected,) = collect(make_d())
    assert collected["run_id"] == job.run_id and collected["status"] != "success"
    assert found(d) == ["kept"]  # its one grant, once; nothing else


def test_a_job_that_kept_no_result_is_lost_and_applies_nothing(make_d, d, gone, tmp_path):
    job = orphan(d, gone, tmp_path / "job", kept=False)
    assert collect(make_d()) == [{"run_id": job.run_id, "status": "failed"}]
    run = shown(d, job.run_id)
    (error,) = run["result"]["errors"]
    assert error["code"] == "JOB_LOST" and "toft runs log" in error["hint"]
    assert a_job(job.ticket_id).status is JobStatus.LOST
    assert found(d) == []


def test_a_job_that_ended_with_main_is_recorded_so_and_applies_nothing(make_d, d, gone, tmp_path):
    """A job that ends with main (a deferred write it asks for holds a secret) and whose
    main died: its run is recorded failed with its own code, whose hint says to run the call
    again, never NOT_GRANTED."""
    job = orphan(d, gone, tmp_path / "job", kept=False, ends_with_main=True)
    assert collect(make_d()) == [{"run_id": job.run_id, "status": "failed"}]
    (error,) = shown(d, job.run_id)["result"]["errors"]
    assert error["code"] == "JOB_ENDED_WITH_MAIN"
    assert "Run the call again" in error["hint"] and f"toft runs show {job.run_id}" in error["hint"]
    assert a_job(job.ticket_id).status is JobStatus.LOST
    assert found(d) == []


def test_a_job_whose_worker_still_runs_is_left_to_run(make_d, d, gone, tmp_path):
    job = orphan(d, gone, tmp_path / "job")
    with SessionsCatalog.for_tenant(acme()) as catalog:  # its worker: this live process
        me = processes.ProcessIdentity(os.getpid(), processes.start_or_empty(os.getpid()))
        catalog.execute(
            "UPDATE jobs SET pid = ?, process_started = ? WHERE ticket_id = ?",
            (me.pid, me.started, job.ticket_id),
        )
    assert collect(make_d()) == []
    assert a_job(job.ticket_id).status is JobStatus.RUNNING
