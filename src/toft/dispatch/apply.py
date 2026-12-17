"""What main does with a runtime's result envelope.

`apply_result` trusts nothing in the envelope that the ticket does not allow. It refuses an
envelope for another ticket, or whose outcome is another run's (TICKET_MISMATCH). It applies
each effect in order as a child dispatch from the effect's module, through the normal gates,
only if the ticket deferred it and the grant is still free; allocated params take the
grant's ids, whatever the envelope says. The first effect that fails makes the call PARTIAL
(it stays FAILED when the call failed) with that effect's error; the effects after it are
not applied, since they may depend on it, and an EFFECTS_SKIPPED warning says how many. An
effect applied in part (PARTIAL) makes the call PARTIAL with its errors, and the next one
still runs. The
applied effects' reports go, in order, in the report's `effects` (replacing any the handler
set), and the artifacts they touched join the call's. Then it records the runtime's child
runs under the call's run (`Dispatcher.record_imported`).
"""

from __future__ import annotations

from typing import Any

from toft.contracts import Effect, ExecutionResult, Issue, RuntimeResult, Status, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.dispatcher import failed_result
from toft.dispatch.grants import Grants
from toft.dispatch.handler import HandlerContext, Outcome
from toft.dispatch.wire import fields_from_json


def apply_result(context: HandlerContext, ticket: Ticket, result: RuntimeResult) -> Outcome:
    """The call's outcome in main. `context` is the executor module's context: effects are
    applied with `dispatch_for`, as the module that asked for them."""
    ran = result.outcome
    if result.ticket_id != ticket.ticket_id or (ran.run_id, ran.operation) != (
        ticket.run_id,
        ticket.operation,
    ):
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "TICKET_MISMATCH",
            f"a runtime result for another call arrived for ticket {ticket.ticket_id} "
            f"({ticket.operation})",
            "Main accepts one result per ticket, for that ticket's own call, and applies "
            "nothing from another. Run the call again; if it repeats, the runtime is not "
            "running toft's worker as it should.",
        )
    warnings, errors = list(ran.warnings), list(ran.errors)
    reports: list[dict[str, Any]] = []
    artifacts = list(ran.artifacts)
    grants = Grants.from_ticket(ticket)
    failed: Issue | None = None
    for effect in result.effects:
        res = _apply(context, grants, effect)
        if not res.ok:
            failed = res.errors[0]
            break
        reports.append(dict(res.report))
        warnings += res.warnings
        errors += res.errors  # an effect applied in part: what it could not do
        artifacts += [a for a in res.artifacts if a not in artifacts]
    status = ran.status
    if status is Status.SUCCESS and len(errors) > len(ran.errors):
        status = Status.PARTIAL
    if failed is not None:
        errors.append(failed)
        status = Status.FAILED if ran.status is Status.FAILED else Status.PARTIAL
        skipped = len(result.effects) - len(reports) - 1
        if skipped:
            warnings.append(
                Issue(
                    "EFFECTS_SKIPPED",
                    f"{skipped} later effect(s) of this call were not applied",
                    "Effects apply in order and stop at the first that fails: fix its error, "
                    "then run the call again.",
                )
            )
    warnings += context.dispatcher.record_imported(context, result.child_runs)
    report = dict(ran.report)
    if result.effects:
        report["effects"] = reports
    return Outcome(
        status=status,
        report=report,
        warnings=tuple(warnings),
        errors=tuple(errors),
        metrics=ran.metrics,
        classification=ran.classification,
        artifacts=tuple(artifacts),
    )


def _apply(context: HandlerContext, grants: Grants, effect: Effect) -> ExecutionResult:
    """One effect's result, applied only if the ticket deferred it and the grant is not used
    yet; a refusal is a failed result naming the effect's operation."""
    call = effect.call
    try:
        grant = grants.use(call.module, call.operation, call.params)
        if effect.value_file is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "VALUE_NOT_DEFERRABLE",
                f"the {call.operation} effect carries a value file, which main does not apply",
                "Write the data into the call's temp folder and pass its path as `staged` "
                "(or `from_file`).",
            )
        cls = context.dispatcher.handler_for(call.operation)
        params = fields_from_json(cls.params_cls, {**call.params, **grant.ids})
    except HandlerError as exc:  # refused before it ran: nothing recorded
        return failed_result(call.operation, exc)
    return context.dispatch_for(call.module, call.operation, check=False, **params)
