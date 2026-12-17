"""The kinds of path a handler holds, each checked again at every use.

- `ScopedPath`: a path inside one scope that can never point outside it. Only storage makes
  one (`storage.path`).
- `OutsidePath`: a path outside `TOFT_HOME`, taken only by the operations that bring files in
  or send them out; the Dispatcher binds it to the call's tenant before the handler runs.
- `ReadOnlyPath`: a path in a level that is only read (personal, from a tenant session), or
  one given to read: it refuses every write.

Where a path lies under `TOFT_HOME` is `toft.core.paths`'s to say.
"""

from __future__ import annotations

import contextlib
import errno
import os
import stat
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any, Self

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.names import WINDOWS_NAME_RULE, name_problem
from toft.core.paths import make_private_folder, refuse_other_tenant
from toft.core.personal import PERSONAL, personal_read_only

_WRITING_LETTERS = frozenset("wax+")  # a mode with one may change the file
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


class ReadOnlyPath(Path):
    """A path that is only read: in personal, as a tenant session reads it, or one storage gave
    to read (`ScopedPath.os_path`). Every path made from one (`/`, `parent`, `with_name`) is
    one too; a `Catalog` opened at one is read-only, however it was made; and its own writes
    (`write_text`, `mkdir`, `unlink`, `open("w")`, ...) are PATH_READ_ONLY. `Path(p)` or
    `str(p)` drops the mark: only toft's own code does that, on purpose."""

    def open(self, mode: str = "r", *args: Any, **kwargs: Any) -> IO[Any]:  # type: ignore[override]
        if _WRITING_LETTERS.intersection(mode):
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
    stream `a.csv:s`) is INVALID_NAME. Neither error repeats what was given. Each name is
    kept composed (Unicode NFC): `e` and a combining accent is `é`, so two spellings of one
    name never both exist."""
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
    parts = tuple(unicodedata.normalize("NFC", p) for p in text.split("/") if p not in ("", "."))
    if ".." in parts:
        raise _outside_scope("the path climbs out with `..`")
    for part in parts:
        why = name_problem(part)
        if why is not None:
            raise _invalid_name(why)
    return parts


def _invalid_name(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_NAME",
        f"a name in the path {why}",
        f"Rename it: {WINDOWS_NAME_RULE}.",
    )


def unservable(name: str) -> str | None:
    """Why toft can't give back `name`, found in a folder, as a path, or None when it can: a
    name Windows refuses (`a:b`, made on POSIX), or one written decomposed (not NFC) by
    another program, which toft's own spelling of it would not find."""
    why = name_problem(name)
    if why is None and unicodedata.normalize("NFC", name) != name:
        why = "is not in composed form (NFC), the form toft spells every name in"
    return why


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


class _Guarded:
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
    note: str | None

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
        """The entries of this folder, by name, every one: an entry toft can't serve
        (`unservable`: `a:b` made on POSIX, a name written decomposed) comes with a `note`
        saying why, and every use of it is INVALID_NAME, so a listing shows it, never hides
        it."""
        for entry in sorted(os.listdir(self._real())):
            child = self._join((entry,))
            child.note = unservable(entry)
            yield child

    def _refuse_unservable(self) -> None:
        if self.note is not None:
            raise _invalid_name(self.note)

    def open(self, mode: str = "r", *, encoding: str = "utf-8") -> IO[Any]:
        """Open the file to read (`r`, `rb`), or to write it whole (`w`, `wb`): written to a
        staged file that replaces it when closed, and is dropped if the block raises. Text is
        UTF-8 unless `encoding` says otherwise, whatever the system's locale."""
        if mode in _READ_MODES:
            real = self._real()
            _refuse_hard_link(real)
            return open(real, mode, encoding=None if "b" in mode else encoding)  # noqa: SIM115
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
            make_private_folder(folder._real())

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

    def __init__(self, target: _Guarded, mode: str, encoding: str) -> None:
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
            fd, "wb" if binary else "w", encoding=None if binary else encoding,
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


class ScopedPath(_Guarded):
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

    __slots__ = (
        "_folder", "_parts", "_root", "note", "read_only", "relative", "scope", "writable"
    )  # fmt: skip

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
        self.note: str | None = None  # why toft can't serve its name (`iterdir`)
        self._real()  # refuses now what a use would refuse

    def _join(self, names: tuple[str, ...]) -> ScopedPath:
        child = object.__new__(ScopedPath)
        child._folder, child._root = self._folder, self._root
        child._parts = (*self._parts, *names)
        child.scope, child.relative = self.scope, "/".join(child._parts)
        child.read_only, child.writable = self.read_only, self.writable
        child.note = self.note
        return child

    def _real(self) -> Path:
        self._refuse_unservable()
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


class OutsidePath(_Guarded):
    """A path outside `TOFT_HOME`, as the caller gave it (`given`): the one other kind of path
    a handler takes, and only the operations on the architecture checker's list take one (a
    params field typed `OutsidePath`). The Dispatcher binds it to the call's tenant before the
    handler runs (`bound`), and every use checks it again, links followed: one in another
    tenant's folder is OTHER_TENANT_PATH, one anywhere else in TOFT_HOME (personal's folder
    included) or above it INSIDE_TOFT_HOME, and a hard-linked file HARD_LINKED_FILE. Errors
    name the param (`label`), never the path."""

    __slots__ = ("_home", "_label", "_own", "_path", "given", "note")

    def __init__(self, given: str | os.PathLike[str]) -> None:
        self.given = os.fspath(given)
        self.note: str | None = None  # why toft can't serve its name (`iterdir`)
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
        self._refuse_unservable()
        if self._path is None:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "OUTSIDE_PATH_UNBOUND",
                f"{self._label} was used before the Dispatcher checked it",
                "Take an outside path as a params field typed OutsidePath: the Dispatcher "
                "binds it to the call's tenant before the handler runs.",
            )
        real = Path(os.path.realpath(self._path))
        place = refuse_other_tenant(self._home, self._own, real, f"`{self._label}`")
        # personal is no other tenant to a tenant (every tenant reads it), but it is in
        # TOFT_HOME, so it is refused here: a session reads it as s.personal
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
