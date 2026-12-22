"""A lake table's write lock (light: no driver). A table with a contract takes one write at a
time, so two writes can't both pass a `unique` rule with the same rows: a write holds an OS
lock (`toft.core.locks`) on `_toft_write.lock` in the table's folder while it checks the
contract and commits (`types/delta/tables.write_lock`), and `dataset.drop` takes the same
lock, so it moves no table a checked write is about to commit to.

The OS frees the lock when its process ends, however it ends, so it never goes stale. Delta
never reads the file: a reader opens only what the log names, and vacuum skips every name that
starts with `_`. Who took it removes it; one left by a process that was killed, or that
Windows kept open, harms nothing, and the next to take the lock removes it."""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import IO, NamedTuple

from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft_dataset.refs import Located

WRITE_LOCK = "_toft_write.lock"
# Windows refuses to open a file another process is removing just now (a PermissionError), as
# a lock's holder does when it is done: tried again for this long before it is an error
DENIED_S = 2.0


class Held(NamedTuple):
    """A table's write lock, held until `drop` (or `unlock`)."""

    handle: IO[bytes]
    path: Path

    def drop(self) -> None:
        """Release the lock and remove its file."""
        locks.drop(self.handle, self.path)

    def unlock(self) -> None:
        """Release the lock alone: its folder has moved, so the path is no longer its own."""
        locks.unlock(self.handle)


@contextlib.contextmanager
def moving(found: Located, *, wait_s: float, busy: str) -> Iterator[None]:
    """Hold off the writes that take the table's lock while the block moves its folder away.
    POSIX holds the lock until the folder has moved (its file goes along). Windows moves no
    folder with an open file in it, so there it is released first, and the same rule does its
    work: while a write holds the lock, the move fails."""
    held = take(found, wait_s=wait_s, busy=busy)
    if os.name == "nt":
        held.drop()
        yield
        return
    try:
        yield
    except BaseException:  # nothing moved: the lock's file is still there to remove
        held.drop()
        raise
    held.unlock()


def take(found: Located, *, wait_s: float, busy: str) -> Held:
    """The table's write lock (`found.path` a path to write), waiting up to `wait_s` seconds
    for another call's: TABLE_BUSY after that, `busy` its hint. A folder that is gone is a
    FileNotFoundError, for the caller to say what that means; any other system error is
    TABLE_LOCK_FAILED."""
    name = found.ref.name
    denied: float | None = None  # since when the file could not be opened

    def attempt() -> Held | None:
        nonlocal denied
        try:
            path = _placed(found)
            handle = None if path is None else locks.try_lock(path)
        except PermissionError:
            denied = denied or time.monotonic()
            if os.name != "nt" or time.monotonic() - denied >= DENIED_S:
                raise
            return None
        denied = None
        return None if handle is None or path is None else Held(handle, path)

    try:
        held = locks.wait_for(attempt, wait_s=wait_s)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise lock_failed(found, exc) from None
    if held is None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "TABLE_BUSY",
            f"{name} is being written by another call, which holds its write lock",
            busy,
        )
    return held


def lock_failed(found: Located, exc: OSError) -> HandlerError:
    """TABLE_LOCK_FAILED: the system refused the lock's file, or the folder it goes in; by
    the error's type only, as its message holds a path."""
    return HandlerError(
        ErrorCategory.RESOURCE,
        "TABLE_LOCK_FAILED",
        f"the write lock of {found.ref.name} could not be taken ({type(exc).__name__})",
        "Check the disk has space, the lake's folder can be written to and no file stands "
        f"where the table's folder goes (toft storage show {found.scope} gives its path), "
        "then run it again.",
    )


def _placed(found: Located) -> Path | None:
    """Where the lock's file goes, checked now: PATH_OUTSIDE_SCOPE for a link planted at its
    name, or a table folder that leads out of the lake. None, to try again, while another call
    is removing the file: Windows then gives it a real path outside the lake, and it is no
    link."""
    lock = found.path / WRITE_LOCK
    try:
        return lock.os_path_to_write()
    except HandlerError as exc:
        if exc.code != "PATH_OUTSIDE_SCOPE" or lock.is_link():
            raise
        return None
