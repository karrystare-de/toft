"""The sessions module's operations. `open`, `touch`, `close` and `resume` are the session's
own bookkeeping: hidden, child-only, run only by the session (`Dispatcher.session_call`, caller
`session`). They are S0, as they change nothing of the tenant's work, only the record of the
session and of the gone ones it finishes, so an archived tenant's sessions record themselves
too. `list` shows the open sessions and their running jobs, `finish` ends one whose process is
gone, and `doctor` finishes every expired one (see `finish.py`). A session that holds a job
whose worker still runs does not expire (the jobs: `jobs.py`)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import personal_read_only
from toft.core.processes import Liveness, liveness
from toft.core.tenant import TenantContext
from toft.dispatch import (
    Handler,
    HandlerContext,
    OpenedBy,
    Outcome,
    Request,
    refuse_unless_session,
)
from toft.sessions import catalog as sessions_catalog  # its `now` is the clock tests set
from toft.sessions.catalog import (
    JobRecord,
    Opening,
    SessionRecord,
    SessionsCatalog,
    SessionStatus,
)
from toft.sessions.finish import (
    LAST,
    Finished,
    by_activity,
    expired,
    finish,
    finish_if_gone,
    named,
    not_found,
    report_of,
)


@dataclass(frozen=True, kw_only=True)
class JobsParams(Params):
    token: str = field(metadata={"help": "The session's token.", "complete": "session"})
    limit: int = field(default=20, metadata={"help": "At most this many, the newest first."})


@dataclass(frozen=True, kw_only=True)
class OpenParams(Params):
    notebook: str | None = field(
        default=None, metadata={"help": "The notebook that opened the session, when known."}
    )
    opened_by: OpenedBy | None = field(
        default=None, metadata={"help": "What opened it: a notebook, a script or the console."}
    )
    resumed: str | None = field(
        default=None,
        metadata={"help": "The session it finished and carries on from: its jobs are now its own."},
    )


@dataclass(frozen=True, kw_only=True)
class ResumeParams(Params):
    token: str | None = field(
        default=None,
        metadata={
            "help": "The session to carry on from: its token, or @last for the tenant's most "
            "recent one; none: the notebook's own open session, if there is one."
        },
    )
    notebook: str | None = field(
        default=None, metadata={"help": "The notebook the new session runs, when known."}
    )


@dataclass(frozen=True, kw_only=True)
class FinishParams(Params):
    token: str = field(
        metadata={
            "help": "The token of an open session whose process is gone (toft sessions list "
            "shows them).",
            "positional": True,
            "complete": "session",
        }
    )


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    dry_run: bool = field(
        default=False,
        metadata={"help": "Only list the expired sessions it would finish; finish none."},
    )


def _refuse_read_only(tenant: TenantContext, operation: str) -> None:
    """S0 as the steps every call needs, yet these write: refused on personal read from a
    tenant session before its catalog is opened, with the error that says why, though that
    catalog would refuse the write too."""
    if tenant.read_only:
        raise personal_read_only(tenant.name, operation)


def _open_sessions(tenant: TenantContext, mine: str | None) -> list[SessionRecord]:
    """The tenant's open sessions but the calling one, the newest first; reading makes no
    catalog."""
    catalog = SessionsCatalog.existing(tenant)
    if catalog is None:
        return []
    with catalog:
        return [r for r in catalog.open_sessions() if r.token != mine]


@dataclass(frozen=True)
class _Jobs:
    """The tenant's running jobs, read once: by the session that holds them, the sessions that
    hold one whose worker still runs (they do not expire), and the jobs that have ended and wait
    for a session to collect them."""

    held: dict[str, list[dict[str, Any]]]
    busy: frozenset[str]
    waiting: list[dict[str, Any]]

    @classmethod
    def read(cls, tenant: TenantContext) -> _Jobs:
        catalog = SessionsCatalog.existing(tenant)
        if catalog is None:
            return cls({}, frozenset(), [])
        with catalog:
            running = catalog.untold_jobs()
        held: dict[str, list[dict[str, Any]]] = {}
        busy = set()
        for job in running:
            worker = liveness(job.worker)
            held.setdefault(job.session, []).append(
                {"run_id": job.run_id, "operation": job.operation, "worker": worker.value}
            )
            if worker is not Liveness.GONE:  # one that can't be told may still run
                busy.add(job.session)
        waiting = [
            {"run_id": j.run_id, "operation": j.operation, "environment": j.environment}
            for j in running
            if j.ended
        ]
        return cls(held, frozenset(busy), waiting)

    def expired(self, record: SessionRecord, moment: datetime) -> bool:
        """Whether `record` expired by `moment`: never while it holds a running job."""
        return record.token not in self.busy and record.expired(moment)


def _named(tenant: TenantContext, token: str, mine: str | None) -> SessionRecord:
    """The open session `token` names in `tenant` (the refusals of `named`)."""
    catalog = SessionsCatalog.existing(tenant)
    if catalog is None:
        return named(None, token, mine)
    with catalog:
        return named(catalog, token, mine)


class _SessionOnly(Handler):
    """What the session runs for itself, in its own tenant's catalog."""

    module = "sessions"
    safety_tier = "S0"
    hidden = True
    child_only = True
    session_runs = True  # Dispatcher.session_call runs it
    recorded = False  # it runs around every call: part of the call, never a run of its own

    def refuse_others(self, request: Request) -> TenantContext:
        """The session's tenant; SESSION_ONLY for anyone but the session itself."""
        refuse_unless_session(
            request,
            self.name,
            "Nothing to do here: toft.init() records the session. See the open sessions "
            "with toft.sessions.list(), or in a terminal: toft sessions list",
        )
        tenant: TenantContext = self.context.tenant
        _refuse_read_only(tenant, self.name)
        return tenant


class _Bookkeeping(_SessionOnly):
    """What the session records of itself."""

    def on_handle(self, request: Request) -> Outcome:
        tenant = self.refuse_others(request)
        with SessionsCatalog.for_tenant(tenant) as catalog:
            record = self.record(catalog, request, self.context.dispatcher.session_id)
        if record is None:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "SESSION_NOT_OPEN",
                f"this session is not open in {tenant.name}",
                "It was closed or finished: open a new session with toft.init().",
            )
        return Outcome(report=report_of(record))

    def record(
        self, catalog: SessionsCatalog, request: Request, token: str
    ) -> SessionRecord | None:
        raise NotImplementedError


class Open(_Bookkeeping):
    """Record the session: when it opened, its tenant, environment, notebook and process.

    The jobs that still run of the session it carries on from are its own from then on."""

    name = "sessions.open"
    params_cls = OpenParams

    def record(
        self, catalog: SessionsCatalog, request: Request, token: str
    ) -> SessionRecord | None:
        tenant = self.context.tenant
        p: OpenParams = request.params
        opening = Opening(
            token, tenant.name, tenant.environment, p.notebook, os.getpid(), p.opened_by
        )
        with catalog.transaction():
            record = catalog.opened(opening)
            before = catalog.record(p.resumed) if p.resumed else None
            if record and before and before.status is SessionStatus.FINISHED:  # never an open one's
                catalog.hand_over(before.token, record.token)
        return record


class Touch(_Bookkeeping):
    """Record a call of the session, which moves its expiry."""

    name = "sessions.touch"

    def record(
        self, catalog: SessionsCatalog, request: Request, token: str
    ) -> SessionRecord | None:
        return catalog.called(token)


class Close(_Bookkeeping):
    """Record that the session closed."""

    name = "sessions.close"

    def record(
        self, catalog: SessionsCatalog, request: Request, token: str
    ) -> SessionRecord | None:
        return catalog.closed(token)


class Resume(_SessionOnly):
    """Finish the session this one carries on from, and every expired gone one.

    It carries on from the notebook's own open session, the one a token names, or the
    tenant's most recent one (@last), and never from one that expired or is still live."""

    name = "sessions.resume"
    params_cls = ResumeParams

    def on_handle(self, request: Request) -> Outcome:
        tenant = self.refuse_others(request)
        p: ResumeParams = request.params
        mine = self.context.dispatcher.session_id
        others = _open_sessions(tenant, mine)
        if not others and p.token is None:  # the common case: nothing to carry on from
            return Outcome(report={"resumed": None, "finished": []})
        moment = sessions_catalog.now()
        jobs = _Jobs.read(tenant)
        warnings: list[Issue] = []
        if p.token is None:
            resumed = self._notebooks(others, p.notebook, moment, jobs, warnings)
        elif p.token == LAST:
            resumed = self._last(others, moment, jobs)
        else:
            record = _named(tenant, p.token, mine)
            if jobs.expired(record, moment):
                raise expired(record, moment)
            resumed = finish(self.context, record)
        handled = {resumed.record.token} if resumed is not None else set()
        finished, _ = _finish_expired(self.context, others, moment, handled, warnings, jobs)
        for done in (resumed, *finished):
            if done is not None:
                warnings += done.warnings
        report = {
            "resumed": resumed.report() if resumed is not None else None,
            "finished": [f.report() for f in finished],
        }
        return Outcome(report=report, warnings=tuple(warnings))

    def _notebooks(
        self,
        others: list[SessionRecord],
        notebook: str | None,
        moment: datetime,
        jobs: _Jobs,
        warnings: list[Issue],
    ) -> Finished | None:
        """The notebook's most recent session whose process is gone and that has not expired,
        finished; None when there is none (a script names no notebook). A failure to finish
        it is a warning: the new session opens fresh all the same."""
        if notebook is None:
            return None
        own = [r for r in others if r.notebook == notebook and not jobs.expired(r, moment)]
        for record in by_activity(own):
            try:
                done = finish_if_gone(self.context, record)
            except HandlerError as exc:
                warnings.append(_not_finished(record, exc))
                return None
            if done is not None:
                return done
        return None

    def _last(self, others: list[SessionRecord], moment: datetime, jobs: _Jobs) -> Finished:
        """The tenant's most recent session (its last call, else its opening) whose process
        is gone, finished; one open in a live process is passed over, and so is the
        console's, which holds no work to carry on. SESSION_EXPIRED when the most recent one
        left has expired, SESSION_NOT_FOUND when there is none."""
        for record in by_activity([r for r in others if r.opened_by != "console"]):
            if jobs.expired(record, moment):
                raise expired(record, moment)
            done = finish_if_gone(self.context, record)
            if done is not None:
                return done
        raise not_found("@last (no open session whose process is gone)")


def _finish_expired(
    context: HandlerContext,
    others: list[SessionRecord],
    moment: datetime,
    handled: set[str],
    warnings: list[Issue],
    jobs: _Jobs,
) -> tuple[list[Finished], list[SessionRecord]]:
    """Every expired session of `others` whose process is gone, finished, and those a live
    process still holds; one that fails is a warning, as this is housekeeping that never
    stops a session's start. One that holds a running job has not expired."""
    finished, live = [], []
    for record in others:
        if record.token in handled or not jobs.expired(record, moment):
            continue
        try:
            done = finish_if_gone(context, record)
        except HandlerError as exc:
            warnings.append(_not_finished(record, exc))
            continue
        if done is None:
            live.append(record)
        else:
            finished.append(done)
    return finished, live


def _not_finished(record: SessionRecord, exc: HandlerError) -> Issue:
    return Issue(
        "SESSION_NOT_FINISHED",
        f"session {record.token} could not be finished ({exc.code}): {exc.message}",
        f"{exc.hint or ''} Then finish it: toft sessions finish {record.token}".lstrip(),
    )


class ListSessions(Handler):
    """List the open sessions of this tenant, with their running jobs.

    Each session's notebook, environment, expiry and the jobs it holds (`worker`: whether
    its worker still runs: running, gone or unknown). A finished session that still holds a
    running job (a CLI command finished it, and took none) is listed too, so no running job
    is out of sight."""

    name = "sessions.list"
    module = "sessions"
    safety_tier = "S0"
    reads_only = True  # it finishes no session: an expired one shows as expired

    def on_handle(self, request: Request) -> Outcome:
        mine = self.context.dispatcher.session_id
        catalog = SessionsCatalog.existing(self.context.tenant)
        jobs = _Jobs.read(self.context.tenant)
        records: list[SessionRecord] = []
        if catalog is not None:
            with catalog:
                records = catalog.open_sessions()
                listed = {r.token for r in records}
                holders = (catalog.record(t) for t in sorted(jobs.held) if t not in listed)
                records += [r for r in holders if r is not None]
        moment = sessions_catalog.now()
        return Outcome(
            report={
                "sessions": [
                    {
                        **report_of(r),
                        "expired": jobs.expired(r, moment),
                        "current": r.token == mine,
                        "jobs": jobs.held.get(r.token, []),
                    }
                    for r in records
                ]
            }
        )


class SessionJobs(Handler):
    """List the runs of the jobs a session holds, and of those that ended, the newest first.

    One that it took over with the session it resumed is among them. That run's own record names
    the session it was started in, so no list of a session's runs has it."""

    name = "sessions.jobs"
    module = "sessions"
    safety_tier = "S0"
    reads_only = True
    hidden = True
    params_cls = JobsParams

    def on_handle(self, request: Request) -> Outcome:
        p: JobsParams = request.params
        catalog = SessionsCatalog.existing(self.context.tenant)
        if catalog is None:
            return Outcome(report={"runs": []})
        with catalog:
            return Outcome(report={"runs": catalog.runs_of_jobs(p.token, max(0, p.limit))})


class WaitingJobs(Handler):
    """List the jobs that have ended with their session gone and that no session has collected.

    The next session of their environment does; in an archived tenant they wait until it is
    brought back, so archiving says how many there are. `untold`: the runs of every job that
    nobody was told the end of, those that go on too: a session ends them."""

    name = "sessions.waiting_jobs"
    module = "sessions"
    safety_tier = "S0"
    reads_only = True
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        jobs = _Jobs.read(self.context.tenant)
        untold = [job["run_id"] for held in jobs.held.values() for job in held]
        return Outcome(report={"jobs": jobs.waiting, "untold": untold})


class Finish(Handler):
    """Finish an open session whose process is gone, so it is listed no more.

    Its temp scopes are cleared and its runs end. One open in a live process is SESSION_LIVE:
    close it where it runs."""

    name = "sessions.finish"
    module = "sessions"
    # S0: it ends only the record and the scratch of a session that is gone, as the sweep
    # does, so a gone session of an archived tenant is finished too
    safety_tier = "S0"
    params_cls = FinishParams

    def on_handle(self, request: Request) -> Outcome:
        tenant: TenantContext = self.context.tenant
        _refuse_read_only(tenant, self.name)
        record = _named(tenant, request.params.token, self.context.dispatcher.session_id)
        done = finish(self.context, record)
        return Outcome(report=done.report(), warnings=done.warnings)


class Doctor(Handler):
    """Finish each session that expired and whose process is gone, and list them.

    It is the one doctor that changes something without being asked: what such a session left is
    closed, and its temp files go."""

    name = "sessions.doctor"
    module = "sessions"
    safety_tier = "S0"  # toft doctor runs every doctor, in an archived tenant too
    params_cls = DoctorParams

    def on_handle(self, request: Request) -> Outcome:
        tenant: TenantContext = self.context.tenant
        dry_run = request.params.dry_run
        if not dry_run:
            _refuse_read_only(tenant, self.name)
        moment = sessions_catalog.now()
        others = _open_sessions(tenant, self.context.dispatcher.session_id)
        jobs = _Jobs.read(tenant)
        stale = [r for r in others if jobs.expired(r, moment)]
        if dry_run:
            notes = [_note("SESSION_WOULD_FINISH", r, "would be finished") for r in stale]
            notes += _job_notes(tenant)
            report = {"expired": [report_of(r) for r in stale], "finished": [], "live": []}
            return Outcome(report={**report, "dry_run": True, "notes": notes})
        warnings: list[Issue] = []
        finished, live = _finish_expired(self.context, stale, moment, set(), warnings, jobs)
        for f in finished:
            warnings += f.warnings
        notes = [_note("SESSION_FINISHED", f.record, "was finished") for f in finished]
        notes += [_note("SESSION_IDLE", r, "is held by its live process") for r in live]
        notes += _job_notes(tenant)  # read again: the finishes may have changed them
        report = {
            "expired": [report_of(r) for r in stale],
            "finished": [f.report() for f in finished],
            "live": [report_of(r) for r in live],
            "dry_run": False,
            "notes": notes,
        }
        return Outcome(report=report, warnings=tuple(warnings))


_NOTE_HINTS = {
    "SESSION_WOULD_FINISH": "toft doctor finishes it, unless its process still holds it.",
    "SESSION_FINISHED": "Nothing to do: it had no call for 12 hours and its process was gone.",
    "SESSION_IDLE": "Its next call renews it. If it is not needed, close it where it runs "
    "(s.close()), or restart that kernel.",
}


def _job_notes(tenant: TenantContext) -> list[dict[str, str]]:
    """A doctor's note on each job that ended and is not finished, and on each one that still
    runs and no open session holds."""
    catalog = SessionsCatalog.existing(tenant)
    if catalog is None:
        return []
    with catalog:
        open_tokens = {r.token for r in catalog.open_sessions()}
        jobs = [(j, j.ended) for j in catalog.untold_jobs()]
    waiting = [_not_finished_yet(j, tenant) for j, ended in jobs if ended]
    return waiting + [_unheld(j) for j, ended in jobs if not ended and j.session not in open_tokens]


def _not_finished_yet(job: JobRecord, tenant: TenantContext) -> dict[str, str]:
    where = f" with environment {job.environment}" if job.environment else ""
    if tenant.archived:
        hint = (
            f"{tenant.name} is archived, so it waits, and nothing of it is lost: bring it back "
            f"(toft tenant unarchive {tenant.name}), and the next session{where} finishes the job."
        )
    else:
        hint = (
            f"The next session{where} to open or make a call finishes it, or an open one is doing "
            "so. If this stays, toft storage doctor names a lock file that is in the way."
        )
    return {
        "code": "JOB_NOT_FINISHED",
        "message": f"job {job.run_id} ({job.operation}) ended after its kernel was gone, and "
        "no session has finished it: what it made is not in place yet",
        "hint": hint,
    }


def _unheld(job: JobRecord) -> dict[str, str]:
    return {
        "code": "JOB_UNHELD",
        "message": f"job {job.run_id} ({job.operation}) runs on, held by no open "
        f"session: session {job.session}, which held it, was finished",
        "hint": "Nothing to do: the next session to open or make a call finishes it once "
        f"it ends. Stop it with: toft runs cancel {job.run_id}",
    }


def _note(code: str, record: SessionRecord, what: str) -> dict[str, str]:
    """A doctor's note (shown, never counted) on an expired session."""
    where = f"notebook {record.notebook}" if record.notebook else "a script"
    return {
        "code": code,
        "message": f"session {record.token} ({where}, expired at {record.expires_at}) {what}",
        "hint": _NOTE_HINTS[code],
    }


HANDLERS: tuple[type[Handler], ...] = (
    Open,
    Touch,
    Close,
    Resume,
    ListSessions,
    SessionJobs,
    WaitingJobs,
    Finish,
    Doctor,
)
