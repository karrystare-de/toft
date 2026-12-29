"""A job's files in its temp scope (the design, "Sessions": jobs outlive the kernel that
started them). A job is a one-shot runtime call; a cursor is never one.

- `worker.log`: the worker's stderr (and stdout: the worker points it at stderr), written by
  the worker as it runs (`storage.procs`), scrubbed by the worker before it is written. Main
  follows it as it grows, so a live call shows it, and a call's run log gets it redacted and
  capped like any run log; a session that finishes the job after main is gone reads it whole
  (`log_chunks`), so run history redacts it before it cuts it.
- `result.json`: the worker's result, the bytes of its result frame, written whole before the
  frame is sent. Main reads the channel while it lives; a session that finishes the job after
  main is gone reads this file, once, by ticket id (`read_result`), and holds it against the
  job's grant record. It holds what the frame holds: what the worker scrubbed of the ticket's
  secrets, never the ticket.
- `unsent`: made by main just before it writes the job's grant record (`mark_unsent`), and
  deleted by the worker once it has its whole ticket, before anything of the job runs
  (`begin`). A session that finds it still there, main and worker gone, knows that nothing of
  the job ran (`never_began`): main died in between.
- `stop`: written by `toft runs cancel` to tell the worker to stop (`ask_to_stop`); the worker
  watches for it (`stop_asked`), and is ended anyway once the cancel's wait is over. A main
  that Ctrl-C stops writes it too, for a call whose end an operation is told of, or that has handed
  its rows to a lake table.
- `progress.json`: how far the job got, as it says itself (`toft.dispatch.progress`).
- `writes.json`: the lake tables it wrote to, and at which versions (`toft.dispatch.writes`).

Whether a job that was told to stop did is its answer's to say, not that of whoever told it: what is
done can't be stopped, and a run whose rows are in a table was not cancelled. An answer that is
whole ends the job as it says, and one that is JOB_STOPPED (`was_stopped`) cancels it. A job that
gives none was ended, and what it says it wrote is all that is known.

Each name is a plain file in the temp scope, reached through a `ScopedPath`.

The grant record's grants (`job_grants`) hold no secret. A job a deferred write of which holds
one (a secret field, or a value the call met as one) ends with main instead (the design,
"Sessions": the owner's call): its record keeps none of its deferred writes, its worker keeps
no result file (`--ends-with-main`), and nothing of it is applied after main. `finish_job`
applies a job's kept result once main is gone, as `apply_result` applies a live one: held
against the grant record, through the normal gates."""

from __future__ import annotations

import codecs
import dataclasses
import itertools
import json
import logging
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from typing import IO, Any, Self

from toft.contracts import DeferredGrant, ExecutionResult, Issue, RuntimeResult, Status, Ticket
from toft.contracts.schema import refuse_other_version
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params, secret_values
from toft.core.paths import while_held
from toft.core.redact import Scrubber
from toft.core.scoped_paths import ScopedPath
from toft.dispatch.apply import Progress, apply_result
from toft.dispatch.dispatcher import FinishedJob
from toft.dispatch.executor import RuntimeCall
from toft.dispatch.handler import Handler, HandlerContext, Outcome, Placement
from toft.dispatch.planner import secrets_of
from toft.dispatch.progress import read_progress
from toft.dispatch.runlog import Capture, RunLog
from toft.dispatch.values import temp_scope
from toft.dispatch.wire import to_json
from toft.dispatch.writes import left_in_tables

GRANTS_VERSION = 1
LOG_CHUNK = 64 * 1024  # how much of a job's log a session reads at a time
STOP_WAIT_S = 5.0  # how long a worker that was told to stop has for it, before it is ended
LOG_FILE = "worker.log"
RESULT_FILE = "result.json"
STOP_FILE = "stop"
STOPPED = "JOB_STOPPED"  # the error in the answer of a job that stopped as it was told to
UNSENT_FILE = "unsent"

log = logging.getLogger("toft.jobs")


def write_result(temp: ScopedPath, payload: bytes) -> None:
    """Keep the result frame's `payload` in the job's temp scope: staged, then moved into
    place, so a reader never sees half of it. OSError or a HandlerError when it can't be."""
    with (temp / RESULT_FILE).open("wb") as sink:
        sink.write(payload)


def read_result(folder: str) -> RuntimeResult | None:
    """The result the job's worker kept in its temp scope `folder`; None when there is none
    (the worker never got that far: it crashed, or was ended; or its scope is gone). A file
    the scope may not read (a link out of it, a hard link) raises the scope's HandlerError,
    and one that is not a result the contract's (INVALID_CONTRACT): what failed is said."""
    if not Path(folder).is_dir():
        return None
    try:
        raw = (temp_scope(folder, writable=False) / RESULT_FILE).read_bytes()
    except FileNotFoundError:
        return None
    return RuntimeResult.from_bytes(raw)


def mark_unsent(temp: ScopedPath) -> None:
    """Say in the job's temp scope that its worker has no ticket yet. Where that can't be
    written the job goes on: one that never begins then ends as lost, which says less."""
    try:
        (temp / UNSENT_FILE).write_bytes(b"")
    except (OSError, HandlerError) as exc:
        log.debug("a job starts without its %s: %s", UNSENT_FILE, type(exc).__name__)


def begin(temp: ScopedPath) -> None:
    """The worker has its whole ticket: from here on the job may have done something.
    JOB_NOT_BEGUN when that can't be said, so that no job runs that later looks as if it
    never had."""
    file = temp / UNSENT_FILE
    try:
        while_held(lambda: file.unlink(missing_ok=True))
    except FileNotFoundError:  # the scope itself is gone, and what it said with it
        return
    except OSError as exc:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "JOB_NOT_BEGUN",
            f"the call was not run: {UNSENT_FILE} in its temp scope can't be deleted "
            f"({type(exc).__name__})",
            "Another program holds the file (a virus scanner, a backup). Run the call again.",
        ) from exc


def never_began(folder: str) -> bool:
    """Whether the job's worker, which is gone, never had its ticket (`mark_unsent`): nothing
    of the job ran. False when it can't be told."""
    try:
        return (temp_scope(folder, writable=False) / UNSENT_FILE).exists()
    except (OSError, HandlerError):
        return False


def open_log(folder: str) -> IO[bytes]:
    """The job's log in its temp scope `folder`, open to read as its worker writes it: what
    a live call follows. Its reader never keeps the temp scope: the call that waits for the
    job discards it as the job ends. OSError, or the scope's HandlerError, when it can't be
    opened."""
    return (temp_scope(folder, writable=False) / LOG_FILE).open("rb", shared=True)


def log_chunks(folder: str) -> Iterator[str]:
    """The job's whole log in its temp scope `folder`, in pieces of about `LOG_CHUNK` bytes
    decoded as UTF-8 (the worker writes UTF-8; a character is never split): run history
    redacts it, then cuts it (`Capture`). Nothing when there is none; a log the scope may
    not read is one line saying why, in its place."""
    if not Path(folder).is_dir():
        return
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    try:
        with open_log(folder) as source:
            while piece := source.read(LOG_CHUNK):
                yield decoder.decode(piece)
    except FileNotFoundError:
        return
    except HandlerError as exc:
        yield f"toft: the job's log was not read ({exc.code}): {exc.message}\n"
        return
    yield decoder.decode(b"", final=True)


def left_log(folder: str, limit: int) -> RunLog | None:
    """The log an ended worker left in its temp scope `folder`, and what it left in lake tables,
    redacted and cut to `limit` bytes as any run log is; None when it can't be told: a live main
    took the scope away, and keeps its own."""
    capture = Capture(limit)
    if not capture.keeps_log or not Path(folder).is_dir():
        return None
    try:
        for piece in (*log_chunks(folder), *_left_lines(folder)):
            capture.write(piece)
    except OSError:  # Windows: the scope goes while it is read
        return None
    return capture.log()


def _left_lines(folder: str) -> Iterator[str]:
    """What the log of a job that gave no answer ends with, as its main would have said it."""
    for issue in left_in_tables(folder):
        yield f"toft: warning: {issue.code}: {issue.message}\n"


def ask_to_stop(folder: str) -> bool:
    """Tell the job's worker to stop: the stop file in its temp scope `folder`; whether it
    was written (the scope is gone once the job ended)."""
    try:
        (temp_scope(folder, writable=True) / STOP_FILE).write_bytes(b"")
    except (OSError, HandlerError):
        return False
    return True


def job_stopped(operation: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        STOPPED,
        f"the job {operation} was told to stop, and stopped before its end",
        "Run the call again if it is still needed.",
    )


def was_stopped(result: RuntimeResult) -> bool:
    """Whether the job's answer says that it stopped before its end, as it was told to."""
    return any(error.code == STOPPED for error in result.outcome.errors)


def whole_answer(folder: str) -> RuntimeResult | None:
    """The answer in the job's temp scope `folder` of a job that came to its end, though it was told
    to stop; None when it gave none that can be read, or failed: told to stop, that is why."""
    try:
        kept = read_result(folder)
    except (HandlerError, OSError):
        return None
    return None if kept is None or kept.outcome.status is Status.FAILED else kept


def stop_asked(temp: ScopedPath) -> bool:
    """Whether the job's worker was told to stop (`ask_to_stop`)."""
    try:
        return (temp / STOP_FILE).exists()
    except (OSError, HandlerError):
        return False


# -- the grant record ------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class JobReport:
    """A job's grant record as the sessions module reports it (`sessions.job_started`,
    `job_ended`, `jobs_to_collect`, `cancel_job`), as the runtimes and runs modules read it:
    no secret, never the ticket. Readers ignore the keys it does not name."""

    ticket_id: str
    run_id: str
    operation: str
    session: str
    tenant: str
    environment: str | None
    runtime: str
    installed: str
    temp_scope: str
    temp_folder: str
    grants: str
    ends_with_main: bool
    pid: int
    status: str
    started_at: str
    ended_at: str | None
    let_go: bool  # its main lives, and left what is still to be told of its end

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(**{f.name: data[f.name] for f in dataclasses.fields(cls)})

    @property
    def placement(self) -> Placement:
        """Where it ran, as run history keeps it for a live job's run."""
        return Placement(runtime=self.runtime, installed=self.installed, ticket_id=self.ticket_id)

    @property
    def at_end(self) -> Mapping[str, Any] | None:
        """What the operation the job's own ends with is told beside its run and its status;
        None when it is told of nothing (no such operation, or a dry run)."""
        return json.loads(self.grants).get("at_end")


@dataclass(frozen=True)
class JobGrants:
    """What a job's grant record keeps of its ticket: `text`, JSON (the caller, when the call
    was planned, its deferred writes, what its end is told with), and whether the job
    `ends_with_main`: a deferred write it may ask for holds a secret, so the record keeps none
    of them."""

    text: str
    ends_with_main: bool


def grants_for(context: HandlerContext, ticket: Ticket, call: RuntimeCall) -> JobGrants:
    """`job_grants` for a call `context`'s Dispatcher plans."""
    at_end = call.ending.params if call.ending is not None else None
    d = context.dispatcher
    return job_grants(ticket, call.request.params, d.handler_for, at_end, met=d.secrets_of(context))


def job_grants(
    ticket: Ticket,
    params: Params,
    handler_for: Callable[[str], type[Handler]],
    at_end: Mapping[str, Any] | None = None,
    *,
    met: Collection[str] = (),
) -> JobGrants:
    """The grant record's grants for `ticket`, whose call has `params` (`handler_for`: the
    Dispatcher's, which names each deferred write's handler; `at_end`: `Ending.params`; `met`:
    every secret the call met in main, those of the calls it was planned to make too)."""
    scrubber = Scrubber(_secrets(ticket, params).union(met))
    tied = any(_holds_secret(handler_for, g, scrubber) for g in ticket.deferred)
    told = None if at_end is None else to_json(at_end, "what a job's end is told with")
    if told is not None and _says_a_secret(told, scrubber):
        told = {}  # it is told of the run and its status alone, as an interrupted one is
    grants = {
        "schema_version": GRANTS_VERSION,
        "caller": ticket.caller,
        "planned_at": ticket.planned_at.isoformat(),
        "deferred": [] if tied else [g.to_dict() for g in ticket.deferred],
        "at_end": told,
    }
    return JobGrants(json.dumps(grants, sort_keys=True), tied)


def grant_ticket(job: JobReport, *, tenant: str) -> Ticket:
    """The ticket as far as the grant record keeps it: its id, run, operation, temp scope,
    caller, when it was planned and its deferred writes; no params. A record of another
    schema version is UNSUPPORTED_SCHEMA_VERSION."""
    grants = json.loads(job.grants)
    refuse_other_version(grants, GRANTS_VERSION, "job_grants")
    return Ticket(
        ticket_id=job.ticket_id,
        toft_version=version("toft"),
        tenant=tenant,
        runtime=job.runtime or None,
        run_id=job.run_id,
        operation=job.operation,
        params={},
        caller=grants["caller"],
        deferred=tuple(DeferredGrant.from_dict(d) for d in grants["deferred"]),
        temp=job.temp_folder,
        planned_at=datetime.fromisoformat(grants["planned_at"]),
    )


def finish_job(
    context: HandlerContext,
    job: JobReport,
    kept: RuntimeResult | None,
    missing: HandlerError,
    progress: Progress | None = None,
) -> tuple[ExecutionResult, bool]:
    """Finish the run of `job` (its grant record), whose main is gone, with the result its
    worker `kept` (None: the run fails with `missing`): applied as `apply_result` applies a
    live one, held against the grant record, with the worker's whole log as its run log and
    where it ran (`JobReport.placement`) in its history. `progress`: how far sessions that
    died finishing it got. Beside the result: whether all that keeps its end was told
    (`Dispatcher.finish_job`)."""
    told = _left_lines(job.temp_folder)
    finishing = FinishedJob(
        run_id=job.run_id,
        operation=job.operation,
        tenant=job.tenant,
        started=_moment(job.started_at),
        log=itertools.chain(log_chunks(job.temp_folder), () if kept is not None else told),
        placement=job.placement,
        at_end=job.at_end,
        progress=read_progress(job.temp_folder) if kept is None else None,
    )

    def apply() -> Outcome:
        if kept is None:
            left = left_in_tables(job.temp_folder)
            return Outcome(Status.FAILED, errors=(Issue.from_error(missing),), warnings=left)
        ticket = grant_ticket(job, tenant=context.tenant.name)
        return apply_result(context, ticket, kept, progress)

    return context.dispatcher.finish_job(context, finishing, apply)


def _holds_secret(
    handler_for: Callable[[str], type[Handler]], grant: DeferredGrant, scrubber: Scrubber
) -> bool:
    """Whether a deferred write's params, or the name of a file it writes, hold a secret: a value
    the call met as one, or a field its operation keeps secret, not left empty. One whose params
    can't be read counts as one too."""
    call = grant.call
    if _says_a_secret(call.to_dict(), scrubber):
        return True
    if any(scrubber.scrub(file) != file for file in grant.files):
        return True
    try:
        return any(secrets_of(call, handler_for(call.operation).params_cls))
    except HandlerError:
        return True


def _says_a_secret(value: Mapping[str, Any], scrubber: Scrubber) -> bool:
    text = json.dumps(value, sort_keys=True, default=str)
    return scrubber.scrub(text) != text


def _secrets(ticket: Ticket, params: Params) -> set[str]:
    """What the call met as secret in main: its secret params, the secret answers planned."""
    found = set(secret_values(params))
    for answer in ticket.answers:
        if answer.secret:
            found.update(_texts(answer.report))
    return found


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for v in value.values():
            yield from _texts(v)
    elif isinstance(value, list | tuple):
        for v in value:
            yield from _texts(v)


def _moment(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
