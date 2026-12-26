"""The calls a page starts and does not wait for (a run form's): each in a session and a thread of
its own, so one that takes an hour holds up no other request of its level. The page asks again
how it went (`Starts.of`), and any page finds its run in the level's history.

A call that must have the level to itself (`Handler.needs_level_alone`) is made by the level's own
worker instead (`own`): a session beside it would be in its way.

Each is started once: the page gives a key with it (`once`), and the same key again, from a
double click or a request sent twice, is the same call.

An answer that holds what the owner wrote is not kept once the page has it (`take`), nor when the
page that would ask for it is gone (`leave`).

How each ended is kept beside its answer, until a page showed it (`see`): so any page can follow
all of them (`followed`), in whatever level its reader is by then, and after a reload."""

from __future__ import annotations

import dataclasses
import threading
import time
from collections.abc import Callable, Collection, Mapping
from concurrent.futures import Future
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from toft.console.backs import ENDED_WELL, Backs, reads_in
from toft.console.levels import CANCELLED as CALL_CANCELLED
from toft.console.levels import LevelSession, OpenSession, Worker, bug, stopping
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.sizes import watched
from toft.dispatch import RunStart, programs, runs_told

AT_ONCE = 20  # sessions open at once: each call holds one, and a thread, until it is closed
CANCELLED_S = 5.0  # for the records of the calls whose program was ended as the console stops
ENDED_KEPT = 50  # calls that ended whose answer is kept for the page to ask
RUNNING, CANCELLED = "running", "cancelled"  # as run history says it of the call's run
STOPPED = ("JOB_CANCELLED", CALL_CANCELLED)  # of a job, and of a call that waited for a program


class Saves(Protocol):
    """What a call saves of what was typed: the draft that goes with it once it ended well."""

    def begun(self, session: LevelSession, run_id: str) -> None: ...

    def saved(self, session: LevelSession) -> None: ...


type OpenIn = Callable[[str, str], LevelSession]  # a level, and an environment of it


@dataclass(eq=False)
class Started:
    """A call a page started. `token` is its session's, once that is open, and `run_id` its run, as
    soon as history has that; of one that is `alone`, whose level answers nothing meanwhile, once
    it ended. `result` or `failure` (its session did not open, or a bug) is there once it ended,
    and `status` and `error` say how, also when the answer is nobody's (`gone`). Its params are kept
    nowhere here, nor the exception: that keeps the frames it went through, and they hold the
    params."""

    level: str
    operation: str
    alone: bool = False  # it has the level to itself
    alike: str | None = None  # what another page would ask for in the same words, and need not
    id: str = field(default_factory=new_id)
    token: str | None = None
    run_id: str | None = None
    ran: str | None = None  # the operation of that run: another one of a call made again
    progress: tuple[int, int] | None = None  # bytes copied, and of how many, while it copies
    result: ExecutionResult | None = None
    failure: Issue | None = None
    gone: bool = False  # its answer was given, or nobody is there to ask for it
    dry: bool = False  # it changes nothing, and only says what it would do
    began_at: str = field(default_factory=lambda: stamp(datetime.now(UTC)))
    ended_at: str | None = None
    status: str = RUNNING
    error: Issue | None = None  # why it failed: the first of its errors
    seen: bool = False  # a page showed how it ended, or nobody wants to know
    # the changes its run made, for Ctrl+Z
    runs_made: tuple[dict[str, Any], ...] = ()

    @property
    def ended(self) -> bool:
        return self.result is not None or self.failure is not None

    def end(self, status: str, error: Issue | None) -> None:
        self.ended_at = stamp(datetime.now(UTC))
        self.status = CANCELLED if error is not None and error.code in STOPPED else status
        self.error = error


def progress_of(call: Started) -> dict[str, int] | None:
    """The bytes that a call has copied, and of how many, while it copies something large."""
    done, total = call.progress or (0, 0)
    return {"done": done, "total": total} if total and call.status == RUNNING else None


def can_cancel(call: Started) -> bool:
    """It waits for a program, which `runs.cancel` ends; a job's own run says that of it."""
    return call.run_id is not None and programs.waiting(call.run_id)


class Starts:
    """Every call the console's pages started, by the level it was started in."""

    def __init__(self, open_session: OpenSession, open_in: OpenIn, backs: Backs) -> None:
        self._open_session, self._backs = open_session, backs
        self._open_in = open_in
        self._lock = threading.Lock()
        self._started: dict[tuple[str, str], Started] = {}  # by its level and `once`, in order
        self._workers: list[Worker[LevelSession]] = []  # those whose session may be open
        self._closed = False

    def start(
        self,
        level: str,
        operation: str,
        params: Mapping[str, Any],
        once: str,
        environment: str | None = None,
        *,
        own: Worker[LevelSession] | None = None,
        held: Callable[[], AbstractContextManager[None]] = nullcontext,
        personal: bool = False,
        alike: str | None = None,
        dry: bool = False,
        undoing: tuple[str, ...] | None = None,
        saves: Saves | None = None,
    ) -> Started:
        """Start a call, or find the one this `once` started, or one of the level's that still
        runs and is `alike` (what another page asked for in the same words); in `environment`, or
        in the console's own. `own`: the level's worker, for a call that must have the level to
        itself, and is made in the block `held` gives. `personal`: at personal, as `level`
        reaches it; the run is the level's. `dry`: it changes nothing. `undoing`: the runs that it
        takes back. `saves`: the draft it saves, which is told of its run before the call does
        anything, and dropped before the call counts as ended."""
        with self._lock:
            if self._closed:
                raise stopping()
            if (before := self._started.get((level, once))) is not None:
                return before
            if alike is not None:
                for one in self._started.values():
                    if (one.level, one.alike) == (level, alike) and not (one.ended or one.gone):
                        self._started[level, once] = one
                        return one
            self._workers = [worker for worker in self._workers if worker.open]
            if len(self._workers) >= AT_ONCE:
                raise HandlerError(
                    ErrorCategory.RESOURCE,
                    "TOO_MANY_STARTED",
                    f"{AT_ONCE} calls started here still run, so this one was not started",
                    "Start it again when one has ended: Runs and jobs lists them.",
                )
            self._forget()
            started = self._started[level, once] = Started(
                level, operation, alone=own is not None, alike=alike, dry=dry
            )
            worker = own or Worker(f"{level}-started", lambda: self._session(level, environment))
            if own is None:
                self._workers.append(worker)

        def copied(done: int, total: int) -> None:
            started.progress = done, total

        run: list[str] = []

        def began(start: RunStart) -> None:
            if not run:  # any other is a part of it, or how another level keeps it
                run.append(start.run_id)
                started.ran = start.operation
                if own is None:
                    started.run_id = start.run_id

        def call(session: LevelSession) -> ExecutionResult:
            if own is None:
                started.token = session.token
            where = session.personal if personal else session

            def told(start: RunStart) -> None:
                is_first = not run
                began(start)
                if is_first and saves is not None:
                    saves.begun(session, start.run_id)

            def make() -> ExecutionResult:
                with runs_told(told):
                    return where.dispatch(operation, from_cli=True, **params)

            with held(), watched(copied):
                made = self._backs.call(level, operation, params, reads_in(where), make, undoing)
                for run_id in undoing or () if made.status in ENDED_WELL else ():
                    self._backs.taken_back(run_id, reads_in(where))
                if saves is not None and made.status in ENDED_WELL:
                    saves.saved(session)
            change = self._backs.change_of(level, started.ran or operation, params, made)
            if change is not None and run and not dry:
                started.runs_made = ({**change, "run_id": run[0]},)
            return made

        def ended(future: Future[ExecutionResult]) -> None:
            exc = future.exception()
            with self._lock:
                started.run_id = run[0] if run else started.run_id
                if exc is not None:
                    said = exc if isinstance(exc, HandlerError) else bug(exc)
                    started.failure = Issue.from_error(said)
                    started.end(Status.FAILED, started.failure)
                else:
                    result = future.result()
                    started.end(result.status, next(iter(result.errors), None))
                    if not started.gone:  # its value is data for code, which no page shows
                        started.result = dataclasses.replace(result, value=None)
            if own is None:
                worker.stop()

        made = worker.ask(call) if own is None else worker.ask_alone(operation, call)
        made.add_done_callback(ended)
        return started

    def _session(self, level: str, environment: str | None) -> LevelSession:
        return self._open_in(level, environment) if environment else self._open_session(level)

    def of(self, level: str, started_id: str) -> Started:
        """The call of `level` with this id."""
        with self._lock:
            return self._of(level, started_id)

    def take(self, level: str, started_id: str) -> Started:
        """The same, and once it ended its answer is not kept here any more: this is the one time
        it is given."""
        with self._lock:
            held = self._of(level, started_id)
            given = dataclasses.replace(held)
            if held.ended:
                held.result, held.gone = None, True
        return given

    def leave(self, level: str, started_id: str) -> None:
        """Nobody will ask for this one's answer: the call goes on, and its answer goes."""
        with self._lock:
            held = self._of(level, started_id)
            held.result, held.gone = None, True

    def followed(self) -> list[Started]:
        """The calls of every level that run, and those that ended and no page has shown yet: each
        once, as it is now, in the order they were started."""
        with self._lock:
            each = {id(one): one for one in self._started.values() if not one.seen}
            return [dataclasses.replace(one) for one in each.values()]

    def see(self, ids: Collection[str]) -> None:
        """A page has shown how these ended. One that still runs is none of them."""
        with self._lock:
            for one in self._started.values():
                if one.id in ids and one.status != RUNNING:
                    one.seen = True

    def _of(self, level: str, started_id: str) -> Started:
        for one in self._started.values():
            if (one.level, one.id) == (level, started_id) and not one.gone:
                return one
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "STARTED_NOT_FOUND",
            "the console no longer holds that call's answer",
            "Its run is in Runs and jobs.",
        )

    def alone(self, level: str, started_id: str) -> Started | None:
        """The call of `level` with this id while it has the level to itself, or waits to; None once
        nobody asks for it."""
        with self._lock:
            found = [s for s in self._started.values() if (s.level, s.id) == (level, started_id)]
        return next((s for s in found if s.alone and not (s.ended or s.gone)), None)

    def _forget(self) -> None:
        """Let go of the oldest ended calls, but for `ENDED_KEPT`."""
        ended = [key for key, one in self._started.items() if one.status != RUNNING]
        for key in ended[:-ENDED_KEPT]:
            del self._started[key]

    def stop(self) -> None:
        """Start no more, and close each session once its call has ended."""
        with self._lock:
            self._closed = True
            workers = list(self._workers)
        for worker in workers:
            worker.stop()

    def closed(self, by: float) -> None:
        """Wait for them until `by`, then close their sessions here (`Worker.closed`). A job goes on
        without the console. A program that main itself runs, a project's tests or a debug run,
        can't: nobody would follow it, and it holds the project's secrets. So it is ended, and its
        run says cancelled."""
        with self._lock:
            workers = list(self._workers)
        for worker in workers:
            worker.wait(by)
        if programs.cancel_all():
            by = max(by, time.monotonic() + CANCELLED_S)
        for worker in workers:
            worker.closed(by)
