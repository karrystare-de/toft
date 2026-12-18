"""Running one ticket the way a runtime does, in this process.

`TicketRun` builds a worker-mode Dispatcher for the ticket's tenant (no catalogs, no files:
`TenantContext.for_runtime`). The runtime handlers of the given modules are registered as
themselves; every main-side handler is replaced by a **stand-in** with the same name and
params, which never runs the real handler:
- a call the ticket answered gets the stored report;
- a write the ticket deferred is recorded as an `Effect` (its allocated params filled with
  main's ids) and returns `{"deferred": true, **ids}` at once; each grant allows one write;
- anything else is refused (NOT_GRANTED) by the Dispatcher before it runs.

Stand-ins are not recorded in run history: main records the real calls, the questions when
it planned and the effects when it applies them. Child runs of runtime operations are kept
in a `BufferedRunStore` and sent back in the result. A ticket runs once (TICKET_USED).

No secret the call met leaves in its envelope: every text the job made in it, keys and
issue codes included (the outcome, the child runs, the effects' params), is scrubbed of
them, and of what looks like one, before it is returned (`_scrubbed`).
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, NotRequired, TypedDict

from toft.contracts import Call, Effect, ExecutionResult, Issue, RuntimeResult, Status, Ticket
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import Scrubber
from toft.core.tenant import TenantContext
from toft.dispatch.dispatcher import Dispatcher, RunStart, failed_result, unexpected_error
from toft.dispatch.grants import Grants, not_granted
from toft.dispatch.handler import Handler, HandlerContext, Outcome, Request
from toft.dispatch.module import ModuleSpec
from toft.dispatch.planner import call_of
from toft.dispatch.runlog import RunLog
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
        self, run_id: str, reason: str, *, log: RunLog | None = None, at: datetime | None = None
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


# what toft itself writes in a result or a run record, from the ticket or its own clock
_RESULT_FIELDS = frozenset({"schema_version", "run_id", "operation", "status"})
_RUN_FIELDS = ("params", "reason")  # a run record's texts the job made, with its result
_MARK = re.compile(r"<[^<>]*>")  # what a scrubbed text holds in place of a secret


def _scrubbed(envelope: RuntimeResult, scrub: Callable[[str], str]) -> RuntimeResult:
    """`envelope` with every text the job made scrubbed (`scrub`), keys included: its
    outcome, its child runs' params and results, its effects' params. A scrubbed effect no
    longer matches its grant, so main refuses it rather than receive the secret."""
    data = envelope.to_dict()
    data["outcome"] = _scrubbed_result(data["outcome"], scrub)
    data["child_runs"] = [_scrubbed_run(run, scrub) for run in data["child_runs"]]
    for effect in data["effects"]:
        effect["params"] = _scrubbed_json(effect["params"], scrub)
    return RuntimeResult.from_dict(data)


def _scrubbed_run(run: dict[str, Any], scrub: Callable[[str], str]) -> dict[str, Any]:
    out = {k: _scrubbed_json(v, scrub) if k in _RUN_FIELDS else v for k, v in run.items()}
    if run.get("result") is not None:
        out["result"] = _scrubbed_result(run["result"], scrub)
    return out


def _scrubbed_result(result: dict[str, Any], scrub: Callable[[str], str]) -> dict[str, Any]:
    """An `ExecutionResult` as JSON, scrubbed but for what toft wrote. An issue's code stays
    a code: what replaced a secret in it is `REDACTED`."""
    out = {k: v if k in _RESULT_FIELDS else _scrubbed_json(v, scrub) for k, v in result.items()}
    for key in ("warnings", "errors"):
        for issue in out.get(key) or ():
            if isinstance(issue, dict) and isinstance(issue.get("code"), str):
                issue["code"] = _code(issue["code"])
    return out


def _code(scrubbed: str) -> str:
    """An issue's code once scrubbed, still a code (main raises an error by it)."""
    return _MARK.sub("REDACTED", scrubbed)


def _scrubbed_json(value: Any, scrub: Callable[[str], str]) -> Any:
    """`value`, JSON values, with every text scrubbed, the keys of a mapping included."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, Mapping):
        return {scrub(k): _scrubbed_json(v, scrub) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_scrubbed_json(v, scrub) for v in value]
    return value


def _stamp(moment: datetime | None) -> str:
    """`moment` (now when None) as a record carries it."""
    return (moment or datetime.now(UTC)).isoformat()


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

    def __repr__(self) -> str:
        return f"TicketRun({self.ticket!r})"

    def result(self) -> RuntimeResult:
        """Run the ticket's call, close the runtime's Dispatcher, and return the envelope."""
        if self._used:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "TICKET_USED",
                f"ticket {self.ticket.ticket_id} has already run",
                "A ticket runs once: plan the call again for a new one.",
            )
        self._used = True
        dispatcher = self._dispatcher()
        try:
            res = self._run(dispatcher)
        finally:
            self._secrets = dispatcher.ticket_secrets()
            problems = dispatcher.close()
        self.value = res.value
        return self._envelope(res, problems)

    def escaped(self, exc: BaseException) -> RuntimeResult:
        """The envelope of a call that `exc` ended after `result()` raised it: a
        BaseException that is not an Exception (a plugin's KeyboardInterrupt, or its own),
        which no handler catches. It fails with UNEXPECTED_ERROR, naming its type only, and
        keeps the effects the runtime already accepted and its child runs, which main applies
        and records as usual. The worker uses it; in main, Ctrl-C stays Ctrl-C."""
        t = self.ticket
        issue = unexpected_error(t.run_id, t.operation, exc)
        failed = ExecutionResult(
            run_id=t.run_id, operation=t.operation, status=Status.FAILED, errors=(issue,)
        )
        return self._envelope(failed, ())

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
        return _scrubbed(envelope, Scrubber(self._secrets).scrub)

    # -- the runtime's Dispatcher ------------------------------------------------------

    def _dispatcher(self) -> Dispatcher:
        t = self.ticket
        tenant = TenantContext.for_runtime(t.tenant, t.environment, Path(t.temp))
        dispatcher = Dispatcher(tenant, self._configs(), self._store, grants=self._grants)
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
        handlers = tuple(h if h.runs_in == "runtime" else self._stand_in(h) for h in spec.handlers)
        # no executor and no run store inside a runtime: runtime operations run right here
        return dataclasses.replace(spec, handlers=handlers, executor=None, run_store=None)

    def _stand_in(self, real: type[Handler]) -> type[Handler]:
        attrs = {
            "__doc__": real.__doc__,
            "__module__": __name__,
            "name": real.name,
            "module": real.module,
            "params_cls": real.params_cls,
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
            return Outcome(report=to_json(grant.report))  # a copy: the job may change it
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
        used = self._grants.use(call)
        params = {**call.params, **used.ids}  # allocated params carry main's ids
        self._effects.append(Effect(Call(call.module, call.operation, params)))
        return Outcome(report={"deferred": True, **used.ids})

    def _run(self, dispatcher: Dispatcher) -> ExecutionResult:
        t = self.ticket
        try:
            cls = dispatcher.handler_for(t.operation)
            params = fields_from_json(cls.params_cls, t.params)
        except HandlerError as exc:
            return failed_result(t.operation, exc, run_id=t.run_id)
        return dispatcher.dispatch(t.operation, self._value_in, **params)
