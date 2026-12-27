"""The session locks: an OS lock on `temp/sessions/<session>.lock` that a session holds from
its first temp operation until storage shuts down with it, and that the OS drops when the
process dies (`toft.core.locks`). A sweep takes the lock of a session that is gone; a lock
another process holds is a session that is open, never judged by a process id.

This process's locks are counted: each holder (a Dispatcher's storage handlers) releases
once, and the last one releases the lock and removes its file.

Finishing a gone session claims its lock (`claim`): taken at once or not at all, and held
by the finishing Dispatcher until it lets go (`unclaim`), so nobody else finishes, or
resumes, that session meanwhile. A step on what a gone session left (`while_gone`: a sweep's
discard, a job's temp scope taken over) holds its lock the same way, for that step."""

from __future__ import annotations

import os
import stat
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import drop, try_lock, wait_for
from toft.core.paths import LONG_PATHS_HINT, path_too_long
from toft.core.tenant import TenantContext
from toft.storage import temp_folders
from toft.storage.temp_folders import LEFTOVERS_LOCK, SCOPES, SESSION, SESSIONS, check_session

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
_claims: dict[Path, int] = {}  # a gone session's lock held to finish it -> who (`claimer`)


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


def claimer(dispatcher: object) -> int:
    """Who claims: the finishing Dispatcher itself, as two Dispatchers of one session (an
    environment switch) share its id."""
    return id(dispatcher)


def claim(tenant: TenantContext, session: str, by: int) -> Path | None:
    """Hold the lock of `session`, which is gone, for `by` to finish it, until `unclaim`;
    None, nothing held, when someone holds it: it is open, or being finished, in this process
    or another. Never waits."""
    path = lock_path(tenant, session)
    with _guard:
        if path in _held:
            return None
        gate = _gates.setdefault(path, threading.Lock())
    with gate:
        with _guard:
            if path in _held:
                return None
        handle = take_free(tenant, path)
        if handle is None:
            return None
        with _guard:
            _held[path] = _Held(handle)
            _claims[path] = by
    return path


def unclaim(path: Path, by: int) -> bool:
    """Let go of the lock `by` claimed at `path`; False when it claimed none there (a live
    session's own lock is never let go of here)."""
    with _guard:
        if _claims.get(path) != by:
            return False
        del _claims[path]
    release(path)
    return True


def claims_of(by: int) -> list[Path]:
    """The locks `by` claimed and still holds."""
    with _guard:
        return [path for path, who in _claims.items() if who == by]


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


def while_gone(tenant: TenantContext, owner: str | None, work: Callable[[], object]) -> bool:
    """Run `work` holding the lock of session `owner` when nobody holds it, as it is gone;
    False, and nothing run, when it is open in this process or another. No session can hold
    the lock of an `owner` that is no session's id: nobody comes back for it."""
    if owner is None or not SESSION.fullmatch(owner):
        work()
        return True
    return while_free(tenant, lock_path(tenant, owner), work)


def while_free(tenant: TenantContext, path: Path, work: Callable[[], object]) -> bool:
    """Run `work` holding the lock on `path` in `temp/`, then let go of it and remove its
    file; False, and nothing run, when this process or another holds it."""
    if held_here(path):
        return False
    handle = take_free(tenant, path)
    if handle is None:  # another process has it
        return False
    try:
        work()
    finally:
        drop(handle, path)
    return True


def held_sessions(tenant: TenantContext) -> list[str]:
    """The sessions whose lock this process or another holds: those that are open. A free
    lock file met on the way goes, as a sweep removes it."""
    folder = temp_folders.folder(tenant, SESSIONS)
    if folder is None:
        return []
    names = sorted(p.stem for p in Path(folder.os_path_to_read()).glob("*.lock"))
    ids = (name for name in names if SESSION.fullmatch(name))
    return [i for i in ids if not while_free(tenant, lock_path(tenant, i), lambda: None)]


def session_live(tenant: TenantContext, session: str) -> HandlerError:
    """SESSION_LIVE: somebody holds the lock of `session`, so it is open, or being finished."""
    where = "this process" if held_here(lock_path(tenant, session)) else "another process"
    return HandlerError(
        ErrorCategory.CONFLICT,
        "SESSION_LIVE",
        f"session {session} is held in {where}: it is open there, or being finished",
        "Only a session whose process is gone can be finished: close it where it runs "
        "(s.close()), or restart that kernel first. toft sessions list shows the open "
        "sessions.",
    )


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
    """The lock on `path` in `temp/` (a session's, or `temp/leftovers.lock`), or None when
    someone holds it. Release it with `toft.core.locks.drop`. TEMP_LOCK_FAILED, naming the
    file, when it can't be opened: a full disk, a folder in its place, a read-only file."""
    try:
        temp_folders.made(tenant, SESSIONS)
        # the temp scopes' folder too, as the session starts: a call's temp scope made and
        # discarded later (a dry run's) then leaves the tenant's folder as it was. A link
        # there is the doctor's to name (TEMP_LINKED): nothing is made through it
        if temp_folders.link_on_the_way(tenant, SCOPES) is None:
            temp_folders.made(tenant, SCOPES)
        return try_lock(path)
    except OSError as exc:
        failed = lock_failed(tenant, path, type(exc).__name__)
        if path_too_long(exc):
            failed.hint = LONG_PATHS_HINT
        raise failed from None


def lock_failed(tenant: TenantContext, path: Path, why: str) -> HandlerError:
    """TEMP_LOCK_FAILED: the lock at `path` can't be opened, for `why` (never the system's
    own words)."""
    name = f"temp/{path.relative_to(tenant.temp).as_posix()}"
    return HandlerError(
        ErrorCategory.RESOURCE,
        "TEMP_LOCK_FAILED",
        f"the lock {name} could not be opened ({why})",
        f"Remove {name} if it is a folder or a read-only file: toft makes it again. Else "
        f"check free disk space and the permissions of {tenant.temp}. Then try again.",
    )


def unusable(tenant: TenantContext) -> list[tuple[Path, HandlerError]]:
    """The lock files of `temp/` that no session can use, each with its TEMP_LOCK_FAILED: a
    folder (or anything else that is no file) in one's place, or a file toft may not write."""
    try:
        folder = temp_folders.folder(tenant, SESSIONS)
    except HandlerError:  # it leads elsewhere, which `storage.doctor` says of the folder
        folder = None
    names = [] if folder is None else sorted(os.listdir(folder.os_path_to_read()))
    paths = [tenant.temp / SESSIONS / name for name in names if name.endswith(".lock")]
    found = []
    for path in (tenant.temp / LEFTOVERS_LOCK, *paths):
        writable = os.access(path, os.W_OK)
        try:  # after: one that is still there now was no lock its session just removed
            is_file = stat.S_ISREG(os.stat(path).st_mode)
        except OSError:
            continue
        if not (is_file and writable):
            why = "it is read-only" if is_file else "it is no file"
            found.append((path, lock_failed(tenant, path, why)))
    return found
