"""The cursors behind the rows a page shows (the design, "The Queries screen's cursor").

The page holds an id; the console holds the cursor, in a session and a thread of its own, so a slow
batch, or a cursor left open, holds back no other request of its level. The thread opens it, gives
each batch as text (`toft.console.rows`), waits until the page asks for the next one, and closes it
for the first of these: its rows ran out, the owner closed it, its page was left, nobody asked for
rows for `LOOK_S`, or the console stops. What waits for a batch is interrupted
(`Session.interrupt`), as Ctrl-C in a terminal does.

What is kept of the rows is in this process's memory only: the last batch until its page has it,
and the whole text of the cells that were cut, up to `WHOLE_MAX` characters. Both go when the page
is left, or `LOOK_S` after the last look at them."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol

from toft.console.levels import LevelSession, bug, stopping
from toft.console.rows import Page, page_of
from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.terminal import unattended

AT_ONCE = 8  # open at once in the console: each has a session, and most a worker
LOOK_S = 600.0  # without a request for rows, and a cursor closes
TICK_S = 5.0  # how often a cursor looks at the clock: one that slept with the computer wakes late
WHOLE_MAX = 32 * 1024 * 1024  # characters of cut cells kept whole, for a cursor

type State = Literal["opening", "open", "reading", "closing", "ended"]
# how a cursor ended: its rows ran out, the owner closed it or cancelled a batch, its page was left,
# nobody asked it for rows, it failed, or the console stopped
type How = Literal["done", "closed", "cancelled", "left", "idle", "failed", "stopped"]


class CursorSession(LevelSession, Protocol):
    """A session that steps cursors, and can be made to stop waiting for one."""

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult: ...

    def close_cursor(self, cursor_id: str) -> ExecutionResult: ...

    def interrupt(self) -> None: ...


type OpenIn = Callable[[str, str | None], CursorSession]  # a level, and an environment of it


class Cursor:
    """One cursor of a page. Every method but `_run` and what it calls is for any thread."""

    def __init__(
        self,
        level: str,
        open_session: Callable[[], CursorSession],
        operation: str,
        params: Mapping[str, Any],
        *,
        look_s: float,
        tick_s: float,
        wall: Callable[[], float],
        gone: Callable[[Cursor], None],
    ) -> None:
        self.level, self.id = level, new_id()
        self._open_session, self._operation = open_session, operation
        self._params: Mapping[str, Any] = params  # until the call is made
        self._look_s, self._tick_s, self._wall, self._gone = look_s, tick_s, wall, gone
        self._changed = threading.Condition()
        self._session: CursorSession | None = None
        self._state: State = "opening"
        self._how: How | None = None
        self._why: How | None = None  # why it is to end, once anybody wants it to
        self._error: Issue | None = None
        self._warnings: tuple[Issue, ...] = ()
        self._run_id: str | None = None
        self._batches = self._rows = 0
        self._batch: Page | None = None  # the last one, until the page says that it has it
        self._whole: dict[tuple[int, int, int], str] = {}  # by batch, row and column, in order
        self._whole_size = 0
        self._looked = (0.0, 0.0)
        self._thread = threading.Thread(
            target=self._run, name=f"toft-console-{level}-cursor", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    # -- what a page asks ---------------------------------------------------------------------

    @property
    def ended(self) -> bool:
        return self._state == "ended"

    @property
    def left(self) -> bool:
        """Whether its page was left: it closes, and nobody is told of it any more."""
        return self._why == "left"

    def told(self, have: int) -> dict[str, Any]:
        """How it goes, for a page that has the batches up to `have`: the next one too, once it
        is there. No request for rows: a page left open does not keep its cursor."""
        with self._changed:
            self._has(have)
            batch = self._batch
            return {
                "state": self._state,
                "how": self._how,
                "error": self._error,
                "warnings": self._warnings,
                "run_id": self._run_id,
                "batches": self._batches,
                "rows": self._rows,
                "batch": None
                if batch is None
                else {"number": self._batches, "columns": batch.columns, "rows": batch.rows},
            }

    def next(self, after: int) -> None:
        """Read the batch after the page's last one. A press while it is on its way, or the same
        request twice, asks for nothing more."""
        with self._changed:
            self._has(after)
            if self._state == "open" and self._why is None and after == self._batches:
                self._state = "reading"
                self._look()
                self._changed.notify_all()

    def end(self, why: How) -> None:
        """Close it: a batch on its way is cancelled. Nothing is left to do for one that ended,
        but to let go of its rows when its page was left."""
        with self._changed:
            if why == "left":
                self._let_go()
            if self._why is None or why == "left":
                self._why = why
            waits = self._state in ("opening", "reading")
            session = self._session
            self._changed.notify_all()
        if waits and session is not None:
            session.interrupt()

    def cell(self, batch: int, row: int, column: int) -> str:
        """The whole text of a cell that was cut."""
        with self._changed:
            text = self._whole.get((batch, row, column))
            self._look()
        if text is None:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "CELL_NOT_KEPT",
                "the console no longer holds the whole text of this cell",
                "Run it again to read it once more: only the last long texts are kept.",
            )
        return text

    def _has(self, have: int) -> None:
        if have >= self._batches:
            self._batch = None

    def _look(self) -> None:
        self._looked = (time.monotonic(), self._wall())

    def _unseen(self) -> bool:
        """Whether nobody asked it for rows for so long, by the process's clock or the wall's."""
        by, wall = self._looked
        return max(time.monotonic() - by, self._wall() - wall) >= self._look_s

    def _let_go(self) -> None:
        self._batch, self._whole, self._whole_size = None, {}, 0

    # -- its thread ---------------------------------------------------------------------------

    def _run(self) -> None:
        error: Issue | None
        with unattended():  # who asks is at a page, not at the console's terminal
            try:
                how, error = self._read()
            except Exception as exc:  # a boundary: the page gets it, by its kind alone
                said = exc if isinstance(exc, HandlerError) else bug(exc)
                how, error = "failed", Issue.from_error(said)
        self._params = {}
        with self._changed:
            self._state, self._how, self._error = "ended", how, error
            self._look()
            self._changed.notify_all()
            while self._why != "left" and not self._unseen():  # its rows can still be looked at
                self._changed.wait(self._tick_s)
            self._let_go()
        self._gone(self)

    def _read(self) -> tuple[How, Issue | None]:
        """Open it, read it as its page asks, and close it and its session: how it ended."""
        if self._why is not None:
            return self._stopped()
        session = self._open_session()
        with self._changed:
            self._session = session
        try:
            return self._step_through(session)
        except KeyboardInterrupt:  # `end` stopped a wait: the run is cancelled, the worker gone
            return self._stopped()
        finally:
            session.close()

    def _step_through(self, session: CursorSession) -> tuple[How, Issue | None]:
        if self._why is not None:  # pressed while the session opened
            return self._stopped()
        params, self._params = self._params, {}
        result = session.dispatch(self._operation, **params)
        del params  # a bound value is held by nothing here from now on
        while result.ok:
            done = result.report.get("done") is not False
            self._take(result, done=done)
            del result  # its table holds a file, which the next step removes
            if done:
                return "done", None
            if (why := self._waited()) is not None:
                closed = session.close_cursor(self._run_id or "")
                return why, None if closed.ok else closed.errors[0]
            result = session.next_batch(self._run_id or "")
        with self._changed:
            self._run_id = self._run_id or result.run_id
        return "failed", result.errors[0]

    def _stopped(self) -> tuple[How, None]:
        why = self._why or "cancelled"
        return "cancelled" if why == "closed" else why, None

    def _take(self, result: ExecutionResult, *, done: bool) -> None:
        """Give a batch to the page."""
        page = page_of(result.value) if result.value is not None else Page([], [], {})
        with self._changed:
            self._run_id = result.run_id
            self._warnings = (*self._warnings, *result.warnings)
            self._batches += 1
            self._rows += len(page.rows)
            if self._why != "left":
                self._batch = page
                self._keep(page)
            self._state = "closing" if done else "open"
            self._look()

    def _keep(self, page: Page) -> None:
        """Keep the whole text of the cells that were cut, letting the oldest go."""
        for (row, column), text in page.whole.items():
            self._whole[self._batches, row, column] = text
            self._whole_size += len(text)
        while self._whole_size > WHOLE_MAX:
            self._whole_size -= len(self._whole.pop(next(iter(self._whole))))

    def _waited(self) -> How | None:
        """Wait for the page: None when it asks for the next batch, else why the cursor closes."""
        with self._changed:
            while self._state == "open" and self._why is None:
                if self._unseen():
                    self._why = "idle"
                    break
                self._changed.wait(self._tick_s)
            if self._why is None:
                return None
            self._state = "closing"
            return "closed" if self._why == "cancelled" else self._why

    def closed(self, by: float) -> None:
        """Wait until its session is closed, at most until `by`; then close it here."""
        with self._changed:
            while not self.ended and (left := by - time.monotonic()) > 0:
                self._changed.wait(left)
            session = None if self.ended else self._session
        if session is not None:
            session.close()


class Cursors:
    """Every cursor of the console's pages."""

    def __init__(
        self,
        open_session: OpenIn,
        *,
        look_s: float = LOOK_S,
        tick_s: float = TICK_S,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self._open_session = open_session
        self._limits: dict[str, Any] = {"look_s": look_s, "tick_s": tick_s, "wall": wall}
        self._lock = threading.Lock()
        self._kept: dict[tuple[str, str], Cursor] = {}  # by its level and `once`
        self._closed = False

    @property
    def kept(self) -> list[Cursor]:
        """Those that are open, or whose rows can still be looked at."""
        with self._lock:
            return list(self._kept.values())

    def start(
        self, level: str, environment: str | None, operation: str, params: Mapping[str, Any],
        once: str,
    ) -> str:  # fmt: skip
        """Open a cursor in a session of `level`, in `environment`, or find the one that this
        `once` opened: its id."""
        with self._lock:
            if self._closed:
                raise stopping()
            if (before := self._kept.get((level, once))) is not None:
                return before.id
            if sum(not cursor.ended for cursor in self._kept.values()) >= AT_ONCE:
                raise HandlerError(
                    ErrorCategory.RESOURCE,
                    "TOO_MANY_CURSORS",
                    f"{AT_ONCE} cursors are open in the console, so this one was not opened",
                    "Close one, or leave the page it is on: each also closes after "
                    f"{LOOK_S / 60:.0f} minutes without a look.",
                )
            cursor = self._kept[level, once] = Cursor(
                level,
                lambda: self._open_session(level, environment),
                operation,
                params,
                gone=self._forget,
                **self._limits,
            )
            cursor.start()
            return cursor.id

    def of(self, level: str, cursor_id: str) -> Cursor:
        """The cursor of `level` with this id."""
        mine = [c for c in self.kept if (c.level, c.id) == (level, cursor_id)]
        found = [c for c in mine if not c.left]
        if not found:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "ROWS_NOT_FOUND",
                "the console no longer holds these rows",
                "Run it again. The run it was is in Runs and jobs.",
            )
        return found[0]

    def _forget(self, cursor: Cursor) -> None:
        with self._lock:
            self._kept = {key: one for key, one in self._kept.items() if one is not cursor}

    def stop(self) -> None:
        """Open no more, and close each."""
        with self._lock:
            self._closed = True
        for cursor in self.kept:
            cursor.end("stopped")

    def closed(self, by: float) -> None:
        """Wait until each is closed, at most until `by`; then close their sessions here."""
        for cursor in self.kept:
            cursor.closed(by)
