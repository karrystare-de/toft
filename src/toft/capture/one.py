"""One window a home. The first holds a lock of the system's for as long as it lives (one that is
killed leaves nothing held), and says beside it which process it is. A second one leaves a note
(`WAKE`) with the level that it was started for, lets that process take the front, and ends once the
note is gone: the first has it, and shows itself."""

from __future__ import annotations

import contextlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from toft.capture.windows import let_to_front
from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import write_atomic

LOCK = "capture-window.lock"
NOTE = "capture-window.json"  # {"process": 1234}
WAKE = "capture-window.wake"
WAIT_S = 5.0  # for the one that is open: it may be saving
EVERY_S = 0.02


@dataclass(frozen=True)
class Press:
    """Another start of the window, and the level that it named, if any."""

    level: str | None = None


@dataclass
class One:
    """The one window of `home`, while it lives."""

    home: Path
    lock: IO[bytes] | None  # None where the system locks no file: then there may be more
    is_over: bool = False

    def pressed_again(self) -> Press | None:
        """Another one that was started since this was asked last: it ends once this is asked."""
        note = self.home / WAKE
        try:
            level = _held(note).get("level")
            note.unlink()
        except OSError:
            return None
        return Press(level if isinstance(level, str) else None)

    def end(self) -> None:
        """Let the next one be: once, as its files are not this one's."""
        if self.is_over:
            return
        self.is_over = True
        with contextlib.suppress(OSError):
            (self.home / NOTE).unlink(missing_ok=True)
        if self.lock is not None:
            locks.drop(self.lock, self.home / LOCK)


def take(
    home: Path,
    level: str | None = None,
    *,
    wait_s: float = WAIT_S,
    to_front: Callable[[int], None] = let_to_front,
) -> One | None:
    """Be the window of `home`; None when there is one, which shows itself now, and hears of the
    `level` that this one was to begin in."""
    by, has_asked = time.monotonic() + wait_s, False
    while True:
        denied: PermissionError | None = None
        try:
            lock = locks.lock_or_say(home / LOCK, denied_s=0)
        except locks.NoLocks:
            return One(home, None)
        except (PermissionError, IsADirectoryError) as exc:
            if os.name != "nt" or locks.refused(home / LOCK):
                raise _cant_lock(home) from exc
            lock, denied = None, exc  # for a moment: the one before is removing it just now
        if lock is not None:
            break
        if denied is None and not has_asked:
            if (process := _process(home)) is not None:
                to_front(process)
            write_atomic(home / WAKE, json.dumps({"level": level}).encode())
            has_asked = True
        elif has_asked and not (home / WAKE).exists():
            return None
        if time.monotonic() > by:
            with contextlib.suppress(OSError):
                (home / WAKE).unlink(missing_ok=True)
            if denied is not None:
                raise _cant_lock(home) from denied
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


def _cant_lock(home: Path) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "WINDOW_LOCK_REFUSED",
        f"toft can't write {home / LOCK}, by which it opens one window only",
        "Delete it: it holds nothing. If that does not help, look whether you may write in its "
        "folder.",
    )


def _held(note: Path) -> dict[str, Any]:
    """What a note says; OSError when there is none."""
    try:
        held = json.loads(note.read_bytes())
    except (ValueError, RecursionError):
        return {}
    return held if isinstance(held, dict) else {}


def _process(home: Path) -> int | None:
    try:
        process = _held(home / NOTE).get("process")
    except OSError:
        return None
    return process if type(process) is int and 0 < process < 2**32 else None


def _named(home: Path) -> str:
    process = _process(home)
    return "" if process is None else f" (process {process})"
