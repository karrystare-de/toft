"""Runtime locks (the design, "Settled when it was built (Task 15a)", Locks): a runtime is
never changed while a call or an open cursor uses it. Calls and open cursors share a
runtime; a change has it alone.

They are exclusive OS locks (`toft.core.locks`), which the OS drops when a process dies, in
the runtime's lock folder, `tenants/<t>/temp/runtimes/<name>/` (a `LockFolder`, whose
methods touch its files: the module never does):
- `change.lock` is the gate. A change holds it from start to end. Taking a use lock takes it
  for a moment too, so no call starts while a change waits or runs.
- `use-<id>.lock` is one call's or one open cursor's hold: each holder locks its own file. A
  change that holds the gate waits until no `use-*` file is locked by anyone (`drain`), and
  removes the files nobody holds (their process ended).

Both wait up to `busy_wait_s`, then raise RUNTIME_BUSY; `say` is told once when a wait
starts. The locks hold between threads of one process as well as between processes: two
handles on one file conflict on Windows and POSIX alike. The folder is the module's own, in
the tenant's temp folder (like storage's session locks, `temp/sessions/`), never inside a
runtime's scope: storage alone writes there."""

from __future__ import annotations

import time
import weakref
from collections.abc import Callable
from pathlib import Path
from typing import IO, Self

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import POLL_S, LockFolder, drop, unlock, wait_for
from toft.core.paths import LONG_PATHS_HINT, path_too_long, shown_home
from toft.core.tenant import TenantContext
from toft.runtimes.names import check_name, usable

FOLDER = "runtimes"  # tenants/<t>/temp/runtimes/<name>/

Say = Callable[[str], None]  # told what a wait waits for, when it starts


def folder(tenant: TenantContext, name: str) -> LockFolder:
    """Runtime `name`'s lock folder. `name` is a runtime's name, never a path: one the rule
    refuses is INVALID_NAME (`check_name`), a runtime's row made before a name was reserved
    (`com0`) too."""
    check_name(name)
    return LockFolder.of(tenant, FOLDER, name)


def folders(tenant: TenantContext) -> list[LockFolder]:
    """The runtime lock folders there are, for runtimes gc to delete those of runtimes that
    are gone. A folder no runtime could be named after is never one."""
    return [w for w in LockFolder.in_area(tenant, FOLDER) if usable(w.name)]


def remove(where: LockFolder) -> str | None:
    """Delete the lock folder of a runtime that is gone (`runtimes remove`), after its change
    lock was released: it takes the change lock again, so nobody holds it while its files
    go. Returns why the folder stays (another process holds a lock in it, or a file there
    can't be deleted), else None. It never raises: a folder left is harmless, and the next
    `runtimes gc` tries again."""
    return where.remove(users="a call or an open cursor")


class UseLock:
    """One call's or one open cursor's hold on a runtime: no change runs while it is held.
    Release it once, with `release()` or at the end of a `with` block; a second release does
    nothing, and one dropped without a release is released when it is garbage-collected. So
    the call that took it can hand it to the cursor it opens."""

    def __init__(self, name: str, path: Path, fh: IO[bytes]) -> None:
        self.name = name
        self.path = path
        self._release = weakref.finalize(self, drop, fh, path)

    @property
    def held(self) -> bool:
        return self._release.alive

    def release(self) -> None:
        self._release()  # runs at most once, whichever thread or finalizer calls it first

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()

    def __repr__(self) -> str:
        return f"UseLock({self.name!r}, held={self.held})"


class ChangeLock:
    """The gate of runtime `name`: no other change, and no new call, until it is released.
    Before it changes the runtime, a change calls `drain()`, which waits for the calls and
    cursors using it to end. `downgrade()` turns it into a use lock for the call that made the
    runtime ready, without letting a change in between."""

    def __init__(
        self, where: LockFolder, fh: IO[bytes], deadline: float, wait_s: float, say: Say | None
    ) -> None:
        self.name = where.name
        self.where = where
        self._deadline = deadline
        self._wait_s = wait_s
        self._say = say
        self._drained = False
        self._said = False  # the wait line is said once per wait, not once per look
        self._release = weakref.finalize(self, unlock, fh)

    @property
    def held(self) -> bool:
        return self._release.alive

    def drain(self) -> None:
        """Wait until no call or cursor uses the runtime (RUNTIME_BUSY when the change's wait
        runs out). Use files nobody holds are removed on the way."""
        while not self._drained:
            held = _locked(self.where, self.where.held_uses)
            if not held:
                self._drained = True
                continue
            # said before the deadline is looked at: the change's own setup may have used the
            # whole wait up, and the person still learns what held them up
            if not self._said and self._say is not None:
                self._say(
                    f"waiting for {_holders(held)} using it to end (up to {self._wait_s:g} s)"
                )
            self._said = True
            if time.monotonic() >= self._deadline:
                raise _in_use(self.name, held, self._wait_s)
            time.sleep(POLL_S)

    def downgrade(self) -> UseLock:
        """A use lock for the caller, then the gate released."""
        try:
            return _use(self.where)
        finally:
            self.release()

    def release(self) -> None:
        self._release()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()

    def __repr__(self) -> str:
        return f"ChangeLock({self.name!r}, held={self.held})"


def for_change(where: LockFolder, *, wait_s: float, say: Say | None = None) -> ChangeLock:
    """The gate of the runtime whose lock folder is `where`, waiting up to `wait_s` seconds
    for another change to end (RUNTIME_BUSY then)."""
    deadline = time.monotonic() + wait_s

    def waiting() -> None:
        if say is not None:
            say(f"waiting for another command changing it (up to {wait_s:g} s)")

    fh = wait_for(lambda: _locked(where, where.take_gate), wait_s=wait_s, waiting=waiting)
    if fh is None:
        raise _being_changed(where.name, wait_s)
    return ChangeLock(where, fh, deadline, wait_s, say)


def for_use(where: LockFolder, *, wait_s: float, say: Say | None = None) -> UseLock:
    """A use lock on the runtime whose lock folder is `where`, waiting up to `wait_s` seconds
    for a change to end (RUNTIME_BUSY then)."""
    return for_change(where, wait_s=wait_s, say=say).downgrade()


def _use(where: LockFolder) -> UseLock:
    got = _locked(where, where.take_use)
    if got is None:  # a new file nobody else knows of: only a broken file system refuses it
        raise _lock_failed(where, "it is locked already")
    fh, path = got
    return UseLock(where.name, path, fh)


def _locked[T](where: LockFolder, take: Callable[[], T]) -> T:
    """`take()`, its OSError said as PATH_TOO_LONG or RUNTIME_LOCK_FAILED."""
    try:
        return take()
    except OSError as exc:
        if path_too_long(exc, where.path):
            raise _too_long(where) from None
        raise _lock_failed(where, type(exc).__name__) from None


def _holders(count: int) -> str:
    return "1 call or open cursor" if count == 1 else f"{count} calls or open cursors"


def _being_changed(name: str, wait_s: float) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "RUNTIME_BUSY",
        f"runtime {name} is being changed by another toft command (waited {wait_s:g} s)",
        f"Another toft command is installing into or rebuilding runtime {name}: wait for it "
        "to finish, then run this again. To wait longer, raise the runtimes busy_wait_s config.",
    )


def _in_use(name: str, holders: int, wait_s: float) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "RUNTIME_BUSY",
        f"runtime {name} is in use ({_holders(holders)}), so it can't be changed "
        f"(waited {wait_s:g} s)",
        f"It is held by a notebook or another toft command using runtime {name}: close its "
        "open cursors (or the notebook), or wait for its calls to end, then run this again. To "
        "wait longer, raise the runtimes busy_wait_s config.",
    )


def _lock_failed(where: LockFolder, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "RUNTIME_LOCK_FAILED",
        f"runtime {where.name}'s lock could not be taken ({why})",
        f"Check free disk space and the permissions of {shown_home(where.path)} (the "
        "runtime's lock folder; nothing else is kept there), then run this again.",
    )


def _too_long(where: LockFolder) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "PATH_TOO_LONG",
        f"runtime {where.name}'s lock folder has a path longer than the system allows",
        LONG_PATHS_HINT,
    )
