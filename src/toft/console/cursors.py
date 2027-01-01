"""The cursors behind the rows a page shows (the design, "The Queries screen's cursor").

The page holds an id; the console holds the cursor, in a session and a thread of its own, so a slow
batch, or a cursor left open, holds back no other request of its level. The thread opens it, gives
each batch as text (`toft.console.rows`), waits until the page asks for the next one, and closes it
for the first of these: its rows ran out, the owner closed it, its page was left, nobody asked for
rows for a while, a restore needs its level alone (`Cursors.give_way`), or the console stops. What
waits for a batch is interrupted (`Session.interrupt`), as Ctrl-C in a terminal does.

A page says that it goes, but a browser that crashes says nothing. So one watch looks at the clock
for all of them (`Times`): a page that is there asks how its cursor goes, and one that asks nothing
for long enough has left. The same watch ends the worker of a cursor whose close is not answered.

What is kept of the rows is in this process's memory only: the last batch until its page has it,
and the whole text of the cells that were cut, up to `WHOLE_MAX` characters. Both go when the page
is left, or as long after the last look at them as a cursor stays open for one. A worker hands a
batch over in a file of the level's temp folder, which is gone before the page is told of the
batch."""

from __future__ import annotations

import dataclasses
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from toft.console.levels import LevelSession, bug, stopping
from toft.console.rows import Page, page_of
from toft.contracts import ExecutionResult, Issue
from toft.core import ages
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.terminal import unattended

AT_ONCE = 8  # open at once in the console: each has a session, and most a worker
WHOLE_MAX = 32 * 1024 * 1024  # characters of cut cells kept whole, for a cursor
EARLY = 0.9  # of the time a runtime gives a cursor nobody asks: the console closes it before


@dataclass(frozen=True)
class Times:
    """After how many seconds a cursor ends by itself, and how often the clock is looked at."""

    look_s: float = 480.0  # without a request for rows; less where a runtime closes it sooner
    # Without a word from its page, counted in ticks, so the time a computer slept is none. An open
    # page asks every 15 s, and once a minute in a tab that is not looked at.
    silent_s: float = 150.0
    asleep_s: float = 600.0  # the same, with a batch on its way: a browser lets a hidden tab sleep
    close_s: float = 30.0  # with its close on its way: its worker is ended then
    tick_s: float = 5.0


type State = Literal["opening", "open", "reading", "closing", "ended"]
# how a cursor ended: its rows ran out, the owner closed it or cancelled a batch, its page was left,
# nobody asked it for rows, a restore needed the level to itself, it failed, or the console stopped
type How = Literal["done", "closed", "cancelled", "left", "idle", "restore", "failed", "stopped"]


class CursorSession(LevelSession, Protocol):
    """A session that steps cursors, and can be made to stop waiting for one."""

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult: ...

    def close_cursor(self, cursor_id: str) -> ExecutionResult: ...

    @property
    def cursor_idle_s(self) -> float: ...

    def close_released(self) -> None: ...

    def interrupt(self) -> None: ...


type OpenIn = Callable[[str, str | None], CursorSession]  # a level, and an environment of it
# Refuses a run whose profile is another one than its page was told, or asked, about.
type Still = Callable[[CursorSession], None]


class Cursor:
    """One cursor of a page. Every method but `_run` and what it calls is for any thread."""

    def __init__(
        self,
        level: str,
        open_session: Callable[[], CursorSession],
        operation: str,
        params: Mapping[str, Any],
        *,
        personal: bool,
        still: Still | None,
        times: Times,
        wall: Callable[[], float],
        gone: Callable[[Cursor], None],
    ) -> None:
        self.level, self.id = level, new_id()
        self._open_session, self._operation = open_session, operation
        self._personal = personal  # it is opened there, and stepped as any other of its session
        self._params: Mapping[str, Any] = params  # until the call is made
        self._still = still
        self._times, self._wall, self._gone = times, wall, gone
        self._look_s = times.look_s
        self._changed = threading.Condition()
        self._session: CursorSession | None = None
        self._state: State = "opening"
        self._how: How | None = None
        self._why: How | None = None  # why it is to end, once anybody wants it to
        self._error: Issue | None = None
        self._warnings: tuple[Issue, ...] = ()
        self._run_id: str | None = None
        self._read_from: str | None = None  # the lake tables that a query named, as its report says
        self._dates: list[dict[str, str]] = []  # the day of each date word, as it says too
        self._batches = self._rows = 0
        self._batch: Page | None = None  # the last one, until the page says that it has it
        self._whole: dict[tuple[int, int, int], str] = {}  # by batch, row and column, in order
        self._whole_size = 0
        self._looked = (0.0, 0.0)
        self._quiet = 0  # ticks since its page last asked anything
        self._closing = 0  # ticks since its close began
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
            self._quiet = 0
            self._has(have)
            batch = self._batch
            return {
                "state": self._state,
                "how": self._how,
                "idle_s": self._look_s,
                "error": self._error,
                "warnings": self._warnings,
                "run_id": self._run_id,
                "read": self._read_from,
                "dates": self._dates,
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
            if self._state != "open" or after != self._batches:
                return
            if self._unseen():  # a computer that just woke up: the watch has not looked yet
                self.end("idle")
            elif self._why is None:
                self._state = "reading"
                self._look()
                self._changed.notify_all()

    def end(self, why: How) -> None:
        """Close it: a batch on its way is cancelled, and so is a close that its owner waits for
        no longer. Nothing is left to do for one that ended, but to let go of its rows when its
        page was left."""
        with self._changed:
            if why == "left":
                self._let_go()
            if self._why is None or why == "left":
                self._why = why
            waits = self._state in ("opening", "reading") or (
                self._state == "closing" and why == "cancelled"
            )
            self._changed.notify_all()
        if waits:
            self._interrupt()

    def give_way(self) -> bool:
        """Close it if it waits for its page: whether its session is about to be closed. A batch
        on its way is left alone."""
        with self._changed:
            if self._state == "open":
                self.end("restore")
                return True
            return self._state == "closing"

    def _interrupt(self) -> None:
        if (session := self._session) is not None:
            session.interrupt()

    def tick(self) -> None:
        """End it when its time has come. The console's watch does this, every `tick_s`."""
        with self._changed:
            self._quiet += 1
            self._closing += self._state == "closing"
            if (why := self._due()) is not None:
                self.end(why)
            stuck = self._closing * self._times.tick_s >= self._times.close_s
        if stuck:
            self._interrupt()

    def _due(self) -> How | None:
        """Why its time has come; None while it has not."""
        silent = self._quiet * self._times.tick_s
        if self._state in ("opening", "reading"):
            return "left" if silent >= self._times.asleep_s else None
        if self._state == "open" and not self._unseen():
            return "left" if silent >= self._times.silent_s else None
        if self._state == "ended":  # its page asks nothing more, but its rows are looked at
            return "left" if self._unseen() else None
        return "idle" if self._state == "open" else None

    def cells(self, places: Sequence[tuple[int, int, int]]) -> list[str]:
        """The whole texts of cells that were cut, by their batch, row and column: all, or none."""
        with self._changed:
            texts = [self._whole.get(place) for place in places]
            self._look()
        whole = [text for text in texts if text is not None]
        if gone := len(places) - len(whole):
            which = "this cell" if len(places) == 1 else f"{gone:,} of these {len(places):,} cells"
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "CELL_NOT_KEPT",
                f"the console no longer holds the whole text of {which}",
                "Run it again to read it once more: only the last long texts are kept.",
            )
        return whole

    def _has(self, have: int) -> None:
        if have >= self._batches:
            self._batch = None

    def _look(self) -> None:
        self._looked, self._quiet = (time.monotonic(), self._wall()), 0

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
            except KeyboardInterrupt:  # its session was still closing as `_interrupt` came
                how, error = self._stopped()
            except Exception as exc:  # a boundary: the page gets it, by its kind alone
                said = exc if isinstance(exc, HandlerError) else bug(exc)
                how, error = "failed", Issue.from_error(said)
        self._params = {}
        with self._changed:
            self._state, self._how, self._error = "ended", how, error
            self._look()
            self._changed.notify_all()
            while self._why != "left":  # its rows can still be looked at
                self._changed.wait()
            self._let_go()
        self._gone(self)

    def _read(self) -> tuple[How, Issue | None]:
        """Open it, read it as its page asks, and close it and its session: how it ended."""
        if self._why is not None:
            return self._stopped()
        session = self._open_session()
        with self._changed:
            self._session = session
            early = EARLY * session.cursor_idle_s - self._times.tick_s
            self._look_s = min(self._look_s, max(0.0, early))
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
        if self._still is not None:  # the session took a moment to open
            self._still(session)
        where = session.personal if self._personal else session
        result = where.dispatch(self._operation, **params)
        del params  # a bound value is held by nothing here from now on
        while result.ok:
            page = page_of(result.value) if result.value is not None else Page([], [], {})
            result = dataclasses.replace(result, value=None)  # its table held a file: that goes
            session.close_released()
            done = result.report.get("done") is not False
            if not self._batches and (another := self._another(session)) is not None:
                self._run_id = result.run_id
                session.close_cursor(result.run_id or "")
                return "failed", another
            self._take(result, page, done=done)
            if done:
                return "done", None
            if (why := self._waited()) is not None:
                return why, _refused(session.close_cursor(self._run_id or ""))
            result = session.next_batch(self._run_id or "")
        with self._changed:
            self._run_id = self._run_id or result.run_id
        return "failed", result.errors[0]

    def _another(self, session: CursorSession) -> Issue | None:
        """Why no row of it is shown: what it runs on was changed while the call was made, so it
        may have read another database than its page was asked about."""
        if self._still is not None:
            try:
                self._still(session)
            except HandlerError as exc:
                return Issue.from_error(exc)
        return None

    def _stopped(self) -> tuple[How, None]:
        why = self._why or "cancelled"
        return "cancelled" if why == "closed" else why, None

    def _take(self, result: ExecutionResult, page: Page, *, done: bool) -> None:
        """Give a batch to the page."""
        with self._changed:
            self._run_id = result.run_id
            self._read_from = self._read_from or result.report.get("read")
            self._dates = self._dates or result.report.get("dates") or []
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
                self._changed.wait()
            if self._why is None:
                return None
            self._state = "closing"
            return "closed" if self._why == "cancelled" else self._why

    def closed(self, by: float) -> None:
        """Wait until its session is closed, at most until `by`; then end what it waits for, and
        close it here."""
        with self._changed:
            while not self.ended and (left := by - time.monotonic()) > 0:
                self._changed.wait(left)
            session = None if self.ended else self._session
        if session is not None:
            session.interrupt()
            session.close()


def _refused(closed: ExecutionResult) -> Issue | None:
    """Why a cursor did not close well. None for one that was closed already: its runtime is
    first where a computer slept past the time of both."""
    if closed.ok or closed.errors[0].code == "CURSOR_NOT_FOUND":
        return None
    return closed.errors[0]


class Cursors:
    """Every cursor of the console's pages."""

    def __init__(
        self,
        open_session: OpenIn,
        *,
        times: Times = Times(),  # noqa: B008 -- it is frozen
        wall: Callable[[], float] = lambda: ages.now().timestamp(),
    ) -> None:
        self._open_session = open_session
        self._times, self._wall = times, wall
        self._lock = threading.Lock()
        self._kept: dict[tuple[str, str], Cursor] = {}  # by its level and `once`
        self._watched = False
        self._closed = False

    @property
    def kept(self) -> list[Cursor]:
        """Those that are open, or whose rows can still be looked at."""
        with self._lock:
            return list(self._kept.values())

    def start(
        self, level: str, environment: str | None, operation: str, params: Mapping[str, Any],
        once: str, *, personal: bool = False, still: Still | None = None,
    ) -> str:  # fmt: skip
        """Open a cursor in a session of `level`, in `environment`, or find the one that this
        `once` opened: its id. `personal`: on what personal has, as `level` reads it. `still` is
        asked right before the call, and again before its first row is shown."""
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
                    f"{self._times.look_s / 60:.0f} minutes without a look.",
                )
            cursor = self._kept[level, once] = Cursor(
                level,
                lambda: self._open_session(level, environment),
                operation,
                params,
                personal=personal,
                still=still,
                times=self._times,
                wall=self._wall,
                gone=self._forget,
            )
            cursor.start()
            if not self._watched:
                self._watched = True
                threading.Thread(
                    target=self._watch, name="toft-console-cursors", daemon=True
                ).start()
            return cursor.id

    def _watch(self) -> None:
        """Look at the clock for every cursor, as long as there is one."""
        while True:
            time.sleep(self._times.tick_s)
            with self._lock:
                kept = list(self._kept.values())
                if not kept:
                    self._watched = False
                    return
            for cursor in kept:
                cursor.tick()

    def of(self, level: str, cursor_id: str) -> Cursor:
        """The cursor of `level` with this id."""
        mine = [c for c in self.kept if (c.level, c.id) == (level, cursor_id)]
        found = [c for c in mine if not c.left]
        if not found:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "ROWS_NOT_FOUND",
                "the console no longer holds these rows",
                "Run it again: the rows go when their page is left, and when its tab sleeps for "
                "long. The run it was is in Runs and jobs.",
            )
        return found[0]

    def give_way(self, level: str) -> None:
        """Close those of `level` that wait for their page, and come back once their sessions are
        closed: a restore replaces the level and needs it to itself. Their rows stay with their
        pages. One with a batch on its way is a call that runs, which a restore waits for as for
        any other: it is refused then."""
        closing = [one for one in self.kept if one.level == level and one.give_way()]
        by = time.monotonic() + self._times.close_s
        for cursor in closing:
            cursor.closed(by)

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
