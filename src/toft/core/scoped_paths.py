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
import re
import stat
import sys
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Self

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.interrupts import finishes, unbroken
from toft.core.names import WINDOWS_NAME_RULE, name_problem
from toft.core.paths import (
    is_within,
    long_form,
    make_private_folder,
    path_too_long,
    plain_spelling,
    real_path,
    refuse_other_tenant,
    same_path,
    when_let_go,
)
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
    """A path that is only read: in personal, as a tenant session reads it, or the read form of
    a scoped or outside path (`os_path_to_read()`). Every path made from one (`/`, `parent`,
    `with_name`) is one too; a `Catalog` opened at one is read-only, however it was made; and
    its own writes (`write_text`, `mkdir`, `unlink`, `open("w")`, ...) are PATH_READ_ONLY.
    `Path(p)` or `str(p)` drops the mark: only toft's own code does that, on purpose."""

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
_READING = (  # never through a link, never waiting for a pipe's writer (each where there is one)
    os.O_RDONLY
    | getattr(os, "O_BINARY", 0)
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_NONBLOCK", 0)
)
_NEW_MODES = frozenset({"x", "xb", "xt"})  # as Python's: only where nothing is
_WRITE_MODES = frozenset({"w", "wb", "wt"}) | _NEW_MODES


_OPENS = 10  # how often a file that is moved right after it is opened is opened again
_NAME_KEPT = 200  # bytes of a file's name that the one it is moved aside to starts with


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


def _itself(path: str, is_kind: Callable[[int], bool]) -> os.stat_result | None:
    """What is at `path` itself, when it is of that kind (`stat.S_ISREG`); None for a link or a
    junction, and for what is not there or can't be looked at."""
    try:
        found = os.lstat(path)
    except OSError:
        return None
    return found if is_kind(found.st_mode) and not getattr(found, "st_reparse_tag", 0) else None


def _names_in(folder: str) -> list[str]:
    """The names in a folder; none when it is gone, or can't be read."""
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def hard_link_refused(found: os.stat_result, home_device: int | None) -> bool:
    """Whether a file with these stats is refused as hard-linked: a regular file with other
    names, which may be in another tenant's folder (identity covers folders, not a file's
    other names). A hard link can't cross volumes, so a file outside TOFT_HOME is refused only
    on TOFT_HOME's volume (`home_device`); None refuses it wherever it is (inside a scope)."""
    if not stat.S_ISREG(found.st_mode) or found.st_nlink <= 1:
        return False
    return home_device is None or found.st_dev == home_device


def _hard_link_refusal() -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "HARD_LINKED_FILE",
        "the file has other names (it is hard-linked), so toft can't tell whose it is",
        "Copy it to a plain file (a copy, not a link) and use the copy.",
    )


def _special_file_refusal() -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_A_FILE",
        "the path is a pipe or a device, not a regular file",
        "Copy what it gives into a regular file, and use that.",
    )


# -- a folder held while toft acts in it --------------------------------------------------------

# where the system acts relative to a folder handle (POSIX: openat, renameat, unlinkat, mkdirat)
_BY_HANDLE = all(
    call in os.supports_dir_fd for call in (os.open, os.rename, os.unlink, os.rmdir, os.mkdir)
)
_WINDOWS = sys.platform == "win32"
# what a volume, or a folder, that takes no hard link answers `os.link` with
_NO_HARD_LINK = frozenset(
    getattr(errno, name) for name in ("EPERM", "ENOTSUP", "EOPNOTSUPP", "ENOSYS", "EMLINK")
)
_NAME_SURROGATE = 0x20000000  # the bit of a reparse tag that leads elsewhere: a link, a junction
_FILE_TRAVERSE = 0x20  # an access that takes part in sharing, unlike FILE_READ_ATTRIBUTES alone
_SHARE_READ_WRITE = 0x1 | 0x2  # and never FILE_SHARE_DELETE: nobody moves or removes it
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000  # what opening a folder takes


def final_path(handle: int) -> str:
    """The path Windows says an open handle is at now, links resolved: `\\\\?\\` forms made
    plain (`C:\\x`, `\\\\host\\share\\x`)."""
    import ctypes
    from ctypes import wintypes

    get = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    get.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    get.restype = wintypes.DWORD
    size = 512
    while True:
        buffer = ctypes.create_unicode_buffer(size)
        needed = get(handle, buffer, size, 0)
        if needed == 0:
            raise ctypes.WinError(ctypes.get_last_error())
        if needed < size:
            return plain_spelling(buffer.value)
        size = needed + 1


def as_named(path: Path) -> Path:
    """`path`, whose last name may end in a space or a dot: Windows drops those from any path
    but one in its long form, and would act on `x` for `x `. As it is, for any other name and
    on other systems."""
    return long_form(path) if _WINDOWS and path.name.endswith((" ", ".")) else path


def final_path_of_file(fd: int) -> str:
    import msvcrt

    return final_path(msvcrt.get_osfhandle(fd))


def open_shared(real: Path) -> int:
    """`real` opened to read on Windows as POSIX opens it: others may move or remove it
    meanwhile, which Python's own open refuses them."""
    import _winapi
    import msvcrt

    try:
        handle = _winapi.CreateFile(
            str(real), _winapi.GENERIC_READ, _SHARE_ALL, 0, _winapi.OPEN_EXISTING, 0, 0
        )
    except OSError as exc:
        exc.filename = str(real)  # as os.open names it
        raise
    try:
        return msvcrt.open_osfhandle(handle, _READING)
    except BaseException:
        _winapi.CloseHandle(handle)
        raise


_DELETE = 0x00010000
_SYNCHRONIZE = 0x00100000
_FILE_READ_ATTRIBUTES = 0x80
_SHARE_ALL = 0x1 | 0x2 | 0x4
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000  # a link is opened as itself
_FILE_DISPOSITION_INFO_EX = 21  # FILE_INFO_BY_HANDLE_CLASS.FileDispositionInfoEx
# FILE_DISPOSITION_FLAG_DELETE | _POSIX_SEMANTICS | _IGNORE_READONLY_ATTRIBUTE
_DELETE_AS_IT_IS = 0x1 | 0x2 | 0x10
_FILE_RENAME_INFO_EX = 22  # FileRenameInfoEx
# FILE_RENAME_FLAG_REPLACE_IF_EXISTS | _POSIX_SEMANTICS | _IGNORE_READONLY_ATTRIBUTE
_REPLACE_AS_IT_IS = 0x1 | 0x2 | 0x40
# what Windows before 10 1809, or a file system without either, answers
_UNSUPPORTED = (1, 50, 87)  # ERROR_INVALID_FUNCTION, ERROR_NOT_SUPPORTED, _INVALID_PARAMETER


def _delete_as_it_is(path: Path) -> None:
    """Delete the file (or link) at `path`, read-only or not, its read-only mark unchanged:
    every name of a hard-linked file shares that mark, so the file's other names keep it.
    It is opened as itself (a link too) and checked to be at `path` before it is deleted; a
    folder is never opened (no backup semantics), so none is deleted (error 5). Windows 10
    1809 and later, on NTFS; elsewhere an OSError whose winerror is one of `_UNSUPPORTED`."""
    import _winapi
    import ctypes
    from ctypes import wintypes

    handle = _winapi.CreateFile(
        str(path), _DELETE | _FILE_READ_ATTRIBUTES, _SHARE_ALL, 0, _winapi.OPEN_EXISTING,
        _FILE_FLAG_OPEN_REPARSE_POINT, 0,
    )  # fmt: skip
    try:
        if not same_path(final_path(handle), path):
            raise PermissionError(errno.EACCES, "it is no longer where it was held", str(path))
        set_info = ctypes.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
        set_info.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        set_info.restype = wintypes.BOOL
        flags = wintypes.DWORD(_DELETE_AS_IT_IS)
        size = ctypes.sizeof(flags)
        if not set_info(handle, _FILE_DISPOSITION_INFO_EX, ctypes.byref(flags), size):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        _winapi.CloseHandle(handle)


def _delete_read_only(path: Path, refused: PermissionError) -> None:
    """`_delete_as_it_is(path)`; `refused` again where this Windows can't, or where it was
    refused for another reason than the read-only mark (a folder, no right to delete)."""
    try:
        when_let_go(lambda: _delete_as_it_is(path))
    except OSError as exc:
        if getattr(exc, "winerror", None) in (*_UNSUPPORTED, 5):  # 5: ERROR_ACCESS_DENIED
            raise refused from None
        raise


def rename_over(source: str | os.PathLike[str], to: str | os.PathLike[str]) -> None:
    """Move the file `source` over the file `to` in one step on Windows, as POSIX's rename does:
    also where `to` is read-only, which its other names stay, and where a program has it open and
    lets others delete it, which reads on in what it opened. `os.replace` refuses both (error 5).
    Windows 10 1809 and later, on NTFS; elsewhere the winerror is one of `_UNSUPPORTED`."""
    import _winapi
    import ctypes
    from ctypes import wintypes

    name = os.fspath(to)
    units = len(name.encode("utf-16-le", "surrogatepass")) // 2  # an emoji is two of them

    class Rename(ctypes.Structure):  # FILE_RENAME_INFO
        _fields_ = [
            ("flags", wintypes.DWORD),
            ("folder", wintypes.HANDLE),
            ("bytes", wintypes.DWORD),
            ("name", wintypes.WCHAR * (units + 1)),
        ]

    set_info = ctypes.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
    set_info.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    set_info.restype = wintypes.BOOL
    asked = Rename(_REPLACE_AS_IT_IS, None, units * 2, name)
    handle = _winapi.CreateFile(
        os.fspath(source), _DELETE | _SYNCHRONIZE, _SHARE_ALL, 0, _winapi.OPEN_EXISTING,
        _FILE_FLAG_OPEN_REPARSE_POINT, 0,
    )  # fmt: skip
    try:
        if not set_info(handle, _FILE_RENAME_INFO_EX, ctypes.byref(asked), ctypes.sizeof(asked)):
            code = ctypes.get_last_error()
            why = ctypes.FormatError(code)
            raise OSError(None, why, os.fspath(source), code, name)
    finally:
        _winapi.CloseHandle(handle)


def _replace_as_it_is(source: str | os.PathLike[str], to: str | Path) -> None:
    """`os.replace`, and `rename_over` where Windows refuses that. A disk that can't do it has the
    file made writable for as long as it takes."""
    with contextlib.suppress(PermissionError):
        os.replace(source, to)
        return
    try:
        rename_over(source, to)
        return
    except OSError as exc:
        if getattr(exc, "winerror", None) not in _UNSUPPORTED:
            raise
    mode = os.lstat(to).st_mode
    try:
        os.chmod(to, mode | stat.S_IWRITE)
        os.replace(source, to)
    except BaseException:
        if os.path.lexists(source):  # it was not replaced
            os.chmod(to, mode)
        raise


# a folder passed through on the way, opened only to go on from (Linux: no read right needed);
# POSIX only, where `_walk` runs
_PASSING = (
    getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_PATH", 0)
) or os.O_RDONLY


def _walk(root: str, folder: Path, refuse: HandlerError) -> int:
    """A handle on real `folder`, reached one name at a time without following a link, from
    the root of the file system: a link swapped in for any folder on the way, the scope's
    own folder and the folders above it too, is `refuse`, never followed. A folder outside
    the root (the one holding an outside file) is opened by its path."""
    if not is_within(str(folder), root):
        return os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    names = [n for n in Path(folder).parts[1:] if n != os.curdir]
    handle = os.open(Path(folder).anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for depth, name in enumerate(names, 1):
            last = depth == len(names)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW if last else _PASSING
            try:
                below = os.open(name, flags, dir_fd=handle)
            except PermissionError:
                if last or depth >= len(Path(root).parts) - 1:  # the root, or below it
                    raise
                # a folder above the root that toft may not read: one of the system's, which
                # it passes by its path
                below = os.open(Path(*Path(folder).parts[: depth + 1]), _PASSING & ~os.O_NOFOLLOW)
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise refuse from None
                raise
            os.close(handle)
            handle = below
            if not stat.S_ISDIR(os.fstat(handle).st_mode):  # O_PATH opens a link as itself
                raise refuse
    except BaseException:
        os.close(handle)
        raise
    return handle


class _Held:
    """Real folder `folder` held while toft acts in it, so a link swapped in for it, or for a
    folder above it, can't send what toft does somewhere else (`refuse` when one is there).

    - POSIX: a handle on the folder, reached from the path's root without following a link
      (`_walk`); toft acts relative to it (`fd`, `at`).
    - Windows: a handle on the folder that shares no deletion, so neither it nor a folder
      above it can be moved or removed while it is held; toft acts by path. An empty folder
      can still be made a junction meanwhile, so what toft makes there is checked by handle
      (`check_made`) and what it does is checked after (`check_still`).
    - Elsewhere: by path, checked after.

    A handle is a number, which nothing closes once it is lost, and Windows lets nobody delete or
    move the folder, or a file made in it, until then. So a Ctrl-C waits until the number is kept
    here, or is a file's own, and what nobody closed is closed when it is dropped."""

    fd: int | None = None
    _pin: int | None = None

    def __init__(self, root: str, folder: Path, refuse: HandlerError) -> None:
        self.folder, self._refuse = folder, refuse
        try:
            self._hold(root, folder, refuse)
        except BaseException:  # a Ctrl-C that waited
            self.close()
            raise

    @unbroken
    def _hold(self, root: str, folder: Path, refuse: HandlerError) -> None:
        if _BY_HANDLE:
            self.fd = _walk(root, folder, refuse)
        elif _WINDOWS:
            import _winapi

            self._pin = _winapi.CreateFile(
                str(folder), _FILE_TRAVERSE, _SHARE_READ_WRITE, 0, _winapi.OPEN_EXISTING,
                _FILE_FLAG_BACKUP_SEMANTICS, 0,
            )  # fmt: skip
            if not same_path(final_path(self._pin), folder):
                raise refuse

    def at(self, name: str) -> str | Path:
        """`name` in the held folder, as the system takes it: next to the handle, or by path."""
        return name if self.fd is not None else as_named(self.folder / name)

    @unbroken
    def create(self, name: str, mode: str = "wb", **text: Any) -> IO[Any]:
        """A new file `name` here (permissions 0600), open to write (`text`: how, with mode
        `w`) and checked to be here (`check_made`): FileExistsError when anything is there."""
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.at(name), flags | getattr(os, "O_BINARY", 0), 0o600, dir_fd=self.fd)
        self.check_made(fd, name)
        return os.fdopen(fd, mode, **text)

    def check_made(self, fd: int, name: str) -> None:
        """Check a file just made as `name` (open as `fd`) is in the held folder; if it is not,
        close it, drop it where it is, by the path its handle gives, and refuse."""
        if not _WINDOWS or self.fd is not None:
            return  # made next to the handle: it can be nowhere else
        made = final_path_of_file(fd)
        if not same_path(made, self.folder / name):
            os.close(fd)
            with contextlib.suppress(FileNotFoundError):
                os.unlink(made)
            raise self._refuse

    def check_still(self) -> None:
        """Refuse when the folder no longer lies where it was held: a junction made of it. On
        Windows one look at the folder itself says so: while it is held, nothing puts another
        in its place, and a folder above it, never empty, can't be made a junction."""
        if self.fd is not None:
            return
        if self._pin is not None:
            tag = getattr(os.lstat(self.folder), "st_reparse_tag", 0)
            moved = bool(tag & _NAME_SURROGATE)
        else:
            moved = not same_path(os.path.realpath(self.folder), self.folder)
        if moved:
            raise self._refuse

    def move_in(
        self,
        source: str | os.PathLike[str],
        name: str,
        *,
        new: bool,
        here: bool = False,
        read_only_too: bool = False,
    ) -> None:
        """Move `source` (with `here`, a name in this folder) to `name` here: over what is
        there (`read_only_too`: as `replace_from`), or with `new` only where nothing is, also
        when something came a moment before (FileExistsError). What holds either file for a
        moment is waited for."""
        from_fd = self.fd if here else None
        if here:
            source = self.at(os.fspath(source))
        if new:
            when_let_go(lambda: _move_new(source, self.at(name), from_fd, self.fd))
        elif read_only_too and _WINDOWS:
            when_let_go(lambda: _replace_as_it_is(source, self.at(name)))
        else:
            to = self.at(name)
            when_let_go(lambda: os.replace(source, to, src_dir_fd=from_fd, dst_dir_fd=self.fd))

    def remove(self, name: str) -> None:
        """Delete the file or link `name` here; what holds it for a moment is waited for."""
        when_let_go(lambda: os.unlink(self.at(name), dir_fd=self.fd))

    @unbroken  # half way, a number that is closed would be closed again, and be another's by then
    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        if self._pin is not None:
            import _winapi

            _winapi.CloseHandle(self._pin)
            self._pin = None

    def __enter__(self) -> _Held:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __del__(self) -> None:
        if self.fd is not None or self._pin is not None:
            self.close()


def move_new_file(
    source: str | os.PathLike[str],
    to: str | os.PathLike[str],
    from_fd: int | None = None,
    to_fd: int | None = None,
) -> bool:
    """Move the file `source` to `to` (each in the folder its handle holds, if any), never over
    anything: FileExistsError. Windows' rename refuses what is there. POSIX's replaces it, so
    the file is given its new name as a hard link, which never replaces, and then loses the
    old one. False, with nothing moved, where that can't be promised: a volume without hard
    links, or a folder."""
    if _WINDOWS:
        os.rename(source, to)
        return True
    try:
        os.link(source, to, src_dir_fd=from_fd, dst_dir_fd=to_fd, follow_symlinks=False)
    except OSError as e:
        if e.errno not in _NO_HARD_LINK:
            raise
        return False
    os.unlink(source, dir_fd=from_fd)
    return True


def _move_new(
    source: str | os.PathLike[str], to: str | Path, from_fd: int | None, to_fd: int | None
) -> None:
    """Move `source` to `to` as `move_new_file` does. A folder, and a file on a volume without
    hard links, is renamed after one more look: there alone, what comes between the look and
    the rename is replaced (by a folder, only an empty one)."""
    if move_new_file(source, to, from_fd, to_fd):
        return
    with contextlib.suppress(FileNotFoundError):
        os.stat(to, dir_fd=to_fd, follow_symlinks=False)
        raise FileExistsError(errno.EEXIST, "something is there", os.fspath(to))
    os.rename(source, to, src_dir_fd=from_fd, dst_dir_fd=to_fd)


@dataclass(frozen=True)
class Outside:
    """What an `OutsidePath` params field gives its handler: a file (the default), or a folder
    and what is inside it (`folder`); to read (the default), or to write too (`write`). With
    `scope_paths`, the field takes `SCOPE:PATH` too (`scope_path`): the Dispatcher leaves one
    unbound, whatever the working folder, for the handler to read in the scope. The field
    declares it in its metadata: `field(metadata={"outside": Outside(folder=True)})`."""

    folder: bool = False
    write: bool = False
    scope_paths: bool = False


# SCOPE:PATH: a scope name (lower case), a colon, the path in it. `C:\x` and `C:/x` name a
# drive, never scope `c`; `./x:y` is the outside file `x:y`.
_SCOPE_PATH = re.compile(r"^([a-z0-9][a-z0-9_./-]*):(.*)$", re.DOTALL)
_DRIVE_PATH = re.compile(r"^[A-Za-z]:[\\/]")


def scope_path(given: str) -> tuple[str, str] | None:
    """The scope and the path in it when `given` is `SCOPE:PATH` (`raw:2026/a.csv`), else
    None: an outside path."""
    found = None if _DRIVE_PATH.match(given) else _SCOPE_PATH.fullmatch(given)
    return None if found is None else (found[1], found[2])


class _Guarded:
    """A path below a root (a scope's folder, or what an outside field was given) that never
    leaves it, checked again at every use, links followed: what `ScopedPath` and
    `OutsidePath` share. `_folder` is the root as given, `_root` its real path when the path
    was made, `_parts` the names below it, and `note` why toft can't serve its name (an entry
    `iterdir` found), or None. A subclass says how each refusal reads and what it may write.

    A library that opens a path itself gets one of two forms of it, checked now: the read form
    (`os_path_to_read()`, a `ReadOnlyPath`) and the write form (`os_path_to_write()`, refused
    unless this path may be written). Writes of its own are atomic: a file is written to a
    staged file beside it, then moved into place, so a reader never sees half of it and a hard
    link is replaced, never written through. Updating a file in place (`a`, `r+`) is
    WRITE_MODE_UNSUPPORTED."""

    __slots__ = ("_folder", "_parts", "_root", "note")
    _folder: Path
    _parts: tuple[str, ...]
    _root: str
    note: str | None

    # -- what a subclass says --------------------------------------------------------------

    def _copy(self, parts: tuple[str, ...]) -> Self:
        """This path's kind, root and rights, at `parts` below the root."""
        raise NotImplementedError

    def _refuse_place(self, real: str) -> None:
        """Refuse a real path in a place this kind never reaches."""

    def _left_root(self) -> HandlerError:
        """The refusal of a root whose real path changed since the path was made."""
        raise NotImplementedError

    def _led_out(self) -> HandlerError:
        """The refusal of a path a link leads out of its root."""
        raise NotImplementedError

    def _may_write(self, action: str) -> None:
        """Refuse `action`, a write, where this path may not make it."""
        raise NotImplementedError

    def _home_device(self) -> int | None:
        """The volume a hard-linked file is refused on (`hard_link_refused`)."""
        return None

    def _root_entry(self) -> tuple[Path, str]:
        """The real folder holding the root, and the root's name: what removing it removes."""
        raise NotImplementedError

    def _below(self, names: tuple[str, ...]) -> Self:
        """The path `names` below this one."""
        return self._copy((*self._parts, *names))

    def _above(self) -> Self:
        """The folder holding this path."""
        raise NotImplementedError

    # -- checking ----------------------------------------------------------------------------

    def _real(self) -> Path:
        """The real path now, checked: inside the root, which is still where it was. In Windows'
        long form when the root was given in it: who does that means what lies past 260 letters
        too, whatever the system's setting (a deletion, `toft.storage.tree`)."""
        if self.note is not None:
            raise _invalid_name(self.note)
        now = real_path(self._folder)
        real = real_path(os.path.join(now, *self._parts))
        self._refuse_place(real)
        if not same_path(now, self._root):
            raise self._left_root()
        if not is_within(real, now):
            raise self._led_out()
        found = Path(real)
        return long_form(found) if str(self._folder).startswith("\\\\?\\") else found

    def _parent_real(self) -> tuple[Path, str]:
        """The real folder holding this path, and its last name: a write or a removal acts on
        the entry itself, never on where a link at its last name leads."""
        if not self._parts:
            return self._root_entry()
        return self._copy(self._parts[:-1])._real(), self._parts[-1]

    def _refuse_hard_link(self, real: Path) -> None:
        try:
            found = os.stat(real)
        except OSError:
            return  # opening it says what is wrong
        if hard_link_refused(found, self._home_device()):
            raise _hard_link_refusal()

    def refuse_hard_link(self) -> None:
        """Refuse now, as reading it would, a file with other names (HARD_LINKED_FILE): for
        a plan that checks a source before any runtime reads it. Nothing for a missing
        path or a folder."""
        self._refuse_hard_link(self._real())

    # -- the path ------------------------------------------------------------------------------

    @property
    def name(self) -> str:
        raise NotImplementedError

    @property
    def parent(self) -> Self:
        """The folder holding this path."""
        return self._copy(self._parts[:-1]) if self._parts else self._above()

    def joinpath(self, *names: str) -> Self:
        """The path `names` below this one, each checked as a path inside a scope is."""
        return self._below(tuple(p for n in names for p in relative_parts(n)))

    def __truediv__(self, name: str) -> Self:
        return self.joinpath(name)

    def os_path_to_read(self) -> ReadOnlyPath:
        """The real path, checked now, for a library that opens a path itself to read it:
        a `ReadOnlyPath`, whose own writes are refused. Hand it on at once, and only to a call
        that reads; the architecture checker refuses it in one that may write."""
        real = self._real()
        self._refuse_hard_link(real)
        return ReadOnlyPath(real)

    def os_path_to_write(self) -> Path:
        """The real path, checked now, for a library that writes a path itself (it writes in
        place, so a hard-linked file is refused): only where this path may be written, else
        PATH_READ_ONLY (PERSONAL_READ_ONLY in personal from a tenant session). Hand it on at
        once."""
        self._may_write("handing it to a library to write")
        real = self._real()
        self._refuse_hard_link(real)
        return Path(real)

    def os_path_itself(self) -> ReadOnlyPath:
        """This path as itself, a link at its last name not followed: the real folder
        holding it, checked now, and its name. The one form for what acts on the entry rather
        than where a link at it leads: `lstat`, `lexists` (`is_link`, `lexists`), and storage
        moving an entry it owns as it is (a trashed link back); never hand it to a call
        that opens it."""
        folder, name = self._parent_real()
        return ReadOnlyPath(folder, name)

    def is_link(self) -> bool:
        """Whether this path itself is a link or a junction (or another reparse point)."""
        try:
            found = os.lstat(self.os_path_itself())
        except FileNotFoundError:
            return False
        return stat.S_ISLNK(found.st_mode) or bool(getattr(found, "st_reparse_tag", 0))

    def lexists(self) -> bool:
        """Whether anything is at this path itself, a link that leads nowhere included."""
        return os.path.lexists(self.os_path_itself())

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
            child = self._below((entry,))
            object.__setattr__(child, "note", unservable(entry))  # a ScopedPath is fixed
            yield child

    def files_at(self, names: Iterable[str]) -> dict[str, os.stat_result]:
        """Which of the paths `names` below this folder are a file, each with its stat. For many
        of them: this folder is looked at once, and not again for each as `self / name` is. What
        is at a link, or in a folder that is one, is left out."""
        real = os.fspath(self._real())
        folders: dict[str, bool] = {}
        found = {}
        for name in names:
            at, parts = real, relative_parts(name)
            for part in parts[:-1]:
                at = os.path.join(at, part)
                if at not in folders:
                    folders[at] = _itself(at, stat.S_ISDIR) is not None
                if not folders[at]:
                    break
            else:
                if (its := _itself(os.path.join(at, *parts[-1:]), stat.S_ISREG)) is not None:
                    found[name] = its
        return found

    def files_in_folders(self) -> Iterator[tuple[str, os.stat_result]]:
        """Every file in a folder of this one, as `folder/name`, with its stat; as `files_at`,
        with one look at this folder. A name toft can't serve is left out."""
        real = os.fspath(self._real())
        for folder in _names_in(real):
            at = os.path.join(real, folder)
            if unservable(folder) or _itself(at, stat.S_ISDIR) is None:
                continue
            for name in _names_in(at):
                its = None if unservable(name) else _itself(os.path.join(at, name), stat.S_ISREG)
                if its is not None:
                    yield f"{folder}/{name}", its

    def open(self, mode: str = "r", *, encoding: str = "utf-8", shared: bool = False) -> IO[Any]:
        """Open the file to read (`r`, `rb`), or to write it whole (`w`, `wb`): written to a
        staged file that replaces it when closed, and is dropped if the block raises. `x` and
        `xb` write it only where nothing is: FileExistsError now, or when it is closed if one
        came meanwhile. Text is UTF-8 unless `encoding` says otherwise, whatever the system's
        locale. `shared`: others may move or remove the file while it is open to read, on
        Windows too (POSIX always lets them)."""
        if mode in _READ_MODES:
            return self._reading(mode, None if "b" in mode else encoding, shared)
        if mode not in _WRITE_MODES:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "WRITE_MODE_UNSUPPORTED",
                f"mode {mode!r} updates a file in place, and toft writes a file whole",
                "Read the file, then write it whole with mode 'w' or 'wb': a reader never sees "
                "half of it.",
            )
        self._may_write("writing it")
        if mode in _NEW_MODES and self.lexists():
            raise FileExistsError(errno.EEXIST, "something is there", self.name)
        return _StagedWrite(self, mode, encoding)  # type: ignore[return-value]

    def _open_by_path(self, real: Path, shared: bool) -> int:
        """`real` opened where nothing opens next to a held folder, and on Windows checked by the
        path its handle gives. One that is elsewhere went right after it was opened (`shared`),
        or a link was swapped in: the path is looked up and opened again, which finds the file
        gone, or another there, or is refused as the link's."""
        for _ in range(_OPENS):
            fd = open_shared(real) if shared and _WINDOWS else os.open(real, _READING)
            if not _WINDOWS or same_path(final_path_of_file(fd), real):
                return fd
            os.close(fd)
            real = self._real()
        raise self._led_out()

    @unbroken  # half way, nothing would close it: Windows lets nobody delete it until then
    def _reading(self, mode: str, encoding: str | None, shared: bool) -> IO[Any]:
        return os.fdopen(self._open_to_read(self._real(), shared), mode, encoding=encoding)

    def _open_to_read(self, real: Path, shared: bool = False) -> int:
        """`real` opened to read, and checked to be the file meant: on POSIX opened next to a
        held folder without following a link, on Windows checked by the path its handle
        gives, so a link swapped in after `_real()` is refused, never read through. A pipe is
        opened without waiting for whoever writes to it, and refused, as a device is."""
        if _BY_HANDLE:
            with _Held(self._root, real.parent, self._led_out()) as held:
                try:
                    fd = os.open(real.name, _READING, dir_fd=held.fd)
                except OSError as e:
                    if e.errno == errno.ELOOP:
                        raise self._led_out() from None
                    raise
        else:
            fd = self._open_by_path(real, shared)
        try:
            found = os.fstat(fd)
            if not (stat.S_ISREG(found.st_mode) or stat.S_ISDIR(found.st_mode)):
                raise _special_file_refusal()  # a folder is the opener's IsADirectoryError
            if hard_link_refused(found, self._home_device()):
                raise _hard_link_refusal()
        except BaseException:
            os.close(fd)
            raise
        return fd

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
        missing, up to the root, each checked as it is made. One that another call makes just
        before counts as there: fine for a folder above, and for this one with `exist_ok`."""
        self._may_write("making a folder")
        missing: list[Self] = []
        here = self
        while not here.exists():
            missing.insert(0, here)
            if not parents or not here._parts:
                break
            here = here._copy(here._parts[:-1])
        if not missing:
            if exist_ok and self.is_dir():
                return
            raise FileExistsError(errno.EEXIST, "the folder exists", self.name)
        for folder in missing:
            try:
                folder._make()
            except FileExistsError:
                if not (exist_ok or folder is not missing[-1]) or not folder.is_dir():
                    raise

    def _make(self) -> None:
        """Make this one folder, in one that is there."""
        real = self._real()
        with _Held(self._root, real.parent, self._led_out()) as held:
            make_private_folder(held.at(real.name), dir_fd=held.fd)
            try:
                held.check_still()
            except HandlerError:  # made through a junction: remove it from where it went
                with contextlib.suppress(OSError):
                    os.rmdir(Path(os.path.realpath(held.folder), real.name))
                raise

    def replace_from(self, source: str | os.PathLike[str], *, read_only_too: bool = False) -> None:
        """Move `source`, a file or folder toft staged on this volume (a temp scope's), to
        this path: a file at this name is replaced, a link at it as the link. The folder
        holding it is held while it moves (`HeldFolder`). Windows refuses to replace a file that
        is read-only, or that a program has open, also one that lets others delete it; with
        `read_only_too` only one that others may not delete is refused (`rename_over`)."""
        self._move_in(source, new=False, read_only_too=read_only_too)

    def create_from(self, source: str | os.PathLike[str]) -> None:
        """`replace_from`, only where nothing is: FileExistsError for a file, a folder or a
        link at this name, one that came a moment ago too, which stays as it is."""
        self._move_in(source, new=True)

    def _move_in(
        self, source: str | os.PathLike[str], *, new: bool, read_only_too: bool = False
    ) -> None:
        self._may_write("moving a file into it")
        folder, name = self._parent_real()
        with HeldFolder(self, folder) as held:
            held.move_in(source, name, new=new, read_only_too=read_only_too)

    def held(self) -> HeldFolder:
        """This folder held while many files are made in it or moved into it, its real place
        found once."""
        self._may_write("writing files into it")
        return HeldFolder(self, self._real())

    def unlink(self, *, missing_ok: bool = False, read_only_too: bool = False) -> None:
        """Delete this file, or a link at its name (never what the link leads to). Windows
        refuses to delete a read-only file; with `read_only_too` it is deleted as it is, its
        read-only mark unchanged, so a hard link to it elsewhere stays read-only (Windows 10
        1809 and later, on NTFS; elsewhere the refusal stands)."""
        self._may_write("deleting it")
        folder, name = self._parent_real()
        with _Held(self._root, folder, self._led_out()) as held:
            held.check_still()
            try:
                try:
                    held.remove(name)
                except PermissionError as refused:
                    if not (read_only_too and _WINDOWS and getattr(refused, "winerror", 0) == 5):
                        raise
                    _delete_read_only(held.folder / name, refused)  # the folder is held
            except FileNotFoundError as exc:
                if not missing_ok or path_too_long(exc):  # Windows says so of a path past its limit
                    raise

    @finishes  # a Ctrl-C half way would leave it under the other name
    def unlink_if(self, same: Callable[[IO[bytes]], bool]) -> str | None:
        """Delete this file if `same` says so of what it holds: None then, else the name it is
        left under. It is moved aside in its folder before `same` looks, so what another
        program saves under its name meanwhile is another file and stays. One that is not
        deleted goes back to its name, or keeps the other (`NAME.toft-ID`) where the name is
        taken by then. Not stopped: a program on POSIX that kept the file open and writes to it
        after `same` looked."""
        self._may_write("deleting it")
        folder, name = self._parent_real()
        short = name.encode()[:_NAME_KEPT].decode(errors="ignore")
        aside = f"{short}.toft-{new_id()}"
        with _Held(self._root, folder, self._led_out()) as held:
            held.check_still()
            held.move_in(name, aside, new=True, here=True)
            try:
                with os.fdopen(os.open(held.at(aside), _READING, dir_fd=held.fd), "rb") as file:
                    delete = same(file)
                if delete:
                    held.remove(aside)
                    return None
            except BaseException:
                with contextlib.suppress(FileExistsError):
                    held.move_in(aside, name, new=True, here=True)
                raise
            try:
                held.move_in(aside, name, new=True, here=True)
            except FileExistsError:
                return aside
            return name

    def rmdir(self) -> None:
        """Delete this empty folder."""
        self._may_write("deleting it")
        folder, name = self._parent_real()
        with _Held(self._root, folder, self._led_out()) as held:
            held.check_still()
            when_let_go(lambda: os.rmdir(held.at(name), dir_fd=held.fd))


class HeldFolder:
    """Real folder `real`, in the root of `path`, held while files are made in it, or files
    toft staged on this volume are moved into it (`HeldFolders`, for many; `replace_from` and
    `create_from`, for one). A link swapped in for it meanwhile sends nothing out of the
    root: what went through a junction made of it is removed there, or moved back to where it
    came from, and refused. A `name` is one name in this folder, already tested: a scoped
    path's `name`."""

    def __init__(self, path: _Guarded, real: Path) -> None:
        self._held = _Held(path._root, real, path._led_out())

    def move_in(
        self,
        source: str | os.PathLike[str],
        name: str,
        *,
        new: bool,
        read_only_too: bool = False,
    ) -> None:
        """Move `source` to `name`: over a file or a link there (`read_only_too`: as
        `replace_from`), or with `new` only where nothing is (FileExistsError)."""
        held = self._held
        held.check_still()
        held.move_in(source, name, new=new, read_only_too=read_only_too)
        try:
            held.check_still()
        except HandlerError:
            with contextlib.suppress(OSError):
                os.replace(Path(os.path.realpath(held.folder), name), source)
            raise

    def create(self, name: str) -> IO[bytes]:
        """A new file `name`, open to write its bytes in place: for a temp scope, where nobody
        reads it before it is whole. FileExistsError when anything is there."""
        return self._held.create(name)

    def close(self) -> None:
        self._held.close()

    def __enter__(self) -> HeldFolder:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class HeldFolders:
    """The folder of each file of many, held from one file to the next: most files of a call go
    to few folders, and finding and holding a folder's real place takes longer than writing a
    small file or moving one."""

    def __init__(self) -> None:
        self._folder: _Guarded | None = None
        self._held: HeldFolder | None = None

    def of(self, path: _Guarded) -> HeldFolder:
        """The folder holding `path`, which is there, held until another is asked for."""
        folder = path.parent
        if self._held is None or folder != self._folder:
            self.close()
            self._folder, self._held = folder, folder.held()
        return self._held

    def close(self) -> None:
        if self._held is not None:
            self._held.close()
            self._held = None

    def __enter__(self) -> HeldFolders:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class _StagedWrite:
    """A file being written whole: a staged file beside the target, which `close()` moves into
    place once the target is checked again (`x`: only where nothing is), and which an error
    drops. The target's folder is held from first to last (`_Held`), and the staged file is
    checked to be in it as soon as it is made, so neither a staged file nor the file lands
    outside the folder checked, and one dropped is dropped where it is.

    One that a Ctrl-C kept from its `with` block, or from closing, is dropped with this."""

    _done = True  # until there is something to move or drop
    _file: IO[Any] | None = None

    def __init__(self, target: _Guarded, mode: str, encoding: str) -> None:
        real = target._real()
        self._target, self._real, self._new = target, real, mode in _NEW_MODES
        # `.<id>.tmp`, never `.NAME.<id>.tmp`: a name near the 255-byte limit leaves no room
        self._staged = f".{new_id()}.tmp"
        try:
            self._begin({} if "b" in mode else {"mode": "w", "encoding": encoding, "newline": ""})
        except BaseException:
            self.discard()
            raise

    @unbroken  # `discard` drops what is known here
    def _begin(self, how: dict[str, Any]) -> None:
        self._held = _Held(self._target._root, self._real.parent, self._target._led_out())
        self._done = False
        self._file = self._held.create(self._staged, **how)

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
        held = self._held
        try:
            self._file.close()
            if not self._unmoved():
                raise _outside_scope("the path now leads somewhere else through a link")
            held.move_in(self._staged, self._real.name, new=self._new, here=True)
        except BaseException:
            self._drop()
            raise
        finally:
            held.close()

    def _unmoved(self) -> bool:
        """Whether the target is still where it was checked, and (held open) its folder too."""
        again = self._target._real()
        if not same_path(again, self._real):
            return False
        if self._held.fd is None:
            return True
        held, there = os.fstat(self._held.fd), os.stat(again.parent)
        return (held.st_dev, held.st_ino) == (there.st_dev, there.st_ino)

    def _drop(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            self._held.remove(self._staged)

    def discard(self) -> None:
        """Drop the staged file: the target stays as it was."""
        if self._done:
            return
        self._done = True
        try:
            if self._file is not None:  # else it was made at most: an encoding nobody knows
                self._file.close()
            self._drop()
        finally:
            self._held.close()

    def __del__(self) -> None:
        if not self._done:
            self.discard()


@dataclass(frozen=True)
class Placed:
    """Where storage placed a scope: its folder, and the folder's real path then (`root`)."""

    folder: str
    root: str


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
    PATH_READ_ONLY, its write form (`os_path_to_write()`) included. A ScopedPath has no
    `__fspath__`: `open(scoped)` fails, so no write gets past these refusals by accident.

    It never changes once made: setting or deleting any of its attributes is PATH_FIXED, so
    a path given to read stays one (the architecture checker refuses the attempt too, as
    `path access`), and a copy of it is itself."""

    __slots__ = ("read_only", "relative", "scope", "writable")

    def __init__(
        self,
        *,
        scope: str,
        folder: Path,
        relative: str = "",
        writable: bool,
        root: str | None = None,
    ) -> None:
        """For storage only (the architecture checker refuses one made anywhere else):
        `folder` is the scope's folder, which storage has placed. `root` is the folder's real
        path when storage placed it, when that was before now: a runtime's copy of a path
        main's storage placed while planning keeps main's (`toft.dispatch.values`)."""
        parts = relative_parts(relative)
        read_only = isinstance(folder, ReadOnlyPath)
        _fill(
            self,
            _folder=folder,
            _parts=parts,
            # the scope's folder as it was when storage placed it: every use compares to it
            _root=real_path(folder) if root is None else root,
            scope=scope,
            relative="/".join(parts),
            read_only=read_only,
            writable=writable and not read_only,
            note=None,
        )
        self._real()  # refuses now what a use would refuse

    def __setattr__(self, name: str, value: object) -> None:
        raise _fixed(name)

    def __delattr__(self, name: str) -> None:
        raise _fixed(name)

    def __copy__(self) -> ScopedPath:
        return self  # it never changes: a copy is itself

    def __deepcopy__(self, memo: dict[int, object]) -> ScopedPath:
        return self

    def _copy(self, parts: tuple[str, ...]) -> ScopedPath:
        child = object.__new__(ScopedPath)
        _fill(
            child,
            _folder=self._folder,
            _root=self._root,
            _parts=parts,
            scope=self.scope,
            relative="/".join(parts),
            read_only=self.read_only,
            writable=self.writable,
            note=None,
        )
        return child

    def _left_root(self) -> HandlerError:
        return _outside_scope(
            f"scope {self.scope!r}'s folder now leads somewhere else (a link replaced it)",
            "Put the scope's folder back where it was and remove the link; toft storage "
            f"show {self.scope} shows where it belongs.",
        )

    def _led_out(self) -> HandlerError:
        return _outside_scope(
            f"a path in scope {self.scope!r} leads out of it through a link or junction",
            "Remove the link from the scope's folder, or copy what it leads to into the scope.",
        )

    def _root_entry(self) -> tuple[Path, str]:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "SCOPE_FOLDER",
            f"scope {self.scope!r}'s own folder is not removed this way",
            f"Trash the whole scope: toft storage trash {self.scope}",
        )

    def _above(self) -> ScopedPath:
        return self  # the scope's own folder is its own parent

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

    @property
    def name(self) -> str:
        """The last name of the path; "" for the scope's own folder."""
        return self._parts[-1] if self._parts else ""

    def placed(self) -> Placed:
        """Where storage placed this path's scope: for a plan only, so a runtime makes the same
        path again (`toft.contracts.AnsweredPath`), never to build a path from."""
        return Placed(folder=str(self._folder), root=self._root)

    def __str__(self) -> str:
        return f"{self.scope}:{self.relative}"

    def __repr__(self) -> str:
        return f"ScopedPath({self.scope!r}, {self.relative!r}, writable={self.writable})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ScopedPath):
            return NotImplemented
        mine = (self.scope, self._parts, self._root, self.writable)
        return mine == (other.scope, other._parts, other._root, other.writable)

    def __hash__(self) -> int:
        return hash((self.scope, self._parts, self._root, self.writable))


def _fill(path: ScopedPath, **values: object) -> None:
    """Set a new ScopedPath's attributes: the one place they are set."""
    for name, value in values.items():
        object.__setattr__(path, name, value)


def _fixed(name: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "PATH_FIXED",
        f"a scoped path never changes: its `{name}` was fixed when storage made it",
        "Ask storage for the path you need: storage.path(scope, relative, write=True) gives "
        "one to write, to the scope's owner only; anyone else writes with storage.write_file.",
    )


@dataclass(frozen=True)
class OutsidePlacement:
    """What main found binding an outside path while planning, for a runtime to bind it the
    same way with no TOFT_HOME (`OutsidePath.placed`): the path as given made absolute
    (`folder`), its real path (`root`), the identity of what it named then (`device`,
    `inode`; None when nothing was there), and TOFT_HOME's volume (`home_device`), where a
    hard-linked file is refused."""

    folder: str
    root: str
    device: int | None
    inode: int | None
    home_device: int | None


def _identity(path: str) -> tuple[int, int] | None:
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_dev, found.st_ino


class OutsidePath(_Guarded):
    """A path outside `TOFT_HOME`, as the caller gave it (`given`): the one other kind of path
    a handler takes, and only the operations on the architecture checker's list take one (a
    params field typed `OutsidePath`). The Dispatcher binds it to the call's tenant before the
    handler runs (`bound`), with what its field declares (`Outside`), and every use checks it
    again, links followed:

    - it reaches exactly what was given: the file, or, for a field that declares a folder,
      the folder and what is inside it; `parent` never climbs above it, and a link inside
      that leads out of it is PATH_OUTSIDE_GIVEN;
    - it writes (or removes) only where its field declares `write`, else PATH_READ_ONLY;
    - one in another tenant's folder is OTHER_TENANT_PATH, one anywhere else in TOFT_HOME
      (personal's folder included) or above it INSIDE_TOFT_HOME, and a hard-linked file on
      TOFT_HOME's volume HARD_LINKED_FILE.

    A runtime has no TOFT_HOME to check against: it binds the path from what main found
    while planning (`placement`, carried in the ticket), and every use there refuses a path
    that names another file than main checked (PATH_OUTSIDE_GIVEN), by its identity.

    Errors name the param (`label`), never the path."""

    __slots__ = ("_home", "_label", "_own", "_placement", "_use", "given")

    def __init__(self, given: str | os.PathLike[str]) -> None:
        self.given = os.fspath(given)
        if sys.platform == "win32":  # Explorer copies a path in quotes, which no name there holds
            self.given = self.given.strip('"')
        self._folder, self._root, self._parts = Path(), "", ()
        self._home: Path | None = None  # None until the Dispatcher binds it
        self._placement: OutsidePlacement | None = None  # a runtime's binding
        self._own, self._label, self._use = "", "the path", Outside()
        self.note = None

    def bound(self, home: Path, own: str, label: str, use: Outside | None = None) -> OutsidePath:
        """This path for tenant `own` in `home`, checked now; `label` names it in errors (the
        param's name) and `use` says what it reaches (`Outside`; a file to read by default).
        A relative path is taken from the working folder, `~` as the user's."""
        made = OutsidePath(self.given)
        made._folder = Path(os.path.abspath(os.path.expanduser(self.given)))
        made._root = real_path(made._folder)
        made._home, made._own, made._label = home, own, label
        made._use = use or Outside()
        real = made._real()
        made._refuse_closed(real)
        made._refuse_hard_link(real)
        return made

    def is_bound(self) -> bool:
        """Whether the Dispatcher bound it (in main, or in a runtime from main's placement)."""
        return self._home is not None or self._placement is not None

    def placement(self) -> OutsidePlacement:
        """What this bound path is now, for a runtime to bind it the same way (`placed`).
        Unbound, OUTSIDE_PATH_UNBOUND."""
        self._real()
        found = _identity(self._root)
        return OutsidePlacement(
            folder=str(self._folder),
            root=self._root,
            device=None if found is None else found[0],
            inode=None if found is None else found[1],
            home_device=self._home_device(),
        )

    def placed(
        self, placement: OutsidePlacement, own: str, label: str, use: Outside | None = None
    ) -> OutsidePath:
        """This path as main bound it while planning (`placement`), in a runtime, which has no
        TOFT_HOME to check against: main refused another tenant's folder and TOFT_HOME, and
        each use here refuses a path that names another file than main checked then
        (PATH_OUTSIDE_GIVEN), a link or a file swapped in since."""
        made = OutsidePath(self.given)
        made._folder, made._root = Path(placement.folder), placement.root
        made._placement, made._own, made._label = placement, own, label
        made._use = use or Outside()
        made._refuse_hard_link(made._real())
        return made

    def _copy(self, parts: tuple[str, ...]) -> OutsidePath:
        child = OutsidePath(self.given)
        child._folder, child._root, child._parts = self._folder, self._root, parts
        child._home, child._own, child._label, child._use = (
            self._home, self._own, self._label, self._use
        )  # fmt: skip
        child._placement = self._placement
        return child

    def _real(self) -> Path:
        if self._home is None and self._placement is None:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "OUTSIDE_PATH_UNBOUND",
                f"{self._label} was used before the Dispatcher checked it",
                "Take an outside path as a params field typed OutsidePath: the Dispatcher "
                "binds it to the call's tenant before the handler runs.",
            )
        return super()._real()

    def _refuse_place(self, real: str) -> None:
        if self._placement is not None:
            self._refuse_swap(self._placement)
            return
        assert self._home is not None  # _real checked it
        place = refuse_other_tenant(self._home, self._own, Path(real), f"`{self._label}`")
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

    def _refuse_closed(self, real: Path) -> None:
        """Refuse what nobody can say of whether it is there: every use would call it missing."""
        try:
            os.stat(real)
        except PermissionError:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "FOLDER_CLOSED",
                f"`{self._label}` is in a folder that your account may not look into",
                "Open that folder to your account, or give a path in another one.",
            ) from None
        except OSError:
            pass  # not there, or opening it says what is wrong

    def _beyond(self, message: str) -> HandlerError:
        return HandlerError(
            ErrorCategory.PERMISSION,
            "PATH_OUTSIDE_GIVEN",
            f"`{self._label}` {message}",
            "Use the path as it was given: a file, or, for a field that takes a folder, what "
            "is inside that folder.",
        )

    def _left_root(self) -> HandlerError:
        return self._beyond("now leads somewhere else than when it was given (a link replaced it)")

    def _refuse_swap(self, placement: OutsidePlacement) -> None:
        """In a runtime: refuse a root that is another file or folder than main checked (one
        moved or copied over it since). One that is gone is left to the use to report."""
        was = (placement.device, placement.inode)
        now = _identity(str(self._folder))
        if was != (None, None) and now is not None and now != was:
            raise self._beyond("is now another file than the one checked when it was planned")

    def _led_out(self) -> HandlerError:
        return self._beyond("leads out of what was given through a link or junction")

    def _below(self, names: tuple[str, ...]) -> OutsidePath:
        if not self._use.folder:
            raise self._beyond("was given as a file, so nothing lies below it")
        return super()._below(names)

    def _above(self) -> OutsidePath:
        raise self._beyond("reaches above what was given")

    def _root_entry(self) -> tuple[Path, str]:
        return Path(real_path(self._folder.parent)), self._folder.name

    def _may_write(self, action: str) -> None:
        if not self._use.write:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "PATH_READ_ONLY",
                f"`{self._label}` was given to read; {action} could change it",
                "Only an outside path whose field declares it written (Outside(write=True)) "
                "is written; this one is read.",
            )
        self._real()

    def _home_device(self) -> int | None:
        if self._placement is not None:
            return self._placement.home_device
        assert self._home is not None
        try:
            return os.stat(self._home).st_dev
        except OSError:
            return None  # no TOFT_HOME to share a volume with: refuse wherever it is

    @property
    def name(self) -> str:
        return self._parts[-1] if self._parts else self._folder.name or Path(self.given).name

    @property
    def absolute(self) -> str:
        """The path as the Dispatcher bound it: absolute, `~` expanded, links not followed;
        for a call that takes an outside path as text and checks it itself
        (`storage.copy_in`). Unbound, OUTSIDE_PATH_UNBOUND."""
        self._real()
        return str(self._folder.joinpath(*self._parts))

    def holder_exists(self) -> bool:
        """Whether the folder holding this path is there: a file to make needs one. It names
        no folder above what was given, only says yes or no."""
        self._real()
        folder, _ = self._parent_real()
        return folder.is_dir()

    def in_git_worktree(self) -> bool:
        """Whether this path lies in a git worktree: a `.git` folder or file in the folder
        holding it or any folder above that, links followed. Something that holds secrets
        (a vault export) is refused there, since git holds source only."""
        self._real()
        folder, _ = self._parent_real()
        return any(os.path.lexists(f / ".git") for f in (folder, *folder.parents))

    def __str__(self) -> str:
        return os.path.join(self.given, *self._parts)

    def __repr__(self) -> str:
        return f"OutsidePath({str(self)!r})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, OutsidePath):
            return NotImplemented
        mine = (self.given, self._root, self._parts, self._own)
        return mine == (other.given, other._root, other._parts, other._own)

    def __hash__(self) -> int:
        return hash((self.given, self._root, self._parts, self._own))
