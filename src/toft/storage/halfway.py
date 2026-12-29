"""What a program that was ended part way leaves in a project that would hold up the next one, made
good: the lock files of a git (`GitLocks`), and packages that uv had half installed or half taken
out (`drop_half_installed`). A project's own files are `toft.storage.putback`'s."""

from __future__ import annotations

import csv
import os
import sys
import time
from collections.abc import Collection, Iterator
from pathlib import Path

from toft.core.checkout import normal
from toft.core.errors import HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.storage import tree

# git commands that Cancel may end: they change no file that the owner works on, and the index
# only as they end, in one step
STOPPABLE = frozenset({
    "add", "blame", "cat-file", "describe", "diff", "fetch", "fsck", "gc", "grep", "log",
    "ls-files", "ls-remote", "ls-tree", "push", "reflog", "rev-list", "rev-parse", "shortlog",
    "show", "stage", "status",
})  # fmt: skip
GIT_GOES_ON = (
    "git may be changing the project's files, which would be left half changed (add, fetch, push "
    "and what only reads can be cancelled)."
)
INDEX_LOCK = "index.lock"
# the commands above that never take the index's lock: one that came meanwhile is another git's
_NO_INDEX = STOPPABLE - {"add", "diff", "stage", "status"}
# of the maintenance that git starts by itself after a commit or a fetch. It goes on once that git
# has ended, and no other git waits for its lock. On Windows alone a fetch waits for it to end
_MAINTENANCE_LOCK = "maintenance.lock"
_WITH_MAINTENANCE = frozenset({"fetch"} if sys.platform == "win32" else ())
DIST_INFO = ".dist-info"
PASSING_S = 1.0  # a lock of another git's that is short has gone by then
_LOOK_S = 0.05
_OBJECTS = 2  # the length of a folder's name in .git/objects that holds objects alone


class GitLocks:
    """The lock files in the git folder of a project, from before a git starts there. `files` is
    the project's folder, `git_folder` the one of its repository (None without one)."""

    def __init__(self, files: ScopedPath, root: Path, git_folder: Path | None) -> None:
        self._files, self._root, self._folder = files, root, git_folder
        self._before = self._there()

    def in_the_way(self) -> list[str]:
        """The locks that were there before and still are: git goes on past none of them."""
        both = self._before & self._there()
        return self._said({lock for lock in both if not _of_maintenance(lock)})

    def drop(self, command: str) -> None:
        """git `command` was ended part way: take away the locks it left. One that was there
        before stays, as does one another git has open or that `command` never takes, such as
        that of git's own maintenance."""
        until = time.monotonic() + PASSING_S
        while (left := self._left(command)) and time.monotonic() < until:
            time.sleep(_LOOK_S)
        for name in self._said(left):
            try:
                self._files.joinpath(*name.split("/")).unlink(missing_ok=True)
            except (OSError, HandlerError):
                _say(f"git left {name}, which toft could not take away: delete it by hand")
            else:
                _say(f"took away {name}, which git left as it was ended")

    def _left(self, command: str) -> set[Path]:
        since = self._there() - self._before
        if command in _NO_INDEX:
            since = {lock for lock in since if lock.name != INDEX_LOCK}
        if command in _WITH_MAINTENANCE:
            return since
        return {lock for lock in since if not _of_maintenance(lock)}

    def _there(self) -> set[Path]:
        return set() if self._folder is None else set(_locks(self._folder))

    def _said(self, locks: set[Path]) -> list[str]:
        """Each by its path in the project; the whole path of one outside it (a worktree's)."""
        return sorted(Path(os.path.relpath(lock, self._root)).as_posix() for lock in locks)


def _of_maintenance(lock: Path) -> bool:
    return lock.name == _MAINTENANCE_LOCK and lock.parent.name == "objects"


def _locks(folder: Path) -> Iterator[Path]:
    for at, folders, names in os.walk(folder):
        if os.path.basename(at) == "objects":
            folders[:] = [name for name in folders if len(name) != _OBJECTS]
        yield from (Path(at, name) for name in names if name.endswith(".lock"))


def drop_half_installed(venv: ScopedPath) -> bool:
    """Take out of `venv` what says that a package is installed when some of its files are not
    there, or not whole: uv goes by that alone, so its next sync would leave the package broken,
    and now installs it. Gives whether there was one."""
    half = [info for packages, info in _infos(venv) if not _whole(packages, info)]
    for info in half:
        tree.remove_tree(info.parent, info.name)
        _say(f"{info.name.removesuffix(DIST_INFO)} was half installed: it goes in anew")
    return bool(half)


def not_whole(venv: ScopedPath, names: Collection[str]) -> list[str]:
    """Which of the packages `names` (each `normal`) are not in `venv`, or not with all their files.
    It looks at the size of each file of theirs, and reads none."""
    there = {normal(info.name.partition("-")[0]): at for at in _infos(venv) if (info := at[1])}
    return sorted(name for name in names if name not in there or not _whole(*there[name]))


def _infos(venv: ScopedPath) -> Iterator[tuple[ScopedPath, ScopedPath]]:
    """Of each package that `venv` says is installed: the folder that it is in, and its
    `.dist-info`."""
    if venv.is_link() or not venv.is_dir():
        return
    for packages in _site_packages(venv):
        for info in packages.iterdir():
            if info.name.endswith(DIST_INFO):
                yield packages, info


def _site_packages(venv: ScopedPath) -> Iterator[ScopedPath]:
    if sys.platform == "win32":
        found = [venv / "Lib" / "site-packages"]
    else:
        lib = venv / "lib"
        found = [one / "site-packages" for one in lib.iterdir()] if lib.is_dir() else []
    yield from (folder for folder in found if folder.is_dir() and not folder.is_link())


def _whole(packages: ScopedPath, info: ScopedPath) -> bool:
    """Whether each file that the package's RECORD lists is there, with no less in it."""
    record = info / "RECORD"
    if not record.is_file():
        return False
    top = str(packages.os_path_to_read())
    try:
        for path, _, size in csv.reader(record.read_text().splitlines()):
            if os.stat(os.path.join(top, path)).st_size < int(size or 0):
                return False
    except (OSError, ValueError):
        return False
    return True


def _say(text: str) -> None:
    sys.stderr.write(f"toft: {text}\n")
