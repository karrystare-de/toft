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

from pathlib import Path
from typing import IO, NamedTuple

from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft_dataset.refs import Located

WRITE_LOCK = "_toft_write.lock"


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


def take(found: Located, *, wait_s: float, busy: str) -> Held:
    """The table's write lock (`found.path` a path to write), waiting up to `wait_s` seconds
    for another call's: TABLE_BUSY after that, `busy` its hint. A folder that is gone is a
    FileNotFoundError, for the caller to say what that means; any other system error is
    TABLE_LOCK_FAILED."""
    name = found.ref.name

    def attempt() -> Held | None:
        path = (found.path / WRITE_LOCK).os_path_to_write()  # a link planted there is refused
        handle = locks.try_lock(path)
        return None if handle is None else Held(handle, path)

    try:
        held = locks.wait_for(attempt, wait_s=wait_s)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "TABLE_LOCK_FAILED",
            f"the write lock of {name} could not be taken ({type(exc).__name__})",
            "Check the disk has space and the lake's folder can be written to (toft storage "
            f"show {found.scope} gives its path), then run it again.",
        ) from None
    if held is None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "TABLE_BUSY",
            f"{name} is being written by another call, which holds its write lock",
            busy,
        )
    return held
