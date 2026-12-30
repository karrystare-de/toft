"""The jobs table's steps (`toft.sessions.jobs`): each is a step of one module's work, refused
for any other caller before anything is read; a job's end is taken once; only a session of
the job's own tenant and environment collects it; and one whose worker can't be told is
never collected. Driven through a Dispatcher, as those modules drive them: by child calls."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.processes import Liveness, ProcessIdentity, liveness, own_start, start_or_empty
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.sessions import MODULE, jobs
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog

from ..conftest import job_record

STEPS = {
    "sessions.job_started": ("runtimes",),
    "sessions.job_ended": ("runtimes",),
    "sessions.job_told": ("runtimes", "runs"),
    "sessions.jobs_to_collect": ("runtimes", "storage"),
    "sessions.job_temps": ("storage",),
    "sessions.jobs_left": ("runtimes",),
    "sessions.cancel_job": ("runs",),
}
# what each step is given, so the caller's refusal is all that can stop it
PARAMS: dict[str, dict[str, Any]] = {
    "sessions.job_started": {
        "ticket_id": "T",
        "run_id": "R",
        "operation": "echo.wait",
        "runtime": "default",
        "temp_scope": "t",
        "temp_folder": "t",
        "grants": "{}",
        "pid": 1,
        "process_started": "x",
    },
    "sessions.job_ended": {"ticket_id": "T", "status": "done"},
    "sessions.job_told": {"ticket_id": "T"},
    "sessions.jobs_to_collect": {},
    "sessions.job_temps": {},
    "sessions.jobs_left": {"runtime": "default"},
    "sessions.cancel_job": {"run_id": "R"},
}


@dataclass(frozen=True, kw_only=True)
class StepParams(Params):
    step: str = field(metadata={"help": "The step to run."})
    params: dict[str, Any] = field(default_factory=dict, metadata={"help": "Its params."})


def _module(name: str) -> ModuleSpec:
    class Caller(Handler):
        """Runs a jobs step as module `name`'s child call."""

        safety_tier = "S0"
        params_cls = StepParams

        def on_handle(self, request: Request) -> Outcome:
            p: StepParams = request.params
            child = self.context.dispatch(p.step, check=False, **p.params)
            report = {
                "ok": child.ok,
                "errors": [e.code for e in child.errors],
                "hints": [e.hint for e in child.errors],
                "report": dict(child.report),
            }
            return Outcome(report=report)

    Caller.name, Caller.module = f"{name}.step", name
    return ModuleSpec(name, ModuleConfig, (Caller,))


def dispatcher(home: Path, environment: str | None = None) -> Dispatcher:
    """A Dispatcher on acme with the sessions module and a stand-in for each module a step
    serves (and `intruder`, which none serves)."""
    tenant = TenantContext.at(home, "acme", environment=environment)
    d = Dispatcher(tenant, {}, NullRunStore(), session_id="01JSESSI0N0000000000000000")
    d.register(MODULE)
    for name in ("runtimes", "storage", "runs", "intruder"):
        d.register(_module(name))
    return d


def step(d: Dispatcher, caller: str, operation: str, /, **params: Any) -> dict[str, Any]:
    """`operation` run as module `caller`'s child call: whether it ran, its errors' codes and
    hints, and its report."""
    res: ExecutionResult = d.dispatch(f"{caller}.step", step=operation, params=params)
    assert res.status is Status.SUCCESS, res.errors
    return dict(res.report)


def _collected(d: Dispatcher) -> list[dict[str, Any]]:
    """What `sessions.jobs_to_collect` gives the runtimes module."""
    return step(d, "runtimes", "sessions.jobs_to_collect")["report"]["jobs"]


@pytest.fixture
def gone() -> ProcessIdentity:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(60)
    return ProcessIdentity(proc.pid, "a start long gone")


def recorded(home: Path, job: JobRecord) -> JobRecord:
    with SessionsCatalog.for_tenant(TenantContext.at(home, "acme")) as catalog:
        catalog.job_started(job)
    return job


@pytest.mark.parametrize("operation", sorted(STEPS))
def test_a_step_refuses_any_other_caller_before_it_reads_anything(create, operation):
    """Before any job was recorded too: the refusal comes first, and makes no catalog. The
    modules it serves get past it."""
    home = create("acme")
    d = dispatcher(home)
    others = {"runtimes", "storage", "runs", "intruder"} - set(STEPS[operation])
    for caller in sorted(others):
        assert step(d, caller, operation, **PARAMS[operation])["errors"] == ["NOT_FOR_CALLER"]
    assert not (home / "tenants" / "acme" / "catalogs" / "sessions.sqlite").exists()
    res = d.dispatch(operation, **PARAMS[operation])
    assert [e.code for e in res.errors] == ["CHILD_ONLY"]  # never a direct call either
    for caller in STEPS[operation]:
        assert "NOT_FOR_CALLER" not in step(d, caller, operation, **PARAMS[operation])["errors"]


def test_the_held_jobs_read_is_the_sessions_own_never_a_modules(create, tmp_path, gone):
    """`current()`'s read: SESSION_ONLY for a module, and the session gets only the jobs it
    holds whose worker is not gone."""
    home = create("acme")
    d = dispatcher(home)
    refused = step(d, "intruder", "sessions.held_jobs")
    assert refused["errors"] == ["SESSION_ONLY"] and "toft sessions list" in refused["hints"][0]
    assert d.session_call("sessions.held_jobs").report == {"jobs": []}  # no catalog yet
    me, this = d.session_id, ProcessIdentity(os.getpid(), start_or_empty(os.getpid()))
    running = recorded(home, job_record(temp=tmp_path, worker=this, session=me))
    recorded(home, job_record(temp=tmp_path, worker=gone, session=me))  # its worker is gone
    recorded(home, job_record(temp=tmp_path, worker=this, session="another session"))
    assert d.session_call("sessions.held_jobs").report == {"jobs": [running.run_id]}


def test_the_refusal_names_commands_that_help_and_the_caller_is_served(create):
    d = dispatcher(create("acme"))
    (hint,) = step(d, "intruder", "sessions.job_temps")["hints"]
    assert "toft sessions list" in hint and "toft runs cancel RUN_ID" in hint
    assert step(d, "storage", "sessions.job_temps")["report"] == {"scopes": []}


def test_a_jobs_end_takes_a_known_status_only_and_once(create, tmp_path, gone):
    home = create("acme")
    d = dispatcher(home)
    job = recorded(home, job_record(temp=tmp_path, worker=gone))
    ended = "sessions.job_ended"
    said = step(d, "runtimes", ended, ticket_id=job.ticket_id, status="finished")
    assert said["errors"] == ["INVALID_PARAMS"]
    said = step(d, "runtimes", ended, ticket_id=job.ticket_id, status="done")
    assert said["report"]["claimed"] is True and said["report"]["status"] == "done"
    again = step(d, "runtimes", ended, ticket_id=job.ticket_id, status="lost")
    assert again["report"]["claimed"] is False and again["report"]["status"] == "done"


def test_a_job_whose_end_was_taken_is_a_session_s_until_all_of_it_was_told(create, tmp_path, gone):
    """Its main may be killed between the two, and the next session goes on: so every sweep keeps
    its temp scope until then."""
    d = dispatcher(home := create("acme"))
    job = recorded(home, job_record(temp=tmp_path, worker=gone, main=gone))
    step(d, "runtimes", "sessions.job_ended", ticket_id=job.ticket_id, status="done")
    assert [(j["run_id"], j["status"]) for j in _collected(d)] == [(job.run_id, "done")]
    assert step(d, "storage", "sessions.job_temps")["report"] == {"scopes": [job.temp_scope]}
    begun = step(d, "runtimes", "sessions.job_finishing", ticket_id=job.ticket_id)["report"]
    assert (begun["claimed"], begun["status"], begun["tries"]) == (True, "done", 1)
    for told in (True, False):  # once
        said = step(d, "runtimes", "sessions.job_told", ticket_id=job.ticket_id)
        assert said["report"] == {"told": told}
    assert _collected(d) == []
    assert step(d, "storage", "sessions.job_temps")["report"] == {"scopes": []}
    begun = step(d, "runtimes", "sessions.job_finishing", ticket_id=job.ticket_id)["report"]
    assert begun["claimed"] is False


def test_a_job_that_runs_is_not_told_of_without_its_status(create, tmp_path, gone):
    d = dispatcher(home := create("acme"))
    job = recorded(home, job_record(temp=tmp_path, worker=gone, main=gone))
    said = step(d, "runtimes", "sessions.job_told", ticket_id=job.ticket_id)
    assert said["report"] == {"told": False} and len(_collected(d)) == 1
    said = step(d, "runtimes", "sessions.job_told", ticket_id=job.ticket_id, status="lost")
    assert said["report"] == {"told": True} and _collected(d) == []


def test_a_main_that_lives_lets_go_of_a_job_it_could_not_tell_all_of(create, tmp_path, gone):
    """Its next call finishes it then, as a session after it would."""
    d = dispatcher(home := create("acme"))
    me = ProcessIdentity(os.getpid(), start_or_empty(os.getpid()))
    job = recorded(home, job_record(temp=tmp_path, worker=gone, main=me))
    step(d, "runtimes", "sessions.job_ended", ticket_id=job.ticket_id, status="done")
    assert _collected(d) == []  # main still tells of it
    said = step(d, "runtimes", "sessions.job_told", ticket_id=job.ticket_id, whole=False)
    assert said["report"] == {"told": False}
    assert [(j["run_id"], j["let_go"]) for j in _collected(d)] == [(job.run_id, True)]


def test_the_jobs_left_in_a_runtime_are_those_whose_worker_may_run_and_whose_main_does_not(
    create, tmp_path, gone
):
    """A change of the runtime waits for them. A main that runs holds the runtime itself."""
    d = dispatcher(home := create("acme"))
    this = ProcessIdentity(os.getpid(), start_or_empty(os.getpid()))
    unknown = ProcessIdentity(os.getpid(), "")  # a process has the number, and may be another
    lives = {
        "running": (this, gone),
        "main unknown": (this, unknown),
        "worker unknown": (unknown, gone),
        "main runs": (this, this),
        "worker gone": (gone, gone),
    }
    run = {
        name: recorded(home, job_record(temp=tmp_path, worker=worker, main=main)).run_id
        for name, (worker, main) in lives.items()
    }
    other = recorded(home, job_record(temp=tmp_path, worker=this, main=gone, runtime="erp"))

    def left(runtime: str) -> dict[str, Any]:
        report = step(d, "runtimes", "sessions.jobs_left", runtime=runtime)["report"]
        return {key: sorted(runs) for key, runs in report.items()}

    assert left("default") == {
        "runs": sorted([run["running"], run["main unknown"]]),
        "unsure": [run["worker unknown"]],
    }
    assert left("erp") == {"runs": [other.run_id], "unsure": []}
    assert left("none") == {"runs": [], "unsure": []}


@pytest.fixture
def worker(process_watch) -> ProcessIdentity:
    """A job's worker that hears no stop."""
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    process_watch(proc.pid)
    return ProcessIdentity(proc.pid, start_or_empty(proc.pid))


def test_a_cancelled_job_is_left_until_its_worker_is_gone(
    create, tmp_path, gone, worker, process_watch
):
    """The cancel takes the job's end first, and then its worker has 5 s to stop."""
    d = dispatcher(home := create("acme"))
    job = recorded(home, job_record(temp=tmp_path, worker=worker, main=gone))
    step(d, "runtimes", "sessions.job_ended", ticket_id=job.ticket_id, status="cancelled")
    left = ("runtimes", "sessions.jobs_left")
    assert step(d, *left, runtime="default")["report"]["runs"] == [job.run_id]
    killed = process_watch(worker.pid)
    killed.end()
    assert killed.gone_within(30)
    assert step(d, *left, runtime="default")["report"]["runs"] == []


def test_a_cancel_is_done_once_the_worker_it_ended_is_gone(
    create, tmp_path, gone, worker, monkeypatch
):
    """So a change of the runtime that comes next finds none of its files in use. A system ends a
    process a moment after it is asked to."""
    end = jobs.end

    def later(identity: ProcessIdentity) -> bool:
        threading.Timer(0.3, end, [identity]).start()
        return True

    d = dispatcher(home := create("acme"))
    missing = tmp_path / "gone"  # its temp scope: nothing there to tell it to stop with
    job = recorded(home, job_record(temp=missing, worker=worker, main=gone))
    with monkeypatch.context() as patched:
        patched.setattr(jobs, "end", later)
        got = step(d, "runs", "sessions.cancel_job", run_id=job.run_id)["report"]
    assert (got["stopped"], got["still_runs"]) == (False, False)
    assert liveness(worker) is Liveness.GONE


@pytest.mark.parametrize("takes", ["done", None])
def test_a_main_that_lives_takes_the_end_of_a_job_that_answered(
    create, tmp_path, gone, monkeypatch, takes
):
    """It has the job's answer, and a job that failed by itself is not `cancelled`: a cancel waits
    for it a while, and then takes the end itself."""
    d = dispatcher(home := create("acme"))
    here = ProcessIdentity(os.getpid(), own_start())
    job = recorded(home, job_record(temp=tmp_path, worker=gone, main=here))

    def main() -> None:
        with SessionsCatalog.for_tenant(TenantContext.at(home, "acme")) as catalog:
            catalog.job_ended(job.ticket_id, JobStatus(takes))

    late = threading.Timer(0.5, main if takes else lambda: None)
    with monkeypatch.context() as patched:
        patched.setattr(jobs, "STOP_WAIT_S", 30 if takes else 0.2)
        late.start()
        got = step(d, "runs", "sessions.cancel_job", run_id=job.run_id)["report"]
        late.join()
    assert got["stopped"] is True and got["status"] == (takes or "cancelled")


def test_a_job_an_older_toft_ended_is_told_and_one_it_left_running_is_not(create, tmp_path, gone):
    """An older toft told of an end before it took it, or not at all."""
    d = dispatcher(home := create("acme"))
    jobs = [recorded(home, job_record(temp=tmp_path, worker=gone, main=gone)) for _ in range(2)]
    step(d, "runtimes", "sessions.job_ended", ticket_id=jobs[0].ticket_id, status="done")
    path = home / "tenants" / "acme" / "catalogs" / "sessions.sqlite"
    with contextlib.closing(sqlite3.connect(path)) as con:
        con.executescript(
            "DROP INDEX jobs_untold; ALTER TABLE jobs DROP COLUMN told; PRAGMA user_version = 4;"
        )
    assert [j["run_id"] for j in _collected(dispatcher(home))] == [jobs[1].run_id]


def test_only_a_session_of_the_jobs_own_environment_collects_it(create, tmp_path, gone):
    """Ticket 30's review: a job started in prod was collected by a dev command, and its
    writes recorded as dev's. It waits for a prod session."""
    home = create("acme")
    job = recorded(home, job_record(temp=tmp_path, worker=gone, environment="prod"))
    for environment in (None, "dev"):
        assert _collected(dispatcher(home, environment)) == []
    collected = _collected(dispatcher(home, "prod"))
    assert [j["run_id"] for j in collected] == [job.run_id]
    assert (collected[0]["tenant"], collected[0]["environment"]) == ("acme", "prod")
