"""The calls a page starts and does not wait for (a run form's): each in a session and a thread of
its own, so one that takes an hour holds up no other request of its level. The page asks again
how it went (`Starts.of`), and any page finds its run in the level's history.

Each is started once: the page gives a key with it (`once`), and the same key again, from a
double click or a request sent twice, is the same call."""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Mapping
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any

from toft.console.levels import LevelSession, OpenSession, Worker, stopping
from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id

AT_ONCE = 20  # calls that run: each holds a session and a thread
ENDED_KEPT = 50  # calls that ended whose answer is kept for the page to ask


@dataclass(eq=False)
class Started:
    """A call a page started. `token` is its session's, once that is open: its run in history
    has it. `result` or `failure` (its session did not open, or a bug) is there once it ended;
    its params are kept nowhere here."""

    level: str
    operation: str
    id: str = dataclasses.field(default_factory=new_id)
    token: str | None = None
    result: ExecutionResult | None = None
    failure: BaseException | None = None

    @property
    def ended(self) -> bool:
        return self.result is not None or self.failure is not None


class Starts:
    """Every call the console's pages started, by the level it was started in."""

    def __init__(self, open_session: OpenSession) -> None:
        self._open_session = open_session
        self._lock = threading.Lock()
        self._started: dict[tuple[str, str], Started] = {}  # by its level and `once`, in order
        self._workers: dict[Started, Worker[LevelSession]] = {}  # of those that run
        self._closed = False

    def start(self, level: str, operation: str, params: Mapping[str, Any], once: str) -> Started:
        """Start a call, or find the one this `once` started."""
        with self._lock:
            if self._closed:
                raise stopping()
            if (before := self._started.get((level, once))) is not None:
                return before
            if len(self._workers) >= AT_ONCE:
                raise HandlerError(
                    ErrorCategory.RESOURCE,
                    "TOO_MANY_STARTED",
                    f"{AT_ONCE} calls started here still run, so this one was not started",
                    "Start it again when one has ended: Runs and jobs lists them.",
                )
            self._forget()
            started = self._started[level, once] = Started(level, operation)
            worker = Worker(f"{level}-started", lambda: self._open_session(level))
            self._workers[started] = worker

        def call(session: LevelSession) -> ExecutionResult:
            started.token = session.token
            return session.dispatch(operation, from_cli=True, **params)

        def ended(future: Future[ExecutionResult]) -> None:
            started.failure = future.exception()
            if started.failure is None:  # its value is data for code, which no page shows
                started.result = dataclasses.replace(future.result(), value=None)
            worker.stop()
            with self._lock:
                self._workers.pop(started, None)

        worker.ask(call).add_done_callback(ended)
        return started

    def of(self, level: str, started_id: str) -> Started:
        """The call of `level` with this id."""
        with self._lock:
            found = [s for s in self._started.values() if (s.level, s.id) == (level, started_id)]
        if not found:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "STARTED_NOT_FOUND",
                "the console no longer holds that call's answer",
                "Its run is in Runs and jobs.",
            )
        return found[0]

    def _forget(self) -> None:
        """Let go of the oldest ended calls, but for `ENDED_KEPT`."""
        ended = [key for key, one in self._started.items() if one.ended]
        for key in ended[:-ENDED_KEPT]:
            del self._started[key]

    def stop(self) -> None:
        """Start no more, and close each session once its call has ended."""
        with self._lock:
            self._closed = True
            workers = list(self._workers.values())
        for worker in workers:
            worker.stop()

    def closed(self, by: float) -> None:
        """Wait for them until `by`, then close their sessions here (`Worker.closed`)."""
        with self._lock:
            workers = list(self._workers.values())
        for worker in workers:
            worker.closed(by)
