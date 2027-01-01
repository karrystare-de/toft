"""The cursors that calls of one Dispatcher left open (fetch_many's): who holds each, its next rows,
its close, and that its run ends once."""

from __future__ import annotations

import dataclasses
import logging
import queue
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import dataclass

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import finishes, interruptible, surrounds
from toft.dispatch._frames import Frame, caught
from toft.dispatch._results import _failed, _noted, _result, failed_result, unexpected_error
from toft.dispatch.executor import cursor_not_found
from toft.dispatch.fetch import HeldCursor
from toft.dispatch.handler import Handler, Outcome, Returns

logger = logging.getLogger("toft.dispatch")

ENDED_KEPT = 256  # why a released cursor ended is kept for this many cursors, the latest


@dataclass(frozen=True)
class _CursorRun:
    """An open cursor's run: the call that opened it, as it was framed (its run, log and
    secrets), finished when the cursor closes; `recorded` when run history holds it. `held`:
    the cursor itself, when main holds it (a source that runs in main), else the executor's."""

    operation: str
    module: str
    history_keys: tuple[str, ...]
    frame: Frame
    recorded: bool
    held: HeldCursor | None = None


class _Cursors:
    """The cursors calls left open here, by id, and the ids their owners dropped. In main
    (`in_runtime` False) each is a run, finished when the cursor closes; in a runtime each
    is the ticket's call, whose next steps run in it, and the ticket closes it. Thread-safe:
    taking a cursor out is one step, so no two closes finish one run."""

    def __init__(self, *, in_runtime: bool) -> None:
        self.in_runtime = in_runtime
        self._open: dict[str, _CursorRun] = {}
        self._lock = threading.Lock()
        # dropped by their owner, closed at the next safe point (a finalizer only queues),
        # each with why it ended when its executor gave a reason (the idle watch)
        self._released: queue.SimpleQueue[tuple[str, Issue | None]] = queue.SimpleQueue()
        self._ended: OrderedDict[str, Issue] = OrderedDict()  # why, for a later step

    def keep(self, cursor_id: str, run: _CursorRun) -> None:
        with self._lock:
            self._open[cursor_id] = run

    def get(self, cursor_id: str) -> _CursorRun | None:
        with self._lock:
            return self._open.get(cursor_id)

    def take(self, cursor_id: str) -> _CursorRun | None:
        """Take the cursor out of the open ones: only the caller that took it closes it."""
        with self._lock:
            return self._open.pop(cursor_id, None)

    def ids(self) -> list[str]:
        with self._lock:
            return list(self._open)

    def clear(self) -> list[_CursorRun]:
        """Forget every open cursor; the ones forgotten."""
        with self._lock:
            runs = list(self._open.values())
            self._open.clear()
            return runs

    def release(self, cursor_id: str, reason: Issue | None = None) -> None:
        """Queue `cursor_id` to close at the next safe point; safe in a finalizer."""
        self._released.put((cursor_id, reason))

    def released(self) -> Iterator[tuple[str, Issue | None]]:
        """The ids released since the last time, each once, with why they ended."""
        while True:
            try:
                yield self._released.get_nowait()
            except queue.Empty:
                return

    def ended(self, cursor_id: str, reason: Issue) -> None:
        """Remember why `cursor_id` ended, for a step that comes later (the latest
        ENDED_KEPT only)."""
        with self._lock:
            self._ended[cursor_id] = reason
            self._ended.move_to_end(cursor_id)
            while len(self._ended) > ENDED_KEPT:
                self._ended.popitem(last=False)

    def why_ended(self, cursor_id: str) -> Issue | None:
        with self._lock:
            return self._ended.get(cursor_id)


class Cursors:
    def close_released(self) -> None:
        """A safe point: close the cursors released since the last one, and let the executor
        give back what released values and batches held (their temp scopes, their files).
        What their closes reported is logged (codes and safe messages): nobody waits for it."""
        if (executor := self._executor) is not None:
            executor.drain()
        self._release_idle()
        for cursor_id, issue in self._close_released():
            logger.warning(
                "dropped cursor %s closed with %s: %s; see: toft runs show %s",
                cursor_id,
                issue.code,
                issue.message,
                cursor_id,
            )

    def close_cursors(self) -> list[Issue]:
        """Close every open cursor now, released ones first: their effects are applied and
        their runs finished (a session closing, before its temp scopes go). What their
        closes reported, errors and warnings. `close()` does this first."""
        if self._cursors.in_runtime:  # a runtime's cursors are its ticket's to close
            return []
        problems = [issue for _, issue in self._close_released()]
        interrupted: BaseException | None = None
        for cursor_id in self._cursors.ids():
            try:
                closed = self._close_open(cursor_id)
            except BaseException as exc:  # Ctrl-C: still close the rest, then re-raise
                interrupted = interrupted or exc
                continue
            if closed is not None:
                problems += (*closed.errors, *closed.warnings)
        if interrupted is not None:
            raise interrupted
        return problems

    @surrounds
    def serving_cursor(self, cursor_id: str) -> Iterator[None]:
        """Run the block as a step of cursor `cursor_id`, which a ticket's call left open in
        this runtime (`TicketRun`): inside that call, so what its source calls is that
        call's child, under the ticket's grants, and what it marks secret is that call's.
        CURSOR_NOT_FOUND when no call here left it open."""
        cursor = self._cursors.get(cursor_id)
        if cursor is None:
            raise cursor_not_found(cursor_id)
        with self._frames.running(cursor.module, cursor.frame), caught(cursor.frame):
            yield

    def _keep_if_open(
        self, cls: type[Handler], result: ExecutionResult, frame: Frame, *, recorded: bool
    ) -> bool:
        """Keep the frame of a call that left its cursor open: in main, its run, to finish
        when the cursor closes; in a runtime, the ticket's call, whose cursor's next steps
        run in it (`serving_cursor`). Whether main keeps the run."""
        if cls.returns is not Returns.CURSOR:
            return False
        in_runtime = self._cursors.in_runtime
        if in_runtime:
            opened = result.status is not Status.FAILED  # its value is the source's cursor
        else:
            opened = result.report.get("done") is False
        with self._lock:
            held = self._opening.pop(result.run_id, None)
        if held is not None and not opened:  # its call failed after the source opened
            held.abandon()
            held = None
        if opened:
            run = _CursorRun(cls.name, cls.module, cls.history_keys, frame, recorded, held)
            self._cursors.keep(result.run_id, run)
        return opened and not in_runtime

    def _release_idle(self) -> None:
        """Queue to close the cursors main holds that got no request for their idle time,
        each with why: closed at this safe point, as a runtime's idle cursor is."""
        now = time.monotonic()
        for cursor_id in self._cursors.ids():
            cursor = self._cursors.get(cursor_id)
            held = cursor.held if cursor is not None else None
            reason = held.idle_reason(now) if held is not None else None
            if reason is not None:
                self._cursors.release(cursor_id, reason)

    def _close_released(self) -> list[tuple[str, Issue]]:
        problems: list[tuple[str, Issue]] = []
        for cursor_id, reason in self._cursors.released():
            closed = self._close_open(cursor_id)
            if closed is not None:  # still open: not closed by its last batch, nor its owner
                problems += [(cursor_id, i) for i in (*closed.errors, *closed.warnings)]
                if reason is not None:
                    self._cursors.ended(cursor_id, reason)
        return problems

    @finishes
    def _close_open(self, cursor_id: str) -> ExecutionResult | None:
        """Close the cursor if it is still open: what its close gave, or None when it was
        not open, or was dropped as `interrupt` asks."""
        cursor = self._cursors.take(cursor_id)  # at once: no second close finishes its run
        if cursor is None:
            return None
        try:
            return self._step(cursor_id, cursor, None, close=True)
        except KeyboardInterrupt:
            if not self.interrupted.is_set():
                raise
            return None

    @finishes
    def _cursor_step(self, cursor_id: str, size: int | None, *, close: bool) -> ExecutionResult:
        step = "close_cursor" if close else "next_batch"
        # a close takes the cursor at once: no second close finishes its run
        cursor = self._cursors.take(cursor_id) if close else self._cursors.get(cursor_id)
        if cursor is None:
            why = self._cursors.why_ended(cursor_id)
            if why is not None:  # its executor ended it, and said why
                return ExecutionResult.failed(cursor_id, step, why)
            return failed_result(step, cursor_not_found(cursor_id))
        if size is not None and (type(size) is not int or size < 1):
            refused = HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"{step}: `size` must be a whole number of 1 or more",
                "Pass size=1 or more, or leave it out for the cursor's own size.",
            )
            return _failed(cursor_id, cursor.operation, refused)
        return self._step(cursor_id, cursor, size, close=close)

    def _step(
        self, cursor_id: str, cursor: _CursorRun, size: int | None, *, close: bool
    ) -> ExecutionResult:
        """One step of an open cursor, inside its run: the executor's batch, or its close. A
        close has taken the cursor out of the open ones already, so no second close
        finishes its run; Ctrl-C leaves it cancelled, its effects dropped."""
        frame = cursor.frame
        try:
            with self._frames.running(cursor.module, frame), caught(frame):
                outcome = self._executor_step(cursor_id, cursor, size, close=close)
            result = _result(cursor_id, cursor.operation, _cursor_outcome(outcome, cursor_id))
            if outcome.cursor is not None and not close:  # a batch: the cursor stays open
                return result
            # the batch closed it; a close that took it meanwhile finishes it
            if not close and self._cursors.take(cursor_id) is None:
                return result
            if not cursor.recorded:
                return result
            note = self._finished(result, cursor.history_keys, frame)
        except BaseException as exc:  # Ctrl-C, SIGTERM: the executor abandoned the cursor
            self._cursors.take(cursor_id)
            self._cancelled(cursor_id, frame, exc, recorded=cursor.recorded)
            if cursor.held is not None:  # the press may have come before the step began
                interruptible(cursor.held.abandon)()
            raise
        return _noted(result, note)

    @interruptible
    def _executor_step(
        self, cursor_id: str, cursor: _CursorRun, size: int | None, *, close: bool
    ) -> Outcome:
        """One step in the executor, or here for a cursor main holds; a failure ends the
        cursor, failed."""
        executor = self._executor
        try:
            if cursor.held is not None:
                self._refuse_interrupted()  # an executor does this itself, and lets go of its own
                return _held_step(cursor.held, size, close=close)
            if executor is None:  # only a cursor opened through it is ever open
                raise cursor_not_found(cursor_id)
            if close:
                return executor.close_cursor(cursor_id)
            return executor.next_batch(cursor_id, size)
        except HandlerError as exc:
            return Outcome(Status.FAILED, errors=(Issue.from_error(exc),))
        except Exception as exc:  # a bug in the executor: report the type only
            return Outcome(
                Status.FAILED, errors=(unexpected_error(cursor_id, cursor.operation, exc),)
            )


def _held_step(held: HeldCursor, size: int | None, *, close: bool) -> Outcome:
    """One step of a cursor main holds. A bug or Ctrl-C in it closes its source on the way
    out: the cursor ends with the step."""
    try:
        return held.close() if close else held.step(size)
    except BaseException:
        held.abandon()
        raise


def _cursor_outcome(outcome: Outcome, cursor_id: str) -> Outcome:
    """A cursor call's outcome with the cursor's id and whether it is done (closed)."""
    report = {**outcome.report, "cursor": cursor_id, "done": outcome.cursor is None}
    return dataclasses.replace(outcome, report=report)
