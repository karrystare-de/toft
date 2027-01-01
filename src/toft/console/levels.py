"""One session per level (personal, or a tenant), opened the first time a request names the
level and kept while the console runs.

A level's session has a thread of its own, which opens it, makes each of its calls, one at a
time, and closes it: two levels answer at once, and nothing of one is ever in the other's
hands. The sessions are the console's own (`Session(...)`), never the process's current one.
A tenant archived meanwhile, or unarchived, gets another session: one keeps to the status it
found when it opened.

A level that is only looked at (Global counts every level's runs) gets no session: a reader
answers (`Levels.look`), which leaves nothing in the level and is closed again. One answers a
read that may take long, too (`Levels.apart`: a lake table's log, by a thousand others), on a
thread of its own, so the level's other requests are not held back. So are the numbers of every
level (`Levels.across`), which tenant commands of their own ask for. Such reads take turns
(`Turns`): a page that is gone by then takes none, and no level has all of them.

A file that a page sends (`toft.console.transfers`) may take long too: the call that stores it has
a session of its own (`passing`), in the same turns.

A call that waits (for a job, say) holds its own level's other requests: one that waits more
than `busy_s` for its turn is LEVEL_BUSY, and was not done. While a call has the level to itself
(`Worker.alone`: a restore, which may take minutes) they wait only `alone_s`: a browser asks
few things at once, and the pages of the other levels would wait with them."""

from __future__ import annotations

import asyncio
import contextlib
import queue
import threading
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Sequence
from concurrent.futures import Future
from dataclasses import asdict
from typing import Any, Protocol

from toft.console.changing import ENDS
from toft.console.run_script import toft_here
from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.terminal import unattended
from toft.dispatch import ModuleSpec, OperationInfo
from toft.dispatch.loaded import updated
from toft.session import Session

STOPPING = "CONSOLE_STOPPING"
CANCELLED = "CALL_CANCELLED"
APART = 6  # readers at once, of all levels: each is a thread, and reads as fast as it can
APART_OF_ONE = 4  # of one level: the others have a turn left
EVERY = ""  # stands for every level, where a read names its own: no level is called so


def stopping() -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        STOPPING,
        "the console is stopping, so this was not done",
        "Start it again with toft console (or run.bat, run.sh), then do it again.",
    )


def held_by(operation: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "LEVEL_BUSY",
        f"{operation} has this level to itself while it runs, so this was not done",
        "Try again when it has ended. The other levels go on.",
    )


def cancelled() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        CANCELLED,
        "the call was cancelled while it ran",
        "Start it again if it is still needed. What it had written stays in its run's log.",
    )


def bug(exc: BaseException | None) -> HandlerError:
    """What a page is told of an error that is none of toft's own: its kind alone, as its text
    may hold anything."""
    return updated(exc, "the console") or HandlerError(
        ErrorCategory.INTERNAL,
        "INTERNAL_ERROR",
        f"the console failed: {type(exc).__name__}",
        "This is a bug in toft. The same call in a terminal (toft ...) shows more.",
    )


class Problem(Protocol):
    """An `Issue`, an error of toft's, a refused request."""

    @property
    def code(self) -> str: ...

    @property
    def message(self) -> str: ...

    @property
    def hint(self) -> str | None: ...


def problem_shown(problem: Problem) -> dict[str, Any]:
    """`problem` as a page reads it, with the place in the call's own text that it is `at`. `over`:
    there is no use in trying the same again."""
    shown = {"code": problem.code, "message": problem.message, "hint": problem.hint}
    at = getattr(problem, "at", None)  # a refused request has none
    if at is not None:
        shown["at"] = asdict(at)
    return shown | {"over": True} if problem.code in ENDS else shown


class Reads(Protocol):
    def read(self, operation: str, /, **params: Any) -> ExecutionResult: ...


class Dispatches(Reads, Protocol):
    def dispatch(self, operation: str, /, **params: Any) -> ExecutionResult: ...


class Calls(Dispatches, Protocol):
    """What makes calls: a level's session, or the tenant commands (`toft.session`)."""

    def close(self) -> None: ...


class LevelSession(Calls, Protocol):
    @property
    def token(self) -> str | None: ...

    @property
    def personal(self) -> Dispatches:
        """Personal, as the level reaches it: read-only from a tenant, whose history has the
        runs."""
        ...

    def operations(self) -> list[OperationInfo]: ...


def reader(level: str, environment: str | None, specs: Sequence[ModuleSpec]) -> Session:
    """A session that keeps no record of itself, so it finishes no expired session either, and
    sweeps nothing: what it reads leaves the level as it was."""
    return Session(level, environment, record=False, runs=False, specs=specs, opened_by="console")


def passing(level: str, environment: str | None, specs: Sequence[ModuleSpec]) -> Session:
    """A session as a command of the terminal has one: its runs are in history, itself is not.
    What `toft doctor` finds and does in one, the console's Doctor does in this."""
    return Session(level, environment, record=False, specs=specs, opened_by="console")


type OpenSession = Callable[[str], LevelSession]


class OpenReader(Protocol):
    """Opens a `reader` of a level: in the environment that is given, else in the console's own."""

    def __call__(self, level: str, environment: str | None = None, /) -> LevelSession: ...


type OpenCommands = Callable[[], Calls]


class Worker[S: Calls]:
    """A session and the one thread that uses it. The thread is a daemon: a call that still
    runs when the console stops never keeps the process."""

    def __init__(
        self,
        name: str,
        open_session: Callable[[], S],
        ended: Callable[[], None] = lambda: None,
    ) -> None:
        """`ended` is told once the session is closed, on the thread that closed it."""
        self.name = name
        self._open_session, self._ended = open_session, ended
        self._session: S | None = None
        self._stopping = False
        self.alone: str | None = None  # the operation that has the level to itself
        self._asked: queue.SimpleQueue[tuple[Future[Any], Callable[[S], Any]] | None] = (
            queue.SimpleQueue()
        )
        self._thread = threading.Thread(target=self._run, name=f"toft-console-{name}", daemon=True)
        self._thread.start()

    def ask[T](self, work: Callable[[S], T]) -> Future[T]:
        """Run `work` with the session, after what was asked before it. What waits when the
        console stops is CONSOLE_STOPPING, and was not done."""
        future: Future[T] = Future()
        self._asked.put((future, work))
        return future

    def ask_alone[T](self, operation: str, work: Callable[[S], T]) -> Future[T]:
        """`ask` for a call of `operation` that has the level to itself, until it has ended."""

        self.alone = operation  # from now on: who asks next waits for this one

        def alone(session: S) -> T:
            self.alone = operation
            try:
                return work(session)
            finally:
                self.alone = None

        return self.ask(alone)

    def _run(self) -> None:
        try:
            with unattended():  # who asks is at a page, not at the console's terminal
                self._work()
        finally:
            self._ended()

    def _work(self) -> None:
        while (asked := self._asked.get()) is not None:
            future, work = asked
            if not future.set_running_or_notify_cancel():
                continue
            try:
                if self._stopping:
                    raise stopping()
                answer = work(self._opened())
            except KeyboardInterrupt:  # `runs.cancel` stopped the program it waited for
                future.set_exception(cancelled())
            except Exception as exc:  # a boundary: the request that asked gets it
                future.set_exception(exc)
            else:
                future.set_result(answer)
        if self._session is not None:
            self._session.close()

    def _opened(self) -> S:
        if self._session is None:  # also after an opening that failed
            self._session = self._open_session()
        return self._session

    def stop(self) -> None:
        """Take no more work, and refuse what waits; close the session once the call that runs
        has ended."""
        self._stopping = True
        with contextlib.suppress(queue.Empty):
            while True:
                asked = self._asked.get_nowait()
                if asked is not None and asked[0].set_running_or_notify_cancel():
                    asked[0].set_exception(stopping())
        self._asked.put(None)

    def leave(self) -> None:
        """Do what was asked so far, then close the session."""
        self._asked.put(None)

    @property
    def open(self) -> bool:
        """Whether its session may still be open: until the thread that closes it has ended."""
        return self._thread.is_alive()

    def wait(self, by: float) -> None:
        """Wait until the session is closed, at most until `by`."""
        self._thread.join(max(0.0, by - time.monotonic()))

    def closed(self, by: float) -> None:
        """Wait until the session is closed, at most until `by`; then close it here, though a
        call still runs: its record ends, and a job it waits for goes on without it."""
        self.wait(by)
        if self._thread.is_alive() and self._session is not None:
            self._session.close()


class Turns:
    """Which of the reads beside the levels' sessions go on, and which wait: `most` at once, and
    `of_one` of a level. The level with the fewest has the next, and of its own the one that has
    waited longest."""

    def __init__(self, most: int, of_one: int) -> None:
        self._most, self._of_one = most, of_one
        self._now = Counter[str]()
        self._waiting: list[tuple[str, asyncio.Future[None]]] = []

    @contextlib.asynccontextmanager
    async def turn(
        self, level: str, gone: asyncio.Future[None], within_s: float
    ) -> AsyncIterator[None]:
        """A turn for `level`, once there is one: LEVEL_BUSY when it did not come in time, and none
        for a page that is `gone` by then, as nobody waits for what it asked."""
        mine: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._waiting.append((level, mine))
        self._begin()
        try:
            await asyncio.wait({mine, gone}, timeout=within_s, return_when=asyncio.FIRST_COMPLETED)
            if gone.done():
                raise HandlerError(
                    ErrorCategory.RESOURCE,
                    "PAGE_LEFT",
                    "the page that asked for this is gone, so it was not read",
                    "Open the page again.",
                )
            if not mine.done():
                raise HandlerError(
                    ErrorCategory.RESOURCE,
                    "LEVEL_BUSY",
                    "other reads of the console still go on, so this one did not begin",
                    "Wait a moment and try again: a table with a very long log takes seconds to "
                    "read. Close the tabs that show such tables, if there are many.",
                )
            yield
        finally:
            if mine.done():
                self._now[level] -= 1
            else:
                self._waiting.remove((level, mine))
            self._begin()

    def _begin(self) -> None:
        while self._now.total() < self._most:
            free = [one for one in self._waiting if self._now[one[0]] < self._of_one]
            if not free:
                return
            level, asked = one = min(free, key=lambda one: self._now[one[0]])
            self._waiting.remove(one)
            self._now[level] += 1
            asked.set_result(None)


class Levels:
    """The levels there are, and a worker for each one used so far."""

    def __init__(
        self,
        open_session: OpenSession,
        open_reader: OpenReader,
        open_passing: OpenSession,
        open_commands: OpenCommands,
        *,
        busy_s: float,
        alone_s: float,
    ) -> None:
        self._open_session, self._open_reader = open_session, open_reader
        self._open_passing = open_passing
        self._busy_s, self._alone_s = busy_s, alone_s
        self._open_commands = open_commands
        self._commands = Worker("tenants", open_commands)
        self._workers: dict[str, Worker[LevelSession]] = {}
        self._status: dict[str, str] = {}  # of each one's tenant, as its session found it
        self._left: list[Worker[LevelSession]] = []  # those another took the place of
        self._readers: dict[Worker[Any], str] = {}  # those not closed yet, and their level
        self._reading = threading.Lock()  # over them: `give_way` is another thread's
        self._turns = Turns(APART, APART_OF_ONE)
        self._closed = False

    async def listed(self) -> list[dict[str, Any]]:
        """Personal and every tenant, as `tenant.list` gives them: read again each time, as a
        tenant may have come since."""
        found = await self._answer(self._commands, lambda c: c.dispatch("tenant.list"))
        return list(found.raise_for_error().report["tenants"])

    async def command[T](self, work: Callable[[Calls], T]) -> T:
        """What `work` makes of the tenant commands."""
        return await self._answer(self._commands, work)

    async def across[T](
        self,
        work: Callable[[Calls], T],
        gone: asyncio.Future[None],
        level: str = EVERY,
        opens: OpenCommands | None = None,
    ) -> T:
        """What `work` reads of every level, or of one, with tenant commands of its own, or with
        what `opens`: it may take seconds, and each request asks the others which levels there are.
        It takes its turn as `apart` does. A level that a call has to itself is not read by itself;
        among all of them, what replaces its folder says so (LEVEL_BEING_RESTORED)."""
        async with self._turns.turn(level, gone, self._busy_s):
            with self._reading:
                worker = self._workers.get(level)
                if worker is not None and worker.alone:
                    raise held_by(worker.alone)
                reader = self._begun(level or "global", opens or self._open_commands, level)
            return await self._read(reader, work)

    async def ask[T](self, level: str, work: Callable[[LevelSession], T]) -> T:
        """What `work` makes of `level`'s session; LEVEL_NOT_FOUND for a level there is not."""
        try:
            self._go_by(level, await self._find(level))
        except HandlerError:
            if level not in self._workers:  # else its session answers all the same
                raise
        return await self._answer(self._workers[level], work, of=f"--tenant {level} ")

    def worker(self, level: str) -> Worker[LevelSession]:
        """The worker of a level whose session has been asked for something."""
        return self._workers[level]

    def _go_by(self, level: str, status: str) -> None:
        """Have a worker for `level`, whose session was opened in a tenant of this `status`: a
        session reads it once, and one opened before the tenant was archived would write on."""
        worker = self._workers.get(level)
        if worker is not None:
            if self._status[level] == status:
                return
            worker.leave()
            self._left = [*(one for one in self._left if one.open), worker]
        self._workers[level] = Worker(level, lambda: self._open_session(level))
        self._status[level] = status

    async def look[T](self, level: str, work: Callable[[LevelSession], T]) -> T:
        """What `work` reads of `level`: through its session when it has one, else a reader."""
        if level not in self._workers:
            await self._find(level)
        if level in self._workers:
            return await self.ask(level, work)
        reader = self._reader(level, self._open_reader)
        assert reader is not None  # no worker of its own, so none that has it to itself
        return await self._read(reader, work)

    async def apart[T](
        self,
        level: str,
        work: Callable[[LevelSession], T],
        gone: asyncio.Future[None],
        *,
        changes: bool = False,
    ) -> T:
        """What `work` reads of `level` in a reader of its own, beside the level's session: it may
        take long, and waits for no call of the level's but one that has it to itself. It waits
        for its turn among the other reads, and does not begin when its page is `gone` by then.
        Work that `changes` something is a run of the level, in a session of its own as well."""
        await self._find(level)
        opens = self._open_passing if changes else self._open_reader
        async with self._turns.turn(level, gone, self._busy_s):
            if (reader := self._reader(level, opens)) is not None:
                return await self._read(reader, work)
        return await self.ask(level, work)

    def _reader(self, level: str, opens: OpenSession) -> Worker[LevelSession] | None:
        """A reader of `level`; None while a call has the level to itself, which another session
        would be in the way of."""
        with self._reading:
            worker = self._workers.get(level)
            if worker is not None and worker.alone:
                return None
            return self._begun(level, lambda: opens(level), level)

    def _begun[S: Calls](self, name: str, opens: Callable[[], S], level: str) -> Worker[S]:
        """A worker for one read of `level`, known until it is closed. With `_reading` held."""
        reader = Worker(f"{name}-reader", opens, lambda: self._closed_one(reader))
        self._readers[reader] = level
        return reader

    def _closed_one(self, reader: Worker[Any]) -> None:
        with self._reading:
            self._readers.pop(reader, None)

    async def _read[S: Calls, T](self, reader: Worker[S], work: Callable[[S], T]) -> T:
        try:
            return await self._answer(reader, work)
        finally:
            reader.stop()  # its own thread closes it, and says so (`_closed_one`)

    def give_way(self, level: str) -> None:
        """Come back once the readers of `level` have answered and are closed: a call of its own
        worker has it to itself from now on, so no more come. One that takes too long is closed
        though it reads."""
        with self._reading:
            readers = [reader for reader, of in self._readers.items() if of in (level, EVERY)]
        by = time.monotonic() + self._busy_s
        for reader in readers:
            reader.closed(by)

    async def _find(self, level: str) -> str:
        """The level's status; LEVEL_NOT_FOUND for a level there is not."""
        found = {one["name"]: str(one.get("status")) for one in await self.listed()}
        if level not in found:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "LEVEL_NOT_FOUND",
                "no level has that name",
                "Pick personal or a tenant in the switcher: toft tenant list shows them.",
            )
        if self._closed:  # meanwhile: no session opens any more
            raise stopping()
        return found[level]

    async def _answer[S: Calls, T](
        self, worker: Worker[S], work: Callable[[S], T], of: str = ""
    ) -> T:
        if self._closed:
            raise stopping()
        future = worker.ask(work)
        answer = asyncio.wrap_future(future)
        await asyncio.wait({answer}, timeout=self._alone_s if worker.alone else self._busy_s)
        if not answer.done() and future.cancel():  # it never started
            if (alone := worker.alone) is not None:
                raise held_by(alone)
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "LEVEL_BUSY",
                "another call of this level still runs, so this one was not made",
                "Try again when it has ended. To see what runs meanwhile, in a terminal: "
                f"{toft_here()} {of}runs list --status running",
            )
        return await answer

    def close(self, within_s: float) -> None:
        """Close every session. Closing again does nothing more."""
        self._closed = True
        with self._reading:
            readers = [*self._readers]
        workers = [*self._workers.values(), *self._left, *readers, self._commands]
        for worker in workers:
            worker.stop()
        by = time.monotonic() + within_s
        for worker in workers:
            worker.closed(by)
