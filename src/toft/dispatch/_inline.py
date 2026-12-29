"""The inline executor: a runtime call through the whole ticket path, in this process.

It plans the call, builds its ticket, runs `TicketRun` here (stand-ins, grants, effects) and
applies the result, with no process and no uv. Plugin tests use it through
`toft.testing.inline_session`. The ticket, the result and a cursor's requests and batch
messages go through their wire format on the way, as with a real runtime, so a report a
runtime could not send fails here too. In-process values pass straight through: no runtime
holds them.

Each call gets its own temp scope from storage and gives it back when it ends
(`toft.dispatch.calls`); a call that opens a cursor keeps it until the cursor closes. A
cursor's effects are applied when it closes (`close_cursor`, or the batch in which its
source runs out); `close()` only abandons what main's Dispatcher left open, its effects
dropped. Unlike the runtimes module's executor it names no runtime in a report: there is
none, and a plugin's tests compare reports whole.
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from toft.contracts import BatchMessage, BatchRequest, Issue, RuntimeResult, Status, Ticket
from toft.core.errors import HandlerError
from toft.dispatch._ticketrun import TicketRun
from toft.dispatch.apply import apply_result
from toft.dispatch.calls import (
    Temp,
    discard_temp,
    keep_progress,
    logged,
    make_temp,
    plan_call,
    ticket_for,
    with_issue,
)
from toft.dispatch.executor import RuntimeCall, cursor_not_found
from toft.dispatch.handler import HandlerContext, Outcome, Returns
from toft.dispatch.module import ModuleSpec

log = logging.getLogger("toft.inline")


@dataclass(frozen=True)
class _InlineCursor:
    """A cursor open in this process: its ticket (main's own), its run, and its temp scope,
    kept until it closes."""

    ticket: Ticket
    run: TicketRun
    temp: Temp


class InlineExecutor:
    """Runs runtime calls in this process. `context` is the executor module's context;
    `modules` are the specs the "runtime" loads (stand-ins for their main-side handlers),
    by default every module registered beside the executor's own."""

    def __init__(
        self, context: HandlerContext, modules: Sequence[ModuleSpec] | None = None
    ) -> None:
        self.context = context
        self._modules = None if modules is None else tuple(modules)
        self._cursors: dict[str, _InlineCursor] = {}

    def __repr__(self) -> str:
        return f"InlineExecutor(module={self.context.module!r})"

    def execute(self, call: RuntimeCall) -> Outcome:
        temp = make_temp(self.context, call)
        try:
            try:
                outcome = self._run(call, temp)
            except HandlerError as exc:  # failed: still give the temp scope back
                outcome = Outcome(Status.FAILED, errors=(Issue.from_error(exc),))
            keep_progress(call, temp)
        except BaseException:  # a bug or Ctrl-C: a temp scope left behind is logged
            keep_progress(call, temp)
            logged(discard_temp(self.context, temp))
            raise
        if outcome.cursor is not None:  # an open cursor keeps its temp scope
            return outcome
        return with_issue(outcome, discard_temp(self.context, temp))

    def next_batch(self, cursor_id: str, size: int | None) -> Outcome:
        return self._serve(cursor_id, BatchRequest(size=size))

    def close_cursor(self, cursor_id: str) -> Outcome:
        return self._serve(cursor_id, BatchRequest(close=True))

    def drain(self) -> None:
        """Nothing to give back: a value passes straight through, holding no scope."""

    def close(self) -> None:
        """Abandon the cursors still open: close their sources, their effects dropped (main's
        Dispatcher closes its cursors before this). It is closed by now, so their temp
        scopes are left to the session's closing sweep."""
        for cursor_id in list(self._cursors):
            self._abandon(cursor_id, discard=False)

    def _run(self, call: RuntimeCall, temp: Temp) -> Outcome:
        ticket = ticket_for(self.context, call, plan_call(self.context, call, temp))
        if call.handler.returns is Returns.CURSOR:
            return self._open(ticket, call.request.value, temp)
        result, value = self.send(ticket, call.request.value)
        outcome = apply_result(self.context, ticket, result)  # against main's own ticket
        return dataclasses.replace(outcome, value=value)

    def send(self, ticket: Ticket, value: Any) -> tuple[RuntimeResult, Any]:
        """Hand the ticket to the "runtime" and take its result back: each through its wire
        format, as a worker reads the ticket and main the result. The output value comes
        back as it is."""
        run = self.ticket_run(ticket, value)
        with self._redacting(run):
            result = run.result()
        return RuntimeResult.from_bytes(result.to_bytes()), run.value

    def ticket_run(self, ticket: Ticket, value: Any) -> TicketRun:
        """The "runtime's" side of one ticket main planned, which it reads through its wire
        format as a worker does. A test may override it to see each ticket."""
        return TicketRun(Ticket.from_bytes(ticket.to_bytes()), self.modules(), value)

    def modules(self) -> tuple[ModuleSpec, ...]:
        """The specs the runtime loads."""
        if self._modules is not None:
            return self._modules
        own = self.context.module
        return tuple(s for s in self.context.dispatcher.modules() if s.name != own)

    # -- cursors -----------------------------------------------------------------------

    def _open(self, ticket: Ticket, value: Any, temp: Temp) -> Outcome:
        """Run a cursor's call up to its first batch; keep it open unless that was all."""
        run = self.ticket_run(ticket, value)
        with self._redacting(run):
            message = _message(run.batch())
        first = run.value
        if message.done:
            return dataclasses.replace(self._finish(ticket, run), value=first)
        self._cursors[ticket.run_id] = _InlineCursor(ticket, run, temp)
        return Outcome(report=message.report, value=first, cursor=ticket.run_id)

    def _serve(self, cursor_id: str, request: BatchRequest) -> Outcome:
        """One request to an open cursor, read as a worker reads it."""
        cursor = self._cursors.get(cursor_id)
        if cursor is None:
            raise cursor_not_found(cursor_id)
        request = BatchRequest.from_bytes(request.to_bytes())
        if self.context.dispatcher.interrupted.is_set():
            self._abandon(cursor_id, discard=True)
            raise KeyboardInterrupt
        if request.close:
            return self._close(cursor_id)
        try:
            with self._redacting(cursor.run):
                message = _message(cursor.run.batch(request.size))
        except BaseException:  # Ctrl-C or a bug: the cursor is abandoned, its effects too
            self._abandon(cursor_id, discard=True)
            raise
        batch = cursor.run.value
        if not message.done:
            return Outcome(value=batch, cursor=cursor_id)
        return dataclasses.replace(self._close(cursor_id), value=batch)

    def _close(self, cursor_id: str) -> Outcome:
        cursor = self._cursors.pop(cursor_id, None)
        if cursor is None:  # closed meanwhile (it ran out, or another close took it)
            raise cursor_not_found(cursor_id)
        try:
            outcome = self._finish(cursor.ticket, cursor.run)
        finally:
            problem = discard_temp(self.context, cursor.temp)
        return with_issue(outcome, problem)

    def _finish(self, ticket: Ticket, run: TicketRun) -> Outcome:
        """Close the cursor in its "runtime" and apply its final envelope here."""
        try:
            with self._redacting(run):
                closed = run.close()
            result = RuntimeResult.from_bytes(closed.to_bytes())
            return apply_result(self.context, ticket, result)
        except HandlerError as exc:
            return Outcome(Status.FAILED, errors=(Issue.from_error(exc),))

    def _abandon(self, cursor_id: str, *, discard: bool) -> None:
        """Close a cursor without applying its effects (interrupted, or main is gone)."""
        cursor = self._cursors.pop(cursor_id, None)
        if cursor is None:
            return
        try:
            cursor.run.close()
        except Exception as exc:  # a boundary: closing is best effort here, its type is logged
            log.warning("abandoned cursor %s not closed: %s", cursor_id, type(exc).__name__)
        if discard:
            logged(discard_temp(self.context, cursor.temp))

    @contextlib.contextmanager
    def _redacting(self, run: TicketRun) -> Iterator[None]:
        """Run a step of `run`, then mark for main's log of the call what the "runtime"
        marked secret meanwhile: here both write to one stderr, which main's log holds. A
        real runtime keeps its own log, and its secrets."""
        try:
            yield
        finally:
            for value in run.marked:
                self.context.mark_secret(value)


def _message(message: BatchMessage) -> BatchMessage:
    """A batch message as main reads it (through its wire format)."""
    return BatchMessage.from_bytes(message.to_bytes())
