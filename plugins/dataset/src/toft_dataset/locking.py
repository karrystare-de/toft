"""A lake table's locks (light: no driver): what keeps its contract, and the table itself, as a
write found them until the write has committed.

They are files in the lake, in `toft.locks/<table>/` beside the table (a `LockFolder` of
`toft.core.locks`; no table's name holds a dot, so none is ever taken for one). Not in the
table's own folder: a drop holds them while that folder moves away.

- **Every write** holds a lock of its own from before it reads the contract until it has
  committed (`writing`). Many are held at once: no write waits for another here.
- **What changes a table's contract or its place** (a contract set or cleared, a drop, a
  restore, the doctor's repair) holds the change lock (`changing`). It waits for the writes
  under way, then gives up (TABLE_BUSY, naming their runs), and a write that starts meanwhile
  waits for it. So no write commits under other rules than the ones it tested, and none makes
  a dropped table again.
- **A write under a contract** holds the write lock too, while it tests the rows and commits
  (`one_write`): two can't both pass a `unique` rule with the same rows.
- **The contract's stamp** (`contract-<id>.stamp`, an empty file) has a new id after each
  change. A job reads the contract as it is planned and writes later, where it can ask main
  nothing: it asks for the rules by the stamp it finds then, and only the planned one has an
  answer.

The OS frees a lock when its process ends, however it ends, so none goes stale: a file left by
a process that was killed harms nothing, and the next look removes it."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator

from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id, new_id
from toft.core.locks import LockFolder
from toft.core.scoped_paths import ScopedPath
from toft_dataset.refs import Located

LOCKS = "toft.locks"  # in the lake's folder: a folder for each table that was written
STAMP = "contract-{}.stamp"  # its id is in its name: a look at it opens no file
CHANGE, WRITE = "change", "write"  # the locks one holder takes at a time (`<name>.lock`)
_LOCK_FILES = (f"{CHANGE}.lock", f"{WRITE}.lock")
CHANGE_WAIT_S = 5.0  # how long a change waits for the writes under way, or another change
WRITE_WAIT_S = 60.0  # how long a write waits for a change, or for another checked write


@contextlib.contextmanager
def writing(found: Located, run_id: str) -> Iterator[str | None]:
    """A write's hold on its table, named by its run: no change of the contract or the table
    starts until the block ends. It yields the contract's stamp. TABLE_BUSY when a change
    holds the table for longer than `WRITE_WAIT_S`."""
    folder = _folder(found)
    with _one_at_a_time(found, folder, CHANGE, wait_s=WRITE_WAIT_S), _failing(found):
        use = folder.take_use(run_id.lower())
        if use is None:  # a new file nobody else knows of: a file system that locks nothing
            raise PermissionError
        stamp = stamp_of(found)
    try:
        yield stamp
    finally:
        locks.drop(*use)


@contextlib.contextmanager
def changing(found: Located) -> Iterator[None]:
    """Hold off every write of the table while the block changes its contract or its place:
    TABLE_BUSY, naming the runs, when one is still under way after `CHANGE_WAIT_S`. The new
    stamp comes first: a change cut short leaves planned jobs refused, never unchecked."""
    folder = _folder(found)
    with _one_at_a_time(found, folder, CHANGE, wait_s=CHANGE_WAIT_S):
        with _failing(found):
            under_way: list[str] = []

            def none_left() -> bool | None:
                under_way[:] = folder.uses()
                return None if under_way else True

            if locks.wait_for(none_left, wait_s=CHANGE_WAIT_S) is None:
                raise _being_written(found, under_way)
            _restamp(_place(found))
        yield


@contextlib.contextmanager
def unchanged(found: Located) -> Iterator[str | None]:
    """For a plan: the contract's stamp, and no change until the block has read the contract it
    is of. A table given to read (a dry run, an explain) is held by nothing: what it plans is
    never committed."""
    if not found.path.writable:
        yield stamp_of(found)
        return
    with _one_at_a_time(found, _folder(found), CHANGE, wait_s=WRITE_WAIT_S):
        yield stamp_of(found)


@contextlib.contextmanager
def one_write(found: Located) -> Iterator[None]:
    """The table's write lock: one write under a contract at a time, each other waiting up to
    `WRITE_WAIT_S` for it (TABLE_BUSY)."""
    with _one_at_a_time(found, _folder(found), WRITE, wait_s=WRITE_WAIT_S):
        yield


def stamp_of(found: Located) -> str | None:
    """The contract's stamp: None for a table whose contract never changed. A name toft did
    not write there is none."""
    with _failing(found):
        return "+".join(_stamps(_place(found))) or None


def _stamps(place: ScopedPath) -> list[str]:
    """The ids of the stamps in a table's lock folder: one, unless a change was cut short."""
    first, last = STAMP.split("{}")
    try:
        names = [path.name for path in place.iterdir()]
    except FileNotFoundError:
        return []
    ids = [name.removeprefix(first).removesuffix(last) for name in names]
    return sorted(one for one in ids if is_id(one) and STAMP.format(one) in names)


def _restamp(place: ScopedPath) -> None:
    """A new stamp, then the old one removed: one that stays (another program has it open)
    makes no two contracts look the same."""
    old = _stamps(place)
    (place / STAMP.format(new_id())).write_bytes(b"")
    for one in old:
        with contextlib.suppress(OSError):
            (place / STAMP.format(one)).unlink()


def blocked(folder: ScopedPath) -> str | None:
    """The name of what stands in a table's lock folder where toft needs a file it can write:
    a folder, a link or a read-only file at a lock's name. None: nothing."""
    return next((name for name in _LOCK_FILES if _unusable(folder / name)), None)


def _unusable(path: ScopedPath) -> bool:
    try:
        return path.is_link() or (path.lexists() and locks.refused(path.os_path_itself()))
    except (OSError, HandlerError):
        return True


def _place(found: Located) -> ScopedPath:
    return found.lake_root / LOCKS / found.ref.table


def _folder(found: Located) -> LockFolder:
    """The table's lock folder (each lock makes it when it is missing), reached through its
    scope, so a link on the way out of the lake is refused (PATH_OUTSIDE_SCOPE); one at a
    lock's own name is no lock (TABLE_LOCK_FAILED)."""
    place = _place(found)
    with _failing(found):
        if not found.lake_root.is_dir():
            raise FileNotFoundError  # the lake's folder is not a lock's to make
        real = place.os_path_to_write()
        if any((place / name).is_link() for name in _LOCK_FILES):
            raise PermissionError
    return LockFolder(real.parent.parent, LOCKS, found.ref.table)


@contextlib.contextmanager
def _one_at_a_time(
    found: Located, folder: LockFolder, name: str, *, wait_s: float
) -> Iterator[None]:
    """The table's lock `name`, held until the block ends; TABLE_BUSY when someone else holds
    it for longer than `wait_s`."""
    with _failing(found):
        handle = locks.wait_for(lambda: folder.take(name), wait_s=wait_s)
    if handle is None:
        raise _held(found, name, wait_s)
    try:
        yield
    finally:
        locks.drop(handle, folder.path / f"{name}.lock")


@contextlib.contextmanager
def _failing(found: Located) -> Iterator[None]:
    """An OSError as TABLE_LOCK_FAILED: the system refused a lock's file, or its folder; by
    the error's type only, as its message holds a path."""
    try:
        yield
    except OSError as exc:
        where = f"{LOCKS}/{found.ref.table}"
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "TABLE_LOCK_FAILED",
            f"the locks of {found.ref.name} could not be taken ({type(exc).__name__})",
            f"They are files in {where} in the lake's folder (toft storage show {found.scope} "
            "gives its path). Make sure the disk has space and toft can write there. If "
            f"something in {where} is in the way (toft dataset doctor names it), delete that "
            "folder while nothing writes the table: toft makes it again.",
        ) from None


def _held(found: Located, name: str, wait_s: float) -> HandlerError:
    if name == WRITE:
        what = "is being written by another call, and a table with a contract takes one at a time"
    else:
        what = "is being changed by another call (its contract, a drop or a restore)"
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TABLE_BUSY",
        f"{found.ref.name} {what}",
        f"This call waited {wait_s:g} s. Run it again when the other one is done.",
    )


def _being_written(found: Located, uses: list[str]) -> HandlerError:
    """TABLE_BUSY for a change, naming the runs that write the table: a use's id starts with
    the run a user can find (`handlers._hold`)."""
    runs = sorted({use.partition("-")[0].upper() for use in uses})
    shown = ", ".join(runs[:3]) + (f" and {len(runs) - 3} more" if len(runs) > 3 else "")
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TABLE_BUSY",
        f"{found.ref.name} is being written by run{'s' * (len(runs) != 1)} {shown}, under the "
        "contract it has now",
        f"This call waited {CHANGE_WAIT_S:g} s. Run it again when the write is done, or stop "
        f"the write first: toft runs cancel {runs[0]} ends a job (toft runs show {runs[0]} "
        "says what it is).",
    )
