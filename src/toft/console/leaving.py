"""What pages leave as they close, and the console could not keep at once.

A page sends it once, and is gone before any answer comes (`Route.insists`): from then on nobody
has it but the console. So what fails only for now (another program holds the level's catalog, or
another call the level; or the tenant is archived, and may be brought back) is done again, in a
thread and a session of its own, until it succeeds, is refused for good, or the console stops,
which waits for it as for any call that runs. What can't be kept is told in the terminal, and to
the pages that open the document next, by the document's id and why: what it said is told
nowhere."""

from __future__ import annotations

import itertools
import threading
import time
from collections.abc import Callable
from contextlib import closing
from typing import Any

from toft.console.levels import LevelSession, OpenSession, bug
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.terminal import unattended

FOR_NOW = {ErrorCategory.RESOURCE, ErrorCategory.EXTERNAL, ErrorCategory.INTERNAL}
ARCHIVED = "TENANT_ARCHIVED"
PAUSES = (1.0, 2.0, 4.0, 8.0, 15.0, 30.0, 60.0)  # before each try; then the last, on and on
LAST_PAUSE = 0.2  # once the console stops: a try costs nothing, and there is not much time
LOST_KEPT = 200  # documents of which it is known that a text was lost

type Keep = Callable[[LevelSession], Any]


def _for_now(why: HandlerError) -> bool:
    return why.category in FOR_NOW or why.code == ARCHIVED


class _Left:
    """What one page left of a document, and why it is not kept yet."""

    def __init__(self, level: str, id_: str, keep: Keep, why: HandlerError) -> None:
        self.level, self.id, self.keep, self.why = level, id_, keep, why
        self.session: LevelSession | None = None
        self.thread: threading.Thread | None = None


class Leaving:
    """Everything left and not kept yet. `tell` is given what is lost: the level, the document's
    id, and why."""

    def __init__(self, open_session: OpenSession, tell: Callable[[str, str, Issue], None]) -> None:
        self._open_session, self._tell = open_session, tell
        self._lock = threading.Lock()
        self._waiting: set[_Left] = set()
        self._lost: dict[tuple[str, str], Issue] = {}
        self._stopping = threading.Event()
        self._closed = False

    def take(self, level: str, id_: str, keep: Keep, why: HandlerError) -> bool:
        """Do `keep` until it succeeds, as it failed by `why`; False when that is for good, or
        the console has stopped: then it is lost."""
        left = _Left(level, id_, keep, why)
        if not _for_now(why) or self._closed:
            self.lose(level, id_, why)
            return False
        # a daemon: a call that keeps it waiting never keeps the process
        left.thread = threading.Thread(
            target=self._insist, args=(left,), name=f"toft-console-{level}-left", daemon=True
        )
        with self._lock:
            self._waiting.add(left)
        left.thread.start()
        return True

    def lose(self, level: str, id_: str, why: HandlerError) -> None:
        """Say that what a page left of a document can't be kept."""
        issue = Issue.from_error(why)
        with self._lock:
            self._lost.pop((level, id_), None)
            self._lost[level, id_] = issue
            for oldest in list(self._lost)[:-LOST_KEPT]:
                del self._lost[oldest]
        self._tell(level, id_, issue)

    def of(self, level: str, id_: str) -> tuple[Issue | None, Issue | None]:
        """Why a text left of this document is not kept yet, and why one never will be."""
        with self._lock:
            waits = [one.why for one in self._waiting if (one.level, one.id) == (level, id_)]
            lost = self._lost.get((level, id_))
        return Issue.from_error(waits[0]) if waits else None, lost

    def seen(self, level: str, id_: str) -> None:
        """Someone writes this document again: that a text of it was lost is told no more."""
        with self._lock:
            self._lost.pop((level, id_), None)

    def _insist(self, left: _Left) -> None:
        with unattended():
            for pause in itertools.chain(PAUSES, itertools.repeat(PAUSES[-1])):
                if self._stopping.wait(pause):
                    time.sleep(LAST_PAUSE)
                with self._lock:
                    if left not in self._waiting:  # there was no time left (`closed`)
                        return
                why = self._try(left)
                if why is not None and _for_now(why):
                    left.why = why
                    continue
                if self._ends(left) and why is not None:
                    self.lose(left.level, left.id, why)
                return

    def _try(self, left: _Left) -> HandlerError | None:
        """Why it is not kept; None when it is."""
        try:
            with closing(self._open_session(left.level)) as session:
                left.session = session
                left.keep(session)
        except Exception as exc:  # a boundary: whatever it is, the text is not kept
            return exc if isinstance(exc, HandlerError) else bug(exc)
        finally:
            left.session = None
        return None

    def _ends(self, left: _Left) -> bool:
        """Wait for it no longer; False when nobody did any more."""
        with self._lock:
            waited = left in self._waiting
            self._waiting.discard(left)
        return waited

    def closed(self, by: float) -> None:
        """Try again at once, and at most until `by`: what is not kept then is lost, and a
        session that is still open is closed here, though its call runs (`Worker.closed`)."""
        self._stopping.set()
        with self._lock:
            self._closed, waiting = True, list(self._waiting)
        for left in waiting:
            assert left.thread is not None  # it has one before it waits
            left.thread.join(max(0.0, by - time.monotonic()))
            if self._ends(left):
                self.lose(left.level, left.id, left.why)
                if (session := left.session) is not None:
                    session.close()
