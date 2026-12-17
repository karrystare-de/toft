"""Paths: where a path lies under `TOFT_HOME`, and the three kinds of path a handler holds.

- `locate` decides where a path lies by file identity (`os.path.samefile`) and on-disk names,
  never by spelling: on a case-insensitive volume `TENANTS/Acme` is the same folder as
  `tenants/acme`, and a link is followed to where it leads.
- `ScopedPath`: a path inside one scope that can never point outside it. Only storage makes
  one (`storage.path`); every use checks it again.
- `OutsidePath`: a path outside `TOFT_HOME`, taken only by the operations that bring files in
  or send them out; the Dispatcher binds it to the call's tenant before the handler runs.
- `ReadOnlyPath`: a path in a level that is only read (personal, from a tenant session), or
  one given to read: it refuses every write.
"""

from __future__ import annotations

import contextlib
import errno
import os
import stat
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Literal, Self

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.names import WINDOWS_NAME_RULE, name_problem

# TOFT_HOME's layout: the one place its folders' names are spelled.
# TOFT_HOME/tenants/<tenant>/{catalogs,files,temp}/
TENANTS = "tenants"
PERSONAL = "personal"  # the owner's own level, kept like a tenant under this reserved name
CATALOGS = "catalogs"
FILES = "files"
TEMP = "temp"
OWN_AREAS = (CATALOGS, FILES, TEMP)

# outside: not under TOFT_HOME; above: holds TOFT_HOME; home: in TOFT_HOME but in no
# tenant's folder; tenants: the tenants folder itself; tenant: another tenant's folder;
# own: the tenant's own folder, outside its three; catalogs, files, temp: one of those three
Area = Literal[
    "outside", "above", "home", "tenants", "tenant", "own", "catalogs", "files", "temp"
]  # fmt: skip

type Listing = dict[Path, frozenset[str]]  # each folder's names, listed once per call


MAX_PATH = 260  # Windows' limit on a path, unless long paths are enabled
LONG_PATHS_HINT = (
    "Windows limits paths to 260 characters: enable long paths (as administrator: reg add "
    "HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem /v LongPathsEnabled /t REG_DWORD "
    "/d 1 /f, then sign in again), or set TOFT_HOME to a shorter folder, e.g. C:\\toft."
)
WIN_HELD_OPEN = (32, 33)  # Windows' sharing and lock violations; access denied (5) is not one


def path_too_long(exc: OSError, path: str | os.PathLike[str] | None = None) -> bool:
    """Whether `exc` failed because a path is too long: Windows' "filename or extension is
    too long" (206), a name too long on POSIX, or Windows' "path not found" (3) for a `path`
    past MAX_PATH, which is what a deep folder gives while long paths are off."""
    winerror = getattr(exc, "winerror", None)
    if winerror == 206 or exc.errno == errno.ENAMETOOLONG:
        return True
    return winerror == 3 and path is not None and len(os.fspath(path)) >= MAX_PATH


def held_open(exc: BaseException) -> bool:
    """Whether `exc` is Windows refusing a file another program holds open: a sharing or a
    lock violation (Excel holds a file it shows with no sharing). Python's open() reports
    those as errno 13 alone, as it reports access denied, so a PermissionError without its
    Windows error that names a file asks Windows again, opening the file for reading."""
    if not isinstance(exc, PermissionError):
        return False
    winerror = getattr(exc, "winerror", None)
    if winerror is None and sys.platform == "win32" and isinstance(exc.filename, str):
        winerror = _open_error(exc.filename)
    return winerror in WIN_HELD_OPEN


def _open_error(path: str) -> int | None:
    """The Windows error that opening `path` for reading, sharing it every way, gives now;
    None when it opens."""
    import _winapi  # Windows' own CreateFile, which keeps the Windows error

    share_all = 1 | 2 | 4  # FILE_SHARE_READ, FILE_SHARE_WRITE and FILE_SHARE_DELETE
    try:
        handle = _winapi.CreateFile(
            path, _winapi.GENERIC_READ, share_all, 0, _winapi.OPEN_EXISTING, 0, 0
        )
    except OSError as exc:
        return getattr(exc, "winerror", None)
    _winapi.CloseHandle(handle)
    return None


# -- read-only paths ---------------------------------------------------------------------------

_WRITE_MODE = frozenset("wax+")
READ_ONLY_HINT = (
    "A tenant session reads personal and never changes it, and storage gives a path to write "
    "only to its scope's owner (storage.path(scope, relative, write=True)). Change it through "
    "the operations that own it."
)


def read_only_refusal(action: str) -> HandlerError:
    """PATH_READ_ONLY: a `ReadOnlyPath` refuses `action` (`writing it`)."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "PATH_READ_ONLY",
        f"this path is only read here; {action} could change it",
        READ_ONLY_HINT,
    )


def personal_read_only(name: str, operation: str) -> HandlerError:
    """PERSONAL_READ_ONLY: a tenant session reads personal (`name`) and never changes it;
    `operation` could."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "PERSONAL_READ_ONLY",
        f"{name} is read-only from a tenant session; {operation} could change it",
        f'Change it in a personal session, toft.init(tenant="{PERSONAL}") in a new kernel or '
        "process, or promote what you wrote (code, a query, a document) from this tenant.",
    )


class ReadOnlyPath(Path):
    """A path that is only read: in personal, as a tenant session reads it, or one storage gave
    to read (`ScopedPath.os_path`). Every path made from one (`/`, `parent`, `with_name`) is
    one too; a `Catalog` opened at one is read-only, however it was made; and its own writes
    (`write_text`, `mkdir`, `unlink`, `open("w")`, ...) are PATH_READ_ONLY. `Path(p)` or
    `str(p)` drops the mark: only toft's own code does that, on purpose."""

    def open(self, mode: str = "r", *args: Any, **kwargs: Any) -> IO[Any]:  # type: ignore[override]
        if _WRITE_MODE.intersection(mode):
            raise read_only_refusal(f"opening it with mode {mode!r}")
        return super().open(mode, *args, **kwargs)

    def write_text(self, *args: Any, **kwargs: Any) -> int:
        raise read_only_refusal("writing it")

    def write_bytes(self, *args: Any, **kwargs: Any) -> int:
        raise read_only_refusal("writing it")

    def touch(self, *args: Any, **kwargs: Any) -> None:
        raise read_only_refusal("touching it")

    def mkdir(self, *args: Any, **kwargs: Any) -> None:
        raise read_only_refusal("making a folder")

    def unlink(self, *args: Any, **kwargs: Any) -> None:
        raise read_only_refusal("deleting it")

    def rmdir(self) -> None:
        raise read_only_refusal("deleting it")

    def rename(self, *args: Any, **kwargs: Any) -> Any:
        raise read_only_refusal("moving it")

    def replace(self, *args: Any, **kwargs: Any) -> Any:
        raise read_only_refusal("moving it")

    def symlink_to(self, *args: Any, **kwargs: Any) -> None:
        raise read_only_refusal("making a link")

    def hardlink_to(self, *args: Any, **kwargs: Any) -> None:
        raise read_only_refusal("making a link")

    def chmod(self, *args: Any, **kwargs: Any) -> None:
        raise read_only_refusal("changing its mode")

    def lchmod(self, *args: Any, **kwargs: Any) -> None:
        raise read_only_refusal("changing its mode")


@dataclass(frozen=True)
class Place:
    area: Area
    tenant: str | None = None  # the tenant whose folder it is in, by its on-disk name
    rest: str = ""  # the POSIX path below the area's folder, in on-disk names


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def case_insensitive(folder: Path) -> bool:
    """Whether the volume holding `folder` ignores case. The probe only works for an
    existing folder whose name has letters: it looks the name up in the other case."""
    swapped = folder.parent / folder.name.swapcase()
    return swapped.exists() and _same(swapped, folder)


def _disk_name(parent: Path, name: str, cache: Listing) -> str:
    """`name`'s spelling on disk inside `parent` (it exists); asked only on a
    case-insensitive volume, where the given spelling may differ."""
    if parent not in cache:
        try:
            cache[parent] = frozenset(os.listdir(parent))
        except OSError:
            cache[parent] = frozenset()
    entries = cache[parent]
    if name in entries:
        return name
    folded = name.casefold()
    for entry in sorted(entries):
        if entry.casefold() == folded and _same(parent / entry, parent / name):
            return entry
    return name


def _eq(a: str, b: str, insensitive: bool) -> bool:
    return a.casefold() == b.casefold() if insensitive else a == b


def locate(home: Path, own: str, path: Path, cache: Listing | None = None) -> Place:
    """The area `path` (links followed) lies in, for the tenant `own`. Pass one `cache` for
    many paths (a folder's files) so each folder is listed once."""
    cache = {} if cache is None else cache
    real = Path(path).resolve()
    tail: list[str] = []  # the parts that do not exist, outermost first, as given
    cur = real
    while not cur.exists() and cur != cur.parent:
        tail.insert(0, cur.name)
        cur = cur.parent
    if not home.exists():
        return Place("outside")
    if not tail and any(_same(h, cur) for h in (home, *home.parents)):
        return Place("home" if _same(home, cur) else "above")
    for ancestor in (cur, *cur.parents):
        if _same(ancestor, home):
            # Probe a folder with letters in its name once a tenant exists; home otherwise.
            probe = home / TENANTS if (home / TENANTS).is_dir() else home
            insensitive = case_insensitive(probe)
            names, folder = [], ancestor
            for part in cur.relative_to(ancestor).parts:
                names.append(_disk_name(folder, part, cache) if insensitive else part)
                folder = folder / names[-1]
            return _interpret([*names, *tail], own, insensitive)
    return Place("outside")


def _interpret(names: list[str], own: str, insensitive: bool) -> Place:
    if not names or not _eq(names[0], TENANTS, insensitive):
        return Place("home", rest="/".join(names))
    if len(names) == 1:
        return Place("tenants")
    tenant, rest = names[1], names[2:]
    if not _eq(tenant, own, insensitive):
        return Place("tenant", tenant, "/".join(rest))
    for area in OWN_AREAS:
        if rest and _eq(rest[0], area, insensitive):
            return Place(area, own, "/".join(rest[1:]))
    return Place("own", own, "/".join(rest))


# -- scoped and outside paths ------------------------------------------------------------------

OUTSIDE_HINT = (
    "Give a path inside the scope, relative to its folder (raw/2026/a.csv), without `..`, a "
    "drive, a root or a link that leads out of it."
)
_DRIVE_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
_READ_MODES = frozenset({"r", "rb", "rt"})
_WRITE_MODES = frozenset({"w", "wb", "wt"})


def _outside_scope(message: str, hint: str = OUTSIDE_HINT) -> HandlerError:
    return HandlerError(ErrorCategory.PERMISSION, "PATH_OUTSIDE_SCOPE", message, hint)


def relative_parts(relative: str) -> tuple[str, ...]:
    """The names of `relative`, a path inside a scope: `/` or `\\` between names, on every
    platform, and empty names and `.` dropped (`a\\b//./c/` is `a/b/c`). A path that leaves the
    scope is PATH_OUTSIDE_SCOPE: one that starts at a root (`/x`, UNC `\\\\host\\share`, a device
    or long form `\\\\?\\C:` or `\\\\.\\CON`), names a drive (`C:\\x`, `C:x`) or holds `..`. A name
    Windows refuses or changes (`name_problem`: a device name, a trailing dot or space, a
    stream `a.csv:s`, a look-alike) is INVALID_NAME. Neither error repeats what was given."""
    if not isinstance(relative, str):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_NAME",
            "a path inside a scope is not text",
            "Give the path as text, e.g. raw/2026/a.csv.",
        )
    text = relative.replace("\\", "/")
    if text.startswith("/"):
        raise _outside_scope("the path starts at a root (an absolute, UNC or device path)")
    if len(text) >= 2 and text[1] == ":" and text[0] in _DRIVE_LETTERS:
        raise _outside_scope("the path names a drive")
    parts = tuple(p for p in text.split("/") if p not in ("", "."))
    if ".." in parts:
        raise _outside_scope("the path climbs out with `..`")
    for part in parts:
        why = name_problem(part)
        if why is not None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_NAME",
                f"a name in the path {why}",
                f"Rename it: {WINDOWS_NAME_RULE}.",
            )
    return parts


def _within(path: str, folder: str) -> bool:
    """Whether `path` is `folder` or lies under it, both real paths, in the volume's case."""
    p, f = os.path.normcase(path), os.path.normcase(folder)
    return p == f or p.startswith(f.rstrip(os.sep) + os.sep)


def _hard_link_refusal() -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "HARD_LINKED_FILE",
        "the file has other names (it is hard-linked), so toft can't tell whose it is",
        "Copy it to a plain file (a copy, not a link) and use the copy.",
    )


def _refuse_hard_link(path: Path) -> None:
    """HARD_LINKED_FILE for a file with more than one name: its other names may be in another
    tenant's folder, and identity covers folders, not a file's other names."""
    try:
        found = os.stat(path)
    except OSError:
        return  # opening it says what is wrong
    if stat.S_ISREG(found.st_mode) and found.st_nlink > 1:
        raise _hard_link_refusal()


class _Checked:
    """A path checked again at every use, links followed: what `ScopedPath` and `OutsidePath`
    share. A subclass gives `_real()` (the real path now, or the refusal), `_join(names)` (a
    path below it) and `_may_write(action)` (the refusal of a write it may not make).

    Writes are atomic: a file is written to a staged file beside it, then moved into place
    with `os.replace`, so a reader never sees half of it and a hard link is replaced, never
    written through. Updating a file in place (`a`, `r+`) is WRITE_MODE_UNSUPPORTED.

    Shortcut: each use checks the path, then calls the file system by the real path it
    checked, so a link swapped in between the two (microseconds, by another process that can
    write in the scope) can still redirect the call. Upgrade to opening each folder by handle
    (`dir_fd` with `O_NOFOLLOW` on POSIX; handles without delete sharing on Windows) if
    anything but the owner can change links under TOFT_HOME."""

    __slots__ = ()

    def _real(self) -> Path:
        raise NotImplementedError

    def _join(self, names: tuple[str, ...]) -> Self:
        raise NotImplementedError

    def _may_write(self, action: str) -> None:
        raise NotImplementedError

    def _shown(self, real: Path) -> Path:
        """`real` as `os_path` gives it: a `ReadOnlyPath` when this path may not be written."""
        return real

    def _parent_real(self) -> tuple[Path, str]:
        """The real folder holding this path, and its last name: a write or a removal acts on
        the entry itself, never on where a link at its last name leads."""
        raise NotImplementedError

    @property
    def name(self) -> str:
        raise NotImplementedError

    @property
    def os_path(self) -> Path:
        """The real path, checked now: for a library that opens a path itself. Hand it on at
        once; keep the `ScopedPath`, never this."""
        return self._shown(self._real())

    def joinpath(self, *names: str) -> Self:
        """The path `names` below this one, each checked as a path inside a scope is."""
        return self._join(tuple(p for n in names for p in relative_parts(n)))

    def __truediv__(self, name: str) -> Self:
        return self.joinpath(name)

    def exists(self) -> bool:
        return os.path.exists(self._real())

    def is_file(self) -> bool:
        return os.path.isfile(self._real())

    def is_dir(self) -> bool:
        return os.path.isdir(self._real())

    def stat(self) -> os.stat_result:
        return os.stat(self._real())

    def iterdir(self) -> Iterator[Self]:
        """The entries of this folder, by name. A name toft could not give back as a path
        (`name_problem`: `a:b` made by another program on POSIX) is left out: no scoped path
        can name it."""
        for entry in sorted(os.listdir(self._real())):
            if name_problem(entry) is None:
                yield self._join((entry,))

    def open(self, mode: str = "r", *, encoding: str | None = None) -> IO[Any]:
        """Open the file to read (`r`, `rb`), or to write it whole (`w`, `wb`): written to a
        staged file that replaces it when closed, and is dropped if the block raises."""
        if mode in _READ_MODES:
            real = self._real()
            _refuse_hard_link(real)
            return open(real, mode, encoding=encoding if "b" not in mode else None)  # noqa: SIM115
        if mode not in _WRITE_MODES:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "WRITE_MODE_UNSUPPORTED",
                f"mode {mode!r} updates a file in place, and toft writes a file whole",
                "Read the file, then write it whole with mode 'w' or 'wb': a reader never sees "
                "half of it.",
            )
        self._may_write("writing it")
        return _StagedWrite(self, mode, encoding)  # type: ignore[return-value]

    def read_bytes(self) -> bytes:
        with self.open("rb") as fh:
            return fh.read()

    def read_text(self, encoding: str = "utf-8") -> str:
        return self.read_bytes().decode(encoding)

    def write_bytes(self, data: bytes) -> int:
        with self.open("wb") as fh:
            return fh.write(data)

    def write_text(self, text: str, encoding: str = "utf-8") -> int:
        """Write `text` whole, as given: no newline is changed on any platform."""
        return self.write_bytes(text.encode(encoding))

    def mkdir(self, *, parents: bool = False, exist_ok: bool = False) -> None:
        """Make this folder (mode 0700), and with `parents` the folders above it that are
        missing, each checked as it is made."""
        self._may_write("making a folder")
        missing: list[Self] = []
        here = self
        while not here.exists():
            missing.insert(0, here)
            if here.name == "" or not parents:
                break
            here = here.parent
        if not missing:
            if exist_ok and self.is_dir():
                return
            raise FileExistsError(errno.EEXIST, "the folder exists", self.name)
        for folder in missing:
            real = folder._real()
            os.mkdir(real, 0o700)
            os.chmod(real, 0o700)  # mkdir's mode is masked by the umask

    def unlink(self, *, missing_ok: bool = False) -> None:
        """Delete this file, or a link at its name (never what the link leads to)."""
        self._may_write("deleting it")
        folder, name = self._parent_real()
        try:
            os.unlink(folder / name)
        except FileNotFoundError:
            if not missing_ok:
                raise

    def rmdir(self) -> None:
        """Delete this empty folder."""
        self._may_write("deleting it")
        folder, name = self._parent_real()
        os.rmdir(folder / name)

    @property
    def parent(self) -> Self:
        raise NotImplementedError


class _StagedWrite:
    """A file being written whole: a staged file beside the target, which `close()` moves into
    place with `os.replace` once the target is checked again, and which an error drops. Where
    the system opens a file relative to a folder (POSIX), the folder is held open, so the
    staged file is made, moved and dropped in the folder that was checked, even if that
    folder is moved meanwhile; Windows refuses to move a folder holding an open file."""

    def __init__(self, target: _Checked, mode: str, encoding: str | None) -> None:
        real = target._real()
        self._target, self._real = target, real
        # `.<id>.tmp`, never `.NAME.<id>.tmp`: a name near the 255-byte limit leaves no room
        self._staged = f".{new_id()}.tmp"
        self._folder: int | None = None
        # os.replace takes folder handles where os.rename does (renameat): one flag for both
        if os.open in os.supports_dir_fd and os.rename in os.supports_dir_fd:
            self._folder = os.open(real.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self._at(self._staged), flags | getattr(os, "O_BINARY", 0), 0o600,
                         dir_fd=self._folder)  # fmt: skip
        except BaseException:
            self._release()
            raise
        binary = "b" in mode
        self._file = os.fdopen(
            fd, "wb" if binary else "w", encoding=None if binary else encoding or "utf-8",
            newline=None if binary else "",
        )  # fmt: skip
        self._done = False

    def _at(self, name: str) -> str | Path:
        """`name` in the staging folder: as is next to its handle, else by its path."""
        return name if self._folder is not None else self._real.parent / name

    def _release(self) -> None:
        if self._folder is not None:
            os.close(self._folder)
            self._folder = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._file, name)

    def __enter__(self) -> _StagedWrite:
        return self

    def __exit__(self, kind: object, *rest: object) -> None:
        if kind is None:
            self.close()
        else:
            self.discard()

    def write(self, data: Any) -> int:
        return self._file.write(data)

    def close(self) -> None:
        """Move the staged file into place, if the target still lies where it was checked."""
        if self._done:
            return
        self._done = True
        try:
            self._file.close()
            if not self._unmoved():
                raise _outside_scope("the path now leads somewhere else through a link")
            os.replace(self._at(self._staged), self._at(self._real.name),
                       src_dir_fd=self._folder, dst_dir_fd=self._folder)  # fmt: skip
        except BaseException:
            self._drop()
            raise
        finally:
            self._release()

    def _unmoved(self) -> bool:
        """Whether the target is still where it was checked, and (held open) its folder too."""
        again = self._target._real()
        if os.path.normcase(again) != os.path.normcase(self._real):
            return False
        if self._folder is None:
            return True
        held, there = os.fstat(self._folder), os.stat(again.parent)
        return (held.st_dev, held.st_ino) == (there.st_dev, there.st_ino)

    def _drop(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self._at(self._staged), dir_fd=self._folder)

    def discard(self) -> None:
        """Drop the staged file: the target stays as it was."""
        if self._done:
            return
        self._done = True
        try:
            self._file.close()
            self._drop()
        finally:
            self._release()


class ScopedPath(_Checked):
    """A path inside one scope (`scope`, and `relative`, the path inside it, `/` between
    names) that can never point outside it. Only storage makes one, from a scope's name
    (`storage.path` returns one; the architecture checker refuses one made anywhere else), and
    every use checks it again: `..`, a drive, a root and a bad name are refused when it is
    made, and a link or junction that leads out of the scope's folder, whenever it was made,
    is PATH_OUTSIDE_SCOPE at the use it would redirect.

    `writable` says storage gave it to write (only to its scope's owner). One made from a
    `ReadOnlyPath` (personal, read from a tenant session) is `read_only`, and refuses every
    write with PERSONAL_READ_ONLY whatever was asked; one given to read refuses with
    PATH_READ_ONLY. `os_path`, for a library that opens a path itself, is then a
    `ReadOnlyPath` too. A ScopedPath has no `__fspath__`: `open(scoped)` fails, so no write
    gets past these checks by accident."""

    __slots__ = ("_folder", "_parts", "_root", "read_only", "relative", "scope", "writable")

    def __init__(self, *, scope: str, folder: Path, relative: str = "", writable: bool) -> None:
        """For storage only: `folder` is the scope's folder, which storage has placed."""
        self._folder = folder
        self._parts = relative_parts(relative)
        # the scope's folder as it was when storage placed it: every use compares against it
        self._root = os.path.realpath(folder)
        self.scope = scope
        self.relative = "/".join(self._parts)
        self.read_only = isinstance(folder, ReadOnlyPath)
        self.writable = writable and not self.read_only
        self._real()  # refuses now what a use would refuse

    def _join(self, names: tuple[str, ...]) -> ScopedPath:
        child = object.__new__(ScopedPath)
        child._folder, child._root = self._folder, self._root
        child._parts = (*self._parts, *names)
        child.scope, child.relative = self.scope, "/".join(child._parts)
        child.read_only, child.writable = self.read_only, self.writable
        return child

    def _real(self) -> Path:
        now = os.path.realpath(self._folder)
        if os.path.normcase(now) != os.path.normcase(self._root):
            raise _outside_scope(
                f"scope {self.scope!r}'s folder now leads somewhere else (a link replaced it)",
                "Put the scope's folder back where it was and remove the link; toft storage "
                f"show {self.scope} shows where it belongs.",
            )
        real = os.path.realpath(os.path.join(now, *self._parts))
        if not _within(real, now):
            raise _outside_scope(
                f"a path in scope {self.scope!r} leads out of it through a link or junction",
                "Remove the link from the scope's folder, or copy what it leads to into the scope.",
            )
        return Path(real)

    def _parent_real(self) -> tuple[Path, str]:
        if not self._parts:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "SCOPE_FOLDER",
                f"scope {self.scope!r}'s own folder is not removed this way",
                f"Trash the whole scope: toft storage trash {self.scope}",
            )
        return self.parent._real(), self._parts[-1]

    def _may_write(self, action: str) -> None:
        if self.read_only:
            raise personal_read_only(PERSONAL, f"{action} in scope {self.scope!r}")
        if not self.writable:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "PATH_READ_ONLY",
                f"scope {self.scope!r} was given to read here; {action} could change it",
                "Ask storage for a path to write: storage.path(scope, relative, write=True), "
                "which it gives only to the scope's owner (a module its own scope, you your "
                "own scopes). Others write with storage.write_file.",
            )

    def _shown(self, real: Path) -> Path:
        return real if self.writable else ReadOnlyPath(real)

    @property
    def name(self) -> str:
        """The last name of the path; "" for the scope's own folder."""
        return self._parts[-1] if self._parts else ""

    @property
    def parent(self) -> ScopedPath:
        """The folder holding this path; the scope's own folder is its own parent."""
        return self._join(()) if not self._parts else self._replace_parts(self._parts[:-1])

    def _replace_parts(self, parts: tuple[str, ...]) -> ScopedPath:
        child = self._join(())
        child._parts, child.relative = parts, "/".join(parts)
        return child

    def __str__(self) -> str:
        return f"{self.scope}:{self.relative}"

    def __repr__(self) -> str:
        return f"ScopedPath({self.scope!r}, {self.relative!r}, writable={self.writable})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ScopedPath):
            return NotImplemented
        return (self.scope, self._parts, self._root, self.writable) == (
            other.scope,
            other._parts,
            other._root,
            other.writable,
        )

    def __hash__(self) -> int:
        return hash((self.scope, self._parts, self._root, self.writable))


class OutsidePath(_Checked):
    """A path outside `TOFT_HOME`, as the caller gave it (`given`): the one other kind of path
    a handler takes, and only the operations on the architecture checker's list take one (a
    params field typed `OutsidePath`). The Dispatcher binds it to the call's tenant before the
    handler runs (`bound`), and every use checks it again, links followed: one in another
    tenant's folder is OTHER_TENANT_PATH, one anywhere else in TOFT_HOME (personal's folder
    included) or above it INSIDE_TOFT_HOME, and a hard-linked file HARD_LINKED_FILE. Errors
    name the param (`label`), never the path."""

    __slots__ = ("_home", "_label", "_own", "_path", "given")

    def __init__(self, given: str | os.PathLike[str]) -> None:
        self.given = os.fspath(given)
        self._path: Path | None = None
        self._home, self._own, self._label = Path(), "", "the path"

    def bound(self, home: Path, own: str, label: str) -> OutsidePath:
        """This path for tenant `own` in `home`, checked now; `label` names it in errors (the
        param's name). A relative path is taken from the working folder, `~` as the user's."""
        made = OutsidePath(self.given)
        made._path = Path(os.path.abspath(os.path.expanduser(self.given)))
        made._home, made._own, made._label = home, own, label
        _refuse_hard_link(made._real())
        return made

    def _real(self) -> Path:
        if self._path is None:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "OUTSIDE_PATH_UNBOUND",
                f"{self._label} was used before the Dispatcher checked it",
                "Take an outside path as a params field typed OutsidePath: the Dispatcher "
                "binds it to the call's tenant before the handler runs.",
            )
        real = Path(os.path.realpath(self._path))
        place = locate(self._home, self._own, real)
        # personal is no other tenant to a tenant (every tenant reads it), but it is in
        # TOFT_HOME, so INSIDE_TOFT_HOME below refuses it: a session reads it as s.personal
        if place.area == "tenant" and not (place.tenant == PERSONAL and self._own != PERSONAL):
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "OTHER_TENANT_PATH",
                f"`{self._label}` is in another tenant's folder",
                "Open a session in that tenant to use it (personal is read with s.personal); "
                f"this one works in {self._own!r}.",
            )
        if place.area != "outside":
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "INSIDE_TOFT_HOME",
                f"`{self._label}` is in TOFT_HOME, or holds it: toft's own folders",
                "Give a path outside TOFT_HOME; a scope's files are reached with storage "
                "(toft storage path SCOPE PATH), and personal's with s.personal.",
            )
        return real

    def _join(self, names: tuple[str, ...]) -> OutsidePath:
        child = OutsidePath(os.path.join(self.given, *names))
        child._home, child._own, child._label = self._home, self._own, self._label
        child._path = None if self._path is None else self._path.joinpath(*names)
        return child

    def _parent_real(self) -> tuple[Path, str]:
        real = self._real()
        return real.parent, real.name

    def _may_write(self, action: str) -> None:
        self._real()

    @property
    def name(self) -> str:
        return Path(self.given).name

    @property
    def parent(self) -> OutsidePath:
        child = OutsidePath(os.path.dirname(self.given) or ".")
        child._home, child._own, child._label = self._home, self._own, self._label
        child._path = None if self._path is None else self._path.parent
        return child

    def __str__(self) -> str:
        return self.given

    def __repr__(self) -> str:
        return f"OutsidePath({self.given!r})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, OutsidePath):
            return NotImplemented
        return (self.given, self._path, self._own) == (other.given, other._path, other._own)

    def __hash__(self) -> int:
        return hash((self.given, self._path, self._own))
