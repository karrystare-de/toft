"""The session locks: an OS lock on `temp/sessions/<session>.lock` that a session holds from
its first temp operation until storage shuts down with it, and that the OS drops when the
process dies (`toft.core.locks`). A sweep takes the lock of a session that is gone; a lock
another process holds is a session that is open, never judged by a process id.

This process's locks are counted: each holder (a Dispatcher's storage handlers) releases
once, and the last one releases the lock and removes its file."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import drop, try_lock, wait_for
from toft.core.tenant import TenantContext
from toft.storage import temp_folders
from toft.storage.temp_folders import SESSIONS, check_session

LOCK_WAIT = 2.0  # seconds `hold` retries a lock a sweep is testing or a session releasing


@dataclass
class _Held:
    """A session lock this process holds, and how many holders share it."""

    handle: IO[bytes]
    holders: int = 1


_held: dict[Path, _Held] = {}
# Re-entrant: gc can run a finalizer (a dropped session releasing its lock) on a thread that
# is inside the guard. Nothing waits while holding it: a slow take holds its path's gate.
_guard = threading.RLock()
_gates: dict[Path, threading.Lock] = {}  # one taker per lock path; the others wait for it


def lock_path(tenant: TenantContext, session: str) -> Path:
    return tenant.temp / SESSIONS / f"{check_session(session)}.lock"


def hold(tenant: TenantContext, session: str) -> Path:
    """Hold `session`'s lock in this process (counted: each holder releases once). Taking it
    can wait up to LOCK_WAIT; meanwhile other sessions' locks come and go freely."""
    path = lock_path(tenant, session)
    with _guard:
        if _count_in(path):
            return path
        gate = _gates.setdefault(path, threading.Lock())
    with gate:  # a second holder waits here for the first one's take
        with _guard:
            if _count_in(path):
                return path
        handle = _take(tenant, path, session)
        with _guard:
            _held[path] = _Held(handle)
    return path


def _count_in(path: Path) -> bool:
    """One more holder of a lock this process holds already (call it inside the guard)."""
    held = _held.get(path)
    if held is None:
        return False
    held.holders += 1
    return True


def release(path: Path) -> None:
    """One holder lets go; the last one releases the lock and removes its file."""
    with _guard:
        held = _held.get(path)
        if held is None:
            return
        held.holders -= 1
        if held.holders > 0:
            return
        del _held[path]
    drop(held.handle, path)


def held_here(path: Path) -> bool:
    """Whether this process holds the lock at `path`: a session of its own that is open."""
    with _guard:
        return path in _held


def _take(tenant: TenantContext, path: Path, session: str) -> IO[bytes]:
    handle = wait_for(lambda: take_free(tenant, path), wait_s=LOCK_WAIT)
    if handle is None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "SESSION_IN_USE",
            f"the lock of session {session} is held by another toft process",
            "Each session sweeps with its own id (its Dispatcher's session_id); open a new "
            "session if this one was copied from another process.",
        )
    return handle


def take_free(tenant: TenantContext, path: Path) -> IO[bytes] | None:
    """The lock on `path` in `temp/sessions/`, or None when someone holds it. Release it with
    `toft.core.locks.drop`."""
    try:
        temp_folders.made(tenant, SESSIONS)
        return try_lock(path)
    except OSError as exc:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "TEMP_LOCK_FAILED",
            f"the session's lock could not be opened ({type(exc).__name__})",
            f"Check free disk space and the permissions of {tenant.temp}, then run the "
            "command again.",
        ) from None
