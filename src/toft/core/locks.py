"""OS file locks: an exclusive lock on a file that the OS drops when its handle closes or its
process dies, so it never goes stale (no pid or heartbeat to judge). Storage holds each
session's lock with them (`temp/sessions/<id>.lock`), and the runtimes module holds its
runtime locks in a `LockFolder`; a module may not import another one.

Two handles conflict even inside one process, on one thread or two: Windows (`msvcrt`) locks
per handle, and POSIX `flock` per open file description (an `fcntl` record lock would not)."""

from __future__ import annotations

import contextlib
import errno
import os
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, TYPE_CHECKING

from toft.core.ids import new_id
from toft.core.interrupts import finishes
from toft.core.names import is_segment, validate_segment
from toft.core.paths import PRIVATE, while_held

if TYPE_CHECKING:
    from toft.core.tenant import TenantContext

POLL_S = 0.05
GATE = "change.lock"  # a LockFolder's gate
USE = "use-{}.lock"  # a LockFolder's use lock, by its id
USES = USE.format("*")
MAKE_TRIES = 3  # a lock makes its folder again this often when something deletes it meanwhile
# what flock (EWOULDBLOCK) and Windows (EACCES) say of a lock that someone else holds
_HELD = {errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES}


class NoLocks(OSError):
    """The system can't lock a file there at all: some shares and mounted folders."""


def try_lock(path: Path, *, denied_s: float | None = None) -> IO[bytes] | None:
    """An exclusive OS lock on `path` (created if missing): the open handle, or None when
    someone else holds it, or when the system locks no file there (`lock_or_say` tells the two
    apart). Release it with `unlock` (or `drop`). A path that can't be opened at all raises its
    OSError; `denied_s` is how long Windows' refusal is tried again first (by default as
    `while_held` does; 0 where another look comes later, or where nobody else knows of the path)."""
    try:
        return lock_or_say(path, denied_s=denied_s)
    except NoLocks:
        return None


def lock_or_say(path: Path, *, denied_s: float | None = None) -> IO[bytes] | None:
    """`try_lock`, for who tries again until it has the lock: NoLocks where no try will ever get
    it, and None only while someone else has the file."""
    fh = _opened(path, denied_s)
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)  # flock: also excludes this process
            if not _still_there(fh, path):
                fh.close()  # nobody else checks a lock on a file that is gone: the caller retries
                return None
    except OSError as exc:
        fh.close()
        if exc.errno in _HELD:
            return None
        raise NoLocks(exc.errno, os.strerror(exc.errno or 0)) from None
    except BaseException:  # Ctrl-C: whoever keeps what it raised keeps the open file with it
        unlock(fh)
        raise
    return fh


def _opened(path: Path, denied_s: float | None) -> IO[bytes]:
    """`path` open, for its lock. Windows refuses to open a file another process is removing
    just then (`drop`; a PermissionError): it is gone a moment later, so it is tried again,
    for up to `denied_s`. A folder in its place or a read-only file raises at once."""

    def passing(_: PermissionError) -> bool:
        return os.name == "nt" and not refused(path)

    return while_held(lambda: open(path, "a+b"), passing=passing, for_s=denied_s)


def refused(path: Path) -> bool:
    """Whether what is at `path` can never be opened to write: a folder, a read-only file. A
    file being removed can't be looked at, or is gone."""
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return False
    return not stat.S_ISREG(mode) or not mode & stat.S_IWRITE


def _still_there(fh: IO[bytes], path: Path) -> bool:
    """Whether `path` is still the file `fh` opened. POSIX lets another process remove it
    (`drop`), and make a new one, between our open and our lock; Windows refuses to remove
    a file that is open. A path that can't be looked at at all (gone, its folder gone, a
    permission) counts as not there: the lock can't be shown to be the one others check."""
    try:
        return os.path.samestat(os.fstat(fh.fileno()), os.stat(path))
    except OSError:
        return False


@finishes  # a press as it begins would leave the lock with whoever keeps what the press raised
def unlock(fh: IO[bytes]) -> None:
    """Release a lock `try_lock` took, now, and close its handle. Windows frees a lock only
    some time after its handle closes, so the byte is unlocked first."""
    try:
        if os.name == "nt":
            import msvcrt

            with contextlib.suppress(OSError):  # not locked (any more): closing is enough
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        fh.close()  # POSIX: closing the descriptor releases the flock at once


def drop(fh: IO[bytes], path: Path) -> None:
    """Release a lock and remove its file. POSIX removes it while still holding the lock,
    and a lock someone takes on it afterwards, through a handle opened before, is refused
    (`try_lock` checks the file is still there); Windows cannot remove an open file, so it
    unlocks first (a file someone opened meanwhile stays, for its next taker to remove)."""
    if os.name != "nt":
        with contextlib.suppress(OSError):
            path.unlink()
    unlock(fh)
    if os.name == "nt":
        with contextlib.suppress(OSError):
            path.unlink()


def wait_for[T](
    take: Callable[[], T | None],
    *,
    wait_s: float,
    every_s: float = POLL_S,
    waiting: Callable[[], None] | None = None,
) -> T | None:
    """`take()` again every `every_s` seconds until it gives a lock (anything but None) or
    `wait_s` seconds have passed: the lock, or None, for the caller to say who holds it.
    `waiting` is called once, when the first try fails, to say what it waits for."""
    deadline = time.monotonic() + wait_s
    while (got := take()) is None:
        if waiting is not None:  # before the deadline: a slow first try may use the wait up
            waiting()
            waiting = None
        if time.monotonic() >= deadline:
            return None
        time.sleep(every_s)
    return got


@dataclass(frozen=True)
class LockFolder:
    """A folder of locks a module keeps in a tenant's temp folder `temp`, `<area>/<name>/`
    (the runtimes module's, `runtimes/<runtime>/`), or in a folder of its own (dataset's, in
    a lake): a gate, `change.lock`, that one holder takes at a time, a `use-<id>.lock` for
    each use, which many hold at once, and any other lock by its name. The module never
    touches its files (only storage and the tenant module place folders): these methods do,
    and each raises the OSError of a file or folder it can't open.

    Taking a lock makes what is missing of the folder, `temp` too (someone may have deleted
    it), each at 0700 like every tenant folder, but nothing above `temp`: a tenant that is
    gone is an error, not a folder to make. `area` and `name` are segments, never paths
    (INVALID_NAME otherwise)."""

    temp: Path
    area: str
    name: str

    def __post_init__(self) -> None:
        validate_segment(self.area, "a lock folder's area")
        validate_segment(self.name, "a lock folder's name")

    @classmethod
    def of(cls, tenant: TenantContext, area: str, name: str) -> LockFolder:
        """`name`'s lock folder in `area`, in `tenant`'s temp folder."""
        return cls(tenant.temp, area, name)

    @classmethod
    def in_area(cls, tenant: TenantContext, area: str) -> list[LockFolder]:
        """The lock folders `area` holds in `tenant`'s temp folder, by name, for a module to
        delete those of things that are gone. A folder whose name is no segment is never
        one."""
        validate_segment(area, "a lock folder's area")
        root = tenant.temp / area
        names = sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
        return [cls(tenant.temp, area, n) for n in names if is_segment(n)]

    @property
    def path(self) -> Path:
        return self.temp / self.area / self.name

    def take_gate(self) -> IO[bytes] | None:
        """The gate's lock, or None while someone else holds it."""
        return self._take(self.path / GATE)

    def gate_held(self) -> bool:
        """Whether someone holds the gate now. A look: it makes no folder and no file, and holds
        the gate for a moment only."""
        if not (gate := self.path / GATE).is_file():
            return False
        try:
            fh = try_lock(gate)
        except FileNotFoundError:  # its folder was removed meanwhile
            return False
        if fh is None:
            return True
        unlock(fh)
        return False

    def take(self, name: str) -> IO[bytes] | None:
        """The folder's lock `<name>.lock` (`name` a segment), or None while someone else
        holds it."""
        validate_segment(name, "a lock's name")
        return self._take(self.path / f"{name}.lock")

    def take_use(self, use: str | None = None) -> tuple[IO[bytes], Path] | None:
        """A new use lock and its file, named by the id `use` (a new one when it is None), or
        None when the file system refuses to lock a file nobody else knows of."""
        use = new_id() if use is None else validate_segment(use, "a use's id")
        path = self.path / USE.format(use)
        fh = self._take(path)
        return None if fh is None else (fh, path)

    def uses(self) -> list[str]:
        """The ids of the use locks someone holds. Those nobody holds (their process ended)
        are removed on the way."""
        first, last = USES.split("*")
        held = [p.name for p in sorted(self.path.glob(USES)) if not _free(p)]
        return [name.removeprefix(first).removesuffix(last) for name in held]

    def held_uses(self) -> int:
        """How many use locks someone holds (`uses`)."""
        return len(self.uses())

    def _take(self, path: Path) -> IO[bytes] | None:
        """`try_lock(path)`, its folder made first. Something may delete the folder between
        the two: then both again, up to MAKE_TRIES times (a path too long to open fails the
        same way each time)."""
        for _ in range(MAKE_TRIES - 1):
            self.make()
            with contextlib.suppress(FileNotFoundError):
                return try_lock(path)
        self.make()
        return try_lock(path)

    def make(self) -> None:
        """The folder, with what is missing of `temp/<area>/`, each at 0700; never anything
        above `temp`."""
        for made in (self.temp, self.temp / self.area, self.path):
            if not made.is_dir():
                made.mkdir(mode=PRIVATE, exist_ok=True)  # another process may make it meanwhile
                made.chmod(PRIVATE)  # mkdir's mode is masked by umask

    def remove(self, *, users: str = "another process") -> str | None:
        """Delete the folder, once nobody holds a lock in it (what it locked is gone): it
        takes the gate first, so nobody takes one while its files go. Returns why it stays
        (someone holds a lock there, or a file there can't be looked at or deleted), else
        None; `users` says who holds a use lock, in the owner's words. It never raises: a
        folder left is harmless, for the next remove to delete."""
        path = self.path
        if not path.is_dir():
            return None
        try:
            gate = try_lock(path / GATE)
        except OSError as exc:
            return f"its locks can't be looked at ({type(exc).__name__})"
        if gate is None:
            return "another process holds its change lock"
        try:
            held = [p.name for p in sorted(path.glob(USES)) if not _free(p)]
        except OSError as exc:
            unlock(gate)
            return f"its locks can't be looked at ({type(exc).__name__})"
        if held:
            unlock(gate)
            return f"{held[0]} is held by {users}"
        drop(gate, path / GATE)
        try:
            path.rmdir()
        except OSError as exc:  # Windows: a file someone opened meanwhile can't go
            return (
                f"it can't be deleted ({type(exc).__name__}): another process has a file in it open"
            )
        return None


def _free(path: Path) -> bool:
    """Whether nobody holds use lock `path`; a free one is removed. One that can't be opened
    now (its holder is removing it) counts as held until the next look."""
    try:
        fh = try_lock(path)
    except OSError:
        return False
    if fh is None:
        return False
    drop(fh, path)
    return True
