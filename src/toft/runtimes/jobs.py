"""Jobs, from main's side (the design, "Sessions": jobs outlive the kernel that started them).

A job is a one-shot runtime call; a cursor never is. As its worker starts, the executor writes
the job's grant record (`record_started`, through `sessions.job_started`): the ticket id, the
deferred writes it may still have main apply with their allocated ids, its temp scope, and its
worker's identity. No secret goes in it, and never the ticket. A job one of whose deferred
writes holds a secret (a secret field, or a value the call met as one) ends with main instead,
as a cursor does (the owner's call): its record keeps no deferred write, and once main is gone
its run is JOB_ENDED_WITH_MAIN, to be run again.

When main lives, the executor takes the job's end once (`sessions.job_ended`) and applies its
result as any call's. When main is gone (a kernel restarted, a process killed), the job runs to
its end all the same, and a session finishes it (`collect`, the session runs
`runtimes.collect`), once its worker and main are both gone, in this order:

1. it takes the job's temp scope over from the session that is gone
   (`storage.temp_take_over`), so the files the job staged there are its own to move into
   place. While another session has it (SESSION_LIVE), that one finishes the job;
2. it begins (`sessions.job_finishing`; from here the job can't be cancelled), and reads the
   result the worker kept there (`toft.dispatch.jobs`). One whose worker never had the ticket,
   as main died just before it was sent, ends here: its run is `interrupted`
   (`runs.job_unbegun`), as nothing of it ran;
3. it holds the result against the grant record (TICKET_MISMATCH for another ticket; an
   effect the record does not grant, or whose grant is used, is never applied), applies it
   through the normal gates, and finishes the job's run with the worker's log as its run log.
   What each effect gave is kept as it is applied (`sessions.job_effect_applied`);
4. it takes the job's end, once, and discards the temp scope, as a live call does.

Until its end is taken the job counts as running, so every sweep keeps its temp scope. So a
session that dies on the way, or is stopped with Ctrl-C, leaves the job to the next one, or to
its own next call, which goes on from there: an effect that was applied is not applied again,
and the one that was being applied is, for which storage knows a file it had moved already. A
job whose next effect ended `MAX_TRIES` sessions is ended without it (EFFECTS_GIVEN_UP).

**In an archived tenant a job that has ended waits.** Nothing there changes, so what the job made
could not be put in place, and to end its run would lose it. A session that opened once the tenant
was archived leaves every such job as it is, and says so; the first one to open once the tenant is
back finishes it. A session that was open already goes on as it began, with this too."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from toft.contracts import ExecutionResult, Issue, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Handler, HandlerContext, Outcome, Request, refuse_unless_session
from toft.dispatch.apply import Progress
from toft.dispatch.calls import Temp
from toft.dispatch.finishing import said_when_slow
from toft.dispatch.jobs import (
    JobGrants,
    JobReport,
    finish_job,
    mark_unsent,
    never_began,
    read_result,
)

JOB_STARTED = "sessions.job_started"
JOB_ENDED = "sessions.job_ended"
TO_COLLECT = "sessions.jobs_to_collect"
JOB_RUNNING = "runs.job_running"
JOB_UNBEGUN = "runs.job_unbegun"
JOB_FINISHING = "sessions.job_finishing"
EFFECT_APPLIED = "sessions.job_effect_applied"
TAKE_OVER = "storage.temp_take_over"
MAX_TRIES = 5  # how many sessions may end on one effect of a job before it is given up

_finishing: set[str] = set()  # the tickets of the jobs this process is finishing now
_finishing_guard = threading.Lock()


def record_started(
    context: HandlerContext,
    ticket: Ticket,
    granted: JobGrants,
    temp: Temp,
    spawned: Mapping[str, Any],
    installed: str,
) -> None:
    """Write the job's grant record (`temp`: its temp scope; `spawned`: env_spawn's report,
    which names the worker and says whether it ends with main; `installed`: what was
    installed for the call, as its run's history keeps it), and first that its worker has no
    ticket yet: what a later session finds, should main die here."""
    mark_unsent(temp.scoped(writable=True))
    context.dispatch(
        JOB_STARTED,
        ticket_id=ticket.ticket_id,
        run_id=ticket.run_id,
        operation=ticket.operation,
        runtime=ticket.runtime or "",
        installed=installed,
        temp_scope=temp.scope,
        temp_folder=str(temp.path),
        grants=granted.text,
        ends_with_main=bool(spawned["ends_with_main"]),
        pid=int(spawned["pid"]),
        process_started=str(spawned.get("started") or ""),
        job_object=spawned.get("job_object"),
    )
    # its run shows as running while its worker lives, main gone or not; where no run
    # history is kept (no runs module) there is no run to show
    context.dispatch(
        JOB_RUNNING,
        check=False,
        run_id=ticket.run_id,
        pid=int(spawned["pid"]),
        process_started=str(spawned.get("started") or ""),
        runtime=ticket.runtime or None,
    )


def take_end(context: HandlerContext, ticket_id: str, status: str) -> bool:
    """Take the job's end once (`done`, `cancelled` or `lost`); False when it was not
    running any more (it was cancelled, or another session took it)."""
    ended = context.dispatch(JOB_ENDED, ticket_id=ticket_id, status=status)
    return bool(ended.report["claimed"])


@dataclass(frozen=True)
class Finished:
    """What the collect says of a job it finished: its run and operation, how the run ended, and
    the files it wrote, if any, as the call's own report lists them."""

    run_id: str
    operation: str
    status: str
    files: list[dict[str, Any]] | None = None
    warnings: tuple[Issue, ...] = ()  # said by the collect, and no part of its list

    def to_dict(self) -> dict[str, Any]:
        listed = {name: value for name, value in vars(self).items() if value is not None}
        del listed["warnings"]
        return listed


def collect(context: HandlerContext) -> tuple[list[Finished], list[Issue]]:
    """Finish every job whose worker and main are both gone: each one finished here, and a
    warning for each that has to wait, as something of toft's own can't be used now, or that
    its end warned of."""
    jobs = [JobReport.from_dict(j) for j in context.dispatch(TO_COLLECT).report["jobs"]]
    finished, warnings = [], []
    for job in jobs:
        try:
            ended = _collect_one(context, job)
        except HandlerError as exc:
            what = f"the job of run {job.run_id} ({job.operation}) waits to be finished"
            warnings.append(Issue(exc.code, f"{what}: {exc.message}", exc.hint, exc.category))
            continue
        if ended is not None:
            finished.append(ended)
            warnings += ended.warnings
    return finished, warnings


def _collect_one(context: HandlerContext, job: JobReport) -> Finished | None:
    """Finish one job, once: None when another session has it, or took its end first, or
    another thread of this process is finishing it."""
    mine = False
    try:
        with _finishing_guard:
            mine = job.ticket_id not in _finishing
            _finishing.add(job.ticket_id)
        return _finish(context, job) if mine else None
    finally:  # Ctrl-C too: this session's next call goes on with it
        if mine:
            _finishing.discard(job.ticket_id)


def _finish(context: HandlerContext, job: JobReport) -> Finished | None:
    taken = _took_over(context, job)
    if taken is None:
        return None
    progress = None
    if taken:
        begun = context.dispatch(JOB_FINISHING, ticket_id=job.ticket_id).report
        if begun["claimed"]:
            progress = _progress(context, job, begun)
        else:  # it was cancelled meanwhile: what it staged is of no use
            context.dispatch("storage.temp_discard", check=False, scope=job.temp_scope)
            return None
    problem = _ended_with_main(job) if job.ends_with_main else _lost(job)
    try:
        kept = read_result(job.temp_folder)
    except HandlerError as exc:  # a file that is no result: the run fails with what it was
        kept, problem = None, exc
    if taken and kept is None and never_began(job.temp_folder):
        return _end_unbegun(context, job)
    status = "done" if kept is not None else "lost"
    # Its end first where no session goes on with it after this one: with no temp scope to
    # have, only the end makes the job this session's; and one given up is never tried again.
    end_first = progress is None or progress.give_up
    if end_first and not take_end(context, job.ticket_id, status):
        return None
    with said_when_slow(job.operation):
        finished = finish_job(context, job, kept, problem, progress)
    if not end_first:
        take_end(context, job.ticket_id, status)
    if taken:
        # one the OS will not delete yet is this session's closing sweep's
        context.dispatch("storage.temp_discard", check=False, scope=job.temp_scope)
    return Finished(
        finished.run_id, finished.operation, finished.status.value, finished.report.get("files")
    )


def _end_unbegun(context: HandlerContext, job: JobReport) -> Finished:
    """End a job whose worker never had its ticket: its run is `interrupted`. The run first: a
    session that dies in between, or can't end it now, leaves the job to the next, which ends
    no run twice."""
    ended = context.dispatch(JOB_UNBEGUN, run_id=job.run_id)
    take_end(context, job.ticket_id, "lost")
    context.dispatch("storage.temp_discard", check=False, scope=job.temp_scope)
    return Finished(job.run_id, job.operation, "interrupted", warnings=ended.warnings)


def _progress(context: HandlerContext, job: JobReport, begun: Mapping[str, Any]) -> Progress:
    """How far the sessions that began to finish `job` before got (`begun`: what
    `sessions.job_finishing` says), and how this one keeps what it applies."""

    def keep(place: int, result: ExecutionResult) -> None:
        text = json.dumps(result.to_dict(), default=str)
        # not kept, it only matters if this session dies too: never why the job fails
        context.dispatch(
            EFFECT_APPLIED, check=False, ticket_id=job.ticket_id, place=place, result=text
        )

    applied = {
        place: ExecutionResult.from_dict(json.loads(text), "an effect applied before")
        for place, text in begun["applied"]
    }
    return Progress(applied, keep, give_up=begun["tries"] > MAX_TRIES)


def _took_over(context: HandlerContext, job: JobReport) -> bool | None:
    """Take the job's temp scope over, with the files it staged: whether it is this
    session's now. None when another session has the scope (SESSION_LIVE, or it took the
    job's end meanwhile), so the job is that one's. When its lock or the catalog can't be
    used now, that is raised: a later try may do better. A scope that no try can take (gone,
    or no scope of a job's) stops nothing: the run then ends with what is wrong."""
    try:
        return bool(context.dispatch(TAKE_OVER, scope=job.temp_scope).report["taken"])
    except HandlerError as exc:
        if exc.category is ErrorCategory.RESOURCE:
            raise
        return None if exc.category is ErrorCategory.CONFLICT else False


def _lost(job: JobReport) -> HandlerError:
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "JOB_LOST",
        f"the job {job.operation} ended without a result, after the session that started "
        "it was gone",
        "Its worker crashed or was ended before it could keep its result, so main wrote nothing "
        "for it; a lake table it had written itself keeps those rows. Its log: toft runs log "
        f"{job.run_id}. Run the call again.",
    )


def _ended_with_main(job: JobReport) -> HandlerError:
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "JOB_ENDED_WITH_MAIN",
        f"the job {job.operation} ended with the session that started it, before its "
        "result was applied",
        "A job ends with its kernel when a deferred write it asks for holds a secret (toft "
        "keeps no secret for a later session), or when its kernel ran in a Windows job object "
        "that let nothing break away. Nothing it would have written was done. Run the call "
        f"again; what it was given: toft runs show {job.run_id}",
    )


class Collect(Handler):
    """Finish the jobs whose session is gone, each once.

    What the session runs as it opens and before each call (`toft.session`), so a job a
    restarted kernel left applies its result once. In an archived tenant it finishes none and
    lists them (`waiting`)."""

    name = "runtimes.collect"
    module = "runtimes"
    safety_tier = "S0"  # the end of a gone call; an archived tenant's session asks what waits
    hidden = True
    child_only = True
    session_runs = True  # Dispatcher.session_call runs it
    recorded = False  # the job's own run is finished, never a run of this

    def on_handle(self, request: Request) -> Outcome:
        refuse_unless_session(
            request,
            self.name,
            "Nothing to do: a session finishes the jobs left to it. See them with: toft "
            "sessions list",
        )
        home = self.context.tenant.session_tenant
        if home.read_only:
            return Outcome(report={"collected": []})
        if home.archived:
            jobs = self.context.dispatch(TO_COLLECT).report["jobs"]
            waiting = [{"run_id": job["run_id"], "operation": job["operation"]} for job in jobs]
            return Outcome(report={"collected": [], "waiting": waiting})
        finished, warnings = collect(self.context)
        report = {"collected": [job.to_dict() for job in finished]}
        return Outcome(report=report, warnings=tuple(warnings))


HANDLERS: tuple[type[Handler], ...] = (Collect,)
