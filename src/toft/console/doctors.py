"""Doctor, as a page asks for it: the same doctors that `toft doctor` runs, run by the same code
(`toft.cli.doctor.examine`), beside the page. It runs when the owner asks and never by itself;
while it runs, asking again is the same look.

**One that hangs hangs alone.** The doctors run one after another in one session, as `toft
doctor` runs them. One that takes longer than `SLOW_S` keeps that session's thread to itself, and
the others go on in a new one; what it says in the end still comes. While it runs, a later look
waits for that one and starts no second.

What is kept of a doctor is what a page shows of it, not its result, and no exception: that
holds the frames it went through."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from concurrent import futures
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from toft.cli.doctor import doctors, examine
from toft.console.levels import STOPPING, Calls, OpenCommands, OpenSession, Worker, bug, stopping
from toft.contracts import ExecutionResult
from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.dispatch import OperationInfo, failed_result

SLOW_S = 15.0

type Running = futures.Future[ExecutionResult]
type Said = dict[str, Any]
type Tell = Callable[[ExecutionResult], Said]
"""What a page is told of a doctor's result: worked out once, in the doctor's own thread."""


@dataclass(eq=False)
class Look:
    """One look of every doctor at a level. `began`: when each doctor that began did, on the
    clock that measures; `said`: what each that ended said; `before`: what each said last in the
    looks before this one."""

    level: str
    once: str
    names: tuple[str, ...]
    before: dict[str, Said] = field(default_factory=dict)
    at: str = field(default_factory=lambda: stamp(datetime.now(UTC)))
    began: dict[str, float] = field(default_factory=dict)
    said: dict[str, Said] = field(default_factory=dict)
    going: bool = True  # some doctors have not begun, or the last one still has its time

    def taking(self, name: str) -> float | None:
        """For how many seconds a doctor has run that has not ended."""
        return None if name in self.said or name not in self.began else _clock(self.began[name])


def _clock(since: float) -> float:
    return time.monotonic() - since


class Doctors:
    """The last look at each level."""

    def __init__(
        self, open_session: OpenSession, open_commands: OpenCommands, slow_s: float = SLOW_S
    ) -> None:
        self._open_session, self._open_commands = open_session, open_commands
        self.slow_s = slow_s
        self._lock = threading.RLock()
        self._looks: dict[str, Look] = {}
        # the doctors that have not ended, and since when they run
        self._running: dict[tuple[str, str], tuple[Running, float]] = {}
        self._workers: list[Worker[Calls]] = []  # those whose session may be open
        self._closed = False

    def last(self, level: str) -> Look | None:
        """The last look at `level` since the console started."""
        return self._looks.get(level)

    def look(self, level: str, ops: Sequence[OperationInfo], once: str, tell: Tell) -> Look:
        """Run every doctor among `ops`, or find the look that runs, or that this `once` began."""
        every = doctors(ops)
        with self._lock:
            if self._closed:
                raise stopping()
            last = self._looks.get(level)
            if last is not None and (last.going or last.once == once):
                return last
            before = {**last.before, **last.said} if last is not None else {}
            look = self._looks[level] = Look(
                level, once, tuple(op.name for op in every), before=before
            )
        go = threading.Thread(
            target=self._go, args=(look, every, tell), name=f"toft-console-{level}-doctor",
            daemon=True,
        )  # fmt: skip
        go.start()
        return look

    def _go(self, look: Look, every: Sequence[OperationInfo], tell: Tell) -> None:
        def open_runner(needs_tenant: bool) -> _Runner:
            opened: Callable[[], Calls] = self._open_commands
            if needs_tenant:
                opened = lambda: self._open_session(look.level)  # noqa: E731
            return _Runner(self, look, opened, tell)

        try:
            for _ in examine(every, open_runner):
                pass
        except HandlerError as exc:
            if exc.code != STOPPING:
                raise
        finally:
            look.going = False

    def begin(self, look: Look, name: str, run: Callable[[], Running]) -> tuple[Running, bool]:
        """The doctor's call: a new one, or (True) the one that an earlier look left running."""
        with self._lock:
            before = self._running.get((look.level, name))
            if before is not None and not before[0].done():
                look.began[name] = before[1]
                return before[0], True
            look.began[name] = time.monotonic()
            found = run()
            self._running[look.level, name] = found, look.began[name]
        found.add_done_callback(lambda _: self._ended(look.level, name, found))
        return found, False

    def _ended(self, level: str, name: str, ended: Running) -> None:
        with self._lock:  # a look that began just now may have put a new call in its place
            if self._running.get((level, name), (None,))[0] is ended:
                del self._running[level, name]

    def worker(self, opened: Callable[[], Calls], level: str) -> Worker[Calls]:
        with self._lock:
            if self._closed:
                raise stopping()
            self._workers = [worker for worker in self._workers if worker.open]
            worker = Worker(f"{level}-doctors", opened)
            self._workers.append(worker)
            return worker

    def stop(self) -> None:
        """Start no other doctor."""
        with self._lock:
            self._closed = True
            workers = list(self._workers)
        for worker in workers:
            worker.stop()

    def closed(self, by: float) -> None:
        """Wait for the doctors that run until `by`, then close their sessions here."""
        for worker in list(self._workers):
            worker.closed(by)


class _Runner:
    """What runs the doctors of a look for `examine`: each in the session of the one before it,
    unless that one still runs."""

    def __init__(self, of: Doctors, look: Look, opened: Callable[[], Calls], tell: Tell) -> None:
        self._of, self._look, self._opened, self._tell = of, look, opened, tell
        self._worker: Worker[Calls] | None = None

    def dispatch(self, operation: str, /, **params: Any) -> None:
        def run() -> Running:
            if self._worker is None:
                self._worker = self._of.worker(self._opened, self._look.level)
            return self._worker.ask(lambda session: session.dispatch(operation, **params))

        future, before = self._of.begin(self._look, operation, run)
        futures.wait({future}, 0 if before else self._of.slow_s)
        slow = not future.done()
        future.add_done_callback(lambda done: self._ended(operation, done))  # at once when it is
        if slow and not before:
            self.close()  # its session, once it ended; the next doctor gets another

    def _ended(self, operation: str, future: Running) -> None:
        exc = future.exception()
        if exc is None:
            result = future.result()
        else:  # its session did not open, or a bug
            result = failed_result(operation, exc if isinstance(exc, HandlerError) else bug(exc))
        try:
            said = self._tell(result)
        except Exception as wrong:  # a boundary: one doctor's words break no other's
            said = self._tell(failed_result(operation, bug(wrong)))
        self._look.said[operation] = said

    def close(self) -> None:
        if self._worker is not None:
            self._worker.stop()
            self._worker = None
