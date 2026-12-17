"""Deleting a tree in a scope: each link and file as itself, each folder emptied first, all
through scoped paths (`toft.core.scoped_paths`), so a deletion acts in a folder it holds and
never follows a link. A link or junction is removed as itself, never what it leads to, and
one swapped in for a folder while it is emptied is refused at its use. Temp scopes use it;
emptying the trash will too.

A `Deadline` stops it between two deletions (`OutOfTime`): what is left stays as it is, for
the next try."""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from toft.core.scoped_paths import ScopedPath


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
        _delete(entry, lambda: entry.unlink(missing_ok=True))
        return
    # emptied through a path whose own folder is this one: a link swapped in for any folder
    # in it that leads out of it is refused at its use, never followed
    inside = ScopedPath(scope=holder.scope, folder=place, writable=True)
    if os.path.normcase(inside.os_path_to_read()) != os.path.normcase(place):
        _delete(entry, lambda: entry.unlink(missing_ok=True))  # a link swapped in meanwhile
        return
    _empty(inside, deadline)
    deadline.check()
    _delete(entry, entry.rmdir)


def _empty(folder: ScopedPath, deadline: Deadline) -> None:
    """Delete everything in `folder`: each link and file as itself, each folder emptied."""
    try:
        with os.scandir(folder.os_path_to_read()) as listing:
            found = [
                (e.name, e.is_dir(follow_symlinks=False) and not e.is_junction()) for e in listing
            ]
    except FileNotFoundError:
        return  # removed meanwhile
    for name, is_folder in found:
        entry = folder / name
        if is_folder:
            _empty(entry, deadline)
            deadline.check()
            _delete(entry, entry.rmdir)
        else:
            deadline.check()
            _delete(entry, lambda e=entry: e.unlink(missing_ok=True))


def _delete(entry: ScopedPath, act: Callable[[], None]) -> None:
    """`act()`, the deletion of `entry`; once more after making `entry` writable when it was
    refused for being read-only (Windows refuses to delete a read-only file; git writes its
    objects read-only). A link is never changed: that would change what it leads to. An
    entry that is gone already is fine."""
    try:
        try:
            act()
        except PermissionError:
            found = os.lstat(Path(entry.parent.os_path_to_read()) / entry.name)  # not followed
            link = stat.S_ISLNK(found.st_mode) or bool(getattr(found, "st_reparse_tag", 0))
            if link or found.st_mode & stat.S_IWRITE:
                raise
            os.chmod(entry.os_path_to_write(), stat.S_IMODE(found.st_mode) | stat.S_IWRITE)
            act()
    except FileNotFoundError:
        pass  # removed meanwhile, or the folder holding it was
