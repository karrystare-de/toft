"""How many bytes each scope of a level takes. Counting them reads every folder of a scope,
which may take minutes, so it is done beside the page: in a thread and a session of its own for
each level, a scope at a time, and what is known shows meanwhile. A size is kept until somebody
asks for it again (`again`) or the console stops: it is never worked out anew because a page
asks what is known. Nothing of it is written anywhere: the sessions keep no record
(`levels.reader`)."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from toft.console.levels import LevelSession, OpenSession, Worker, bug
from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import HandlerError

AT_ONCE = 4  # scopes counted at once, one of each level: they read the same disk


@dataclass(frozen=True)
class Size:
    """What a scope took `at` a moment; `bytes` is None when it could not be counted, and
    `problem` says why, or what it leaves out."""

    bytes: int | None
    at: str
    problem: Issue | None = None


@dataclass(eq=False)
class _Level:
    names: dict[str, str] = field(default_factory=dict)  # of the scopes there are, by id
    known: dict[str, Size] = field(default_factory=dict)
    todo: list[str] = field(default_factory=list)
    counting: str | None = None  # the scope that is counted now
    working: bool = False

    def waiting(self) -> set[str]:
        """The scopes that a size is still to come for."""
        return {*self.todo, *([self.counting] if self.counting else [])}


@dataclass(frozen=True)
class Known:
    """The sizes there are, by the scopes' ids, and how many are still to come."""

    sizes: Mapping[str, Size]
    left: int


class Sizes:
    """The sizes of every level's scopes that a page asked for."""

    def __init__(self, open_reader: OpenSession) -> None:
        self._open_reader = open_reader
        self._lock = threading.Lock()
        self._turns = threading.Semaphore(AT_ONCE)
        self._levels: dict[str, _Level] = {}
        self._workers: list[Worker[LevelSession]] = []  # those whose session may be open
        self._closed = False

    def of(self, level: str, names: Mapping[str, str], *, whole: bool = True) -> Known:
        """What is known of the scopes `names` (their names by their ids), and start on those
        that were never counted. `whole`: they are all the level has, so any other is gone."""
        with self._lock:
            mine = self._levels.setdefault(level, _Level())
            if whole:
                mine.names = dict(names)
                mine.known = {id_: size for id_, size in mine.known.items() if id_ in names}
                mine.todo = [id_ for id_ in mine.todo if id_ in names]
            else:
                mine.names |= names
            begun = mine.known.keys() | mine.waiting()
            mine.todo += [id_ for id_ in names if id_ not in begun]
            self._go_on(level, mine)
            sizes = {id_: mine.known[id_] for id_ in names if id_ in mine.known}
            return Known(sizes, len(mine.waiting() & names.keys()))

    def again(self, level: str, names: Mapping[str, str], *, whole: bool = True) -> Known:
        """Count the scopes `names` again; what was known of them shows until then."""
        with self._lock:
            mine = self._levels.setdefault(level, _Level())
            mine.names |= names
            if whole:
                mine.todo = [*names]
            else:  # the one somebody waits for goes first
                mine.todo = [*names, *(id_ for id_ in mine.todo if id_ not in names)]
        return self.of(level, names, whole=whole)

    def give_way(self, level: str) -> None:
        """Stop counting in `level` and forget what is known: something is about to replace its
        scopes, and needs the level closed. A count that runs is dropped."""
        with self._lock:
            mine = self._levels.pop(level, None)
            if mine is not None:
                mine.todo = []
            workers = [worker for worker in self._workers if worker.name == _named(level)]
        for worker in workers:
            worker.stop()
            worker.closed(0)

    def _go_on(self, level: str, mine: _Level) -> None:
        """Start counting when there is something to count and nobody does."""
        if self._closed or mine.working or not mine.todo:
            return
        mine.working = True
        self._workers = [worker for worker in self._workers if worker.open]
        worker = Worker(_named(level), lambda: self._open_reader(level))
        self._workers.append(worker)

        def ended(future: Future[None]) -> None:
            exc = future.exception()
            if exc is not None:  # its session did not open, or a bug: said of each one left
                said = Issue.from_error(exc if isinstance(exc, HandlerError) else bug(exc))
                with self._lock:
                    mine.known |= dict.fromkeys(mine.waiting(), Size(None, _now(), said))
                    mine.todo, mine.counting, mine.working = [], None, False
            worker.stop()

        worker.ask(lambda session: self._count_all(mine, session)).add_done_callback(ended)

    def _count_all(self, mine: _Level, session: LevelSession) -> None:
        while True:
            with self._turns:
                with self._lock:
                    if self._closed or not mine.todo:
                        mine.working = False
                        return
                    id_ = mine.counting = mine.todo.pop(0)
                    name = mine.names[id_]
                size = _counted(session, name)
                with self._lock:
                    mine.counting = None
                    if id_ in mine.names:
                        mine.known[id_] = size

    def stop(self) -> None:
        """Start on no other scope."""
        with self._lock:
            self._closed = True
            workers = list(self._workers)
        for worker in workers:
            worker.stop()

    def closed(self, _by: float) -> None:
        """Close the sessions here, and wait for none: a count that still runs is dropped, and
        nothing is lost with it."""
        for worker in list(self._workers):
            worker.closed(0)


def _named(level: str) -> str:
    return f"{level}-sizes"


def _counted(session: LevelSession, name: str) -> Size:
    found = session.read("storage.show", scope=name, size=True)
    if not found.ok:  # its folder leads out of the scope, or it went meanwhile
        return Size(None, _now(), found.errors[0])
    said = Size(int(found.report["bytes"]), _now())
    return replace(said, problem=found.warnings[0]) if found.warnings else said


def _now() -> str:
    return stamp(datetime.now(UTC))


def shown(size: Size | None) -> dict[str, Any]:
    """A scope's size as a page has it: nothing yet, or its bytes, how old they are, and what is
    wrong with them."""
    if size is None:
        return {"bytes": None, "sized_at": None, "size_problem": None}
    problem = size.problem
    said = problem and {"code": problem.code, "message": problem.message, "hint": problem.hint}
    return {"bytes": size.bytes, "sized_at": size.at, "size_problem": said}
