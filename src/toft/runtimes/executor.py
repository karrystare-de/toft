"""The runtime executor: main's Dispatcher hands it every `runs_in="runtime"` call, and it
runs the call in a runtime's worker process (the design, "The worker: running one ticket").

One call, in order:

1. a temp scope for the call (`storage.temp_create`): the worker works in it, and main
   reads the call's value from it;
2. the plan (`toft.dispatch.calls.plan_call`): features, questions answered in main,
   children, deferred writes; the call's input value is written into the temp scope;
3. the runtime, made ready and held (`ensure_runtime`): its use lock is released when the
   call ends, in a `finally`, never by a finalizer;
4. the worker, `python -m toft.worker` in the runtime (`storage.env_spawn`, a job's: it
   outlives main, `storage.procs`), and the job's grant record in the `sessions` catalog
   (`jobs.record_started`: ticket id, deferred writes with no secret, the worker's identity),
   written before the ticket is sent: main sends it the ticket and receives its one result
   over the channel (`WorkerChannel`), while the worker's log (its stderr, in the temp scope)
   is followed to main's `sys.stderr` (in a notebook, the cell's output) and kept as the
   call's run log: the worker process, seen from main, is `toft.runtimes.process.Worker`;
5. the job's end, taken once (`sessions.job_ended`), then the effects the worker asked for,
   applied in main (`apply_result`), each kept as it is; an end another took (`toft runs
   cancel`) applies nothing (JOB_CANCELLED). Once the Dispatcher has told of the call's end
   (`RuntimeCall.after_end`), the job is done with and its temp scope goes: until then a main
   that is killed leaves both to the next session (`jobs.py`);
6. the call's value, read from its file in the temp scope (memory-mapped): the value holds
   the scope until it is released (`TempScopes`).

The report gains `runtime` (where it ran), `installed` (what was installed for it, comma
separated; a long list ends "and N more", so run history keeps it) and `ticket_id`, under
keys the handler's own report does not use; run history keeps those three, never the ticket.

A one-shot call is a job (the design, "Sessions"): it outlives the kernel that started it.
While main lives, the worker is gone when the call returns: killed if it still runs (with
everything it started: `storage.procs`), reaped, its pipes closed. A worker that exits
without a result is RUNTIME_CRASHED. Ctrl-C kills it, the run is recorded as cancelled, the
temp scope is discarded, the runtime released, and the KeyboardInterrupt goes on. Main waits
for the worker in short steps, never in a blocking pipe read, so Ctrl-C is felt at once (on
Windows a blocking read cannot be interrupted). If main itself is killed, or its kernel
restarted, the worker runs on to its end and keeps its result in the temp scope; a later
session finishes the job from it (`runtimes.collect`, `jobs.py`). The trade-off: a crash of
main no longer stops its jobs; `toft runs cancel RUN_ID` does.

With TOFT_DEBUG=1 main starts the worker with `--debug`: the worker's clean environment
has no TOFT_* variable to carry it.

Cursors (`fetch_many`; the design, "Cursors (`fetch_many`)"). A cursor is no job: no grant
record, and its worker closes with its kernel (it exits when its stdin ends; on Windows its job
object, closed with main, ends it). A cursor call runs steps 1 to 4 as any call does, but a
cursor ticket's first message may be its result: the worker refused the ticket, or the source
failed or was empty before its first batch. That result is applied and no cursor stays open.
Otherwise the first message is the first batch, and the cursor stays open in its worker, which
keeps the runtime's use lock and the call's temp scope until the cursor closes (a runtime with
an open cursor is busy):

- `next_batch` sends a request and gets the next batch back. The batch the source runs out in
  closes the cursor, and so does a request answered with the result (its batch could not be
  sent).
- `close_cursor` sends a close and waits for the final result as a one-shot call waits for
  its result (Ctrl-C works), so a slow source cleanup keeps its effects. Only the idle
  watch's close is bounded, by the exit wait (`EXIT_WAIT_S`), because it must free the
  runtime: a worker that does not answer it in time is killed, its effects dropped
  (CURSOR_NOT_CLOSED).
- Every close applies the final result here, stops the worker, frees the runtime and lets go
  of the temp scope.
- A batch is read through `value_path`: a file name that is not a plain name inside the
  scope closes the cursor FAILED (VALUE_NOT_IN_TEMP). A batch does not hold the scope: its
  file is removed at the next step once its table is released, and the scope goes when the
  cursor closes (`TempScopes.batch`).
- A worker that dies closes the cursor FAILED (RUNTIME_CRASHED, whose hint says where its
  stderr went). Ctrl-C during a step kills the worker, frees the runtime, discards the scope
  and drops the cursor without its effects; the KeyboardInterrupt goes on. Main tries for a
  cursor's lock between short sleeps (`_take`), so Ctrl-C is felt while the idle watch holds
  it, and never with the lock just taken; Ctrl-C there abandons the cursor too, as `close()`
  does (the worker killed first, which ends the holder's wait).
- `close()` abandons what main's Dispatcher left open (it closes its cursors first): the
  worker is stopped, the runtime freed, the effects dropped, and nothing raises or hangs (a
  cursor's lock is waited for at most `JOIN_S`).

The idle watch. Each open cursor has one thread that sleeps until its deadline: its last
request plus `cursor_idle_s` (the runtimes config). A step moves the deadline when it starts
and when it ends, so a long batch is not idle time. When the watch wakes and no request came
since, it closes the worker side: it sends the close, receives the final result within the
exit wait (the one bounded close), stops the worker and frees the runtime, so the runtime is
free and the secrets are gone at once. It keeps that result on the cursor's record and hands
the cursor to main's Dispatcher with why it ended (`release_cursor`, the one thing of the
Dispatcher's the executor keeps). The Dispatcher closes it at its next safe point through
`close_cursor`, which applies the kept result instead of talking to the worker, lets go of
the temp scope and finishes the run (with a CURSOR_IDLE_CLOSED warning). Nothing on the
watch's thread touches a catalog, applies an effect or records a run. One lock per cursor
orders the two threads: a wake during a step does nothing (it does not wait for the lock;
the step moves the deadline), and a step that finds the worker side closed by the watch says
why and leaves the close to the release queue. The watch ends when the cursor ends, however
it ends.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import logging
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, cast

from toft.contracts import BatchRequest, ExecutionResult, Issue, RuntimeResult, Status, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import (
    UnbrokenEvent,
    interruptible,
    last,
    start_thread,
    too_late,
    unbroken,
)
from toft.dispatch import (
    HISTORY_TEXT_MAX,
    HandlerContext,
    Outcome,
    Placement,
    Returns,
    RuntimeCall,
    apply_result,
    cursor_not_found,
)
from toft.dispatch import channel as worker_channel
from toft.dispatch.apply import Progress
from toft.dispatch.calls import (
    Temp,
    TempScopes,
    keep_progress,
    logged,
    plan_call,
    ticket_for,
    with_issue,
)
from toft.dispatch.channel import doctor_hint
from toft.dispatch.dispatcher import unexpected_error
from toft.dispatch.jobs import (
    STOP_WAIT_S,
    ask_to_stop,
    grants_for,
    open_log,
    stop_asked,
    was_stopped,
    whole_answer,
)
from toft.dispatch.writes import left_in_tables, read_writes, say_left
from toft.runtimes import jobs, process
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.ensure import Ready, ensure_runtime
from toft.runtimes.process import POLL_S, Worker

log = logging.getLogger("toft.runtimes")


@dataclass(eq=False)
class _OpenCursor:
    """A cursor open in its worker: what it holds until it closes (the worker, the runtime's
    use lock, the call's temp scope). `lock` is held by whatever acts on it: a step, the
    idle watch, `close`. `watch` is the idle watch's thread and `last_request` when a step
    last started or ended (`time.monotonic()`); `kept` is the final result (or why there is
    none) once the watch closed the worker side; `ended` is set once the cursor is closed or
    dropped, which ends the watch."""

    cursor_id: str
    operation: str
    ticket: Ticket
    worker: Worker
    ready: Ready
    temp: Temp
    placement: Placement  # what its every step reports of where it runs
    lock: threading.Lock = field(default_factory=threading.Lock)
    watch: threading.Thread | None = None
    last_request: float = 0.0
    kept: RuntimeResult | Issue | None = None
    ended: UnbrokenEvent = field(default_factory=UnbrokenEvent)


class RuntimeExecutor:
    """Runs runtime calls in a runtime's worker process. `context` is the runtimes module's
    context: the temp scope, the runtime's changes and the spawn are its child calls."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context
        self._temps = TempScopes(context)
        self._cursors: dict[str, _OpenCursor] = {}
        self._idle_s = cast(RuntimesConfig, context.config).cursor_idle_s
        # the idle watch's only way to main: a queue the Dispatcher drains at a safe point
        self._release = context.dispatcher.release_cursor
        self._interrupted = context.dispatcher.interrupted

    def __repr__(self) -> str:
        return "RuntimeExecutor()"

    def execute(self, call: RuntimeCall) -> Outcome:
        self._temps.drain()
        temp = self._temps.make(call)
        try:
            try:
                outcome = self._run(call, temp)
            except HandlerError as exc:  # failed: still report a temp scope left behind
                outcome = Outcome(Status.FAILED, errors=(Issue.from_error(exc),))
            keep_progress(call, temp)
        except BaseException as stop:  # Ctrl-C or a bug: a temp scope left behind is logged
            keep_progress(call, temp)
            say_left(stop, _left(temp))
            if not call.after_end:
                logged(self._temps.let_go(temp))
            raise
        # an open cursor keeps its temp scope, and a job until its end was told
        if outcome.cursor is not None or call.after_end:
            return outcome
        return with_issue(outcome, self._temps.let_go(temp))

    def next_batch(self, cursor_id: str, size: int | None) -> Outcome:
        return self._step(cursor_id, BatchRequest(size=size))

    def close_cursor(self, cursor_id: str) -> Outcome:
        return self._step(cursor_id, BatchRequest(close=True))

    def drain(self) -> None:
        self._temps.drain()

    def close(self) -> None:
        """Main's Dispatcher is closing (it closed its cursors first): abandon the cursors
        still open, without their effects, and leave the temp scopes still held to the
        session's closing sweep. Never raises."""
        self._temps.close()
        for record in list(self._cursors.values()):
            self._abandon_logged(record)

    # -- one call ----------------------------------------------------------------------

    def _run(self, call: RuntimeCall, temp: Temp) -> Outcome:
        plan = plan_call(self.context, call, temp)
        with self.context.at_home() as home:  # a read of personal's runs in the tenant's own
            ready = ensure_runtime(
                home,
                plan.features,
                runtime=plan.runtime,
                made_for=plan.made_for,
                takes_over=plan.takes_over,
                exact=plan.exact,
            )
        outcome = None
        said: list[Issue] = []  # what a job said as it started
        try:
            placement = Placement(runtime=ready.row.name, installed=installed_text(ready.installed))
            try:  # the ticket names the runtime it runs in, for the worker's hints
                ticket = ticket_for(
                    self.context, call, dataclasses.replace(plan, runtime=ready.row.name), temp
                )
                placement = dataclasses.replace(placement, ticket_id=ticket.ticket_id)
                if call.handler.returns is Returns.CURSOR:
                    outcome = self._open(call.request.run_id, ready, ticket, temp, placement)
                else:
                    outcome = self._job(call, ready, ticket, temp, said)
            except HandlerError as exc:
                outcome = Outcome(Status.FAILED, errors=(Issue.from_error(exc),))
            warnings = (*ready.warnings, *said, *outcome.warnings)
            return dataclasses.replace(outcome, warnings=warnings, placement=placement)
        finally:
            if outcome is None or outcome.cursor is None:  # an open cursor keeps the runtime
                ready.lock.release()

    def _job(
        self, call: RuntimeCall, ready: Ready, ticket: Ticket, temp: Temp, said: list[Issue]
    ) -> Outcome:
        """Run the ticket as a job, in a worker in the runtime, its grant record written
        before the worker gets the ticket; then take the job's end once and apply its result
        here. A job cancelled meanwhile (`toft runs cancel`) is JOB_CANCELLED, nothing of it
        applied, and warns of what it left in a lake table. Ctrl-C cancels it (`_stopped`) and
        goes on, unless it had come to its end by then. What it did stands from there on, so
        Ctrl-C waits until the call has told of it. A worker that ends with main anyway
        (main's job object lets nothing break away) is said at once, on stderr and in `said`,
        the run's warnings."""
        granted = grants_for(self.context, ticket, call)
        tied = granted.ends_with_main  # a deferred write holds a secret: it ends with main
        worker, spawned = self._spawn(ready, temp, outlives_main=not tied)
        if spawned["ends_with_main"] and not tied:
            said.append(_ends_with_main(ticket))
            print(f"toft: warning: {said[-1].code}: {said[-1].message}", file=sys.stderr)
        try:
            installed = installed_text(ready.installed)
            jobs.record_started(self.context, ticket, granted, temp, spawned, installed)
        except BaseException:  # no record, no ticket sent: nothing of the job runs
            worker.stop()
            raise
        try:
            result = last(interruptible(_result))(worker, ticket)
        except BaseException as stop:
            answer = self._stopped(call, ticket, temp, worker, stop)
            if answer is None:
                raise
            result = answer
        worker.stop()
        if isinstance(result, HandlerError):  # the worker crashed, or was ended by a cancel
            how = "cancelled" if stop_asked(temp.scoped(writable=False)) else "lost"
            if not self._take_end(call, ticket.ticket_id, temp, how) or how == "cancelled":
                return _cancelled(ticket, call, temp)
            return Outcome(Status.FAILED, errors=(Issue.from_error(result),), warnings=_left(temp))
        how = "cancelled" if was_stopped(result) else "done"
        if not self._take_end(call, ticket.ticket_id, temp, how) or how == "cancelled":
            return _cancelled(ticket, call, temp)
        # a later session applies nothing of a job that ends with main
        keep = None if granted.ends_with_main else jobs.keep_effects(self.context, ticket.ticket_id)
        outcome = _applied(self.context, ticket, result, worker, keep)
        return self._temps.value_of(outcome, temp, result.value_file)

    def _stopped(
        self, call: RuntimeCall, ticket: Ticket, temp: Temp, worker: Worker, stop: BaseException
    ) -> RuntimeResult | None:
        """Ctrl-C (`stop`) as the job ran: it is cancelled with the call (`execute` says what it
        left in a lake table). A job that writes to one by then, or that something is told the end
        of, is told to stop first and given a moment, any other is ended at once. One that came to
        its end all the same gives its answer here, and Ctrl-C waits until the call has done with
        that."""
        folder = str(temp.path)
        try:
            if (call.tells_its_end or read_writes(folder)) and ask_to_stop(folder):
                worker.wait_for_its_end(STOP_WAIT_S)
        finally:
            worker.stop()
        answer = whole_answer(folder)
        if answer is not None and too_late(stop):
            return answer
        try:
            self._take_end(call, ticket.ticket_id, temp, "cancelled")
        except HandlerError as exc:  # Ctrl-C goes on; what kept its end is said
            print(
                f"toft: warning: {exc.code}: the job's end was not recorded: {exc}",
                file=sys.stderr,
            )
        return None

    def _take_end(self, call: RuntimeCall, ticket_id: str, temp: Temp, status: str) -> bool:
        """Take the job's end once (`jobs.take_end`). When it is this call's, the job and its temp
        scope are kept until all of its end was told."""

        def taken() -> bool:
            claimed = jobs.take_end(self.context, ticket_id, status)
            if claimed:
                call.after_end.append(functools.partial(self._after_end, ticket_id, temp))
            return claimed

        return unbroken(taken)()

    def _after_end(self, ticket_id: str, temp: Temp, whole: bool) -> Issue | None:
        """The job's end was told, all of it when it is `whole`: its temp scope goes. Else the job
        and its scope are left, for this session's next call or the session after it."""
        if whole and jobs.all_told(self.context, ticket_id):
            return self._temps.let_go(temp)
        self._temps.leave(temp)
        jobs.let_go(self.context, ticket_id)
        return None

    def _spawn(
        self, ready: Ready, temp: Temp, *, outlives_main: bool = False
    ) -> tuple[Worker, dict[str, Any]]:
        """A worker for one ticket, in the runtime and the call's temp scope (a job's
        `outlives_main`), and env_spawn's report, which names it."""
        with self.context.at_home() as home:
            spawned = home.dispatch(
                "storage.env_spawn",
                scope=ready.row.scope,
                argv=worker_channel.worker_argv(ends_with_main=not outlives_main),
                temp=temp.scope,
                outlives_main=outlives_main,
            )
        if spawned.value is None:  # a failed spawn raised already: it started nothing
            raise _no_process(ready.row.name)
        log = functools.partial(open_log, str(temp.path)) if outlives_main else None
        worker = Worker(spawned.value, ready.row.name, log, interrupted=self._interrupted)
        return worker, dict(spawned.report)

    # -- cursors -----------------------------------------------------------------------

    def _open(
        self, cursor_id: str, ready: Ready, ticket: Ticket, temp: Temp, placement: Placement
    ) -> Outcome:
        """Run a cursor's call up to its first message; keep the cursor open unless that
        message was its result or its last batch."""
        worker, _ = self._spawn(ready, temp)
        record: _OpenCursor | None = None
        try:
            got = worker.open(ticket)
            record = _OpenCursor(
                cursor_id, ticket.operation, ticket, worker, ready, temp, placement
            )
            if isinstance(got, RuntimeResult):  # refused, or ended before its first batch
                worker.stop()
                return self._outcome(record, got)
            try:
                table = self._temps.batch(temp, got.value_file)
            except HandlerError as exc:  # its batch can't be read: the cursor ends, failed
                closed = self._close_worker(record, ask=not got.done)
                return self._outcome(record, closed, Issue.from_error(exc))
            if got.done:
                closed = self._close_worker(record, ask=False)
                return dataclasses.replace(self._outcome(record, closed), value=table)
            with _taken(record.lock):
                self._watch_idle(record)  # a thread that cannot start fails the call as above
        except BaseException:  # Ctrl-C or a bug: nothing is left running
            if record is not None:
                record.ended.set()  # its idle watch, if it started, ends at once
            worker.stop()
            raise
        self._cursors[cursor_id] = record
        return Outcome(report=got.report, value=table, cursor=cursor_id)

    def _step(self, cursor_id: str, request: BatchRequest) -> Outcome:
        """One request to an open cursor: its next batch, or its close."""
        self._temps.drain()
        record = self._cursors.get(cursor_id)
        if record is None:
            raise cursor_not_found(cursor_id)
        try:
            _take(record.lock)  # tried between sleeps, so Ctrl-C is felt while it waits
        except BaseException:  # Ctrl-C while another holds it: abandoned, as at any raise
            self._abandon_logged(record)
            raise
        try:
            if record.ended.is_set():  # closed meanwhile (another step took it, or `close`)
                raise cursor_not_found(cursor_id)
            record.last_request = time.monotonic()  # a request: the idle deadline moves
            try:
                if self._interrupted.is_set():  # nothing is asked of its worker any more
                    raise KeyboardInterrupt
                outcome = self._serve(record, request)
            except BaseException:  # Ctrl-C or a bug: the cursor is dropped, its effects too
                self._drop(record)
                raise
            record.last_request = time.monotonic()  # and again once it is answered
            return dataclasses.replace(outcome, placement=record.placement)
        finally:
            record.lock.release()

    def _serve(self, record: _OpenCursor, request: BatchRequest) -> Outcome:
        """`request` to the open cursor `record` (its lock held)."""
        if record.kept is not None:  # the idle watch closed its worker side
            if request.close:
                return self._end(record, record.kept, warning=self._idled(record))
            # the release queue closes it: until then it stays the Dispatcher's. Queued again
            # in case the watch's entry was drained before the Dispatcher held the cursor (a
            # close of a cursor no longer open does nothing)
            reason = self._idle_reason(record)
            self._release(record.cursor_id, reason)
            return Outcome(Status.FAILED, errors=(reason,), cursor=record.cursor_id)
        if request.close:
            return self._end(record, self._close_worker(record, ask=True))
        try:
            got = record.worker.ask(request)
        except HandlerError as exc:  # the worker died, or its channel broke: closed, failed
            self._let_worker_go(record)
            return self._end(record, Issue.from_error(exc))
        if isinstance(got, RuntimeResult):  # its batch could not be sent: the cursor ended
            self._let_worker_go(record)
            return self._end(record, got)
        try:
            table = self._temps.batch(record.temp, got.value_file)
        except HandlerError as exc:  # its batch can't be read: the cursor ends, failed
            closed = self._close_worker(record, ask=not got.done)
            return self._end(record, closed, Issue.from_error(exc))
        if not got.done:
            return Outcome(value=table, cursor=record.cursor_id)
        closed = self._close_worker(record, ask=False)
        return dataclasses.replace(self._end(record, closed), value=table)

    def _close_worker(
        self, record: _OpenCursor, *, ask: bool, bounded: bool = False
    ) -> RuntimeResult | Issue:
        """The worker side of a close: ask the cursor to close (unless its last batch came),
        receive its final result (`bounded`, the idle close: within the exit wait), then stop
        the worker and free the runtime. The result, or why there is none."""
        try:
            limit = worker_channel.EXIT_WAIT_S if bounded else None  # the idle close only
            return record.worker.final(ask=ask, limit=limit)
        except HandlerError as exc:
            return Issue.from_error(exc)
        finally:
            self._let_worker_go(record)

    def _end(
        self,
        record: _OpenCursor,
        got: RuntimeResult | Issue,
        failure: Issue | None = None,
        warning: Issue | None = None,
    ) -> Outcome:
        """The main side of a close, once its worker side is done: the final result applied
        here, then the temp scope let go."""
        problem = None
        try:
            record.ended.set()  # its idle watch ends
            self._cursors.pop(record.cursor_id, None)
            outcome = self._outcome(record, got, failure)
        finally:
            if record.ended.is_set():  # else a Ctrl-C came first, and `_drop` lets it all go
                problem = self._temps.let_go(record.temp)
        return with_issue(with_issue(outcome, warning), problem)

    def _outcome(
        self, record: _OpenCursor, got: RuntimeResult | Issue, failure: Issue | None = None
    ) -> Outcome:
        """The cursor's outcome: its final result applied (failed by `failure`, a batch main
        could not read; its effects still apply), or failed with why there is none."""
        if isinstance(got, Issue):  # no result: nothing it deferred is applied
            return Outcome(Status.FAILED, errors=(got,) if failure is None else (failure, got))
        try:
            outcome = _applied(self.context, record.ticket, got, record.worker)
        except HandlerError as exc:
            return Outcome(Status.FAILED, errors=(Issue.from_error(exc),))
        if failure is None:
            return outcome
        errors = (failure, *outcome.errors)  # its effects applied all the same
        return dataclasses.replace(outcome, status=Status.FAILED, errors=errors)

    def _let_worker_go(self, record: _OpenCursor) -> None:
        """Stop the worker and free the runtime (both harmless a second time)."""
        try:
            record.worker.stop()
        finally:
            record.ready.lock.release()

    def _drop(self, record: _OpenCursor) -> None:
        """Drop a cursor without its effects (its lock held): interrupted, or main closing."""
        if record.ended.is_set():  # its close went far enough to let go of everything itself
            return
        record.ended.set()  # its idle watch ends
        self._cursors.pop(record.cursor_id, None)
        try:
            self._let_worker_go(record)
        finally:
            logged(self._temps.let_go(record.temp))

    def _abandon(self, record: _OpenCursor) -> None:
        """Drop a cursor main left open. Its worker is killed first, so a step or the idle watch
        that waits on it ends and lets go of the cursor's lock. The wait for the lock is
        bounded: a thread that was interrupted holding it never lets it go, and closing must
        not hang, so past the bound the cursor is dropped without it."""
        try:
            record.worker.stop()
        finally:
            limit = process.JOIN_S
            with _taken(record.lock, limit) as taken:
                if not taken:
                    log.warning(
                        "abandoned cursor %s: its lock was still held after %g s; dropped "
                        "without it",
                        record.cursor_id,
                        limit,
                    )
                self._drop(record)

    def _abandon_logged(self, record: _OpenCursor) -> None:
        """`_abandon`, which never raises: what stops it is logged by type, so the others
        still go, and a Ctrl-C that abandoned it goes on."""
        try:
            self._abandon(record)
        except Exception as exc:  # a boundary: the type is logged, never its message
            log.warning("abandoned cursor %s not stopped: %s", record.cursor_id, type(exc).__name__)

    # -- the idle watch ----------------------------------------------------------------

    def _watch_idle(self, record: _OpenCursor) -> None:
        """Start the cursor's idle watch (its lock held): one thread for the open cursor."""
        record.last_request = time.monotonic()
        watch = threading.Thread(
            target=self._watch, args=(record,), name="toft-cursor-idle", daemon=True
        )
        record.watch = watch
        start_thread(watch)

    def _watch(self, record: _OpenCursor) -> None:
        """The idle watch's thread: sleep until the cursor's deadline, wake, look, and sleep
        again until the cursor idled or ended."""
        while not record.ended.wait(self._idle_left(record)):
            if self._on_idle(record):
                return

    def _idle_left(self, record: _OpenCursor) -> float:
        return max(0.0, record.last_request + self._idle_s - time.monotonic())

    def _on_idle(self, record: _OpenCursor) -> bool:
        """The watch woke at the cursor's deadline: close the worker side unless a request
        came since, keep the result, and hand the cursor to main's release queue. Whether the
        watch is done (the cursor idled or ended). Never touches a catalog, an effect or a
        run: the Dispatcher's close does that, on main's side."""
        if not record.lock.acquire(timeout=POLL_S):
            return False  # a step is in progress: it moves the deadline, look again
        try:
            if record.ended.is_set() or record.kept is not None:
                return True
            if self._idle_left(record) > 0:
                return False  # a request came since: a stale wake
            try:
                record.kept = self._close_worker(record, ask=True, bounded=True)
            except Exception as exc:  # a boundary: this thread has nobody to raise to
                record.kept = unexpected_error(record.cursor_id, record.operation, exc)
        finally:
            record.lock.release()
        self._release(record.cursor_id, self._idle_reason(record))
        return True

    def _idle_reason(self, record: _OpenCursor) -> Issue:
        """Why an idle cursor is gone, for its user's next fetch."""
        return Issue.from_error(
            HandlerError(
                ErrorCategory.NOT_FOUND,
                "CURSOR_NOT_FOUND",
                f"cursor {record.cursor_id} was closed: it got no request for {self._idle_s:g} s",
                f"See what it fetched: toft runs show {record.cursor_id}. Open a new one with "
                f"{record.operation}; to keep cursors open longer, raise the runtimes config "
                "cursor_idle_s.",
            )
        )

    def _idled(self, record: _OpenCursor) -> Issue:
        return Issue(
            "CURSOR_IDLE_CLOSED",
            f"the cursor got no request for {self._idle_s:g} s, so it was closed; what it "
            "fetched until then is complete",
            "To keep cursors open longer, raise the runtimes config cursor_idle_s.",
        )


def _take(lock: threading.Lock, limit: float | None = None) -> bool:
    """`lock`, tried between short sleeps; whether it was taken (always, unless `limit`
    seconds passed first). On Windows Ctrl-C is not felt while main waits for a lock, only as
    the wait returns: a wait that got the lock would raise with it held and nobody to let it
    go. A try does not wait, and Ctrl-C is felt in the sleep between tries, the lock not ours."""
    deadline = None if limit is None else time.monotonic() + limit
    taken = lock.acquire(blocking=False)
    while not taken and (deadline is None or time.monotonic() < deadline):
        time.sleep(POLL_S)
        taken = lock.acquire(blocking=False)
    return taken


@contextlib.contextmanager
def _taken(lock: threading.Lock, limit: float | None = None) -> Iterator[bool]:
    """`_take(lock, limit)` for a block, which lets go of it after."""
    taken = _take(lock, limit)
    try:
        yield taken
    finally:
        if taken:
            lock.release()


def _result(worker: Worker, ticket: Ticket) -> RuntimeResult | HandlerError:
    """What the job answered, or why it gave no answer."""
    try:
        return worker.run(ticket)
    except HandlerError as exc:
        return exc


def _applied(
    context: HandlerContext,
    ticket: Ticket,
    result: RuntimeResult,
    worker: Worker,
    keep: Callable[[Mapping[int, ExecutionResult]], None] | None = None,
) -> Outcome:
    """The worker's result applied here, with what went wrong around it on the channel; `keep`
    keeps what each effect gave, as main may be killed before the job's end was told."""
    progress = None if keep is None else Progress({}, keep)
    outcome = apply_result(context, ticket, result, progress)
    return dataclasses.replace(outcome, warnings=(*outcome.warnings, *worker.channel.warnings))


def installed_text(names: tuple[str, ...], limit: int = HISTORY_TEXT_MAX) -> str:
    """What was installed for a call, comma separated, at most `limit` characters (what run
    history keeps): a list too long for that ends "and N more"."""
    text = ", ".join(names)
    shown = len(names)
    while len(text) > limit and shown > 1:
        shown -= 1
        text = f"{', '.join(names[:shown])} and {len(names) - shown} more"
    if len(text) <= limit:
        return text
    return "1 feature" if len(names) == 1 else f"{len(names)} features"  # no name fits


def _ends_with_main(ticket: Ticket) -> Issue:
    return Issue(
        "JOB_ENDS_WITH_MAIN",
        f"the job {ticket.operation} ends if this kernel does: it runs in a Windows job object "
        "(a launcher's, an IDE's) that lets no process break away",
        "Keep this kernel running until the call ends; for jobs that outlive their kernel, "
        "start Jupyter or Python from a terminal, outside that launcher.",
    )


def _cancelled(ticket: Ticket, call: RuntimeCall, temp: Temp) -> Outcome:
    """JOB_CANCELLED, with what the job left in lake tables."""
    if call.ending is not None:
        call.ending.cancelled = True
    left = _left(temp)
    kept = "What it wrote to a lake table stays there. " if left else ""
    error = Issue(
        "JOB_CANCELLED",
        f"the job {ticket.operation} was cancelled while it ran (toft runs cancel)",
        f"Main wrote nothing for it. {kept}Its log: toft runs log {ticket.run_id}. Run the call "
        "again if it is still needed.",
        ErrorCategory.CONFLICT,
    )
    return Outcome(Status.FAILED, errors=(error,), warnings=left)


def _left(temp: Temp) -> tuple[Issue, ...]:
    """What a job that gave no answer left in lake tables: said on stderr, too, so the run's log has
    it."""
    left = left_in_tables(str(temp.path))
    for issue in left:
        print(f"toft: warning: {issue.code}: {issue.message}", file=sys.stderr)
    return left


def _no_process(runtime: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INTERNAL,
        "SPAWN_FAILED",
        f"storage.env_spawn gave no process for runtime {runtime}",
        f"This is a toft bug: report it. Meanwhile, fix the runtime: {doctor_hint(runtime)}.",
    )
