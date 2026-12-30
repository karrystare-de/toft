"""Jobs in the `sessions` catalog (the design, "Sessions": jobs outlive the kernel that
started them): the grant record main writes as a job starts, the claim that takes its end
once, what the sweeps keep, and the cancel.

These are hidden steps of other modules' work, never runs of their own, each for the module
that takes it: `job_started`, `job_ended`, `job_effects_applied`, `job_told` and `jobs_to_collect`
for the runtimes module (its executor, and the collect a session runs, which also takes
`job_finishing`: what a session that dies meanwhile leaves the next one to go on from) and
`jobs_left` for its changes, which wait for the jobs that go on in a runtime, `job_told`
for the runs module's cancel too, `job_temps` for storage's sweeps (and
`jobs_to_collect`, for the temp scopes a session may take over), `running_job` and
`cancel_job` for the runs module (`runs.show` and `runs.log`, `runs.cancel`). A job's worker is
named by its identity (`toft.core.processes`), so any process tells whether it still runs, and
ends it."""

from __future__ import annotations

import os
import time
from collections.abc import Collection
from dataclasses import asdict, dataclass, field
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import PERSONAL, personal_read_only
from toft.core.processes import Liveness, ProcessIdentity, end, liveness, own_start
from toft.core.tenant import TenantContext
from toft.dispatch import (
    Handler,
    Outcome,
    Request,
    refuse_unless_caller,
    refuse_unless_session,
)
from toft.dispatch.jobs import STOP_WAIT_S, JobReport, ask_to_stop, whole_answer
from toft.dispatch.writes import read_writes
from toft.sessions import catalog as sessions_catalog
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog

_POLL_S = 0.1


@dataclass(frozen=True, kw_only=True)
class JobStartedParams(Params):
    ticket_id: str = field(metadata={"help": "The job's ticket id."})
    run_id: str = field(metadata={"help": "Its run."})
    operation: str = field(metadata={"help": "Its operation."})
    runtime: str = field(metadata={"help": "The runtime it runs in."})
    installed: str = field(default="", metadata={"help": "What was installed for it."})
    temp_scope: str = field(metadata={"help": "Its temp scope's name."})
    temp_folder: str = field(metadata={"help": "Its temp scope's folder."})
    grants: str = field(metadata={"help": "JSON: its caller, planned_at and deferred writes."})
    ends_with_main: bool = field(
        default=False, metadata={"help": "Its worker ends with main: nothing of it outlives it."}
    )
    pid: int = field(metadata={"help": "Its worker's pid."})
    process_started: str = field(metadata={"help": "When its worker started (its identity)."})
    job_object: str | None = field(default=None, metadata={"help": "Windows: its job's name."})
    main_started: str | None = field(
        default=None, metadata={"help": "When main started (its identity); None: this process."}
    )


@dataclass(frozen=True, kw_only=True)
class JobEndedParams(Params):
    ticket_id: str = field(metadata={"help": "The job's ticket id."})
    status: JobStatus = field(metadata={"help": "done, cancelled or lost."})


@dataclass(frozen=True, kw_only=True)
class JobToldParams(Params):
    ticket_id: str = field(metadata={"help": "The job's ticket id."})
    status: JobStatus | None = field(
        default=None, metadata={"help": "How it ended, when nobody took its end yet."}
    )
    whole: bool = field(
        default=True, metadata={"help": "False: a part is left, for main's next call to tell."}
    )


@dataclass(frozen=True, kw_only=True)
class JobFinishingParams(Params):
    ticket_id: str = field(metadata={"help": "The job's ticket id."})


@dataclass(frozen=True, kw_only=True)
class JobEffectsParams(Params):
    ticket_id: str = field(metadata={"help": "The job's ticket id."})
    place: int = field(metadata={"help": "The first deferred write's place in its result, from 0."})
    results: tuple[str, ...] = field(
        metadata={"help": "JSON: the ExecutionResult that it and each one after it gave."}
    )


@dataclass(frozen=True, kw_only=True)
class JobRunParams(Params):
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
        """Where the jobs are recorded: where their temp scopes are."""
        tenant: TenantContext = self.context.tenant
        return tenant.session_tenant

    def refuse_other_callers(self, request: Request) -> None:
        """NOT_FOR_CALLER for any module but those it serves, first of all."""
        refuse_unless_caller(
            request,
            self.name,
            self.callers,
            "Nothing to do here: toft writes the jobs table itself. See the running jobs "
            "with: toft sessions list; stop one with: toft runs cancel RUN_ID",
        )

    def catalog(self, request: Request) -> SessionsCatalog:
        """The jobs' catalog, to write in: made when there is none yet."""
        self.refuse_other_callers(request)
        if self.home.read_only:
            raise personal_read_only(self.home.name, self.name)
        return SessionsCatalog.for_tenant(self.home)

    def existing(self, request: Request) -> SessionsCatalog | None:
        """The jobs' catalog when there is one, to read in (None: no job was ever recorded)."""
        self.refuse_other_callers(request)
        return SessionsCatalog.existing(self.home)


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
            tenant=self.context.tenant.name,
            environment=self.context.tenant.environment,
            runtime=p.runtime,
            installed=p.installed,
            temp_scope=p.temp_scope,
            temp_folder=p.temp_folder,
            grants=p.grants,
            ends_with_main=p.ends_with_main,
            pid=p.pid,
            process_started=p.process_started,
            job_object=p.job_object,
            main_pid=me,
            main_started=own_start() if p.main_started is None else p.main_started,
            status=JobStatus.RUNNING,
            started_at=_now(),
        )
        with self.catalog(request) as catalog:
            catalog.job_started(job)
        return Outcome(report=job_report(job))


class JobEnded(_JobStep):
    """Take a running job's end, once: `done` (its result is applied), `cancelled` or
    `lost`. `claimed` is False when it was not running any more (cancelled meanwhile, or
    another session took it first): its effects must not be applied. The job is kept until all of
    its end was told (`sessions.job_told`)."""

    name = "sessions.job_ended"
    params_cls = JobEndedParams

    def on_handle(self, request: Request) -> Outcome:
        p: JobEndedParams = request.params
        with self.catalog(request) as catalog:
            claimed = catalog.job_ended(p.ticket_id, p.status)
            now = claimed or catalog.job(p.ticket_id)
        if now is None:
            raise _no_job(p.ticket_id)
        return Outcome(report={**job_report(now), "claimed": claimed is not None})


class JobTold(_JobStep):
    """All that keeps how a run ended was told of a job's end: nothing of it is left to do, and its
    temp scope may go. `told` is False when it was told before. With `whole=False` a part is left:
    main, which lives, lets go of the job, so its next call finishes it as a later session would."""

    name = "sessions.job_told"
    params_cls = JobToldParams
    callers = ("runtimes", "runs")

    def on_handle(self, request: Request) -> Outcome:
        p: JobToldParams = request.params
        with self.catalog(request) as catalog:
            if not p.whole:
                catalog.job_let_go(p.ticket_id)
            told = p.whole and catalog.job_told(p.ticket_id, p.status) is not None
        return Outcome(report={"told": told})


class JobFinishing(_JobStep):
    """Begin to finish a job whose worker and main are both gone, before its result is
    applied: its `status` (one whose end was taken is told of it still), how many `tries` that
    makes since a deferred write of it was last applied, and each one applied so far (`applied`:
    its place, what it gave). Every sweep keeps its temp scope, and another session goes on with it
    if this one dies, but it can't be cancelled any more. `claimed` is False when all of its end was
    told."""

    name = "sessions.job_finishing"
    params_cls = JobFinishingParams

    def on_handle(self, request: Request) -> Outcome:
        ticket_id = request.params.ticket_id
        with self.catalog(request) as catalog:
            job = catalog.job_finishing(ticket_id)
            applied = catalog.effects_applied(ticket_id)
        status, tries = (None, 0) if job is None else (job.status.value, job.tries)
        report = {"claimed": job is not None, "status": status, "tries": tries, "applied": applied}
        return Outcome(report=report)


class JobEffectsApplied(_JobStep):
    """Keep what deferred writes of a job gave, one after another, once they are applied."""

    name = "sessions.job_effects_applied"
    params_cls = JobEffectsParams

    def on_handle(self, request: Request) -> Outcome:
        p: JobEffectsParams = request.params
        with self.catalog(request) as catalog:
            catalog.keep_effects(p.ticket_id, p.place, p.results)
        return Outcome()


class JobsToCollect(_JobStep):
    """The jobs whose worker and main are both gone and whose end is still to be told, of this
    session's tenant, a read of personal's from it included, and environment: a session of both
    finishes them (reads their result once, and applies it, under the call's own tenant and
    environment). One whose worker or main can't be told is
    listed under `unknown`, never collected. Storage asks too: only their temp scopes may be taken
    over from the session that made them."""

    name = "sessions.jobs_to_collect"
    callers = ("runtimes", "storage")

    def on_handle(self, request: Request) -> Outcome:
        catalog = self.existing(request)
        if catalog is None:
            return Outcome(report={"jobs": [], "unknown": []})
        home, levels = self.home, (self.home.name, PERSONAL)
        with catalog:
            jobs = [
                j
                for j in catalog.untold_jobs()
                if j.tenant in levels and j.environment == home.environment
            ]
        ended = [j for j in jobs if j.ended]
        # a worker or main whose start can't be told may still run: never collected
        unknown = [j for j in jobs if Liveness.UNKNOWN in j.lives]
        report = {"jobs": [job_report(j) for j in ended], "unknown": [j.run_id for j in unknown]}
        return Outcome(report=report)


class JobTemps(_JobStep):
    """The temp scopes of the jobs still running, or whose end is still to be told: every sweep
    keeps them."""

    name = "sessions.job_temps"
    callers = ("storage",)

    def on_handle(self, request: Request) -> Outcome:
        catalog = self.existing(request)
        if catalog is None:
            return Outcome(report={"scopes": []})
        with catalog:
            scopes = sorted({j.temp_scope for j in catalog.untold_jobs()})
        return Outcome(report={"scopes": scopes})


@dataclass(frozen=True, kw_only=True)
class JobsLeftParams(Params):
    runtime: str = field(metadata={"help": "The runtime they run in."})


class JobsLeft(_JobStep):
    """The runs of the jobs that go on in a runtime though their main is gone, going by their worker
    and not by their record: a cancel takes a job's end while its worker still stops. A main that
    lives holds the runtime for its job (`toft.runtimes.locks`); its lock went with one that is
    gone. `unsure`: those whose worker this process can't tell of, which may still run."""

    name = "sessions.jobs_left"
    params_cls = JobsLeftParams

    def on_handle(self, request: Request) -> Outcome:
        p: JobsLeftParams = request.params
        catalog = self.existing(request)
        if catalog is None:
            return Outcome(report={"runs": [], "unsure": []})
        with catalog:
            jobs = [j for j in catalog.untold_jobs() if j.runtime == p.runtime]
        left: dict[Liveness, list[str]] = {state: [] for state in Liveness}
        for job in jobs:
            worker, main = job.lives
            if main is not Liveness.RUNNING:
                left[worker].append(job.run_id)
        report = {"runs": left[Liveness.RUNNING], "unsure": left[Liveness.UNKNOWN]}
        return Outcome(report=report)


class RunningJob(_JobStep):
    """The running job of a run, or none: where a log viewer reads what it writes."""

    name = "sessions.running_job"
    reads_only = True
    params_cls = JobRunParams
    callers = ("runs",)

    def on_handle(self, request: Request) -> Outcome:
        catalog = self.existing(request)
        if catalog is None:
            return Outcome(report={"job": None})
        with catalog:
            job = catalog.job_of_run(request.params.run_id)
        running = job is not None and job.status is JobStatus.RUNNING
        return Outcome(report={"job": job_report(job) if running else None})


class CancelJob(_JobStep):
    """Cancel a running job: tell its worker to stop, and give it `STOP_WAIT_S` to answer. One
    that answers, its main takes the end of, as the answer says; when that is not `cancelled`, the
    job had come to its end (`outcome`: how, by its answer), and stays as it ended: `main_lives`
    to record that, or the next call or session does. Else its end is
    taken here (`cancelled`), and its worker and what that started are ended
    (`toft.core.processes.end`). `writes`: what it said it wrote to lake tables until then.
    `still_runs`: it could not be ended, so not all of its end may be told, and its runtime stays
    its own. NOT_A_RUNNING_JOB for a run that is no running job."""

    name = "sessions.cancel_job"
    params_cls = JobRunParams
    callers = ("runs",)

    def on_handle(self, request: Request) -> Outcome:
        p: JobRunParams = request.params
        catalog = self.existing(request)
        if self.home.read_only:
            raise personal_read_only(self.home.name, self.name)
        if catalog is None:
            raise not_a_running_job(p.run_id)
        with catalog:
            job = catalog.job_of_run(p.run_id)
            if job is None or job.status is not JobStatus.RUNNING or job.tries:
                raise not_a_running_job(p.run_id, being_finished=job is not None and job.tries > 0)
            told = ask_to_stop(job.temp_folder)
            stopped = told and _answers(catalog, job)
            # before the worker is ended: a main that lives takes the temp scope away after that
            writes = [asdict(write) for write in read_writes(job.temp_folder)]
            answer = whole_answer(job.temp_folder)
            claimed = None
            if answer is None:
                claimed = catalog.job_ended(job.ticket_id, JobStatus.CANCELLED)
            now = claimed or catalog.job_of_run(p.run_id) or job
        report: dict[str, Any] = {"told": told, "stopped": stopped, "writes": writes}
        if answer is not None or now.status is JobStatus.DONE:
            outcome = None if answer is None else answer.outcome.status.value
            report |= {"outcome": outcome, "main_lives": _main_lives(job)}
            return Outcome(report={**job_report(now), **report})
        ended = end(job.worker)  # what it started too, whether it stopped or not
        still = _is_after(STOP_WAIT_S, job, (Liveness.RUNNING,))  # it takes a moment to go
        report |= {"ended": ended, "still_runs": still}
        return Outcome(report={**job_report(now), **report, "status": JobStatus.CANCELLED.value})


class HeldJobs(Handler):
    """The runs of the jobs this session holds whose worker may still run: what
    `toft.current()` shows. The session's own read, never a run (`@last-run` stays put)."""

    name = "sessions.held_jobs"
    module = "sessions"
    safety_tier = "S0"
    hidden = True
    child_only = True
    session_runs = True  # Dispatcher.session_call runs it
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        refuse_unless_session(
            request, self.name, "Nothing to do: see the running jobs with: toft sessions list"
        )
        tenant: TenantContext = self.context.tenant
        catalog = SessionsCatalog.existing(tenant.session_tenant)
        mine = self.context.dispatcher.session_id
        if catalog is None or mine is None:
            return Outcome(report={"jobs": []})
        with catalog:
            held = catalog.running_jobs(mine)
        runs = [j.run_id for j in held if liveness(j.worker) is not Liveness.GONE]
        return Outcome(report={"jobs": runs})


def _answers(catalog: SessionsCatalog, job: JobRecord) -> bool:
    """Whether the job, which was told to stop, ends by itself in `STOP_WAIT_S`; its main, while
    that lives, has as long again to take the end that the job's answer gives it."""
    lives = (Liveness.RUNNING, Liveness.UNKNOWN)
    if _is_after(STOP_WAIT_S, job, lives):
        return False
    deadline = time.monotonic() + STOP_WAIT_S
    while _main_lives(job) and time.monotonic() < deadline:
        now = catalog.job_of_run(job.run_id)
        if now is None or now.status is not JobStatus.RUNNING:
            break
        time.sleep(_POLL_S)
    return True


def _main_lives(job: JobRecord) -> bool:
    return liveness(ProcessIdentity(job.main_pid, job.main_started)) is Liveness.RUNNING


def _is_after(seconds: float, job: JobRecord, states: Collection[Liveness]) -> bool:
    """Whether the job's worker is still one of `states` after `seconds`; False as soon as not."""
    deadline = time.monotonic() + seconds
    while liveness(job.worker) in states:
        if time.monotonic() >= deadline:
            return True
        time.sleep(_POLL_S)
    return False


def job_report(job: JobRecord) -> dict[str, Any]:
    """`job` as the steps report it (`JobReport`): what its readers in other modules see."""
    return JobReport(
        ticket_id=job.ticket_id,
        run_id=job.run_id,
        operation=job.operation,
        session=job.session,
        tenant=job.tenant,
        environment=job.environment,
        runtime=job.runtime,
        installed=job.installed,
        temp_scope=job.temp_scope,
        temp_folder=job.temp_folder,
        grants=job.grants,
        ends_with_main=job.ends_with_main,
        pid=job.pid,
        status=job.status.value,
        started_at=job.started_at,
        ended_at=job.ended_at,
        let_go=job.let_go,
    ).to_dict()


def _now() -> str:
    return sessions_catalog.now().isoformat(timespec="seconds")


def not_a_running_job(run_id: str, *, being_finished: bool = False) -> HandlerError:
    now = ": its job ended, and a session puts what it made into place" if being_finished else ""
    return HandlerError(
        ErrorCategory.CONFLICT,
        "NOT_A_RUNNING_JOB",
        f"run {run_id} is not a running job{now}",
        "Only a runtime call that is still running can be cancelled; a cursor closes with its "
        f"session. See what it did: toft runs show {run_id}; the running jobs: toft sessions "
        "list",
    )


def _no_job(ticket_id: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "JOB_NOT_FOUND",
        f"no job has ticket {ticket_id}",
        "This is a toft bug: report it. The jobs recorded now: toft sessions list",
    )


HANDLERS: tuple[type[Handler], ...] = (
    JobStarted,
    JobEnded,
    JobTold,
    JobFinishing,
    JobEffectsApplied,
    JobsLeft,
    JobsToCollect,
    JobTemps,
    RunningJob,
    CancelJob,
    HeldJobs,
)
