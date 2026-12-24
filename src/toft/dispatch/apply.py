"""What main does with a runtime's result envelope.

`apply_result` trusts nothing in the envelope that the ticket does not allow. It refuses an
envelope for another ticket, or whose outcome is another run's (TICKET_MISMATCH). It takes
the result for the call in progress once (`Dispatcher.record_imported`: RESULT_APPLIED for a
second time, TICKET_MISMATCH in another call) and records the runtime's child runs under the
call's run first, with the runtime's times kept within the call's. Then it applies each
effect in order as a child dispatch from the effect's module, through the normal gates,
only if the ticket deferred it and the grant is still free; allocated params take the
grant's ids, whatever the envelope says. A param that is what main planned, but scrubbed, is
taken as it was planned (`Grants.as_planned`): a name may hold a secret's letters.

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

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from toft.contracts import Effect, ExecutionResult, Issue, RuntimeResult, Status, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import texts_of
from toft.dispatch.dispatcher import failed_result
from toft.dispatch.files import download_report
from toft.dispatch.grants import Grants
from toft.dispatch.handler import HandlerContext, Outcome
from toft.dispatch.planner import FOLDER_WRITE
from toft.dispatch.scrubbing import lost_keys
from toft.dispatch.wire import fields_from_json

MOST_NAMED = 10  # how many of the files not written an error names


@dataclass(frozen=True)
class Progress:
    """How far sessions that are gone got with a result, for one that goes on with it: what
    each effect they applied gave (`applied`, by its place), which is taken as it is, never
    applied again; and `keep(place, result)`, which keeps what one more gave. With `give_up`
    no more are applied (EFFECTS_GIVEN_UP)."""

    applied: Mapping[int, ExecutionResult]
    keep: Callable[[int, ExecutionResult], None]
    give_up: bool = False


def apply_result(
    context: HandlerContext,
    ticket: Ticket,
    result: RuntimeResult,
    progress: Progress | None = None,
) -> Outcome:
    """The call's outcome in main. `context` is the executor module's context: effects are
    applied with `dispatch_for`, as the module that asked for them. `progress`: a job's that
    a session finishes, main gone."""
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
    effects = [_planned(context, grants, effect) for effect in result.effects]
    status = ran.status
    for place, effect in enumerate(effects):
        before = progress.applied.get(place) if progress else None
        if progress and progress.give_up and before is None:
            res = failed_result(effect.call.operation, _given_up(effects[place:]))
        else:
            res = _apply(context, grants, effect, before)
            if progress and before is None:
                progress.keep(place, res)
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
        skipped = len(effects) - place - 1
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
    if effects:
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


def _planned(context: HandlerContext, grants: Grants, effect: Effect) -> Effect:
    """`effect` with each param the runtime scrubbed as main planned it. Such a one holds a secret,
    which main may not know of: run history then keeps none of that text here, either."""
    call = grants.as_planned(effect)
    for name, value in call.params.items():
        sent = effect.call.params.get(name, value)
        if value != sent:
            for text in texts_of(value) | lost_keys(sent, value):
                context.mark_secret(text)
    return replace(effect, call=call)


def _given_up(effects: Sequence[Effect]) -> HandlerError:
    """EFFECTS_GIVEN_UP for the effects no session applied, naming the files they move."""
    named = [f"{e.call.params.get('scope')}:{name}" for e in effects for name in _moves(e)]
    shown = ", ".join(named[:MOST_NAMED])
    more = f" and {len(named) - MOST_NAMED} more" if len(named) > MOST_NAMED else ""
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "EFFECTS_GIVEN_UP",
        f"{len(effects)} write(s) of this job were given up, as each session that began the next "
        f"one ended before it was done" + (f". Not finished: {shown}{more}" if named else ""),
        "What was written is in the call's `files`. Run the call again for the rest: with "
        "if_exists='overwrite' if it had that, else with 'skip', which keeps what is there. If a "
        "session ends again as it finishes the job, report it as a toft bug.",
    )


def _moves(effect: Effect) -> list[str]:
    """The files `effect` moves into its scope, each by its path there."""
    params = effect.call.params
    if effect.call.operation == FOLDER_WRITE:
        return [str(params.get("path"))]
    folder = f"{params['dir']}/" if params.get("dir") else ""
    return [f"{folder}{n}" for n in params.get("names", ())] if "staged" in params else []


def _apply(
    context: HandlerContext, grants: Grants, effect: Effect, before: ExecutionResult | None = None
) -> ExecutionResult:
    """One effect's result, applied only if the ticket deferred it and the grant is not used
    yet; a refusal is a failed result naming the effect's operation. `before`: what it gave
    when a session that is gone applied it."""
    call = effect.call
    try:
        grant = grants.use(call)
        if before is not None:
            return before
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
