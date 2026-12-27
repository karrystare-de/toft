"""One window a home. The first holds a lock of the system's for as long as it lives (one that is
killed leaves nothing held), and says beside it which process it is. A second one leaves a note
(`WAKE`), lets that process take the front, and ends once the note is gone: the first has it, and
shows itself."""

from __future__ import annotations

import contextlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from toft.capture.windows import let_to_front
from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import write_atomic

LOCK = "capture-window.lock"
NOTE = "capture-window.json"  # {"process": 1234}
WAKE = "capture-window.wake"
WAIT_S = 5.0  # for the one that is open: it may be saving
EVERY_S = 0.02


@dataclass
class One:
    """The one window of `home`, while it lives."""

    home: Path
    lock: IO[bytes] | None  # None where the system locks no file: then there may be more

    def pressed_again(self) -> bool:
        """Whether another one was started since this was asked last: it has ended by now."""
        try:
            (self.home / WAKE).unlink()
        except OSError:
            return False
        return True

    def end(self) -> None:
        with contextlib.suppress(OSError):
            (self.home / NOTE).unlink(missing_ok=True)
        if self.lock is not None:
            locks.drop(self.lock, self.home / LOCK)


def take(
    home: Path, wait_s: float = WAIT_S, to_front: Callable[[int], None] = let_to_front
) -> One | None:
    """Be the window of `home`; None when there is one, which shows itself now."""
    by, asked = time.monotonic() + wait_s, False
    while True:
        try:
            lock = locks.lock_or_say(home / LOCK, denied_s=0)
        except locks.NoLocks:
            return One(home, None)
        except PermissionError:  # the one before is removing it just now
            lock = None
        if lock is not None:
            break
        if not asked:
            if (process := _process(home)) is not None:
                to_front(process)
            (home / WAKE).touch()
            asked = True
        elif not (home / WAKE).exists():
            return None
        if time.monotonic() > by:
            with contextlib.suppress(OSError):
                (home / WAKE).unlink(missing_ok=True)
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "WINDOW_NOT_ANSWERING",
                "toft's capture window is open already, and does not answer",
                "Wait a moment and press its key again. If that does not help, end it in the Task "
                f"Manager{_named(home)}: what was typed in it is kept.",
            )
        time.sleep(EVERY_S)
    with contextlib.suppress(OSError):
        (home / WAKE).unlink(missing_ok=True)
        write_atomic(home / NOTE, json.dumps({"process": os.getpid()}).encode())
    return One(home, lock)


def _process(home: Path) -> int | None:
    try:
        process = json.loads((home / NOTE).read_bytes())["process"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    return process if type(process) is int and 0 < process < 2**32 else None


def _named(home: Path) -> str:
    process = _process(home)
    return "" if process is None else f" (process {process})"
