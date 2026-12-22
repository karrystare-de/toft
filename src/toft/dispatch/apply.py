"""What main does with a runtime's result envelope.

`apply_result` trusts nothing in the envelope that the ticket does not allow. It refuses an
envelope for another ticket, or whose outcome is another run's (TICKET_MISMATCH). It takes
the result for the call in progress once (`Dispatcher.record_imported`: RESULT_APPLIED for a
second time, TICKET_MISMATCH in another call) and records the runtime's child runs under the
call's run first, with the runtime's times kept within the call's. Then it applies each
effect in order as a child dispatch from the effect's module, through the normal gates,
only if the ticket deferred it and the grant is still free; allocated params take the
grant's ids, whatever the envelope says.

The first effect that does not fully succeed (FAILED, or PARTIAL: applied in part) stops the
effects after it, since they may depend on it: an EFFECTS_SKIPPED warning says how many. The
call is then PARTIAL (it stays FAILED when the call failed) and gets every error and warning
of the effect that stopped it. Each effect's status is read, not its errors: a PARTIAL with
no error stops the rest too. The reports of the effects applied, a PARTIAL one included, go
in order in the report's `effects` (replacing any the handler set), and the artifacts they
touched join the call's. The files the `storage.write_file` effects wrote are the report's
`files` too, one row each (`toft.dispatch.files.download_report`), after the rows of the files
the job kept as they were (`toft.dispatch.downloads.Delivery.kept`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.contracts import Effect, ExecutionResult, Issue, RuntimeResult, Status, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.dispatcher import failed_result
from toft.dispatch.files import download_report
from toft.dispatch.grants import Grants
from toft.dispatch.handler import HandlerContext, Outcome
from toft.dispatch.planner import FOLDER_WRITE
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
    notes = context.dispatcher.record_imported(context, ticket.run_id, result.child_runs)
    warnings, errors = [*ran.warnings, *notes], list(ran.errors)
    reports: list[dict[str, Any]] = []
    written: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []  # each file's write
    artifacts = list(ran.artifacts)
    grants = Grants.from_ticket(ticket)
    status = ran.status
    for place, effect in enumerate(result.effects):
        res = _apply(context, grants, effect)
        warnings += res.warnings
        errors += res.errors
        if res.status is not Status.FAILED:  # applied, at least in part
            reports.append(dict(res.report))
            if effect.call.operation == FOLDER_WRITE:
                written.append((effect.call.params, res.report))
            artifacts += [a for a in res.artifacts if a not in artifacts]
        if res.status is Status.SUCCESS:
            continue
        status = Status.FAILED if ran.status is Status.FAILED else Status.PARTIAL
        skipped = len(result.effects) - place - 1
        if skipped:
            warnings.append(
                Issue(
                    "EFFECTS_SKIPPED",
                    f"{skipped} later effect(s) of this call were not applied",
                    "Effects apply in order and stop at the first that does not fully "
                    "succeed, since the next may depend on it: fix its errors, then run the "
                    "call again.",
                )
            )
        break
    report = dict(ran.report)
    if result.effects:
        report["effects"] = reports
    if written:
        report["files"] = [*report.get("files", ()), *download_report(written)]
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
        grant = grants.use(call)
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
