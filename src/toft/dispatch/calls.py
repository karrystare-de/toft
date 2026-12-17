"""Main's side of a runtime call, shared by every executor (the inline one, and the runtimes
module's): the call's temp scope, its plan and its ticket.

Each call gets its own temp scope from storage (`storage.temp_create`, made for the
executor's module in the session) and gives it back when it ends (`storage.temp_discard`).
A scope that cannot be removed is a TEMP_NOT_REMOVED warning on the call: storage keeps it
for the session's sweep, and the call keeps its result.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toft.contracts import Issue, Ticket
from toft.dispatch.executor import RuntimeCall
from toft.dispatch.handler import HandlerContext, Outcome
from toft.dispatch.planner import Plan, ticket_params
from toft.dispatch.wire import fields_to_json


@dataclass(frozen=True)
class Temp:
    """A call's temp scope: its name in storage and its folder."""

    scope: str
    path: Path


def make_temp(context: HandlerContext, call: RuntimeCall) -> Temp:
    """A new temp scope for `call`, made for the executor's module (`context`) in its
    session. One storage cannot make raises storage's own hinted error."""
    request = call.request
    made = context.dispatch(
        "storage.temp_create",
        purpose=f"{request.operation} run {request.run_id}",
        session=context.dispatcher.session_id,
    ).report
    return Temp(made["scope"], Path(made["path"]))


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


def plan_call(context: HandlerContext, call: RuntimeCall, temp: Temp) -> Plan:
    """The call's plan, made as the plugin (its questions and grants carry the plugin's
    name), with the temp folder the runtime works in."""
    request = call.request
    planner = context.dispatcher.planner_for(
        context,
        call.handler.module,
        run_id=request.run_id,
        temp_scope=str(temp.path),
        dry_run=getattr(request.params, "dry_run", False) is True,
    )
    return planner.plan(call.handler, request.params)


def ticket_for(context: HandlerContext, call: RuntimeCall, plan: Plan) -> Ticket:
    """The call's single-use ticket: its params as the runtime parses them, the configs of
    the modules whose handlers run there, and everything planned."""
    request = call.request
    return plan.ticket(
        operation=request.operation,
        params=ticket_params(request.params, request.caller),
        configs=_configs(context, call, plan),
        caller=request.caller,
    )


def _configs(context: HandlerContext, call: RuntimeCall, plan: Plan) -> dict[str, Any]:
    """The configs of the modules whose handlers run in the runtime, nothing more."""
    running = {call.handler.module}
    running |= {context.dispatcher.handler_for(c.operation).module for c in plan.children}
    return {m: fields_to_json(c, "a config") for m, c in call.configs.items() if m in running}


def with_issue(outcome: Outcome, problem: Issue | None) -> Outcome:
    """`outcome` with `problem` added to its warnings, if there is one."""
    if problem is None:
        return outcome
    return dataclasses.replace(outcome, warnings=(*outcome.warnings, problem))
