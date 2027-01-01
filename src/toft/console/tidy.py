"""What the console does by itself as it starts: `docs.gc`, which deletes for good the documents
and library files whose 30 days in the trash are over, and `toolkit.gc`, which deletes the kits'
zips after their seven, of personal and of each tenant that is not archived; with `TOFT_TENANT`, of
its tenant alone, as the others are out of reach.

It has a thread and sessions of its own, once the console answers, so nobody waits for it. It
looks first, which leaves nothing in the level: only where the time of one is over does it make
the change, a run like any other. A level where that fails stops neither the console nor the
other levels: it is told in the terminal, and of documents on the Knowledge home's trash and on
the library's. A
restore waits until the level it is in is done, and it goes on with the next when the restore is
over (`held`)."""

from __future__ import annotations

import functools
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass

from toft.console.levels import Calls, OpenCommands, OpenSession, bug
from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.tenant import locked_tenant
from toft.core.terminal import unattended


@dataclass(frozen=True)
class Cleaning:
    """One of its operations, and what the terminal says, `says(level, why)`, when something stayed
    that it would delete: "" is the levels' own list. `on_pages`: the pages say it too."""

    operation: str
    says: Callable[[str, Issue], str]
    on_pages: bool


def _trash_stayed(level: str, why: Issue) -> str:
    again = f"toft --tenant {level} docs gc" if level else "toft docs gc, in each tenant"
    return (
        f"documents{_of(level)} whose 30 days in the trash are over were not deleted "
        f"({why.code}: {why.message}). {why.hint or ''} Then: {again}"
    )


def _zips_stayed(level: str, why: Issue) -> str:
    if why.code == "ZIP_FOLDER_STAYS":  # the zip is gone: what stayed is not toft's
        return f"{why.message}. {why.hint or ''}"
    return (
        f"zips of kits{_of(level)} whose seven days are over were not deleted "
        f"({why.code}: {why.message}). The next toft toolkit zip deletes them."
    )


def _of(level: str) -> str:
    return f" of {level}" if level else ""


TRASH = Cleaning("docs.gc", _trash_stayed, on_pages=True)
ZIPS = Cleaning("toolkit.gc", _zips_stayed, on_pages=False)
LOOKS_AT = ("deleted", "files", "halves", "anew")  # of a dry run: whether there is something to do


class Tidy:
    """`failed` holds why a level's trash was not emptied, by level ("" when the levels could not
    be listed); `tell` is given the same as it happens, for each cleaning."""

    def __init__(
        self,
        open_commands: OpenCommands,
        open_reader: OpenSession,
        open_session: OpenSession,
        tell: Callable[[str, Issue, Cleaning], None],
    ) -> None:
        self._open_commands, self._open_reader = open_commands, open_reader
        self._open_session, self._tell = open_session, tell
        self.failed: dict[str, Issue] = {}
        self.made: Callable[[str, str], None] = lambda level, run_id: None  # told of each run
        self._stopped = False
        self._session: Calls | None = None  # the one that is open now
        self._in_level = threading.Lock()
        # a daemon: a level that keeps it waiting never keeps the process
        self._thread = threading.Thread(target=self._run, name="toft-console-tidy", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Begin no other level."""
        self._stopped = True

    def closed(self, by: float) -> None:
        """Wait for it, at most until `by`; then close its session here, though its call still
        runs (as `Worker.closed`)."""
        if self._thread.ident is None:  # the console never answered
            return
        self._thread.join(max(0.0, by - time.monotonic()))
        if self._thread.is_alive() and (session := self._session) is not None:
            session.close()

    @contextmanager
    def held(self) -> Iterator[None]:
        """It is in no level in this block."""
        with self._in_level:
            yield

    @contextmanager
    def _open[S: Calls](self, session: S) -> Iterator[S]:
        with closing(session):
            self._session = session
            try:
                yield session
            finally:
                self._session = None

    def _run(self) -> None:
        with unattended():
            levels: list[str] = []
            self._try("", TRASH, lambda: levels.extend(self._levels()))
            for level in levels:
                with self._in_level:
                    for cleaning in (TRASH, ZIPS):
                        if not self._stopped:
                            work = functools.partial(self._empty, level, cleaning.operation)
                            self._try(level, cleaning, work)

    def _try(self, level: str, cleaning: Cleaning, work: Callable[[], Issue | None]) -> None:
        try:
            issue = work()
        except Exception as exc:  # a boundary: the other levels go on
            issue = Issue.from_error(exc if isinstance(exc, HandlerError) else bug(exc))
        if issue is not None:
            if cleaning.on_pages:
                self.failed[level] = issue
            self._tell(level, issue, cleaning)

    def _levels(self) -> list[str]:
        with self._open(self._open_commands()) as commands:
            listed = commands.dispatch("tenant.list").raise_for_error().report["tenants"]
        held_to = locked_tenant()
        return [
            level["name"]
            for level in listed
            if level["status"] != "archived" and held_to in (None, level["name"])
        ]

    def _empty(self, level: str, gc: str) -> Issue | None:
        """Delete what `gc` deletes; why some stayed, when it says so."""
        with self._open(self._open_reader(level)) as looks:
            waiting = looks.dispatch(gc, dry_run=True).raise_for_error().report
        if not any(waiting.get(key) for key in LOOKS_AT) or self._stopped:
            return None
        with self._open(self._open_session(level)) as session:
            done = session.dispatch(gc)
            self.made(level, done.run_id)
            done.raise_for_error()
        return next(iter((*done.errors, *done.warnings)), None)
