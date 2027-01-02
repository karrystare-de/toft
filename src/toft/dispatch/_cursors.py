"""The cursors that calls of one Dispatcher left open (fetch_many's): who holds each, its next rows,
its close, and that its run ends once."""

from __future__ import annotations

import dataclasses
import logging
import queue
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import finishes, interruptible, surrounds
from toft.dispatch._frames import Frame, Frames, caught
from toft.dispatch._history import History
from toft.dispatch._results import failed_result, noted, result_of, unexpected_error
from toft.dispatch.executor import Executor, cursor_not_found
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
    frame: Frame
    recorded: bool
    held: HeldCursor | None = None


class Cursors:
    """The cursors calls left open here, by id, and the ids their owners dropped. In main
    (`in_runtime` False) each is a run, finished when the cursor closes; in a runtime each
    is the ticket's call, whose next steps run in it, and the ticket closes it. Thread-safe:
    taking a cursor out is one step, so no two closes finish one run.

    Who serves a cursor nobody else has to know: main, for a source that runs in it
    (`HeldCursor`), or the executor, which `executor` gives once there is one. `history` and
    `frames`: the Dispatcher's own. `interrupted`: set from any thread, it ends the step that
    waits, and each later one (`Dispatcher.interrupt`).

    `lock`: an RLock of their own, for the tables here. The Dispatcher's is held while a handler
    starts, and a session asks both of its Dispatchers for a cursor: a slow start at personal would
    hold up each batch of the tenant's. Who has the Dispatcher's may take this one, never the
    other way round, so no two threads wait for each other: with this one held, nothing but a look
    at a table is done. An RLock, as Python may run a `__del__` in the middle of a look, which may
    look too. `release` takes none."""

    def __init__(
        self,
        *,
        history: History,
        frames: Frames,
        executor: Callable[[], Executor | None],
        interrupted: threading.Event,
        lock: AbstractContextManager[object],
        in_runtime: bool,
    ) -> None:
        self._history = history
        self._frames = frames
        self._executor = executor
        self._interrupted = interrupted
        self._in_runtime = in_runtime
        self._open: dict[str, _CursorRun] = {}
        # one that main holds, from its opening call until its run keeps it (`keep_if_open`)
        self._opening: dict[str, HeldCursor] = {}
        self._lock = lock
        # dropped by their owner, closed at the next safe point (a finalizer only queues),
        # each with why it ended when its executor gave a reason (the idle watch)
        self._released: queue.SimpleQueue[tuple[str, Issue | None]] = queue.SimpleQueue()
        self._ended: OrderedDict[str, Issue] = OrderedDict()  # why, for a later step

    def has(self, cursor_id: str) -> bool:
        """Whether cursor `cursor_id` is open here."""
        return self._get(cursor_id) is not None

    def _get(self, cursor_id: str) -> _CursorRun | None:
        with self._lock:
            return self._open.get(cursor_id)

    def _take(self, cursor_id: str) -> _CursorRun | None:
        """Take the cursor out of the open ones: only the caller that took it closes it."""
        with self._lock:
            return self._open.pop(cursor_id, None)

    def _ids(self) -> list[str]:
        with self._lock:
            return list(self._open)

    def release(self, cursor_id: str, reason: Issue | None = None) -> None:
        """Queue `cursor_id` to close at the next safe point, with why it ended when its executor
        says. Nothing else, and no lock: the garbage collector may call it in the middle of
        anything, of what holds the lock too."""
        self._released.put((cursor_id, reason))

    def _drained(self) -> Iterator[tuple[str, Issue | None]]:
        """The ids released since the last time, each once, with why they ended."""
        while True:
            try:
                yield self._released.get_nowait()
            except queue.Empty:
                return

    def _remember(self, cursor_id: str, reason: Issue) -> None:
        """Remember why `cursor_id` ended, for a step that comes later (the latest
        ENDED_KEPT only)."""
        with self._lock:
            self._ended[cursor_id] = reason
            self._ended.move_to_end(cursor_id)
            while len(self._ended) > ENDED_KEPT:
                self._ended.popitem(last=False)

    def _why_ended(self, cursor_id: str) -> Issue | None:
        with self._lock:
            return self._ended.get(cursor_id)

    def next(self, cursor_id: str, size: int | None) -> ExecutionResult:
        """`Dispatcher.next_batch`: a safe point, then the step."""
        self.close_released()
        return self._cursor_step(cursor_id, size, close=False)

    def close(self, cursor_id: str) -> ExecutionResult:
        """`Dispatcher.close_cursor`: a safe point, then the step."""
        self.close_released()
        return self._cursor_step(cursor_id, None, close=True)

    def close_released(self) -> None:
        """A safe point: close the cursors released since the last one, and let the executor
        give back what released values and batches held (their temp scopes, their files).
        What their closes reported is logged (codes and safe messages): nobody waits for it."""
        if (executor := self._executor()) is not None:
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

    def close_all(self) -> list[Issue]:
        """Close every open cursor now, released ones first. What their closes reported, errors
        and warnings."""
        if self._in_runtime:  # a runtime's cursors are its ticket's to close
            return []
        problems = [issue for _, issue in self._close_released()]
        interrupted: BaseException | None = None
        for cursor_id in self._ids():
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

    def abandon_all(self) -> None:
        """Forget every open cursor: those left by a close that Ctrl-C stopped. The executor drops
        its own as it closes, and main its sources here."""
        with self._lock:
            runs = list(self._open.values())
            self._open.clear()
        for left in runs:
            if left.held is not None:
                left.held.abandon()

    @surrounds
    def serving(self, cursor_id: str) -> Iterator[None]:
        """Run the block inside the call that left cursor `cursor_id` open. CURSOR_NOT_FOUND when
        none here did."""
        cursor = self._get(cursor_id)
        if cursor is None:
            raise cursor_not_found(cursor_id)
        with self._frames.running(cursor.module, cursor.frame), caught(cursor.frame):
            yield

    def hold(
        self, run_id: str, opened: Outcome, *, shut_down: Callable[[], Sequence[Issue]]
    ) -> Outcome:
        """Hold the cursor of a source that runs in main, which call `run_id` `opened`: what that
        call gives, its first batch. `shut_down`: what shuts down the handler that the cursor has
        to itself, once its source is closed (`HeldCursor`)."""
        held = HeldCursor(run_id, opened, shut_down=shut_down)
        with self._lock:
            self._opening[run_id] = held  # first: whatever ends the call finds it there
        outcome = interruptible(held.opening)()
        if outcome.cursor is None:  # its first batch had every row, and it is closed
            with self._lock:
                del self._opening[run_id]
        return cursor_outcome(outcome, run_id)

    def let_go(self, run_id: str) -> None:
        """Ctrl-C stopped call `run_id`: close the source of the cursor that it was opening in
        main, as nobody has that cursor."""
        with self._lock:
            held = self._opening.pop(run_id, None)
        if held is not None:
            interruptible(held.abandon)()

    def keep_if_open(
        self, cls: type[Handler], result: ExecutionResult, frame: Frame, *, recorded: bool
    ) -> bool:
        """Keep the frame of a call that left its cursor open: in main, its run, to finish
        when the cursor closes; in a runtime, the ticket's call, whose cursor's next steps
        run in it (`serving`). Whether main keeps the run."""
        if cls.returns is not Returns.CURSOR:
            return False
        if self._in_runtime:
            opened = result.status is not Status.FAILED  # its value is the source's cursor
        else:
            opened = result.report.get("done") is False
        with self._lock:
            held = self._opening.pop(result.run_id, None)
        if held is not None and not opened:  # its call failed after the source opened
            held.abandon()
            held = None
        if opened:
            run = _CursorRun(cls.name, cls.module, frame, recorded, held)
            with self._lock:
                self._open[result.run_id] = run
        return opened and not self._in_runtime

    def _release_idle(self) -> None:
        """Queue to close the cursors main holds that got no request for their idle time,
        each with why: closed at this safe point, as a runtime's idle cursor is."""
        now = time.monotonic()
        for cursor_id in self._ids():
            cursor = self._get(cursor_id)
            held = cursor.held if cursor is not None else None
            reason = held.idle_reason(now) if held is not None else None
            if reason is not None:
                self.release(cursor_id, reason)

    def _close_released(self) -> list[tuple[str, Issue]]:
        problems: list[tuple[str, Issue]] = []
        for cursor_id, reason in self._drained():
            closed = self._close_open(cursor_id)
            if closed is not None:  # still open: not closed by its last batch, nor its owner
                problems += [(cursor_id, i) for i in (*closed.errors, *closed.warnings)]
                if reason is not None:
                    self._remember(cursor_id, reason)
        return problems

    @finishes
    def _close_open(self, cursor_id: str) -> ExecutionResult | None:
        """Close the cursor if it is still open: what its close gave, or None when it was
        not open, or was dropped as `interrupt` asks."""
        cursor = self._take(cursor_id)  # at once: no second close finishes its run
        if cursor is None:
            return None
        try:
            return self._step(cursor_id, cursor, None, close=True)
        except KeyboardInterrupt:
            if not self._interrupted.is_set():
                raise
            return None

    @finishes
    def _cursor_step(self, cursor_id: str, size: int | None, *, close: bool) -> ExecutionResult:
        step = "close_cursor" if close else "next_batch"
        # a close takes the cursor at once: no second close finishes its run
        cursor = self._take(cursor_id) if close else self._get(cursor_id)
        if cursor is None:
            why = self._why_ended(cursor_id)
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
            return failed_result(cursor.operation, refused, run_id=cursor_id)
        return self._step(cursor_id, cursor, size, close=close)

    def _step(
        self, cursor_id: str, cursor: _CursorRun, size: int | None, *, close: bool
    ) -> ExecutionResult:
        """One step of an open cursor, inside its run: the executor's batch, or its close. A
        close has taken the cursor out of the open ones already, so no second close
        finishes its run; Ctrl-C leaves it cancelled, its effects dropped."""
        frame = cursor.frame
        taken = close  # out of the open ones, by this step: then this one ends the run
        try:
            with self._frames.running(cursor.module, frame), caught(frame):
                outcome = self._executor_step(cursor_id, cursor, size, close=close)
            result = result_of(cursor_id, cursor.operation, cursor_outcome(outcome, cursor_id))
            if outcome.cursor is not None and not close:  # a batch: the cursor stays open
                return result
            # the batch closed it; a close that took it meanwhile finishes it
            taken = taken or self._take(cursor_id) is not None
            if not taken or not cursor.recorded:
                return result
            note = frame.write_end(self._history, result)
        except BaseException as exc:  # Ctrl-C, SIGTERM: the executor abandoned the cursor
            taken = taken or self._take(cursor_id) is not None
            recorded = taken and cursor.recorded
            frame.write_cancelled(self._history, cursor_id, exc, recorded=recorded)
            if cursor.held is not None:  # the press may have come before the step began
                interruptible(cursor.held.abandon)()
            raise
        return noted(result, note)

    @interruptible
    def _executor_step(
        self, cursor_id: str, cursor: _CursorRun, size: int | None, *, close: bool
    ) -> Outcome:
        """One step in the executor, or here for a cursor main holds; a failure ends the
        cursor, failed."""
        executor = self._executor()
        try:
            if cursor.held is not None:
                if self._interrupted.is_set():  # an executor asks itself, and lets go of its own
                    raise KeyboardInterrupt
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


def cursor_outcome(outcome: Outcome, cursor_id: str) -> Outcome:
    """A cursor call's outcome with the cursor's id and whether it is done (closed)."""
    report = {**outcome.report, "cursor": cursor_id, "done": outcome.cursor is None}
    return dataclasses.replace(outcome, report=report)
