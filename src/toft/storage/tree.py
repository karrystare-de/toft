"""Deleting a tree in a scope: each link and file as itself, each folder emptied first, all
through scoped paths (`toft.core.scoped_paths`), so a deletion acts in a folder it holds and
never follows a link. A link or junction is removed as itself, never what it leads to, and
one swapped in for a folder while it is emptied is refused at its use. Temp scopes use it,
and so does `gc`, which empties the trash.

On Windows what lies in the folder is asked for by the long form of its path, whatever the
system's setting: what is trashed lies some 40 letters deeper than it did in its scope, so with
long paths off a file that could be made there can't be named here in the plain way.

A `Deadline` stops it between two deletions (`OutOfTime`): what is left stays as it is, for
the next try."""

from __future__ import annotations

import errno
import os
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from toft.core.paths import long_form, path_too_long, same_path
from toft.core.scoped_paths import ScopedPath


class ReadOnlyLink(PermissionError):
    """A read-only file with another name (a hard link) that this Windows can't delete as it
    is: making it writable would make the file's other names writable too, so it stays."""


class OutOfTime(Exception):
    """The time a deletion had ran out; what is left is as it was."""


@dataclass(frozen=True)
class Deadline:
    """When a deletion stops: `at` on `clock` (None: never)."""

    at: float | None = None
    clock: Callable[[], float] = time.monotonic

    @classmethod
    def within(cls, seconds: float | None, clock: Callable[[], float] = time.monotonic) -> Deadline:
        return cls(None if seconds is None else clock() + seconds, clock)

    def check(self) -> None:
        """OutOfTime once the time is up."""
        if self.at is not None and self.clock() >= self.at:
            raise OutOfTime


NO_LIMIT = Deadline()


def remove_tree(holder: ScopedPath, name: str, deadline: Deadline = NO_LIMIT) -> None:
    """Remove `name` in the folder `holder`: a link (or junction) or a file as itself, never
    what a link leads to; a folder with everything in it. What is gone already (another
    session's sweep removed it meanwhile) is fine. Past `deadline` it stops (OutOfTime)."""
    place = Path(holder.os_path_to_read()) / name
    if not os.path.lexists(place):
        return
    entry = holder / name
    if os.path.islink(place) or os.path.isjunction(place) or not os.path.isdir(place):
        deadline.check()
        _delete(entry, lambda: entry.unlink(missing_ok=True, read_only_too=True))
        return
    inside = _rooted(holder.scope, place)
    if inside is None:
        _delete(entry, lambda: entry.unlink(missing_ok=True))
        return
    _empty(inside, deadline)
    deadline.check()
    _delete(entry, entry.rmdir)


def _rooted(scope: str, place: Path) -> ScopedPath | None:
    """Folder `place` as a path whose own folder it is: a link swapped in for any folder in it
    that leads out of it is refused at its use, never followed. None when a link was swapped in
    for `place` itself. All in it is asked for by the long form of its path."""
    place = long_form(place)
    inside = ScopedPath(scope=scope, folder=place, writable=True)
    return inside if same_path(inside.os_path_to_read(), place) else None


def _empty(folder: ScopedPath, deadline: Deadline) -> None:
    """Delete everything in `folder`: each link and file as itself, each folder emptied. Its
    entries are the folder's own listing, never paths made from their names: one may have a
    name toft can't serve (`CON.txt`, `a:b`, one spelled decomposed or that ends in a dot), and
    goes all the same."""
    try:
        real = folder.os_path_to_read()
        with os.scandir(real) as listing:
            folders = {
                e.name for e in listing if e.is_dir(follow_symlinks=False) and not e.is_junction()
            }
        found = list(folder.iterdir())
    except FileNotFoundError as exc:
        if path_too_long(exc):
            raise
        return  # removed meanwhile
    for entry in found:
        if entry.name in folders:
            # a name toft can't serve is no path to look into; the folder itself is one
            inside = entry if entry.note is None else _rooted(folder.scope, Path(real) / entry.name)
            if inside is None:
                _delete(entry, lambda e=entry: e.unlink(missing_ok=True))
                continue
            _empty(inside, deadline)
            deadline.check()
            _delete(entry, entry.rmdir)
        else:
            deadline.check()
            _delete(entry, lambda e=entry: e.unlink(missing_ok=True, read_only_too=True))


def _delete(entry: ScopedPath, act: Callable[[], None]) -> None:
    """`act()`, the deletion of `entry`. A file is deleted as it is, read-only too (git
    writes its objects read-only). Where Windows can't do that (before Windows 10 1809),
    `act()` runs once more after making `entry` writable, when it is a file with no other
    name or a folder: a hard link's read-only mark is its other names' too (`ReadOnlyLink`),
    and a link is never changed, as that would change what it leads to. On POSIX a mode
    never stops a deletion, so none is changed. An entry that is gone already is fine; one past the
    limit of a path only looks so to Windows, and raises."""
    try:
        try:
            act()
        except PermissionError:
            found = os.lstat(Path(entry.parent.os_path_to_read()) / entry.name)  # not followed
            link = stat.S_ISLNK(found.st_mode) or bool(getattr(found, "st_reparse_tag", 0))
            if os.name != "nt" or link or found.st_mode & stat.S_IWRITE:
                raise
            if not stat.S_ISDIR(found.st_mode) and found.st_nlink > 1:
                raise ReadOnlyLink(
                    errno.EACCES, "a read-only hard link this Windows can't delete as it is",
                    entry.name,
                ) from None  # fmt: skip
            os.chmod(entry.os_path_to_write(), stat.S_IMODE(found.st_mode) | stat.S_IWRITE)
            act()
    except FileNotFoundError as exc:
        if path_too_long(exc):
            raise
        # removed meanwhile, or the folder holding it was
