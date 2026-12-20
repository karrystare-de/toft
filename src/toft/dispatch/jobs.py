"""A job's files in its temp scope (the design, "Sessions": jobs outlive the kernel that
started them). A job is a one-shot runtime call; a cursor is never one.

- `worker.log`: the worker's stderr (and stdout: the worker points it at stderr), written by
  the worker as it runs (`storage.procs`). Main follows it as it grows, so a live call shows
  it, and a call's run log gets it redacted and capped like any run log; a session that
  finishes the job after main is gone reads it whole.
- `result.json`: the worker's result, the bytes of its result frame, written whole before the
  frame is sent. Main reads the channel while it lives; a session that finishes the job after
  main is gone reads this file, once, by ticket id (`read_result`), and holds it against the
  job's grant record. It holds what the frame holds: what the worker scrubbed of the ticket's
  secrets, never the ticket.
- `stop`: written by `toft runs cancel` to tell the worker to stop (`ask_to_stop`); the worker
  watches for it (`stop_asked`), and is ended anyway once the cancel's wait is over.

Each name is a plain file in the temp scope, reached through a `ScopedPath`.

The grant record's grants (`job_grants`) hold no secret: a deferred write whose params hold one
(a secret field, or a value the call met as one) is withheld, counted only, so no session
applies it after main. `finish_job` applies a job's kept result once main is gone, as
`apply_result` applies a live one: held against the grant record, through the normal gates."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from datetime import datetime
from importlib.metadata import version
from typing import Any

from toft.contracts import Call, DeferredGrant, ExecutionResult, RuntimeResult, Ticket
from toft.core.errors import HandlerError
from toft.core.params import Params, parse, secret_values
from toft.core.redact import Scrubber
from toft.core.scoped_paths import ScopedPath
from toft.dispatch.apply import apply_result
from toft.dispatch.dispatcher import FinishedJob
from toft.dispatch.handler import HandlerContext, Outcome
from toft.dispatch.values import temp_scope
from toft.dispatch.wire import fields_from_json

GRANTS_VERSION = 1
LOG_LIMIT = 1024 * 1024  # what of a job's log a session reads; run history caps it again
LOG_FILE = "worker.log"
RESULT_FILE = "result.json"
STOP_FILE = "stop"


def write_result(temp: ScopedPath, payload: bytes) -> None:
    """Keep the result frame's `payload` in the job's temp scope: staged, then moved into
    place, so a reader never sees half of it. OSError or a HandlerError when it can't be."""
    with (temp / RESULT_FILE).open("wb") as sink:
        sink.write(payload)


def read_result(folder: str) -> RuntimeResult | None:
    """The result the job's worker kept in its temp scope `folder`; None when there is none
    (the worker never got that far: it crashed, or was ended). A file that is not a result
    raises the contract's HandlerError (INVALID_CONTRACT)."""
    path = temp_scope(folder, writable=False) / RESULT_FILE
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except HandlerError:  # a link that leads out of the scope: no result of the job's
        return None
    return RuntimeResult.from_bytes(raw)


def read_log(folder: str, limit: int) -> str:
    """The end of the job's log in its temp scope `folder`, at most `limit` bytes, decoded as
    UTF-8 (the worker writes UTF-8); "" when there is none."""
    path = temp_scope(folder, writable=False) / LOG_FILE
    try:
        raw = path.read_bytes()
    except (FileNotFoundError, HandlerError):
        return ""
    return raw[-limit:].decode("utf-8", errors="replace") if limit > 0 else ""


def ask_to_stop(folder: str) -> bool:
    """Tell the job's worker to stop: the stop file in its temp scope `folder`; whether it
    was written (the scope is gone once the job ended)."""
    try:
        (temp_scope(folder, writable=True) / STOP_FILE).write_bytes(b"")
    except (OSError, HandlerError):
        return False
    return True


def stop_asked(temp: ScopedPath) -> bool:
    """Whether the job's worker was told to stop (`ask_to_stop`)."""
    try:
        return (temp / STOP_FILE).exists()
    except (OSError, HandlerError):
        return False


# -- the grant record ------------------------------------------------------------------


def job_grants(context: HandlerContext, ticket: Ticket, params: Params) -> tuple[str, int]:
    """The grant record's `grants` (JSON: the caller, when the call was planned, its deferred
    writes) and how many deferred writes were withheld: those whose params hold a secret."""
    scrub = Scrubber(_secrets(ticket, params)).scrub
    kept: list[dict[str, Any]] = []
    withheld = 0
    for grant in ticket.deferred:
        if _holds_secret(context, grant.call, scrub):
            withheld += 1
        else:
            kept.append(grant.to_dict())
    grants = {
        "version": GRANTS_VERSION,
        "caller": ticket.caller,
        "planned_at": ticket.planned_at.isoformat(),
        "deferred": kept,
    }
    return json.dumps(grants, sort_keys=True), withheld


def grant_ticket(context: HandlerContext, job: Mapping[str, Any]) -> Ticket:
    """The ticket as far as the grant record keeps it: its id, run, operation, temp scope,
    caller, when it was planned and the deferred writes not withheld; no params."""
    grants = json.loads(job["grants"])
    return Ticket(
        ticket_id=job["ticket_id"],
        toft_version=version("toft"),
        tenant=context.tenant.name,
        runtime=job["runtime"] or None,
        run_id=job["run_id"],
        operation=job["operation"],
        params={},
        caller=grants["caller"],
        deferred=tuple(DeferredGrant.from_dict(d) for d in grants["deferred"]),
        temp=job["temp_folder"],
        planned_at=datetime.fromisoformat(grants["planned_at"]),
    )


def finish_job(
    context: HandlerContext,
    job: Mapping[str, Any],
    kept: RuntimeResult | None,
    missing: HandlerError,
) -> ExecutionResult:
    """Finish the run of `job` (its grant record), whose main is gone, with the result its
    worker `kept` (None: the run fails with `missing`): applied as `apply_result` applies a
    live one, held against the grant record, and the worker's log as its run log."""
    finishing = FinishedJob(
        run_id=job["run_id"],
        operation=job["operation"],
        started=_moment(job["started_at"]),
        log=read_log(job["temp_folder"], LOG_LIMIT),
    )

    def apply() -> Outcome:
        if kept is None:
            raise missing
        return apply_result(context, grant_ticket(context, job), kept)

    return context.dispatcher.finish_job(context, finishing, apply)


def _holds_secret(context: HandlerContext, call: Call, scrub: Any) -> bool:
    """Whether a deferred write's params hold a secret: a value the call met as one, or a
    field its operation keeps secret. One whose params can't be read is held back too."""
    text = json.dumps(call.to_dict(), sort_keys=True, default=str)
    if scrub(text) != text:
        return True
    try:
        cls = context.dispatcher.handler_for(call.operation)
        raw = fields_from_json(cls.params_cls, dict(call.params))
        params = parse(cls.params_cls, raw, caller=call.module)  # as its child dispatch
    except HandlerError:
        return True
    return bool(secret_values(params))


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
