"""Main's side of a runtime call, shared by every executor (the inline one, and the runtimes
module's): the call's temp scope, its plan and its ticket, and the plan `explain` shows
(`explain_plan`).

Each call gets its own temp scope from storage (`storage.temp_create`, made for the
executor's module in the session) and gives it back when it ends (`storage.temp_discard`).
A scope that cannot be removed is a TEMP_NOT_REMOVED warning on the call: storage keeps it
for the session's sweep, and the call keeps its result. An operation that runs in main and
stages files makes one for itself the same way (`own_temp`).

A runtime's value comes back as a file in the scope, which main reads memory-mapped
(`TempScopes`, the runtimes module's executor): the scope is then held by the call until it
ends (or its cursor closes) and by the value until it is released, and goes when the last
holder lets go. A value released while a call runs (the garbage collector can free it
anywhere, even inside a catalog transaction) waits for the executor's next step
(`TempScopes.drain`). A cursor's batches do not hold the scope: it goes when the cursor
closes, and a released batch's file is removed at the next step, so a long cursor does not
fill the disk.
"""

from __future__ import annotations

import dataclasses
import logging
import queue
import threading
import weakref
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toft.contracts import Issue, Status, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import surrounds
from toft.core.params import parse
from toft.core.scoped_paths import ScopedPath
from toft.dispatch.executor import RuntimeCall
from toft.dispatch.handler import Handler, HandlerContext, Outcome, Request
from toft.dispatch.planner import Plan, ticket_params
from toft.dispatch.progress import read_progress
from toft.dispatch.values import read_value, temp_scope, value_file, write_value_in
from toft.dispatch.wire import fields_to_json

log = logging.getLogger("toft.calls")


@dataclass(frozen=True)
class Temp:
    """A call's temp scope: its name in storage and its folder. Who still needs it is
    `TempScopes`'s to count."""

    scope: str
    path: Path

    def scoped(self, *, writable: bool) -> ScopedPath:
        """The scope, to write a value into or read one from."""
        return temp_scope(str(self.path), writable=writable)


def make_temp(context: HandlerContext, call: RuntimeCall) -> Temp:
    """A new temp scope for `call`, made for the executor's module (`context`) in its
    session. One storage cannot make raises storage's own hinted error."""
    return _new_temp(context, call.request, "run")[0]


def _new_temp(context: HandlerContext, request: Request, purpose: str) -> tuple[Temp, ScopedPath]:
    """A new temp scope, and the path to write in it that storage gives."""
    made = context.dispatch(
        "storage.temp_create",
        purpose=f"{request.operation} {purpose} {request.run_id}",
        session=context.dispatcher.session_id,
    )
    return Temp(made.report["scope"], Path(made.report["path"])), made.value


def discard_temp(context: HandlerContext, temp: Temp) -> Issue | None:
    """Give the call's temp scope back; what kept it is a TEMP_NOT_REMOVED warning (storage's
    own, with its hint), never an error."""
    res = context.dispatch("storage.temp_discard", scope=temp.scope, check=False)
    problem = next(iter((*res.errors, *res.warnings)), None)
    if problem is None or problem.code == "TEMP_NOT_REMOVED":
        return problem
    return Issue(
        "TEMP_NOT_REMOVED",
        f"the call's temp scope {temp.scope} was not removed ({problem.code})",
        problem.hint or "The session's sweep tries again when it closes.",
    )


@dataclass
class OwnTemp:
    """What `own_temp` gives an operation: `folder`, to write in, and `left`, once it is
    given back, a TEMP_NOT_REMOVED warning when storage could not remove it yet."""

    folder: ScopedPath
    left: tuple[Issue, ...] = ()


@surrounds
def own_temp(
    context: HandlerContext, request: Request, *, purpose: str = "run"
) -> Iterator[OwnTemp]:
    """A folder for what an operation stages: files storage moves into place, say. In main it
    is a temp scope made for `purpose` and given back on every path; what kept it is in
    `left`, for the call's warnings. A runtime's call has its temp scope already, which goes
    with the call. A child call finds a file there by its name (`values.shared_file`)."""
    if request.planned is not None and request.planned.temp is not None:
        yield OwnTemp(temp_scope(request.planned.temp, writable=True))
        return
    temp, folder = _new_temp(context, request, purpose)
    own, shared = OwnTemp(folder), context.dispatcher.own_temps
    outer = shared.get(request.run_id)  # a call with two shares the one it made last
    shared[request.run_id] = folder
    try:
        yield own
    finally:
        del shared[request.run_id]
        if outer is not None:
            shared[request.run_id] = outer
        problem = discard_temp(context, temp)
        own.left = () if problem is None else (problem,)


def plan_call(context: HandlerContext, call: RuntimeCall, temp: Temp) -> Plan:
    """The call's plan, made as the plugin (its questions and grants carry the plugin's
    name), with the temp folder the runtime works in. A call that main planned before it knew
    it is a job is planned with what that plan heard."""
    request = call.request
    if call.planner is not None:
        return call.planner.for_job(str(temp.path)).plan(call.handler, request.params)
    planner = context.dispatcher.planner_for(
        context,
        call.handler.module,
        run_id=request.run_id,
        temp_scope=str(temp.path),
        dry_run=getattr(request.params, "dry_run", False) is True,
    )
    return planner.plan(call.handler, request.params)


def explain_plan(
    context: HandlerContext,
    operation: str,
    params: Mapping[str, Any],
    *,
    features_only: bool = False,
) -> tuple[type[Handler], Plan | None]:
    """The handler of `operation`, and the plan a top-level call of it with `params` would
    get, made in explain mode: as its own module, with no secret fetched and nothing granted
    (`Plan.would_ask` and `Plan.would_defer` name what would be; a call that is a dry run
    itself would be granted no write, so it names none). No plan for an operation that runs
    in main, unless it is `planned_in_main`: it never gets one; when it says which runtime call
    it makes (`Handler.runtime_call`), the handler and the plan are that call's. Raises what the
    call would: UNKNOWN_OPERATION (with a close name), its own INVALID_PARAMS, an outside path's
    refusal (OTHER_TENANT_PATH), a planner error. With `features_only` the plan is made for the
    runtime alone, so what the call would need besides may be missing
    (`Planner.features_only`). Only the executor's module may
    (NOT_EXECUTOR): planning asks main's questions as the plugin."""
    dispatcher = context.dispatcher
    holder = dispatcher.executor_module()
    if holder != context.module:  # a main-side operation too: the refusal does not depend on it
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "NOT_EXECUTOR",
            f"module {context.module!r} cannot plan a call on behalf of a plugin",
            "Only the module that provides the executor plans calls; see what a call would "
            "do with: toft runtimes explain OPERATION"
            + (f" (the executor is `{holder}`)." if holder else "."),
        )
    return _explained(context, operation, params, None, features_only)


def _explained(
    context: HandlerContext,
    operation: str,
    params: Mapping[str, Any],
    caller: str | None,
    features_only: bool = False,
) -> tuple[type[Handler], Plan | None]:
    """`explain_plan` of a call `caller` makes (None: a top-level one)."""
    dispatcher = context.dispatcher
    cls = dispatcher.handler_for(operation)
    parsed = parse(cls.params_cls, params, caller=caller)  # a top-level call sets nothing internal
    parsed = dispatcher.bound(parsed)  # its outside paths bound, as a call's before it is planned
    planner = dispatcher.planner_for(
        context,
        cls.module,
        dry_run=getattr(parsed, "dry_run", False) is True,  # its writes would not be granted
        explain=True,
        features_only=features_only,
    )
    if cls.runs_in == "runtime" or cls.planned_in_main:
        return cls, planner.plan(cls, parsed)
    called = cls.runtime_call(parsed, planner)
    return (
        (cls, None) if called is None else _explained(context, *called, cls.module, features_only)
    )


def ticket_for(
    context: HandlerContext, call: RuntimeCall, plan: Plan, value_in: Temp | None = None
) -> Ticket:
    """The call's single-use ticket: its params as the runtime parses them, the configs of
    the modules whose handlers run there, and everything planned. With `value_in`, the
    call's input value is written into that temp scope first and the ticket names its file
    (a runtime reads it from there; VALUE_NOT_ARROW for a value that is no table)."""
    request = call.request
    written = None
    if value_in is not None and request.value is not None:
        written = write_value_in(request.value, value_in.scoped(writable=True))
    return plan.ticket(
        operation=request.operation,
        params=ticket_params(request.params, request.caller),
        configs=_configs(context, call, plan),
        value_in=written,
        caller=request.caller,
    )


def _configs(context: HandlerContext, call: RuntimeCall, plan: Plan) -> dict[str, Any]:
    """The configs of the modules whose handlers run in the runtime, nothing more."""
    running = {call.handler.module}
    running |= {context.dispatcher.handler_for(c.operation).module for c in plan.children}
    return {m: fields_to_json(c, "a config") for m, c in call.configs.items() if m in running}


def keep_progress(call: RuntimeCall, temp: Temp) -> None:
    """Before the temp scope of a job goes: what it last wrote of its progress, for the operation
    the call ends with. It is all that says what was done by a job that left no result (its worker
    crashed, it was stopped), or whose result is lost: Ctrl-C came after it, as main cleaned up."""
    if call.ending is not None and call.tells_its_end:
        call.ending.progress = read_progress(str(temp.path))


def with_issue(outcome: Outcome, problem: Issue | None) -> Outcome:
    """`outcome` with `problem` added to its warnings, if there is one."""
    if problem is None:
        return outcome
    return dataclasses.replace(outcome, warnings=(*outcome.warnings, problem))


def logged(problem: Issue | None) -> None:
    """A problem with no call to report it to (a release, an abandoned cursor)."""
    if problem is not None:
        log.warning("%s: %s", problem.code, problem.message)


class TempScopes:
    """The temp scopes of one executor's calls, given back when their last holder lets go:
    the call itself, and a value read from it. `context` is the executor module's context:
    it dispatches storage's temp operations."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context
        self._lock = threading.Lock()  # holds: a finalizer may run on any thread
        self._holds: dict[str, int] = {}  # each scope's holders, by its name in storage
        # what waits for the next step: scopes whose value was released inside a call (let
        # go), and the files of released batches (removed)
        self._waiting: queue.SimpleQueue[tuple[Temp, str | None]] = queue.SimpleQueue()
        self._closed = False

    def make(self, call: RuntimeCall) -> Temp:
        """A new temp scope for `call`, held by the call."""
        temp = make_temp(self.context, call)
        with self._lock:
            self._holds[temp.scope] = 1
        return temp

    def holds(self, temp: Temp) -> int:
        """How many still hold `temp`: 0 once it was given back."""
        with self._lock:
            return self._holds.get(temp.scope, 0)

    def value_of(self, outcome: Outcome, temp: Temp, name: str | None) -> Outcome:
        """`outcome`, applied already, with the call's value read memory-mapped from file
        `name` of the scope and holding the scope until it is released. A value that cannot
        be read fails the call but keeps what was applied (its report, warnings, artifacts)."""
        if name is None:
            return outcome
        try:
            table = read_value(temp.scoped(writable=False), name)
        except HandlerError as exc:
            errors = (*outcome.errors, Issue.from_error(exc))
            return dataclasses.replace(outcome, status=Status.FAILED, errors=errors)
        with self._lock:
            self._holds[temp.scope] += 1
        weakref.finalize(table, _released, weakref.ref(self), temp, None).atexit = False
        return dataclasses.replace(outcome, value=table)

    def batch(self, temp: Temp, name: str | None) -> Any:
        """A cursor's batch, the table in file `name` of the scope (read as `value_of` reads
        it). It does not hold the scope; once released, its file is removed at the next step."""
        if name is None:
            return None
        table = read_value(temp.scoped(writable=False), name)
        weakref.finalize(table, _released, weakref.ref(self), temp, name).atexit = False
        return table

    def let_go(self, temp: Temp) -> Issue | None:
        """One holder is done; the last one discards the scope. Once closed, the session's
        sweep does that instead (main's Dispatcher is closed)."""
        with self._lock:
            if temp.scope not in self._holds:  # it was left (`leave`)
                return None
            left = self._holds[temp.scope] - 1
            if left > 0:
                self._holds[temp.scope] = left
                return None
            del self._holds[temp.scope]
            if self._closed:
                return None
        return discard_temp(self.context, temp)

    def leave(self, temp: Temp) -> None:
        """Leave the scope where it is, whoever holds it: another call gives it back."""
        with self._lock:
            self._holds.pop(temp.scope, None)

    def drain(self) -> None:
        """At a safe point (main's, between top-level calls, or the executor's next step): let
        go of the scopes whose value was released, and remove the files of released batches."""
        while True:
            try:
                temp, batch = self._waiting.get_nowait()
            except queue.Empty:
                return
            if batch is None:
                logged(self.let_go(temp))
            else:
                _remove(temp, batch)

    def close(self) -> None:
        """Stop giving scopes back: the session's closing sweep takes what is left."""
        self._closed = True


def _released(scopes: weakref.ref[TempScopes], temp: Temp, batch: str | None) -> None:
    """A table's finalizer: queue what it held for its executor's next step. It can run
    anywhere (inside a call, a catalog transaction, on any thread), so it touches nothing."""
    owner = scopes()
    if owner is not None and not owner._closed:
        owner._waiting.put((temp, batch))


def _remove(temp: Temp, name: str) -> None:
    """A released batch's file. One that stays (a mapped file on Windows) goes with its scope,
    when the cursor closes or at the sweep: logged, never raised."""
    try:
        value_file(temp.scoped(writable=True), name).unlink(missing_ok=True)
    except (OSError, HandlerError) as exc:  # the scope may be gone already, the file with it
        log.warning("batch file %s not removed yet: %s", name, type(exc).__name__)
