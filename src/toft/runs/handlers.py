"""Run-history operations: `show` and `recent` (`list` and `counts` are in `listing`, `log` in
`logs`, and what every read shares in `reading`); `cancel`, which stops a running job (a runtime
call, which outlives the kernel that started it); and `session_finished`, which ends the runs
a finished session left running, its jobs still running aside."""

from __future__ import annotations

import functools
import json
import os
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from types import MappingProxyType
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import unbroken
from toft.core.params import Params
from toft.core.personal import personal_read_only
from toft.core.processes import ProcessIdentity
from toft.core.tenant import TenantContext
from toft.dispatch import (
    Handler,
    Outcome,
    Request,
    programs,
    refuse_unless_caller,
    refuse_unless_sessions_module,
)
from toft.dispatch.dispatcher import told_whole, with_progress
from toft.dispatch.jobs import JobReport, left_log
from toft.dispatch.progress import read_progress
from toft.runs import presets
from toft.runs.again import Rerun
from toft.runs.catalog import (
    CANCELLED,
    RUNNING,
    LeftRun,
    RunCatalog,
    RunHistory,
    RunRow,
    TreeRow,
    end_session,
    end_unbegun,
    job_running,
    process_runs,
    status_of,
    utc_now,
)
from toft.runs.cleaning import Gc
from toft.runs.ended import EndedRuns
from toft.runs.failing import Failures
from toft.runs.latest import LatestRuns
from toft.runs.listing import CountRuns, ListRuns, wide
from toft.runs.log_finding import LogFind
from toft.runs.logs import Log
from toft.runs.makers import RunMakers
from toft.runs.reading import (
    Read,
    Report,
    RunParams,
    duration,
    find,
    lasting,
    limit_field,
    line,
    refuse_below_one,
    running_job,
    runtime_operations,
)
from toft.runs.touching import NamedRuns, Touching
from toft.runs.usual import usually


@dataclass(frozen=True, kw_only=True)
class RecentParams(Params):
    limit: int = limit_field(10)
    top_level: bool = field(default=False, metadata={"help": "Leave child runs out."})


RECORDED_S = 10.0  # for the call whose program was ended to make good what that left, and be told


class Show(Read):
    """Show one run: its params, result, artifacts and child runs as a tree."""

    name = "runs.show"
    params_cls = RunParams

    def run(self, cat: RunCatalog | None, p: RunParams) -> Report:
        row = find(cat, p.run_id, elsewhere=self.elsewhere)
        assert cat is not None  # find raised RUN_NOT_FOUND without one
        status = status_of(row)
        job = running_job(self.context, row) if row.status == RUNNING else None
        runtimes = runtime_operations(self.context.dispatcher)
        by = cat.one("SELECT * FROM runs WHERE id = ?", (row.handed_by,), row=RunRow)
        to = cat.one("SELECT id FROM runs WHERE handed_by = ?", (row.id,))
        told = wide(row, runtimes, by.params_json if by is not None else None)
        kids = cat.query(
            "WITH RECURSIVE t(id, depth, path) AS ("
            " SELECT id, 1, id FROM runs WHERE parent_run_id = ?"
            " UNION ALL SELECT r.id, t.depth + 1, t.path || '/' || r.id"
            " FROM runs r JOIN t ON r.parent_run_id = t.id WHERE t.depth < 20)"
            " SELECT runs.*, t.depth FROM t JOIN runs ON runs.id = t.id ORDER BY t.path",
            (row.id,),
            row=TreeRow,
        )  # path sorts depth-first: ids are fixed-width and time-ordered
        children, runs = [], cache(process_runs)
        for k in kids:
            more = wide(k, runtimes)
            shown = {
                **line(k, status_of(k, runs)),
                "about": more["about"],
                "runs_in": more["runs_in"],
            }
            shown["operation"] = "  " * (k.depth - 1) + shown["operation"]  # the tree
            children.append(shown)
        progress = read_progress(job.temp_folder) if job is not None else None
        usual = usually(cat, row) if status == RUNNING else None
        return {
            "run_id": row.id,
            "operation": row.operation,
            "about": told["about"],
            "status": status,
            "module": row.module,
            "caller": row.caller,
            "parent_run_id": row.parent_run_id,
            "handed_by": row.handed_by,  # neither is the other's child
            "handed_to": to["id"] if to is not None else None,
            "rerun_of": row.rerun_of,
            "tenant": row.tenant,
            "level": row.level,
            "environment": row.environment,
            "runs_in": job.runtime if job is not None else told["runs_in"],
            "session_id": row.session_id,
            "opened_by": row.opened_by,
            "notebook": row.notebook,
            "job": job is not None,  # a running job: runs.cancel stops it, runs.log follows it
            # so is a call of this process that waits for a program
            "can_cancel": job is not None or programs.waiting(row.id),
            "started_at": row.started_at,
            "finished_at": row.finished_at,
            "duration": duration(row, status),
            "params": json.loads(row.params_json),
            "result": json.loads(row.result_json) if row.result_json else None,
            "artifacts": json.loads(row.artifacts_json),
            "children": children,
            # how far a running job got, when it says so itself (a pipeline's steps)
            **({} if progress is None else {"progress": progress}),
            # how long such a run usually takes, once that can be said
            **({} if usual is None else {"usually_takes": lasting(usual)}),
        }


class Recent(Read):
    """The latest runs with the artifacts they touched (what @last-run names)."""

    name = "runs.recent"
    params_cls = RecentParams

    def run(self, cat: RunCatalog | None, p: RecentParams) -> Report:
        refuse_below_one(p.limit)
        if cat is None:
            return self.found([])
        top = " WHERE parent_run_id IS NULL" if p.top_level else ""
        rows = cat.query(
            f"SELECT * FROM runs{top} ORDER BY id DESC LIMIT ?", (p.limit,), row=RunRow
        )
        runs = cache(process_runs)
        return self.found(
            [
                {
                    "run_id": r.id,
                    "operation": r.operation,
                    "status": status_of(r, runs),
                    "started_at": r.started_at,
                    "parent_run_id": r.parent_run_id,
                    "artifacts": json.loads(r.artifacts_json),
                }
                for r in rows
            ]
        )


@dataclass(frozen=True, kw_only=True)
class SessionFinishedParams(Params):
    session: str = field(metadata={"help": "The token of the session that was finished."})
    keep: tuple[str, ...] = field(
        default=(), metadata={"help": "The runs of its jobs still running: they go on."}
    )


@dataclass(frozen=True)
class Told:
    """What telling of a run's end warned of, and whether all of it was told."""

    warnings: Sequence[Issue] = ()
    whole: bool = True


class _TellsEnds(Handler):
    """What ends the run of a call from outside it: an operation that keeps how its own runs end
    (`Handler.ends_with`) could not be told as it did, so it is told now."""

    def _tell(self, ended: Sequence[LeftRun]) -> Told:
        """Have the operation that each run's own ends with write that it was interrupted. What
        that warns of, or a problem doing so, as warnings. To be called with run history
        closed, as the operation is a call of its own."""
        told = [self._tell_of(run) for run in ended]
        return Told(tuple(w for one in told for w in one.warnings), all(one.whole for one in told))

    def _tell_of(self, run: LeftRun) -> Told:
        if run.dry_run:  # a dry run's end is never kept
            return Told()
        return self._tell_end(run.id, run.operation, "interrupted")

    def _tell_cancelled(self, job: JobReport, reason: str) -> Told:
        """End the run of a job whose end was taken as cancelled, for `reason`: in run history,
        with where it ran and what its worker wrote, and with the operation its own ends with,
        which is told how far it got. A main that lives tells of it too: whoever is first."""
        history = RunHistory.for_session(self.context.tenant, self.context.config)
        # the cancel took the job's end, so what its call recorded meanwhile (JOB_CANCELLED)
        # gives way; its log stays, and so does where it ran
        history.cancelled(
            job.run_id,
            reason,
            worker_log=left_log(job.temp_folder, history.max_log_bytes),
            report=job.placement.report(),
        )
        if job.at_end is None:
            return Told()
        progress = with_progress(None, read_progress(job.temp_folder))
        return self._tell_end(job.run_id, job.operation, "cancelled", job.at_end, progress)

    def _tell_end(
        self,
        run_id: str,
        operation: str,
        status: str,
        params: Mapping[str, Any] = MappingProxyType({}),
        value: Any = None,
    ) -> Told:
        """Have the operation that a run of `operation` ends with write that it ended so, with
        `params` (what its plan gave for it, where that is known) and `value`."""
        cls = self._operations.get(operation)  # none: its plugin is not installed now
        if cls is None or cls.ends_with is None:
            return Told()
        tenant = self.context.tenant
        if tenant.session_tenant is not tenant:  # the call would write in personal's catalog
            why = f"it ran in {tenant.session_tenant.name}, and this call reads {tenant.name}"
        else:
            told = {**params, "run": run_id, "status": status}
            # Ctrl-C waits for the calls it makes too: half an end is never told again
            done = unbroken(self.context.dispatch)(cls.ends_with, value, check=False, **told)
            if done.ok:
                return Told(done.warnings, told_whole(done))
            why = ", ".join(dict.fromkeys(e.code for e in done.errors))
        not_recorded = Issue(
            "END_NOT_RECORDED",
            f"{cls.ends_with} did not write that run {run_id} was {status} ({why})",
            f"Run history has it: toft runs show {run_id}. `toft doctor` looks at the "
            "tenant's catalogs.",
        )
        return Told((not_recorded,), whole=False)

    @functools.cached_property
    def _operations(self) -> dict[str, type[Handler]]:
        modules = self.context.dispatcher.modules()
        return {handler.name: handler for spec in modules for handler in spec.handlers}


class Cancel(_TellsEnds):
    """Cancel a running job: runtime calls outlive their kernel, so closing it stops none.

    From any session or a terminal. Its worker is told to stop, and ended with what it started
    after 5 s. toft applies nothing that it made; what it changed itself, in a database say,
    stays changed. A call of the console that waits for a program (a project's tests, a debug run)
    is cancelled from any of its pages: the program is ended, on Windows at once, and what it
    wrote stays, but toft puts a project's pyproject.toml, uv.lock and .python-version back. A
    program whose end would leave something half changed (a runtime's reset, a git checkout) is
    NOT_CANCELLABLE. A run that is neither (it ended, is a cursor, or another process runs it) is
    NOT_A_RUNNING_JOB, which says where to stop it."""

    name = "runs.cancel"
    asks_first = (
        "It is ended part way, and can't go on afterwards, only be run again. toft applies nothing "
        "that a job made; what the job, or the program that a call waits for, wrote itself stays."
    )
    module = "runs"
    safety_tier = "S1"  # it stops a call's work part way
    params_cls = RunParams

    def on_handle(self, request: Request) -> Outcome:
        p: RunParams = request.params
        tenant = self.context.tenant
        if tenant.read_only:
            raise personal_read_only(tenant.name, self.name)
        cat = RunCatalog.existing(tenant)
        if cat is None:
            raise find(None, p.run_id)  # RUN_NOT_FOUND
        with cat:
            row = find(cat, p.run_id)
        # a call may have waited for programs, to make its runtime, before it started its job
        if running_job(self.context, row) is None:
            try:
                over = programs.cancel(row.id)
            except programs.CantCancel as exc:
                raise _goes_on(row, exc.why) from None
            if over is not None:
                return self._ended(row, over)
        stopped = self.context.dispatch("sessions.cancel_job", check=False, run_id=row.id)
        if not stopped.ok:
            raise _not_cancelled(row, stopped.errors[0])
        job = JobReport.from_dict(stopped.report)
        told = self._tell_cancelled(job, "cancelled with toft runs cancel")
        # else a session tells it all again, once its worker and its main are gone too
        if told.whole and not stopped.report["still_runs"]:
            self.context.dispatch("sessions.job_told", check=False, ticket_id=job.ticket_id)
        report = {
            "run_id": row.id,
            "operation": row.operation,
            "status": "cancelled",
            "ticket_id": job.ticket_id,
            "stopped": stopped.report["stopped"],  # it stopped when told to, before its end
        }
        return Outcome(report=report, warnings=tuple(told.warnings))

    def _ended(self, row: RunRow, over: threading.Event) -> Outcome:
        """How the call of this process ended whose program was: its own thread records that, once
        what the program left half done is made good."""
        over.wait(RECORDED_S)
        with RunCatalog.for_tenant(self.context.tenant) as cat:
            status = status_of(find(cat, row.id))
        report = {
            "run_id": row.id,
            "operation": row.operation,
            "status": status,
            "ticket_id": None,
            "stopped": status == CANCELLED,  # else it had come to its end first
        }
        return Outcome(report=report)


class SessionFinished(_TellsEnds):
    """End each run a finished session left running, so it shows as interrupted.

    Its process is gone. An operation that keeps how its runs end (`Handler.ends_with`) is told
    of each. The sessions module runs it as it finishes the session; it is never a run itself."""

    name = "runs.session_finished"
    module = "runs"
    safety_tier = "S0"  # ends a gone session's runs, in an archived tenant too
    params_cls = SessionFinishedParams
    hidden = True
    child_only = True
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: SessionFinishedParams = request.params
        refuse_unless_sessions_module(request, self.name)
        tenant = self.context.tenant
        if tenant.read_only:  # S0, as a gone session's end needs, yet it writes
            raise personal_read_only(tenant.name, self.name)
        cat = RunCatalog.existing(tenant)
        if cat is None:  # no history yet: no run to end, and nothing is made
            return Outcome(report={"session": p.session, "interrupted": 0})
        with cat:
            ended = end_session(cat, p.session, utc_now(), p.keep)
        return Outcome(
            report={"session": p.session, "interrupted": len(ended)},
            warnings=tuple(self._tell(ended).warnings),
        )


def _own_history(tenant: TenantContext) -> RunCatalog | None:
    """The history the session's runs are kept in, to write in: its own tenant's, for a read of
    personal from it too. None when there is none, or it is only read."""
    own = tenant.session_tenant
    return None if own.read_only else RunCatalog.existing(own)


@dataclass(frozen=True, kw_only=True)
class JobRunParams(Params):
    run_id: str = field(metadata={"help": "The job's run."})
    pid: int = field(metadata={"help": "Its worker's pid."})
    process_started: str = field(
        default="", metadata={"help": "When its worker started, as toft.core.processes tells it."}
    )
    runtime: str | None = field(default=None, metadata={"help": "The runtime it runs in."})


class JobRunning(Handler):
    """Run a job's run as its worker's: it shows as running while the worker lives, though
    main, which started it, is gone (the runtimes module's executor runs it)."""

    name = "runs.job_running"
    module = "runs"
    safety_tier = "S0"
    params_cls = JobRunParams
    hidden = True
    child_only = True
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: JobRunParams = request.params
        refuse_unless_caller(
            request,
            self.name,
            ("runtimes",),
            "Nothing to do here: toft makes a job's run its worker's itself. See the running "
            "jobs with: toft sessions list",
        )
        cat = _own_history(self.context.tenant)
        if cat is None:
            return Outcome(report={"run_id": p.run_id, "running": False})
        with cat:
            worker = ProcessIdentity(p.pid, p.process_started)
            running = job_running(cat, p.run_id, worker, p.runtime)
        return Outcome(report={"run_id": p.run_id, "running": running})


@dataclass(frozen=True, kw_only=True)
class JobUnbegunParams(Params):
    run_id: str = field(metadata={"help": "The job's run."})


class JobUnbegun(_TellsEnds):
    """End the run of a job that never began, so it shows as interrupted: main, which started
    it, was gone before its worker had the call (the runtimes module's collect runs it). An
    operation that keeps how its runs end (`Handler.ends_with`) is told of it: the session's
    own end finds the run ended."""

    name = "runs.job_unbegun"
    module = "runs"
    safety_tier = "S0"  # a gone call's end: in an archived tenant too
    params_cls = JobUnbegunParams
    hidden = True
    child_only = True
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: JobUnbegunParams = request.params
        refuse_unless_caller(
            request,
            self.name,
            ("runtimes",),
            "Nothing to do here: a session ends such a run itself. See the running jobs with: "
            "toft sessions list",
        )
        cat = _own_history(self.context.tenant)
        if cat is None:
            return Outcome(report={"run_id": p.run_id, "ended": False, "whole": True})
        with cat:
            ended = end_unbegun(cat, p.run_id, utc_now())
        told = self._tell(ended)
        report = {"run_id": p.run_id, "ended": bool(ended), "whole": told.whole}
        return Outcome(report=report, warnings=tuple(told.warnings))


@dataclass(frozen=True, kw_only=True)
class JobCancelledParams(Params):
    job: dict[str, Any] = field(metadata={"help": "The job, as the sessions module reports it."})


class JobCancelled(_TellsEnds):
    """End the run of a job that was cancelled, by whom was killed before that was written (the
    runtimes module's collect runs it): as `runs.cancel` does. `whole`: all that keeps how a run
    ended was told."""

    name = "runs.job_cancelled"
    module = "runs"
    safety_tier = "S0"  # a gone call's end
    params_cls = JobCancelledParams
    hidden = True
    child_only = True
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: JobCancelledParams = request.params
        refuse_unless_caller(
            request,
            self.name,
            ("runtimes",),
            "Nothing to do here: a session ends such a run itself. Cancel a running job with: "
            "toft runs cancel RUN_ID",
        )
        job = JobReport.from_dict(p.job)
        told = self._tell_cancelled(job, "cancelled, and the session that did was gone")
        report = {"run_id": job.run_id, "whole": told.whole}
        return Outcome(report=report, warnings=tuple(told.warnings))


def _goes_on(row: RunRow, why: str) -> HandlerError:
    """The refusal of a call whose program would leave something half changed."""
    return HandlerError(
        ErrorCategory.CONFLICT,
        "NOT_CANCELLABLE",
        f"run {row.id} ({row.operation}) can't be cancelled: {why}",
        f"It ends by itself. Follow it: toft runs log {row.id}",
    )


# where a call that main runs in another process can be stopped, by what opened its session
STOPPED_THERE = {
    "console": "It runs in the console: cancel it on its page there, under Runs and jobs.",
    "notebook": "It runs in a notebook: interrupt that notebook's kernel.",
    "script": "A script runs it: press Ctrl-C in the terminal that the script runs in.",
    "cli": "It runs in another terminal: press Ctrl-C there.",
}


def _runs_elsewhere(row: RunRow) -> tuple[str, str]:
    """Why a run that main itself runs is not cancelled from here, and what stops it."""
    if row.parent_run_id is not None:
        parent = row.parent_run_id
        return f"is part of run {parent}", f"Cancel that one: toft runs cancel {parent}"
    if row.pid == os.getpid():
        return "waits for no program that toft could end", "It ends by itself, once it is done."
    where = STOPPED_THERE.get(row.opened_by or "", "Stop it in the program that runs it.")
    return "runs in another process, which alone can stop it", where


def _not_cancelled(row: RunRow, refused: Issue) -> HandlerError:
    """The cancel's refusal: the sessions module's NOT_A_RUNNING_JOB (its hint), saying what
    the run is; with no sessions module no job runs at all, and it is that refusal too."""
    if refused.code in ("NOT_A_RUNNING_JOB", "UNKNOWN_OPERATION"):
        in_main = row.runtime is None and not row.operation.endswith(".fetch_many")
        if in_main and status_of(row) == RUNNING:
            why, hint = _runs_elsewhere(row)
            message = f"run {row.id} ({row.operation}) {why}"
            return HandlerError(ErrorCategory.CONFLICT, "NOT_A_RUNNING_JOB", message, hint)
        what = "a cursor" if row.operation.endswith(".fetch_many") else status_of(row)
        hint = refused.hint if refused.code == "NOT_A_RUNNING_JOB" else None
        return HandlerError(
            ErrorCategory.CONFLICT,
            "NOT_A_RUNNING_JOB",
            f"run {row.id} ({row.operation}) is not a running job: it is {what}",
            hint or f"See what it did: toft runs show {row.id}",
        )
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "NOT_CANCELLED",
        f"run {row.id} was not cancelled ({refused.code})",
        f"Try again; see it with: toft runs show {row.id}",
    )


HANDLERS: tuple[type[Handler], ...] = (
    ListRuns, CountRuns, LatestRuns, RunMakers, Touching, NamedRuns, EndedRuns, Failures, Show,
    Recent, Log, LogFind, Cancel, Rerun, *presets.HANDLERS, SessionFinished, JobRunning,
    JobUnbegun, JobCancelled, Gc,
)  # fmt: skip
