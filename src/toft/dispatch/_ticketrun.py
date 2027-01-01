"""Running one ticket the way a runtime does, in this process.

`TicketRun` builds a worker-mode Dispatcher for the ticket's tenant (no catalogs, no files:
`TenantContext.for_runtime`). The runtime handlers of the given modules are registered as
themselves, and so are main-side ones marked `child_in_runtime` (ADR 0004), which run here
only as planned children, and the ticket's own call when it is one of main's that turned out
to be a job (`may_be_job`). Every other main-side handler is replaced by a **stand-in** with
the same name and params, which never runs the real handler:
- a call the ticket answered gets the stored report;
- a write the ticket deferred is recorded as an `Effect` (its allocated params filled with
  main's ids) and returns `{"deferred": true, **ids}` at once; each grant allows one write;
- anything else is refused (NOT_GRANTED) by the Dispatcher before it runs.

Stand-ins are not recorded in run history: main records the real calls, the questions when
it planned and the effects when it applies them. Child runs of runtime operations are kept
in a `BufferedRunStore` and sent back in the result. A ticket runs once (TICKET_USED).

A plain call runs with `result()`. A call that opens a cursor (fetch_many) is served with
`batch(size)`, whose first call runs it up to its first batch, and `close()`, which cancels
the source and returns the final envelope. Either way the runtime's Dispatcher stays open
only as long as the call or the cursor does. A source that fails in a later batch, or asks
there for a call the ticket did not grant, ends the cursor FAILED; the effects deferred
until then still go back.

No secret the call met leaves in its envelope: every text the job made in it, keys and
issue codes included (the outcome, the child runs, the effects' params), is scrubbed of
them, and of what looks like one, before it is returned (`_scrubbed`).
"""

from __future__ import annotations

import dataclasses
import inspect
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, NotRequired, TypedDict

from toft.contracts import (
    BatchMessage,
    Call,
    Effect,
    ExecutionResult,
    Issue,
    RuntimeResult,
    Status,
    Ticket,
)
from toft.core import ages
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import Scrubber
from toft.core.tenant import TenantContext
from toft.dispatch.dispatcher import Dispatcher, RunStart, failed_result, unexpected_error
from toft.dispatch.fetch import SourceCursor
from toft.dispatch.grants import Grants, not_granted, runs_as_job, runs_here
from toft.dispatch.handler import Handler, HandlerContext, Outcome, Request, Returns
from toft.dispatch.jobs import job_stopped
from toft.dispatch.loaded import load_ahead
from toft.dispatch.module import ModuleSpec
from toft.dispatch.planner import call_of
from toft.dispatch.runlog import RunLog
from toft.dispatch.scrubbing import Scrub, scrubbed_after, scrubbed_params, scrubbed_result
from toft.dispatch.values import answered_path
from toft.dispatch.wire import fields_from_json, to_json


class StandIn(Handler):
    """Base of the stand-ins: answers a main-side operation inside a runtime from the ticket."""

    runs_in = "main"
    recorded = False  # main records the real call: the question when planning, or the effect
    answer: ClassVar[Callable[[HandlerContext, Request], Outcome]]

    def on_handle(self, request: Request) -> Outcome:
        return type(self).answer(self.context, request)


class RunRecord(TypedDict):
    """One run a runtime sends back in its result's `child_runs` (`BufferedRunStore`)."""

    run_id: str
    operation: str
    module: str
    safety_tier: str
    caller: str | None
    parent_run_id: str | None
    params: dict[str, Any]  # sanitized, as JSON values
    status: str  # running, then a result's status or cancelled
    result: dict[str, Any] | None  # the ExecutionResult as JSON, once it finished
    reason: NotRequired[str]  # why it was cancelled
    started_at: str  # ISO 8601 with the zone, by the runtime's clock
    finished_at: str | None


class BufferedRunStore:
    """Run history inside a runtime: kept in memory and sent back in the result, where main
    records it under the call's run (`Dispatcher.record_imported`).

    One record per run: the `RunStart` fields a runtime knows (params already sanitized),
    `status` and `result`, the ExecutionResult as run history keeps it (the handler's
    `history_keys` only, issues redacted), and when it started and ended by the runtime's
    clock (`started_at`, `finished_at`: ISO 8601 with the zone), which main keeps within the
    call's own times. The tenant, level and session are main's, so main fills them. It keeps
    no log: main's capture of the call holds what the job wrote."""

    max_log_bytes = 0

    def __init__(self) -> None:
        self._runs: dict[str, RunRecord] = {}

    def started(self, run: RunStart) -> None:
        self._runs[run.run_id] = RunRecord(
            run_id=run.run_id,
            operation=run.operation,
            module=run.module,
            safety_tier=run.safety_tier,
            caller=run.caller,
            parent_run_id=run.parent_run_id,
            params=to_json(run.params, f"the params of {run.operation}"),
            status="running",
            result=None,
            started_at=_stamp(run.started_at),
            finished_at=None,
        )

    def finished(
        self, result: ExecutionResult, *, log: RunLog | None = None, at: datetime | None = None
    ) -> None:
        record = self._runs[result.run_id]
        record["status"] = result.status.value
        record["result"] = to_json(result.to_dict(), f"the result of {result.operation}")
        record["finished_at"] = _stamp(at)

    def cancelled(
        self,
        run_id: str,
        reason: str,
        *,
        log: RunLog | None = None,
        at: datetime | None = None,
        report: Mapping[str, Any] | None = None,
        warnings: Sequence[Issue] = (),
    ) -> None:
        record = self._runs[run_id]
        record["status"] = "cancelled"
        record["reason"] = reason
        record["finished_at"] = _stamp(at)

    def records(self) -> tuple[RunRecord, ...]:
        return tuple(RunRecord(**r) for r in self._runs.values())  # copies


def _texts(value: Any) -> list[str]:
    """Every text in a JSON value (an answer's report)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [t for v in value.values() for t in _texts(v)]
    if isinstance(value, list | tuple):
        return [t for v in value for t in _texts(v)]
    return []


def _scrubbed(
    envelope: RuntimeResult,
    scrubber: Scrubber,
    names: Sequence[str],
    grants: Grants,
) -> RuntimeResult:
    """`envelope` with every text the job made scrubbed, keys included: its outcome but
    for the names in its report (`names`), its child runs' results, and what stands in their params
    and its effects' (a param's own name is toft's, `scrubbed_params`).
    What main planned of an effect it takes from its own grant (`Effect.grant`), so a name with a
    secret's letters is not lost, and of a file's path and place its own words stay
    (`Grants.own_words`). What the job named itself, scrubbed of anything, main refuses rather than
    receive the secret."""
    data, scrub = envelope.to_dict(), scrubber.scrub
    data["outcome"] = scrubbed_result(data["outcome"], scrub, names)
    data["child_runs"] = [_scrubbed_run(run, scrub) for run in data["child_runs"]]
    for sent, effect in zip(envelope.effects, data["effects"], strict=True):
        own = {
            name: scrubbed_after(effect["params"][name], words, scrubber)
            for name, words in grants.own_words(sent).items()
        }
        effect["params"] = {**scrubbed_params(effect["params"], scrub), **own}
    return RuntimeResult.from_dict(data)


def _scrubbed_run(run: dict[str, Any], scrub: Scrub) -> dict[str, Any]:
    out = {**run, "params": scrubbed_params(run["params"], scrub)}
    if "reason" in run:
        out["reason"] = scrub(run["reason"])
    if run.get("result") is not None:
        out["result"] = scrubbed_result(run["result"], scrub)
    return out


def _stamp(moment: datetime | None) -> str:
    """`moment` (now when None) as a record carries it."""
    return (moment or ages.now()).isoformat()


class TicketRun:
    """One single-use ticket, run in this process with only what it grants. `modules` are
    the specs the runtime loads; `value` is the call's in-process input."""

    def __init__(self, ticket: Ticket, modules: Sequence[ModuleSpec], value: Any = None) -> None:
        self.ticket = ticket
        self.value: Any = None  # the call's in-process output, once `result()` ran
        self._value_in = value
        self._modules = tuple(modules)
        self._grants = Grants.from_ticket(ticket)
        self._store = BufferedRunStore()
        self._effects: list[Effect] = []
        self._secrets: frozenset[str] = frozenset()  # what the call met, once it ran
        self._used = False
        # a cursor's state between batches: the open Dispatcher, the opening call's result,
        # its source, a failure while reading it, and the final envelope once closed
        self._worker: Dispatcher | None = None
        self._opened: ExecutionResult | None = None
        self._cursor: SourceCursor | None = None
        self._failure: Issue | None = None
        self._final: RuntimeResult | None = None
        self._ran: Dispatcher | None = None  # the runtime's Dispatcher, once it is made

    def __repr__(self) -> str:
        return f"TicketRun({self.ticket!r})"

    @property
    def marked(self) -> frozenset[str]:
        """What the call marked secret in the runtime so far. Only to redact a log of the
        call: main's, for an executor that runs the runtime in main's process (the inline
        one), or a job's, which its worker scrubs: never part of what the runtime sends
        back."""
        return self._ran.ticket_secrets() if self._ran is not None else frozenset()

    @property
    def opens_cursor(self) -> bool:
        """Whether the ticket's call opens a cursor here: a runtime operation that returns
        one (fetch_many). Serve it with `batch()` and `close()`, any other with `result()`."""
        return any(
            h.name == self.ticket.operation
            and h.runs_in == "runtime"
            and h.returns is Returns.CURSOR
            for spec in self._modules
            for h in spec.handlers
        )

    def result(self) -> RuntimeResult:
        """Run the ticket's call, close the runtime's Dispatcher, and return the envelope."""
        self._use()
        dispatcher = self._dispatcher()
        try:
            res = self._run(dispatcher, cursor=False)
        finally:
            self._secrets = dispatcher.ticket_secrets()
            problems = dispatcher.close()
        self.value = res.value
        return self._envelope(res, problems)

    # -- a cursor ----------------------------------------------------------------------

    def batch(self, size: int | None = None) -> BatchMessage:
        """The cursor's next batch, up to `size` rows (default: the call's own size), in
        `value`. The first call runs the ticket's call (fetch_many) up to its first batch,
        of the call's own size. Once `done`, it serves empty batches with the columns: call
        `close()`."""
        if self._opened is None:
            return self._open()
        if self._final is not None:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "BATCH_AFTER_CLOSE",
                f"the cursor of ticket {self.ticket.ticket_id} is closed",
                "A closed cursor serves no more batches; open a new one with <module>.fetch_many.",
            )
        cursor, worker = self._cursor, self._worker
        if cursor is None or worker is None or cursor.done or self._failure is not None:
            self.value = cursor.empty() if cursor is not None else None
            return BatchMessage(0, None, True)
        try:
            with worker.serving_cursor(self.ticket.run_id):
                table = cursor.take(size)
        except HandlerError as exc:  # the source failed: the cursor is done, the call FAILED
            self._failure = Issue.from_error(exc)
        except Exception as exc:  # a bug in the module: its type only
            self._failure = unexpected_error(self.ticket.run_id, self.ticket.operation, exc)
        if self._failure is not None:
            self.value = cursor.empty()
            return BatchMessage(0, None, True)
        self.value = table
        return BatchMessage(table.num_rows, None, cursor.done)

    def close(self) -> RuntimeResult:
        """Close the cursor: cancel its source if rows are left, close the runtime's
        Dispatcher, and return the final envelope (effects, child runs, and the cursor's
        `rows` and `batches`). A second call returns the same envelope. What escapes the
        source's cleanup or a handler's shutdown and is not an Exception (Ctrl-C, sys.exit)
        fails it with UNEXPECTED_ERROR, naming its type only, and is raised once the envelope
        is made: the cursor is closed all the same, and in main Ctrl-C stays Ctrl-C."""
        if self._final is not None:
            return self._final
        opened, dispatcher = self._opened, self._worker
        if opened is None or dispatcher is None:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "CURSOR_NOT_OPEN",
                f"ticket {self.ticket.ticket_id} has no open cursor to close",
                "Call batch() first: it runs the call and opens the cursor.",
            )
        outcome, escaped = self._closed(opened, dispatcher)  # it keeps what escapes, never raises
        self._secrets = dispatcher.ticket_secrets()  # the envelope is scrubbed of them
        try:
            problems = dispatcher.close()
        except BaseException as exc:  # a handler's shutdown escaped; the others are shut down
            t, problems, escaped = self.ticket, [], escaped or exc
            issue = unexpected_error(t.run_id, t.operation, exc)
            outcome = dataclasses.replace(
                outcome, status=Status.FAILED, errors=(*outcome.errors, issue)
            )
        self.value = None
        self._final = self._envelope(outcome, problems)
        if escaped is not None:
            raise escaped
        return self._final

    def _closed(
        self, opened: ExecutionResult, dispatcher: Dispatcher
    ) -> tuple[ExecutionResult, BaseException | None]:
        """The cursor's final result: its source closed, its report and metrics added to the
        opening call's, a failure while reading or closing it kept. With it, what escaped
        the source's cleanup that is not an Exception, for `close()` to raise."""
        report, metrics = dict(opened.report), dict(opened.metrics)
        warnings = list(opened.warnings)
        cursor, escaped = self._cursor, None
        try:
            if cursor is not None:
                metrics.update(rows=cursor.rows, batches=cursor.batches)  # if its close fails
                with dispatcher.serving_cursor(self.ticket.run_id):
                    final = cursor.close()
                report.update(final.report)
                metrics.update(final.metrics)
                warnings += final.warnings
        except HandlerError as exc:  # its report failed: still send the effects back
            self._failure = self._failure or Issue.from_error(exc)
        except Exception as exc:  # a bug in the module: its type only
            self._failure = self._failure or unexpected_error(
                self.ticket.run_id, self.ticket.operation, exc
            )
        except BaseException as exc:  # Ctrl-C or sys.exit in its cleanup: raised once closed
            escaped = exc
            self._failure = self._failure or unexpected_error(
                self.ticket.run_id, self.ticket.operation, exc
            )
        failure = self._failure
        outcome = dataclasses.replace(
            opened,
            status=Status.FAILED if failure else opened.status,
            report=report,
            metrics=metrics,
            warnings=tuple(warnings),
            errors=(*opened.errors, *((failure,) if failure else ())),
            value=None,
        )
        return outcome, escaped

    def _open(self) -> BatchMessage:
        self._use()
        dispatcher = self._dispatcher()
        try:
            res = self._run(dispatcher, cursor=True)
        except BaseException:
            self._secrets = dispatcher.ticket_secrets()  # `escaped()` scrubs its envelope
            dispatcher.close()
            raise
        self._worker, self._opened = dispatcher, res
        if isinstance(res.value, SourceCursor):
            self._cursor = res.value
            self.value = res.value.first
            self._secrets = dispatcher.ticket_secrets()  # its report is scrubbed of them
            report = self._envelope(res, ()).outcome.report
            return BatchMessage(self.value.num_rows, None, res.value.done, report)
        self.value = None  # it failed before the source opened
        return BatchMessage(0, None, True)

    def _use(self) -> None:
        if self._used:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "TICKET_USED",
                f"ticket {self.ticket.ticket_id} has already run",
                "A ticket runs once: plan the call again for a new one.",
            )
        self._used = True

    def escaped(self, exc: BaseException) -> RuntimeResult:
        """The envelope of a call that `exc` ended after `result()`, or a cursor's first
        `batch()`, raised it: a BaseException that is not an Exception (a plugin's
        KeyboardInterrupt, or its own), which no handler catches. It fails with
        UNEXPECTED_ERROR, naming its type only, and keeps the effects the runtime already
        accepted and its child runs, which main applies and records as usual. The worker uses
        it; in main, Ctrl-C stays Ctrl-C."""
        t = self.ticket
        issue = unexpected_error(t.run_id, t.operation, exc)
        return self._envelope(ExecutionResult.failed(t.run_id, t.operation, issue), ())

    def stopped(self) -> RuntimeResult:
        """The envelope of a job that was told to stop, and stopped before its end (JOB_STOPPED).
        Main applies nothing of it."""
        t = self.ticket
        issue = Issue.from_error(job_stopped(t.operation))
        return self._envelope(ExecutionResult.failed(t.run_id, t.operation, issue), ())

    def _envelope(self, res: ExecutionResult, problems: Sequence[Issue]) -> RuntimeResult:
        """The result main gets. An outcome JSON cannot carry (a date or a Decimal in the
        report) fails the call with NOT_JSON, but the effects the runtime already accepted
        and its child runs still go back: main applies and records them as usual."""
        operation = self.ticket.operation
        warnings = (*res.warnings, *problems)
        try:
            outcome = dataclasses.replace(
                res,
                report=to_json(res.report, f"the report of {operation}"),
                metrics=to_json(res.metrics, f"the metrics of {operation}"),
                warnings=warnings,
                value=None,
            )
        except HandlerError as exc:  # NOT_JSON: the type is named, never the value
            outcome = dataclasses.replace(
                res,
                status=Status.FAILED,
                report={},
                metrics={},
                warnings=warnings,
                errors=(*res.errors, Issue.from_error(exc)),
                value=None,
            )
        envelope = RuntimeResult(
            ticket_id=self.ticket.ticket_id,
            outcome=outcome,
            child_runs=self._store.records(),
            effects=tuple(self._effects),
        )
        own = (h for spec in self._modules for h in spec.handlers if h.name == operation)
        names = next((h.result_names for h in own), ())
        return _scrubbed(envelope, Scrubber(self._secrets), names, self._grants)

    # -- the runtime's Dispatcher ------------------------------------------------------

    def _dispatcher(self) -> Dispatcher:
        t = self.ticket
        here = {op.split(".")[0] for op in (t.operation, *(c.operation for c in t.children))}
        load_ahead(name for s in self._modules if s.name in here for name in s.loads)
        tenant = TenantContext.for_runtime(t.tenant, t.environment, Path(t.temp))
        dispatcher = self._ran = Dispatcher(
            tenant, self._configs(), self._store, grants=self._grants
        )
        try:
            for spec in self._modules:
                dispatcher.register(self._worker_spec(spec))
        except BaseException:
            dispatcher.close()
            raise
        return dispatcher

    def _configs(self) -> dict[str, ModuleConfig]:
        """The configs the ticket carries, of the modules this runtime loads."""
        sent = self.ticket.configs
        return {
            s.name: s.config_cls.from_dict(fields_from_json(s.config_cls, sent[s.name]))
            for s in self._modules
            if s.name in sent
        }

    def _worker_spec(self, spec: ModuleSpec) -> ModuleSpec:
        def real(h: type[Handler]) -> bool:
            return runs_here(h) or (h.name == self.ticket.operation and runs_as_job(h))

        handlers = tuple(h if real(h) else self._stand_in(h) for h in spec.handlers)
        # no executor and no run store inside a runtime: runtime operations run right here, and the
        # global view is never asked from there
        return dataclasses.replace(
            spec, handlers=handlers, executor=None, run_store=None, tally=None
        )

    def _stand_in(self, real: type[Handler]) -> type[Handler]:
        attrs = {
            "__doc__": real.__doc__,
            "__module__": __name__,
            "name": real.name,
            "module": real.module,
            "params_cls": inspect.getattr_static(real, "params_cls"),  # late ones stay unread
            "safety_tier": real.safety_tier,
            "hidden": real.hidden,
            "child_only": real.child_only,
            "needs_tenant": real.needs_tenant,
            "answer": staticmethod(self._answer),
        }
        return type(f"{real.__name__}StandIn", (StandIn,), attrs)

    def _answer(self, context: HandlerContext, request: Request) -> Outcome:
        caller = request.caller
        if caller is None:  # the Dispatcher refuses this first; never answer a top-level call
            raise not_granted(self._grants.module, request.operation)
        call = call_of(caller, request.operation, request.params)
        kind, grant = self._grants.find(call)
        if kind == "answer":
            if grant.secret:  # each of its texts is redacted from every result sent back
                for text in _texts(grant.report):
                    context.mark_secret(text)
            report = to_json(grant.report)  # a copy: the job may change it
            path = None if grant.path is None else answered_path(grant.path)
            return Outcome(report=report, value=path)
        if kind != "deferred":
            raise not_granted(caller, request.operation)
        if request.value is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "VALUE_NOT_DEFERRABLE",
                f"{request.operation} was deferred with an in-process value, which main "
                "cannot receive",
                "Write the data into the call's temp folder (context.tenant.temp) and pass "
                "its path as `staged` (or `from_file`) instead of a value.",
            )
        place, used = self._grants.take(call)
        params = {**call.params, **used.ids}  # allocated params carry main's ids
        asked = Call(call.module, call.operation, params)
        again = {"again": True} if asked in [e.call for e in self._effects] else {}
        self._effects.append(Effect(asked, grant=place))
        return Outcome(report={"deferred": True, **again, **used.ids})

    def _run(self, dispatcher: Dispatcher, *, cursor: bool) -> ExecutionResult:
        t = self.ticket
        try:
            cls = dispatcher.handler_for(t.operation)
            if self.opens_cursor != cursor:  # a cursor is served in batches, anything else once
                raise HandlerError(
                    ErrorCategory.INTERNAL,
                    "CURSOR_MISMATCH",
                    f"{t.operation} {'opens no' if cursor else 'opens a'} cursor",
                    "Serve a cursor's ticket with batch() and close(), any other with result().",
                )
            params = fields_from_json(cls.params_cls, t.params)
        except HandlerError as exc:
            return failed_result(t.operation, exc, run_id=t.run_id)
        return dispatcher.dispatch(t.operation, self._value_in, **params)
