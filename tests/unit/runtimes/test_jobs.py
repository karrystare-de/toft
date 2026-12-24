"""Jobs: one-shot runtime calls, which outlive the kernel that started them (the design,
"Sessions"). Main writes each job's grant record as it starts and takes its end once; a
session finishes a job whose main is gone (`runtimes.collect`), from the result its worker
kept; `toft runs cancel` stops one. A cursor is no job. Real workers where a process must
run (`spawns.mode = "real"`); a job whose main is gone is made here, as such a main leaves
it: its grant record, its run and the result file."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

import pytest

from toft.contracts import Call, DeferredGrant, Effect, Issue, RuntimeResult, Ticket
from toft.core import processes
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.processes import ProcessIdentity
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, Outcome, Request, RunStart
from toft.dispatch.channel import result_payload
from toft.dispatch.jobs import LOG_FILE, RESULT_FILE, mark_unsent, open_log, write_result
from toft.dispatch.values import temp_scope
from toft.runs.catalog import RunHistory, RunsConfig
from toft.runs.handlers import JobUnbegun
from toft.runtimes.jobs import MAX_TRIES
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog

from ..conftest import job_grants_text, job_record
from ..storage.test_temp import dispatcher as storage_session
from ..storage.test_temp import make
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


def wait_until_it_says(log: IO[bytes], words: str) -> None:
    """Read a running job's `log` on, until its call has said `words`."""
    deadline = time.monotonic() + WAIT_S
    read = b""
    while words.encode() not in read:
        assert time.monotonic() < deadline, f"the job never said {words!r}"
        time.sleep(0.05)
        read += log.read()


def in_a_thread(
    d: Dispatcher, operation: str, **params: Any
) -> tuple[threading.Thread, dict[str, Any]]:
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
            try:
                held = path.read_bytes()
            except FileNotFoundError:  # gone since it was listed (a checkpointed -wal)
                continue
            assert b'"plugin_versions"' not in held, path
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


def test_a_job_cancelled_from_another_session_ends_its_call_cancelled(make_d, d, spawns):
    """The executor's side of `toft runs cancel` (the runs module's tests hold the rest): the
    call that waits for the job ends JOB_CANCELLED, and nothing it would write is applied."""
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


def test_a_log_open_as_its_job_ends_keeps_no_temp_scope(make_d, d, spawns):
    """`toft runs cancel` and `toft runs log` read the log of a job from another process, just
    as the call that waits for the job gives its temp scope back."""
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "real"
    thread, box = in_a_thread(d, "echo.wait", name="never", say="hello", seconds=WAIT_S)
    job = wait_for_a_running_job()
    with open_log(job.temp_folder) as log:
        # a worker still starting may be ended (STOP_WAIT_S) before it can say it was told to stop
        wait_until_it_says(log, "hello")
        ok(make_d().dispatch("runs.cancel", run_id=job.run_id))
        thread.join(WAIT_S)
        assert not thread.is_alive() and not box["res"].warnings
        after()
        assert "told to stop" in log.read().decode()  # its reader reads on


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
    operation: str = "echo.register",
    kept: bool = True,
    worker: ProcessIdentity | None = None,
    log: str = "the job said this\n",
    **record: Any,
) -> JobRecord:
    """What a main killed mid-job leaves when the job then ends: its grant record (main
    gone, its worker `worker` or gone too), its run `running`, its log, and in its temp
    folder the result its worker kept (`kept`), asking for `effects` (default: one under
    its one grant); `record` sets the rest of the grant record."""
    folder.mkdir(parents=True, exist_ok=True)
    ticket = Ticket(
        ticket_id=new_id(),
        toft_version="0",
        tenant="acme",
        runtime="default",
        run_id=new_id(),
        operation=operation,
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
    grants = job_grants_text(DeferredGrant(GRANT), planned_at=ticket.planned_at.isoformat())
    job = job_record(
        temp=folder,
        worker=worker or gone,
        main=gone,
        **{"ticket_id": ticket.ticket_id, "run_id": ticket.run_id, "grants": grants, **record},
    )
    with SessionsCatalog.for_tenant(acme()) as catalog:
        catalog.job_started(job)
    (folder / LOG_FILE).write_bytes(log.encode("utf-8"))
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


def row_of(job: JobRecord, status: str) -> dict[str, Any]:
    """What a collect says of `job`, when it wrote no file."""
    return {"run_id": job.run_id, "operation": job.operation, "status": status}


def test_a_session_finishes_a_job_whose_main_is_gone_once(make_d, d, gone, tmp_path):
    job = orphan(d, gone, tmp_path / "job")
    first, second = make_d(), make_d()
    assert collect(first) == [row_of(job, "success")]
    assert collect(second) == []  # two sessions: its effects apply once
    assert collect(first) == []
    assert found(first) == ["kept"]
    run = shown(first, job.run_id)
    assert run["status"] == "success"
    assert [c["operation"] for c in run["children"]] == ["artifacts.register"]  # its effect
    assert a_job(job.ticket_id).status is JobStatus.DONE
    assert "the job said this" in ok(first.dispatch("runs.log", run_id=job.run_id))["log"]


def test_a_job_that_ended_in_a_tenant_archived_meanwhile_waits_until_it_is_back(
    make_d, d, gone, tmp_path
):
    """An archived tenant takes no change, so what the job made stays where it is: a session that
    knows the tenant is archived says which jobs wait, and changes nothing. One opened once the
    tenant is back finishes them as any other."""
    job = orphan(d, gone, tmp_path / "job")
    later = make_d(archived=True)
    for _ in range(2):
        report = ok(later.session_call("runtimes.collect"))
        assert report["collected"] == []
        assert report["waiting"] == [{"run_id": job.run_id, "operation": job.operation}]
    assert a_job(job.ticket_id).status is JobStatus.RUNNING and a_job(job.ticket_id).tries == 0
    assert (tmp_path / "job" / RESULT_FILE).is_file()
    assert found(later) == [] and shown(later, job.run_id)["result"] is None
    assert collect(make_d()) == [row_of(job, "success")]
    assert found(d) == ["kept"] and shown(d, job.run_id)["status"] == "success"


def test_a_session_open_before_the_archive_goes_on_as_it_began(make_d, d, gone, tmp_path):
    """It took the tenant as it was: it finishes what is left to it, as it may still write."""
    early = make_d()
    job = orphan(d, gone, tmp_path / "job")
    assert ok(make_d(archived=True).session_call("runtimes.collect"))["collected"] == []
    assert collect(early) == [row_of(job, "success")] and found(early) == ["kept"]


@pytest.mark.parametrize(
    ("ends_with_main", "code"), [(True, "JOB_ENDED_WITH_MAIN"), (False, "JOB_LOST")]
)
def test_a_job_that_kept_nothing_waits_in_an_archived_tenant_too(
    make_d, d, gone, tmp_path, ends_with_main, code
):
    """One rule for them all: nothing of an archived tenant changes, its runs neither. How such a
    job ended (one tied to its kernel by a secret, one that crashed) is told once the tenant is
    back."""
    job = orphan(d, gone, tmp_path / "job", kept=False, ends_with_main=ends_with_main)
    waiting = ok(make_d(archived=True).session_call("runtimes.collect"))["waiting"]
    assert [row["run_id"] for row in waiting] == [job.run_id]
    assert shown(d, job.run_id)["result"] is None
    assert collect(make_d()) == [row_of(job, "failed")]
    (error,) = shown(d, job.run_id)["result"]["errors"]
    assert error["code"] == code


ENDS: list[tuple[str, str]] = []  # what `kept.closed` was told, in order


@dataclass(frozen=True, kw_only=True)
class ClosedParams(Params):
    run: str
    status: str


class Closed(Handler):
    """Write down how a run of `kept.work` ended."""

    name = "kept.closed"
    module = "kept"
    params_cls = ClosedParams
    safety_tier = "S0"
    hidden = child_only = True

    def on_handle(self, request: Request) -> Outcome:
        ENDS.append((request.params.run, request.params.status))
        return Outcome(warnings=(Issue("KEPT_NOTHING", request.params.run),))


class Work(Handler):
    """A call that keeps a record of how it ended."""

    name = "kept.work"
    module = "kept"
    safety_tier = "S1"
    planned_in_main = True
    ends_with = "kept.closed"

    def on_handle(self, request: Request) -> Outcome:
        raise AssertionError("not run here")


def test_an_operation_that_keeps_its_runs_ends_is_told_of_one_that_waited_once_it_is_collected(
    make_d, d, gone
):
    """`Handler.ends_with`: in an archived tenant there is no end yet to tell it of, and it may
    write nothing there."""
    ENDS.clear()
    kept = ModuleSpec("kept", ModuleConfig, (Work, Closed))
    with storage_session(toft_home()) as other:
        folder = Path(make(other)["path"])
    job = orphan(d, gone, folder, kept=False, operation="kept.work")
    mark_unsent(temp_scope(str(folder), writable=True))
    for archived in (True, True, False, False):
        later = make_d(archived=archived)
        later.register(kept)
        told = later.session_call("runtimes.collect")
        if archived:
            assert [w["run_id"] for w in ok(told)["waiting"]] == [job.run_id]
            assert ENDS == [] and not told.warnings
        elif ok(told)["collected"]:
            assert [w.code for w in told.warnings] == ["KEPT_NOTHING"]
    assert [(job.run_id, "interrupted")] == ENDS


def test_a_kept_result_for_another_ticket_applies_nothing(make_d, d, gone, tmp_path):
    job = orphan(d, gone, tmp_path / "job", effects=(Effect(GRANT),), ticket_id=new_id())
    assert collect(make_d()) == [row_of(job, "failed")]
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
    assert collect(make_d()) == [row_of(job, "failed")]
    run = shown(d, job.run_id)
    (error,) = run["result"]["errors"]
    assert error["code"] == "JOB_LOST" and "toft runs log" in error["hint"]
    assert a_job(job.ticket_id).status is JobStatus.LOST
    assert found(d) == []


def test_a_job_whose_temp_scope_can_t_be_taken_over_ends_its_run_all_the_same(
    make_d, d, gone, tmp_path
):
    """Its grant record names a temp scope made for another module (SCOPE_OWNED for the
    collect): nothing in it is this session's to move or discard, and no later try could do
    better, so the run ends now, with what its result asks for besides files."""
    with storage_session(toft_home()) as other:
        folder = Path(make(other, "probe")["path"])
    job = orphan(d, gone, folder)
    assert collect(make_d()) == [row_of(job, "success")]
    assert found(d) == ["kept"] and folder.is_dir()


def test_what_the_end_of_a_job_that_never_began_warns_of_is_said_by_the_collect(
    make_d, d, gone, monkeypatch
):
    """An operation that keeps how its runs end (`Handler.ends_with`) may be unable to now."""
    with storage_session(toft_home()) as other:
        folder = Path(make(other)["path"])
    job = orphan(d, gone, folder, kept=False)
    mark_unsent(temp_scope(str(folder), writable=True))
    real = JobUnbegun.on_handle

    def warns(self: JobUnbegun, request: Request) -> Outcome:
        return replace(real(self, request), warnings=(Issue("END_NOT_RECORDED", "not kept"),))

    monkeypatch.setattr(JobUnbegun, "on_handle", warns)
    told = make_d().session_call("runtimes.collect")
    assert ok(told)["collected"] == [row_of(job, "interrupted")]
    assert [w.code for w in told.warnings] == ["END_NOT_RECORDED"]


def test_a_job_that_ended_with_main_is_recorded_so_and_applies_nothing(make_d, d, gone, tmp_path):
    """A job that ends with main (a deferred write it asks for holds a secret) and whose
    main died: its run is recorded failed with its own code, never NOT_GRANTED. The hint has you
    look at the run first: a table it had written itself keeps those rows."""
    job = orphan(d, gone, tmp_path / "job", kept=False, ends_with_main=True)
    assert collect(make_d()) == [row_of(job, "failed")]
    (error,) = shown(d, job.run_id)["result"]["errors"]
    assert error["code"] == "JOB_ENDED_WITH_MAIN"
    assert "look at the run before you call it again" in error["hint"]
    assert f"toft runs show {job.run_id}" in error["hint"]
    assert a_job(job.ticket_id).status is JobStatus.LOST
    assert found(d) == []


def test_an_end_that_can_t_be_written_is_tried_a_few_times_and_then_let_be(
    make_d, d, gone, tmp_path, monkeypatch
):
    """Never for ever: each session would wait for it. What it wrote is written once."""
    job = orphan(d, gone, tmp_path / "job")

    def full(*_args: Any, **_kw: Any) -> None:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "busy", "Try again.")

    with monkeypatch.context() as m:
        m.setattr(RunHistory, "finished", full)
        for _ in range(MAX_TRIES):
            res = make_d().session_call("runtimes.collect")
            assert ok(res)["collected"] == []
            assert [w.code for w in res.warnings] == ["JOB_END_UNTOLD"]
        assert collect(make_d()) == [row_of(job, "success")]
        assert collect(make_d()) == []
    assert found(d) == ["kept"]


def test_a_job_whose_worker_still_runs_is_left_to_run(make_d, d, gone, tmp_path):
    me = ProcessIdentity(os.getpid(), processes.start_or_empty(os.getpid()))
    job = orphan(d, gone, tmp_path / "job", worker=me)  # its worker: this live process
    assert collect(make_d()) == []
    assert a_job(job.ticket_id).status is JobStatus.RUNNING


def test_a_kept_result_that_is_no_file_of_its_scope_fails_the_run_saying_why(
    make_d, d, gone, tmp_path
):
    """A result file hard linked to a file elsewhere is no result of the job's: the run fails
    with what was wrong (HARD_LINKED_FILE), never JOB_LOST, and nothing is applied."""
    folder = tmp_path / "job"
    job = orphan(d, gone, folder, kept=False)
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_bytes(b"{}")
    os.link(elsewhere, folder / RESULT_FILE)
    assert collect(make_d()) == [row_of(job, "failed")]
    (error,) = shown(d, job.run_id)["result"]["errors"]
    assert error["code"] == "HARD_LINKED_FILE"
    assert found(d) == []


def test_a_grant_record_of_another_schema_version_applies_nothing(make_d, d, gone, tmp_path):
    grants = job_grants_text(DeferredGrant(GRANT), schema_version=2)
    job = orphan(d, gone, tmp_path / "job", grants=grants)
    assert collect(make_d()) == [row_of(job, "failed")]
    (error,) = shown(d, job.run_id)["result"]["errors"]
    assert error["code"] == "UNSUPPORTED_SCHEMA_VERSION"
    assert found(d) == []


def test_a_long_log_is_redacted_before_it_is_cut_and_its_cut_said(make_d, d, gone, tmp_path):
    """Ticket 30's review: a log just over what run history keeps, a secret at its front
    whose name the cut falls after. The run keeps the log redacted, then cut, from a line
    start, and says how much it cut."""
    limit = RunsConfig().max_log_bytes
    secret = "LEAKMARK" * 25
    head = f"PGPASSWORD={secret}\n"
    log = head + "x" * 63 + "\n"
    log += ("y" * 1023 + "\n") * ((limit - len(log) + 145) // 1024 + 1)
    assert len(log) - limit > len("PGPASSWORD=")  # the raw cut falls inside the secret
    job = orphan(d, gone, tmp_path / "job", log=log)
    assert collect(make_d()) == [row_of(job, "success")]
    kept = ok(d.dispatch("runs.log", run_id=job.run_id))
    assert "LEAKMARK" not in kept["log"] and kept["cut"] > 0
    assert kept["written"] == len(log) and kept["log"].startswith("y")


def test_a_collected_run_keeps_where_it_ran(make_d, d, gone, tmp_path):
    """Its runtime, what was installed for it and its ticket, as a live job's run keeps
    them (run history's executor keys), whether it applied or failed."""
    done = orphan(d, gone, tmp_path / "done", runtime="etl", installed="dataset")
    lost = orphan(d, gone, tmp_path / "lost", kept=False, runtime="etl", installed="dataset")
    collect(make_d())
    for job in (done, lost):
        report = shown(d, job.run_id)["result"]["report"]
        assert (report["runtime"], report["installed"]) == ("etl", "dataset")
        assert report["ticket_id"] == job.ticket_id
    listed = ok(d.dispatch("runs.list", where="runtime=etl", all=True))
    assert {r["run_id"] for r in listed["runs"]} >= {done.run_id, lost.run_id}
