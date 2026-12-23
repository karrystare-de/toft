"""What the console does by itself as it starts: `docs.gc`, which deletes for good the documents
whose 30 days in the trash are over, of personal and of each tenant that is not archived.

It has a thread and sessions of its own, once the console answers, so nobody waits for it. It
looks first, which leaves nothing in the level: only where a document's time is over does it make
the change, a run like any other. A level where that fails stops neither the console nor the
other levels: it is told in the terminal, and on the Knowledge home's trash."""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable
from contextlib import closing

from toft.console.levels import OpenCommands, OpenSession, bug
from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.terminal import unattended

GC = "docs.gc"


class Tidy:
    """`failed` holds why it did not go, by level ("" when the levels could not be listed);
    `tell` is given the same as it happens."""

    def __init__(
        self,
        open_commands: OpenCommands,
        open_reader: OpenSession,
        open_session: OpenSession,
        tell: Callable[[str, Issue], None],
    ) -> None:
        self._open_commands, self._open_reader = open_commands, open_reader
        self._open_session, self._tell = open_session, tell
        self.failed: dict[str, Issue] = {}
        self._stopped = False
        # a daemon: a level that keeps it waiting never keeps the process
        self._thread = threading.Thread(target=self._run, name="toft-console-tidy", daemon=True)

    def start(self) -> None:
        self._thread.start()

    @property
    def ended(self) -> bool:
        return self._thread.ident is not None and not self._thread.is_alive()

    def stop(self) -> None:
        """Begin no other level."""
        self._stopped = True

    def _run(self) -> None:
        with unattended():
            levels: list[str] = []
            self._try("", lambda: levels.extend(self._levels()))
            for level in levels:
                if not self._stopped:
                    self._try(level, functools.partial(self._empty, level))

    def _try(self, level: str, work: Callable[[], Issue | None]) -> None:
        try:
            issue = work()
        except Exception as exc:  # a boundary: the other levels go on
            issue = Issue.from_error(exc if isinstance(exc, HandlerError) else bug(exc))
        if issue is not None:
            self.failed[level] = issue
            self._tell(level, issue)

    def _levels(self) -> list[str]:
        with closing(self._open_commands()) as commands:
            listed = commands.dispatch("tenant.list").raise_for_error().report["tenants"]
        return [level["name"] for level in listed if level["status"] != "archived"]

    def _empty(self, level: str) -> Issue | None:
        """Delete them; why some stayed, when a warning says so."""
        with closing(self._open_reader(level)) as looks:
            waiting = looks.dispatch(GC, dry_run=True).raise_for_error().report["deleted"]
        if not waiting:
            return None
        with closing(self._open_session(level)) as session:
            done = session.dispatch(GC).raise_for_error()
        return next(iter(done.warnings), None)
