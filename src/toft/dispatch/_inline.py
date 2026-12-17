"""The inline executor: a runtime call through the whole ticket path, in this process.

It plans the call, builds its ticket, runs `TicketRun` here (stand-ins, grants, effects) and
applies the result, with no process and no uv. Plugin tests use it through
`toft.testing.inline_session`. The ticket and the result go through their wire format on the
way, as with a real runtime, so a report a runtime could not send fails here too. In-process
values pass straight through: no runtime holds them.

Each call gets its own temp scope from storage and gives it back when it ends
(`toft.dispatch.calls`). Unlike the runtimes module's executor it names no runtime in a
report: there is none, and a plugin's tests compare reports whole.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Sequence
from typing import Any

from toft.contracts import Issue, RuntimeResult, Status, Ticket
from toft.core.errors import HandlerError
from toft.dispatch._ticketrun import TicketRun
from toft.dispatch.apply import apply_result
from toft.dispatch.calls import Temp, discard_temp, make_temp, plan_call, ticket_for, with_issue
from toft.dispatch.executor import RuntimeCall
from toft.dispatch.handler import HandlerContext, Outcome
from toft.dispatch.module import ModuleSpec

log = logging.getLogger("toft.inline")


class InlineExecutor:
    """Runs runtime calls in this process. `context` is the executor module's context;
    `modules` are the specs the "runtime" loads (stand-ins for their main-side handlers),
    by default every module registered beside the executor's own."""

    def __init__(
        self, context: HandlerContext, modules: Sequence[ModuleSpec] | None = None
    ) -> None:
        self.context = context
        self._modules = None if modules is None else tuple(modules)

    def __repr__(self) -> str:
        return f"InlineExecutor(module={self.context.module!r})"

    def execute(self, call: RuntimeCall) -> Outcome:
        temp = make_temp(self.context, call)
        try:
            outcome = self._run(call, temp)
        except HandlerError as exc:  # failed: still give the temp scope back
            outcome = Outcome(Status.FAILED, errors=(Issue.from_error(exc),))
        except BaseException:  # a bug or Ctrl-C: a temp scope left behind is logged
            problem = discard_temp(self.context, temp)
            if problem is not None:
                log.warning("%s: %s", problem.code, problem.message)
            raise
        return with_issue(outcome, discard_temp(self.context, temp))

    def close(self) -> None:
        pass  # nothing stays open between calls

    def _run(self, call: RuntimeCall, temp: Temp) -> Outcome:
        ticket = ticket_for(self.context, call, plan_call(self.context, call, temp))
        result, value = self.send(ticket, call.request.value)
        outcome = apply_result(self.context, ticket, result)  # against main's own ticket
        return dataclasses.replace(outcome, value=value)

    def send(self, ticket: Ticket, value: Any) -> tuple[RuntimeResult, Any]:
        """Hand the ticket to the "runtime" and take its result back: each through its wire
        format, as a worker reads the ticket and main the result. The output value comes
        back as it is."""
        run = TicketRun(Ticket.from_bytes(ticket.to_bytes()), self.modules(), value)
        return RuntimeResult.from_bytes(run.result().to_bytes()), run.value

    def modules(self) -> tuple[ModuleSpec, ...]:
        """The specs the runtime loads."""
        if self._modules is not None:
            return self._modules
        own = self.context.module
        return tuple(s for s in self.context.dispatcher.modules() if s.name != own)
