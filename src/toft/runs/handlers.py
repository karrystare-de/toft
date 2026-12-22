"""Run-history operations: `list`, `show`, `recent` and `log`; `cancel`, which stops a running
job (a runtime call, which outlives the kernel that started it); and `session_finished`, which
ends the runs a finished session left running, its jobs still running aside. Reading the
history is not itself recorded (`recorded = False`), so `@last-run` names the owner's own last
run. Read from a tenant session, personal's history has none of the session's runs at
personal: they are in the tenant's, and finding nothing there says so (`elsewhere`)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import personal_read_only
from toft.core.sizes import human_size
from toft.dispatch import (
    Handler,
    Outcome,
    Request,
    refuse_unless_caller,
    refuse_unless_sessions_module,
)
from toft.dispatch.jobs import JobReport
from toft.runs.catalog import (
    INTERRUPTED,
    RUNNING,
    LogRow,
    RunCatalog,
    RunHistory,
    RunRow,
    RunsConfig,
    TreeRow,
    end_session,
    job_running,
    log_cutoff,
    status_of,
    utc_now,
)
from toft.runs.listing import CountRuns, ListRuns
from toft.runs.reading import Read, Report, duration, find, limit_field, line, refuse_below_one

RUN = {"help": "A run's id, the first part of one, or @last-run.", "positional": True}


@dataclass(frozen=True, kw_only=True)
class RunParams(Params):
    run_id: str = field(metadata={**RUN, "complete": "run"})


@dataclass(frozen=True, kw_only=True)
class RecentParams(Params):
    limit: int = limit_field(10)
    top_level: bool = field(default=False, metadata={"help": "Leave child runs out."})


class Show(Read):
    """Show one run: its params, result, artifacts and child runs as a tree."""

    name = "runs.show"
    params_cls = RunParams

    def run(self, cat: RunCatalog | None, p: RunParams) -> Report:
        row = find(cat, p.run_id, elsewhere=self.elsewhere)
        assert cat is not None  # find raised RUN_NOT_FOUND without one
        status = status_of(row)
        kids = cat.query(
            "WITH RECURSIVE t(id, depth, path) AS ("
            " SELECT id, 1, id FROM runs WHERE parent_run_id = ?"
            " UNION ALL SELECT r.id, t.depth + 1, t.path || '/' || r.id"
            " FROM runs r JOIN t ON r.parent_run_id = t.id WHERE t.depth < 20)"
            " SELECT runs.*, t.depth FROM t JOIN runs ON runs.id = t.id ORDER BY t.path",
            (row.id,),
            row=TreeRow,
        )  # path sorts depth-first: ids are fixed-width and time-ordered
        children = []
        for k in kids:
            shown = line(k)
            shown["operation"] = "  " * (k.depth - 1) + shown["operation"]  # the tree
            children.append(shown)
        return {
            "run_id": row.id,
            "operation": row.operation,
            "status": status,
            "module": row.module,
            "caller": row.caller,
            "parent_run_id": row.parent_run_id,
            "tenant": row.tenant,
            "level": row.level,
            "environment": row.environment,
            "session_id": row.session_id,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
            "duration": duration(row, status),
            "params": json.loads(row.params_json),
            "result": json.loads(row.result_json) if row.result_json else None,
            "artifacts": json.loads(row.artifacts_json),
            "children": children,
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
        return self.found(
            [
                {
                    "run_id": r.id,
                    "operation": r.operation,
                    "status": status_of(r),
                    "started_at": r.started_at,
                    "parent_run_id": r.parent_run_id,
                    "artifacts": json.loads(r.artifacts_json),
                }
                for r in rows
            ]
        )


class Log(Read):
    """Print what a run wrote to stderr: its log, redacted, the end kept."""

    name = "runs.log"
    params_cls = RunParams

    def run(self, cat: RunCatalog | None, p: RunParams) -> Report:
        row = find(cat, p.run_id, elsewhere=self.elsewhere)
        assert cat is not None  # find raised RUN_NOT_FOUND without one
        config: RunsConfig = self.context.config  # type: ignore[assignment]
        report: Report = {"run_id": row.id, "operation": row.operation}
        cutoff = log_cutoff(datetime.now(UTC), config.keep_log_days)
        kept = cat.one(
            "SELECT * FROM logs WHERE run_id = ? AND kept_at >= ?", (row.id, cutoff), row=LogRow
        )
        if kept is not None:
            report |= {"written": kept.written, "cut": kept.cut}
            if kept.cut:
                report["note"] = (
                    f"the first {human_size(kept.cut)} were cut: a log keeps the end of what a "
                    f"call wrote, at most {human_size(config.max_log_bytes)} "
                    "(RunsConfig.max_log_bytes)"
                )
            return {**report, "log": kept.text}
        return {**report, "log": None, "note": self._none(cat, row, config)}

    def _none(self, cat: RunCatalog, row: RunRow, config: RunsConfig) -> str:
        """Why a run has no log to show."""
        written = row.log_written
        if written:
            return (
                f"its log was pruned: logs are kept {config.keep_log_days} days "
                f"(RunsConfig.keep_log_days); the run itself stays: toft runs show {row.id}"
            )
        if written == 0:
            return "it wrote nothing to stderr"
        if row.parent_run_id:
            top = _top_level(cat, row.id)
            return (
                "a child run keeps no log of its own: what it wrote is in the log of the "
                f"call it was part of: toft runs log {top}"
            )
        status = status_of(row)
        if status == RUNNING:
            return "it is still running: its log is kept when it ends"
        if status == INTERRUPTED:
            return "its process ended before it finished, so no log was kept"
        return "no log was kept for it (RunsConfig.max_log_bytes was 0)"


def _top_level(cat: RunCatalog, run_id: str) -> str:
    """The outermost recorded run above `run_id`."""
    found = cat.one(
        "WITH RECURSIVE up(id, parent, depth) AS ("
        " SELECT id, parent_run_id, 0 FROM runs WHERE id = ?"
        " UNION ALL SELECT r.id, r.parent_run_id, up.depth + 1"
        " FROM runs r JOIN up ON r.id = up.parent WHERE up.depth < 20)"
        " SELECT id FROM up ORDER BY depth DESC LIMIT 1",
        (run_id,),
    )
    return str(found["id"]) if found else run_id


@dataclass(frozen=True, kw_only=True)
class SessionFinishedParams(Params):
    session: str = field(metadata={"help": "The token of the session that was finished."})
    keep: tuple[str, ...] = field(
        default=(), metadata={"help": "The runs of its jobs still running: they go on."}
    )


class SessionFinished(Handler):
    """End each run a finished session left running, so it shows as interrupted.

    Its process is gone. The sessions module runs it as it finishes the session; it is never
    a run itself."""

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
            count = end_session(cat, p.session, utc_now(), p.keep)
        return Outcome(report={"session": p.session, "interrupted": count})


class Cancel(Handler):
    """Cancel a running job: runtime calls outlive their kernel, so closing it stops none.

    From any session or a terminal. Its worker is told to stop, so the call is interrupted;
    after 5 s it is ended with what it started, and the run is recorded cancelled. Nothing it
    would have written is applied. A run that is no running job (it ended, or is a cursor)
    is NOT_A_RUNNING_JOB."""

    name = "runs.cancel"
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
        stopped = self.context.dispatch("sessions.cancel_job", check=False, run_id=row.id)
        if not stopped.ok:
            raise _not_cancelled(row, stopped.errors[0])
        job = JobReport.from_dict(stopped.report)
        # the cancel took the job's end, so what its call recorded meanwhile (JOB_CANCELLED)
        # gives way; its log stays, and so does where it ran
        history = RunHistory.for_session(tenant, self.context.config)
        placed = job.placement.report()
        history.cancelled(row.id, "cancelled with toft runs cancel", report=placed)
        report = {
            "run_id": row.id,
            "operation": row.operation,
            "status": "cancelled",
            "ticket_id": job.ticket_id,
            "stopped": stopped.report["stopped"],  # it stopped when told to, before its end
        }
        return Outcome(report=report)


@dataclass(frozen=True, kw_only=True)
class JobRunParams(Params):
    run_id: str = field(metadata={"help": "The job's run."})
    pid: int = field(metadata={"help": "Its worker's pid."})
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
        cat = RunCatalog.existing(self.context.tenant)
        if cat is None or self.context.tenant.read_only:  # no history kept here
            return Outcome(report={"run_id": p.run_id, "running": False})
        with cat:
            running = job_running(cat, p.run_id, p.pid, p.runtime)
        return Outcome(report={"run_id": p.run_id, "running": running})


def _not_cancelled(row: RunRow, refused: Issue) -> HandlerError:
    """The cancel's refusal: the sessions module's NOT_A_RUNNING_JOB (its hint), saying what
    the run is; with no sessions module no job runs at all, and it is that refusal too."""
    if refused.code in ("NOT_A_RUNNING_JOB", "UNKNOWN_OPERATION"):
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
    ListRuns, CountRuns, Show, Recent, Log, Cancel, SessionFinished, JobRunning,
)  # fmt: skip
