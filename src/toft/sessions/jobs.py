"""Jobs in the `sessions` catalog (the design, "Sessions": jobs outlive the kernel that
started them): the grant record main writes as a job starts, the claim that takes its end
once, what the sweeps keep, and the cancel.

These are hidden steps of other modules' work, never runs of their own, each for the module
that takes it: `job_started`, `job_ended` and `jobs_to_collect` for the runtimes module (its
executor, and the collect a session runs), `job_temps` for storage's sweeps, `cancel_job` for
`runs.cancel`. A job's worker is named by its identity (`toft.core.processes`), so any
process tells whether it still runs, and ends it."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import personal_read_only
from toft.core.processes import Liveness, end, liveness, start_or_empty
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.jobs import ask_to_stop
from toft.sessions import catalog as sessions_catalog
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog

STOP_WAIT_S = 5.0  # how long a cancel waits for a worker told to stop, before it ends it
_POLL_S = 0.1


@dataclass(frozen=True, kw_only=True)
class JobStartedParams(Params):
    ticket_id: str = field(metadata={"help": "The job's ticket id."})
    run_id: str = field(metadata={"help": "Its run."})
    operation: str = field(metadata={"help": "Its operation."})
    runtime: str = field(metadata={"help": "The runtime it runs in."})
    temp_scope: str = field(metadata={"help": "Its temp scope's name."})
    temp_folder: str = field(metadata={"help": "Its temp scope's folder."})
    grants: str = field(metadata={"help": "JSON: its caller, planned_at and deferred writes."})
    ends_with_main: bool = field(
        default=False, metadata={"help": "Its worker ends with main: nothing of it outlives it."}
    )
    pid: int = field(metadata={"help": "Its worker's pid."})
    process_started: str = field(metadata={"help": "When its worker started (its identity)."})
    job_object: str | None = field(default=None, metadata={"help": "Windows: its job's name."})


@dataclass(frozen=True, kw_only=True)
class JobEndedParams(Params):
    ticket_id: str = field(metadata={"help": "The job's ticket id."})
    status: str = field(metadata={"help": "done, cancelled or lost."})


@dataclass(frozen=True, kw_only=True)
class CancelJobParams(Params):
    run_id: str = field(metadata={"help": "The run of a running job."})


class _JobStep(Handler):
    """A step of another module's work on the jobs table."""

    module = "sessions"
    safety_tier = "S0"  # a call's own bookkeeping: a job still runs on an archived tenant
    hidden = True
    child_only = True
    recorded = False
    callers: tuple[str, ...] = ("runtimes",)

    @property
    def home(self) -> TenantContext:
        """Where the jobs are recorded: where their temp scopes are, the session's own
        tenant for personal read from a tenant session (`TenantContext.temp_home`)."""
        tenant: TenantContext = self.context.tenant
        return tenant.temp_home or tenant

    def catalog(self, request: Request) -> SessionsCatalog:
        if request.caller not in self.callers:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "NOT_FOR_CALLER",
                f"{self.name} is a step of the {' or '.join(self.callers)} module's work, not "
                f"for {request.caller or 'a direct call'}",
                "Nothing to do here: toft runs runtime calls, and cancels them with: toft runs "
                "cancel RUN_ID",
            )
        if self.home.read_only:
            raise personal_read_only(self.home.name, self.name)
        return SessionsCatalog.for_tenant(self.home)


class JobStarted(_JobStep):
    """Write a job's grant record as it starts, held by this session, run by this process."""

    name = "sessions.job_started"
    params_cls = JobStartedParams

    def on_handle(self, request: Request) -> Outcome:
        p: JobStartedParams = request.params
        me = os.getpid()
        job = JobRecord(
            ticket_id=p.ticket_id,
            run_id=p.run_id,
            operation=p.operation,
            session=self.context.dispatcher.session_id,
            started_by=self.context.dispatcher.session_id,
            runtime=p.runtime,
            temp_scope=p.temp_scope,
            temp_folder=p.temp_folder,
            grants=p.grants,
            ends_with_main=p.ends_with_main,
            pid=p.pid,
            process_started=p.process_started,
            job_object=p.job_object,
            main_pid=me,
            main_started=start_or_empty(me),
            status=JobStatus.RUNNING,
            started_at=_now(),
        )
        with self.catalog(request) as catalog:
            catalog.job_started(job)
        return Outcome(report=job_report(job))


class JobEnded(_JobStep):
    """Take a running job's end, once: `done` (its result is applied), `cancelled` or
    `lost`. `claimed` is False when it was not running any more (cancelled meanwhile, or
    another session took it first): its effects must not be applied."""

    name = "sessions.job_ended"
    params_cls = JobEndedParams

    def on_handle(self, request: Request) -> Outcome:
        p: JobEndedParams = request.params
        status = JobStatus(p.status)
        with self.catalog(request) as catalog:
            claimed = catalog.job_ended(p.ticket_id, status)
            now = claimed or catalog.job(p.ticket_id)
        if now is None:
            raise _no_job(p.ticket_id)
        return Outcome(report={**job_report(now), "claimed": claimed is not None})


class JobsToCollect(_JobStep):
    """The running jobs whose worker and main are both gone: a session finishes them (reads
    their result once, and applies it)."""

    name = "sessions.jobs_to_collect"

    def on_handle(self, request: Request) -> Outcome:
        catalog = SessionsCatalog.existing(self.home)
        if catalog is None:
            return Outcome(report={"jobs": []})
        self.catalog(request)  # the caller's check
        with catalog:
            jobs = catalog.running_jobs()
        found = [(j, liveness(j.worker), liveness(j.main)) for j in jobs]
        gone = [j for j, worker, main in found if worker is main is Liveness.GONE]
        # a worker or main whose start can't be told may still run: never collected
        unknown = [j for j, worker, main in found if Liveness.UNKNOWN in (worker, main)]
        report = {"jobs": [job_report(j) for j in gone], "unknown": [j.run_id for j in unknown]}
        return Outcome(report=report)


class JobTemps(_JobStep):
    """The temp scopes of the jobs still running: every sweep keeps them."""

    name = "sessions.job_temps"
    callers = ("storage",)

    def on_handle(self, request: Request) -> Outcome:
        catalog = SessionsCatalog.existing(self.home)
        if catalog is None:
            return Outcome(report={"scopes": []})
        self.catalog(request)
        with catalog:
            scopes = sorted({j.temp_scope for j in catalog.running_jobs()})
        return Outcome(report={"scopes": scopes})


class CancelJob(_JobStep):
    """Cancel a running job: take its end (`cancelled`), tell its worker to stop, then end
    the worker and what it started (`toft.core.processes.end`) once it has had `STOP_WAIT_S`.
    NOT_A_RUNNING_JOB for a run that is no running job."""

    name = "sessions.cancel_job"
    params_cls = CancelJobParams
    callers = ("runs",)

    def on_handle(self, request: Request) -> Outcome:
        p: CancelJobParams = request.params
        catalog = SessionsCatalog.existing(self.home)
        if catalog is None:
            raise not_a_running_job(p.run_id)
        self.catalog(request)
        with catalog:
            job = catalog.job_of_run(p.run_id)
            claimed = None if job is None else catalog.job_ended(job.ticket_id, JobStatus.CANCELLED)
        if claimed is None:
            raise not_a_running_job(p.run_id)
        told = ask_to_stop(claimed.temp_folder)
        stopped = _gone_within(claimed, STOP_WAIT_S if told else 0.0)
        ended = end(claimed.worker)  # what it started too, whether it stopped or not
        report = {**job_report(claimed), "told": told, "stopped": stopped, "ended": ended}
        return Outcome(report=report)


def _gone_within(job: JobRecord, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while liveness(job.worker) is not Liveness.GONE:
        if time.monotonic() >= deadline:
            return False
        time.sleep(_POLL_S)
    return True


def job_report(job: JobRecord) -> dict[str, Any]:
    return {
        "ticket_id": job.ticket_id,
        "run_id": job.run_id,
        "operation": job.operation,
        "session": job.session,
        "runtime": job.runtime,
        "temp_scope": job.temp_scope,
        "temp_folder": job.temp_folder,
        "grants": job.grants,
        "ends_with_main": job.ends_with_main,
        "pid": job.pid,
        "status": job.status.value,
        "started_at": job.started_at,
        "ended_at": job.ended_at,
    }


def _now() -> str:
    return sessions_catalog.now().isoformat(timespec="seconds")


def not_a_running_job(run_id: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "NOT_A_RUNNING_JOB",
        f"run {run_id} is not a running job",
        "Only a runtime call that is still running can be cancelled (a cursor closes with "
        "its session). See what it did: toft runs show RUN_ID; see the running jobs: toft "
        "sessions list",
    )


def _no_job(ticket_id: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "JOB_NOT_FOUND",
        f"no job has ticket {ticket_id}",
        "This is a toft bug: report it.",
    )


HANDLERS: tuple[type[Handler], ...] = (JobStarted, JobEnded, JobsToCollect, JobTemps, CancelJob)
