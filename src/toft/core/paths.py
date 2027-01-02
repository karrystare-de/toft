"""Where a path lies under `TOFT_HOME`, decided by file identity (`os.path.samefile`) and
on-disk names, never by spelling: on a case-insensitive volume `TENANTS/Acme` is the same
folder as `tenants/acme`, and a link is followed to where it leads (`locate`,
`refuse_other_tenant`). Also `TOFT_HOME`'s layout names, `make_private_folder`,
`write_atomic`, `path_too_long` / `held_open` for Windows' errors, `while_held` to try again
what one of them refuses for a moment (`when_let_go` for a move or a deletion, `one_wait` for one
bound on all that a call waits), `seen` to tell whether a file was written to since it was
read, `disks_of` for the disks a folder is on, and `shown_home` for a path in a message. Two real
paths are compared by `real_path` or `resolved` and `is_within` or `same_path`, never by
`os.path.realpath` or `Path.resolve`, which on Windows can be wrong while a file changes. The
kinds of path a handler holds are in `toft.core.scoped_paths`."""

from __future__ import annotations

import contextlib
import errno
import functools
import os
import re
import shlex
import stat
import sys
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NamedTuple, Protocol

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.interrupts import surrounds
from toft.core.personal import PERSONAL

# TOFT_HOME's layout: the one place its folders' names are spelled.
# TOFT_HOME/tenants/<tenant>/{catalogs,files,temp}/
TENANTS = "tenants"
CATALOGS = "catalogs"
FILES = "files"
TEMP = "temp"
TRASH = "trash"  # temp/trash/: one slot per entry, by its id
OWN_AREAS = (CATALOGS, FILES, TEMP)
# A lake's folder holds its tables, the file storage writes so the folder describes itself,
# and what file browsers leave in any folder. Storage writes the first; the dataset doctor
# knows them all, and a plugin may not import storage.
LAKE_TOML = "lake.toml"
LAKE_LOCKS = "toft.locks"  # in a lake's folder: a folder for each table that was written
OS_LITTER = frozenset({".DS_Store", "Thumbs.db", "desktop.ini"})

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
# long paths are for files: Windows starts no program whose own path is longer
SHORTER_HOME = (
    "Windows starts no program whose path is longer than 260 characters, whether long paths are "
    "enabled or not. Set TOFT_HOME to a shorter folder, e.g. C:\\toft."
)
_OWN_STREAMS = ("::$DATA", ":Zone.Identifier:$DATA")  # a file's data, a download's mark
WIN_HELD_OPEN = (32, 33)  # Windows' sharing and lock violations; access denied (5) is not one
_FULL = (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))
_WIN_FULL = (39, 112)  # Windows' ERROR_HANDLE_DISK_FULL and ERROR_DISK_FULL
# what Windows gives for moving a folder that holds a file another program has open
WIN_ACCESS_DENIED = 5
DENIED_S = 2.0  # how long what Windows refuses for a moment is tried again (`while_held`)
DENIED_POLL_S = 0.005
# How old a file's time must be for a later write to show in it (`seen`): FAT keeps it to two
# seconds, every other file system finer; and some more, as a clock is read in steps.
RESTS_S = 3.0
OTHER_CLOCK_S = 600.0  # the same on a server, whose clock may be slow (Windows lets in 5 minutes)
# How long after a write a later one has another time (`at_rest`): every clock but FAT's and an old
# server's has steps finer than the first; theirs are of 1 or 2 s, so show no part of a second.
STEP_S = 0.02
WHOLE_STEP_S = 2.0
_WINDOWS = sys.platform == "win32"  # which system this is, however a test names it later
_LOOKS = 10  # how often `real_path` looks up a file that moves at each look
_WIN_LINK_LOOP = 1921  # Windows' "can't resolve the name": a link that leads to itself
PRIVATE = 0o700  # a folder toft makes: only its owner reads it


def shown_home(path: Path) -> str:
    """`path` with the home folder as `~`: where a file is, without the user's name."""
    try:
        return str(Path("~") / path.relative_to(Path.home()))
    except (ValueError, RuntimeError):  # outside the home folder, or no home folder known
        return str(path)


def home_hidden(text: str) -> str:
    """`text` with the home folder written as `~` wherever it names it: as the OS writes it,
    with forward slashes (a `file:` URL), and on Windows in any case. A tool's message (uv's)
    names files by their whole path, and that holds the user's name."""
    try:
        home = Path.home()
    except RuntimeError:  # no home folder known
        return text
    if home == Path(home.anchor):  # a home at a drive's root is no folder to hide
        return text
    forms = sorted({str(home), home.as_posix()}, key=len, reverse=True)
    # the whole folder, not the start of another one's name (`C:\Users\ann` in `annie`)
    pattern = "(?:" + "|".join(re.escape(f) for f in forms) + r")(?![\w.-])"
    return re.sub(pattern, "~", text, flags=re.IGNORECASE if os.name == "nt" else 0)


def path_too_long(exc: OSError, path: str | os.PathLike[str] | None = None) -> bool:
    """Whether `exc` failed because a path is too long: Windows' "filename or extension is
    too long" (206), or a name too long on POSIX. While long paths are off, Windows says of most
    paths past MAX_PATH that they are not found (3; `open` gives no Windows error at all): `path`,
    or without it one that `exc` names itself. While they are on, such a one is just not there."""
    winerror = getattr(exc, "winerror", None)
    if winerror == 206 or exc.errno == errno.ENAMETOOLONG:
        return True
    if winerror != 3 and not (_WINDOWS and winerror is None and exc.errno == errno.ENOENT):
        return False
    named = [os.fspath(p) for p in ((exc.filename, exc.filename2) if path is None else (path,))
             if isinstance(p, str | os.PathLike)]  # fmt: skip
    past = any(len(p) >= MAX_PATH and not str(p).startswith("\\\\?\\") for p in named)
    return past and not (_WINDOWS and _takes_long_paths())


def is_full(exc: OSError) -> bool:
    """Whether `exc` is a disk with no room left (or the user's share of it)."""
    return exc.errno in _FULL or getattr(exc, "winerror", None) in _WIN_FULL


def held_open(exc: BaseException) -> bool:
    """Whether `exc` is Windows refusing a file another program holds open: a sharing or a
    lock violation (Excel holds a file it shows with no sharing). Python's open() reports
    those as errno 13 alone, as it reports access denied, so a PermissionError without its
    Windows error that names a file asks Windows again, opening the file for reading. One in the
    system's own words that names none is of a file that is open already: Windows refuses to read
    or write there only what another program has locked (a database its bytes)."""
    if not isinstance(exc, PermissionError):
        return False
    winerror = getattr(exc, "winerror", None)
    if winerror is None and sys.platform == "win32":
        if exc.filename is None:
            return exc.args == (errno.EACCES, os.strerror(errno.EACCES))
        if isinstance(exc.filename, str | os.PathLike):
            winerror = _open_error(os.fspath(exc.filename))
    return winerror in WIN_HELD_OPEN


def while_held[T](
    do: Callable[[], T],
    *,
    passing: Callable[[PermissionError], bool] = held_open,
    for_s: float | None = None,
) -> T:
    """`do()`, tried again while Windows refuses it for a moment only: `passing` says whether a
    refusal may pass (by default: another program holds the file, as a virus scanner holds
    each new one while it reads it). For up to `for_s` seconds from the first refusal
    (DENIED_S, or what `one_wait` has left of it; 0 tries once), then the refusal is raised, as
    any other is at once."""
    all_of_it = _waits.get() if for_s is None else None
    limit = all_of_it.left if all_of_it else DENIED_S if for_s is None else for_s
    since: float | None = None
    while True:
        try:
            return do()
        except PermissionError as exc:
            since = since or time.monotonic()
            waited = time.monotonic() - since
            if waited >= limit or not passing(exc):
                if all_of_it is not None:
                    all_of_it.left = max(all_of_it.left - waited, 0)
                raise
        time.sleep(DENIED_POLL_S)


@dataclass
class _Waits:
    """What a call has left to wait for files that nobody lets go of."""

    left: float


_waits: ContextVar[_Waits | None] = ContextVar("toft-waits", default=None)


@surrounds
def one_wait(for_s: float = DENIED_S, *, anew: bool = False) -> Iterator[None]:
    """In this block (and thread) `while_held` waits `for_s` seconds in all, and not for each file,
    for what is never let go: a call that goes on past a file (gc, a sweep, a move's originals) says
    after two seconds what stayed, and not after as many for each of thousands. With 0 it waits for
    nothing: for what the next toft does all the same. A wait that ended well takes nothing of it,
    as whoever held that file only looks at each one. One within another never waits longer than
    the outer one has left, and what it takes is the outer one's too. `anew`: this one is within
    none, whatever is there, and nothing is once it ends: a Ctrl-C as a block ends that is in no
    call (`surrounds`) can leave its bound behind, and in a notebook nothing would be waited for
    from then on."""
    outer = None if anew else _waits.get()
    has = for_s if outer is None else min(for_s, outer.left)
    mine = _Waits(has)
    _waits.set(mine)
    try:
        yield
    finally:
        _waits.set(outer)
        if outer is not None:
            outer.left = max(outer.left - (has - mine.left), 0)


def when_let_go[T](do: Callable[[], T]) -> T:
    """`do()`, a move or a deletion, `while_held`. Of a move Windows says "access denied", and not
    "in use", when what it would replace is open, or a file in the folder that it moves."""
    return while_held(do, passing=_may_let_go)


def _may_let_go(exc: PermissionError) -> bool:
    if held_open(exc):
        return True
    if getattr(exc, "winerror", None) != WIN_ACCESS_DENIED or exc.filename2 is None:
        return False
    try:
        there = os.lstat(exc.filename2)
    except OSError:  # nothing to replace: it is what moves
        return True
    # a folder, or a read-only file, is never replaced, however long one waits
    return stat.S_ISREG(there.st_mode) and bool(there.st_mode & stat.S_IWRITE)


class Seen(NamedTuple):
    """A file as it was when a read of it began (`seen`): what tells whether it was written to
    since."""

    size: int
    modified_ns: int
    which: tuple[int, int, int]  # its disk, its id, and on POSIX when anything of it changed
    rests: bool  # whether a write that comes later shows in its time

    def moved(self, now: Seen) -> bool:
        """Whether a write shows: another size, or another time."""
        return (now.size, now.modified_ns) != (self.size, self.modified_ns)

    def surely(self, now: Seen) -> bool:
        """Whether it surely is as it was. When it neither `moved` nor is `surely` the same, only
        its content can tell: a file saved twice within a tick of its disk's clock has one time,
        and another file may have been given the time of this one."""
        return self.rests and (now.size, now.modified_ns, now.which) == self[:3]


def seen(look: Callable[[], os.stat_result], *, rests_s: float = RESTS_S) -> Seen:
    """The file that `look` looks at (`os.fstat` of the open file, right before it is read)."""
    # first: a write between the two must not count as an old one
    began = time.time_ns()  # noqa: TID251  # as files have it
    found = look()
    # Windows has the time a file was made there, which says nothing of a write
    changed = 0 if os.name == "nt" else found.st_ctime_ns
    rests = max(found.st_mtime_ns, changed) <= began - int(rests_s * 1_000_000_000)
    which = (found.st_dev, found.st_ino, changed)
    return Seen(found.st_size, found.st_mtime_ns, which, rests)


def at_rest(look: Callable[[], os.stat_result]) -> Seen:
    """`seen`, once a write that comes later will show in the file's time: one that comes within
    the same step of its disk's clock does not. It waits for that where the file was written a
    moment ago, 20 ms or, where times are whole seconds, 2 s; so for many files that were written
    before the first is looked at it waits once. A server's clock that is ahead by more is not
    waited for."""
    now = seen(look)
    step = STEP_S if now.modified_ns % 1_000_000_000 else WHOLE_STEP_S
    left = step - (time.time_ns() - now.modified_ns) / 1_000_000_000  # noqa: TID251  # a file's
    if not 0 < left <= 2 * step:  # FAT rounds a time up
        return now
    time.sleep(left)
    return seen(look)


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


def has_streams(path: str | os.PathLike[str]) -> bool:
    """Whether a file or folder on Windows holds more than its own data. A file written by the
    name `a:b` is a stream of a file `a`, no file of its own: a list shows `a`, and what copies
    `a` by its data leaves the stream behind. The mark Windows puts on a download
    (`Zone.Identifier`) does not count. False elsewhere, where `a:b` is a name like another,
    and for a path that can't be looked at."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class Stream(ctypes.Structure):
        _fields_ = [("size", ctypes.c_longlong), ("name", ctypes.c_wchar * (MAX_PATH + 36))]

    k32 = ctypes.WinDLL("kernel32")
    k32.FindFirstStreamW.restype = wintypes.HANDLE
    k32.FindFirstStreamW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]  # fmt: skip
    k32.FindNextStreamW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.FindClose.argtypes = [wintypes.HANDLE]
    found = Stream()
    handle = k32.FindFirstStreamW(os.fspath(path), 0, ctypes.byref(found), 0)
    if handle in (None, wintypes.HANDLE(-1).value):  # a folder with none; no such file
        return False
    try:
        while found.name in _OWN_STREAMS:
            if not k32.FindNextStreamW(handle, ctypes.byref(found)):
                return False
        return True
    finally:
        k32.FindClose(handle)


def real_path(path: str | os.PathLike[str]) -> str:
    """Where `path` really is, links followed, in one spelling, so two real paths can be compared
    (`is_within`, `same_path`): `os.path.realpath`, but right on Windows too while the file is
    made, moved or deleted. There the system opens what is at a path and only then says where it
    is, so a file that moves in between is said to be where it went, and one that is deleted in
    `$Extend\\$Deleted`; and Python keeps the `\\\\?\\` it is told when a second look finds no
    file. So here:

    - The system is asked by the long form, which takes one look, and follows a link past 260
      characters whatever its setting.
    - An answer that is the path asked for is right. Any other is believed only when something
      on the way leads there (`_led`); else the file went as it was looked at, and it is looked
      up again: one that went is found where it was asked for, as any missing one is. One that
      never comes to rest gives the last answer, for the caller to refuse.
    - The answer is spelled plain (`C:\\x`, `\\\\host\\share\\x`), but in the long form where the
      plain one would not lead to it: a name Windows changes (`x `), or longer than this
      process may use. A path that was given too long stays plain, so its use is refused
      (PATH_TOO_LONG): in the long form toft would make files few programs can open."""
    if not _WINDOWS:
        return os.path.realpath(path)
    asked, too_long = os.fspath(path), False
    if asked.startswith("\\\\?\\"):
        asked = os.path.normpath(asked)
    else:
        asked = os.path.abspath(asked)  # as Windows reads it: without a last dot or space
        too_long = len(asked) >= MAX_PATH
        if not asked.startswith("\\\\.\\"):  # a device has no long form
            asked = _long(asked)
    for _ in range(_LOOKS):
        found = os.path.realpath(asked)
        if same_path(found, asked) or same_path(found, _led(asked, found)):
            break
    plain = plain_spelling(found)
    usable = len(plain) < MAX_PATH or too_long or _takes_long_paths()
    return plain if usable and os.path.abspath(plain) == plain else found


def _led(asked: str, found: str) -> str:
    """Where the way of `asked` leads, one name after the other from its drive: only a link
    (`_may_lead`) or a short name (`LONGNA~1`) leads elsewhere, or a drive that stands for a
    folder (`subst`, a mapped one), which `found`, the system's answer, is never on."""
    drive, root, names = os.path.splitroot(asked)
    here = drive + root
    if not is_within(found, here):
        here = os.path.realpath(here)
    for name in names.split(os.sep):
        here = os.path.join(here, name)
        if "~" in name or _may_lead(here):
            here = os.path.realpath(here)
    return here


def _may_lead(path: str) -> bool:
    """Whether what is at `path` itself is a link, a junction, or anything else Windows may follow
    elsewhere (a reparse point: a mounted volume, a server's DFS folder); not when nothing is
    there, or it can't be looked at."""
    try:
        return os.lstat(path).st_reparse_tag != 0
    except OSError:
        return False


def resolved(path: str | os.PathLike[str]) -> Path:
    """`Path(path).resolve()`, but where `real_path` says it is: as there, a link that leads to
    itself is a RuntimeError, and a name with a null a ValueError."""
    if not _WINDOWS:
        return Path(path).resolve()
    real = Path(real_path(path))
    try:
        real.stat()
    except OSError as exc:
        if exc.winerror == _WIN_LINK_LOOP:
            raise RuntimeError("a link leads to itself") from None
    return real


@functools.cache
def _takes_long_paths() -> bool:
    """Whether this process may use a plain path past MAX_PATH: Windows' setting, and Python's
    own word that it can. Windows only."""
    import ctypes

    ask = getattr(ctypes.WinDLL("ntdll"), "RtlAreLongPathsEnabled", None)
    if ask is None:  # before Windows 10 1607, which has no such setting
        return False
    ask.restype = ctypes.c_ubyte
    return bool(ask())


def plain_spelling(path: str) -> str:
    """`path` without Windows' long or device prefix (`\\\\?\\C:\\x` is `C:\\x`)."""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    return path.removeprefix("\\\\?\\")


def long_form(path: Path) -> Path:
    """Absolute `path` in Windows' long form (`\\\\?\\C:\\x`), which takes any name as it is and
    more than 260 characters whatever the system's setting; as it is on other systems."""
    return path if not _WINDOWS else Path(_long(plain_spelling(str(path))))


def _long(plain: str) -> str:
    return "\\\\?\\UNC\\" + plain[2:] if plain.startswith("\\\\") else "\\\\?\\" + plain


def last_name(path: str) -> str:
    """The last name of a path, of whichever system it is: split at both separators."""
    return re.split(r"[/\\]", path)[-1]


def same_path(a: str | os.PathLike[str], b: str | os.PathLike[str]) -> bool:
    """Whether two real paths are one, in the volume's case, whichever form each is in."""
    return _compared(a) == _compared(b)


def is_within(path: str | os.PathLike[str], folder: str | os.PathLike[str]) -> bool:
    """Whether `path` is `folder` or lies under it, both real paths, in the volume's case,
    whichever form each is in."""
    p, f = _compared(path), _compared(folder)
    return p == f or p.startswith(f.rstrip(os.sep) + os.sep)


def place_in(path: str, folder: str | os.PathLike[str]) -> str | None:
    """Where `path` lies below `folder`, whose links are followed, as a POSIX path (`q3/a.ipynb`);
    None when it is outside. Nothing looks `path` up: its disk may be a share that is gone, which
    keeps whoever asks waiting."""
    return _place_in(path, folder) or _place_in(path, resolved(folder))


def _place_in(path: str, folder: str | os.PathLike[str]) -> str | None:
    plain, root = (os.path.normpath(plain_spelling(str(p))) for p in (path, folder))
    if not is_within(plain, root) or same_path(plain, root):
        return None
    return "/".join(Path(plain).parts[len(Path(root).parts) :])


def really_within(path: str | os.PathLike[str], folder: str | os.PathLike[str]) -> bool:
    """`is_within` for two paths as they are given: links followed (`resolved`)."""
    return is_within(resolved(path), resolved(folder))


def _compared(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(plain_spelling(os.fspath(path)))


# -- which physical disk ---------------------------------------------------------------------------


def disks_of(
    path: str | os.PathLike[str], *, root: str | os.PathLike[str] = "/"
) -> frozenset[str] | None:
    """The physical disks that `path`, which is there, lies on: two folders that have one in common
    are lost with it. None where the system does not tell: a share, a folder in memory, a
    container's, a drive that a program makes up. It asks what anybody may ask, and starts no
    program. A disk that is itself a file (a virtual disk) is a disk of its own here. `root`: where
    `/sys`, `/proc` and `/dev` are, for a test."""
    try:
        if _is_share(os.fspath(path)):  # one that is gone takes seconds to say so
            return None
        device = os.stat(path).st_dev
        if _WINDOWS:
            return _windows_disks(real_path(path))
        if sys.platform == "darwin":
            return _mac_disk(device, os.path.join(root, "dev"))
        return _linux_disks(os.path.realpath(path), device, os.fspath(root))
    except (OSError, ValueError):  # it went, or no right to it; a name with a null
        return None


def _is_share(path: str) -> bool:
    return _WINDOWS and plain_spelling(path).startswith("\\\\")


def _windows_disks(real: str) -> frozenset[str] | None:
    """Of the volume that is mounted there, at a letter or in a folder, each disk with a part of it.
    Opened with no right at all, a volume still says this to everybody, BitLocker's too."""
    if sys.platform != "win32" or _is_share(real):  # a letter that stands for a share
        return None
    import ctypes
    from ctypes import wintypes

    most = 64  # disks of one volume; Windows says so when there are more

    class Part(ctypes.Structure):
        _fields_ = [("disk", wintypes.DWORD), ("start", ctypes.c_longlong),
                    ("length", ctypes.c_longlong)]  # fmt: skip

    class Parts(ctypes.Structure):
        _fields_ = [("count", wintypes.DWORD), ("each", Part * most)]

    k32 = ctypes.WinDLL("kernel32")
    k32.GetVolumePathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    k32.GetVolumeNameForVolumeMountPointW.argtypes = k32.GetVolumePathNameW.argtypes
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        wintypes.DWORD, wintypes.HANDLE,
    ]  # fmt: skip
    k32.DeviceIoControl.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
    ]  # fmt: skip
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    asked = _long(plain_spelling(real))
    mount, volume = ctypes.create_unicode_buffer(len(asked) + 2), ctypes.create_unicode_buffer(64)
    if not k32.GetVolumePathNameW(asked, mount, len(mount)):
        return None
    if not k32.GetVolumeNameForVolumeMountPointW(mount.value, volume, len(volume)):
        return None
    share_all, open_existing, volume_disk_extents = 1 | 2 | 4, 3, 0x560000
    handle = k32.CreateFileW(volume.value.rstrip("\\"), 0, share_all, None, open_existing, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return None
    parts, told = Parts(), wintypes.DWORD()
    try:
        if not k32.DeviceIoControl(
            handle, volume_disk_extents, None, 0, ctypes.byref(parts), ctypes.sizeof(parts),
            ctypes.byref(told), None,
        ):  # fmt: skip
            return None
    finally:
        k32.CloseHandle(handle)
    return frozenset(str(part.disk) for part in parts.each[: parts.count]) or None


def _mac_disk(device: int, dev: str) -> frozenset[str] | None:
    """Of the volume with this number, `disk3s5`, the disk it is a slice of. All volumes of an APFS
    container are of one such disk; that two containers share a drive it does not tell."""
    with os.scandir(dev) as found:
        for one in found:
            disk = re.match(r"disk\d+", one.name)
            if disk and one.stat(follow_symlinks=False).st_rdev == device:
                return frozenset({disk[0]})
    return None


def _linux_disks(real: str, device: int, root: str) -> frozenset[str] | None:
    """Of the block device with this number, the disks under it. The files of btrfs have a number
    that no device has: there the mount says which device it is made of."""
    node = _block_device(device, root)
    if node is None and (source := _mounted(real, root)) is not None:
        node = _block_device(os.stat(os.path.join(root, source.lstrip("/"))).st_rdev, root)
    return None if node is None else frozenset(_disks_under(node))


def _block_device(device: int, root: str) -> str | None:
    """Where the kernel's tree has the block device with this number."""
    link = os.path.join(root, "sys/dev/block", f"{os.major(device)}:{os.minor(device)}")
    return os.path.realpath(link) if os.path.exists(link) else None


def _disks_under(node: str) -> set[str]:
    """The disk of a partition, and those that an encrypted, a joined or a mirrored one lies on."""
    if os.path.exists(os.path.join(node, "partition")):
        node = os.path.dirname(node)
    slaves = os.path.join(node, "slaves")
    under = os.listdir(slaves) if os.path.isdir(slaves) else []
    if not under:
        return {os.path.basename(node)}
    return set().union(*(_disks_under(os.path.realpath(os.path.join(slaves, n))) for n in under))


def _mounted(real: str, root: str) -> str | None:
    """The device in `/dev` that the file system `real` is on was mounted from; None for one that
    was mounted from no device."""
    at, source = "", None
    with open(os.path.join(root, "proc/self/mountinfo"), encoding="utf-8") as lines:
        for line in lines:
            mount, _, of = line.partition(" - ")
            point = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), mount.split()[4])
            if is_within(real, point) and len(point) >= len(at):
                at, source = point, of.split()[1]  # of two at one place, the last lies on top
    return source if source is not None and source.startswith("/dev/") else None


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


def same_name_key(name: str) -> str:
    """The one key for "is this the same name" when no volume is at hand to ask (a folder
    grant's one write per file): composed (NFC, the form `relative_parts` keeps every name
    in, so `é` as one character and as `e` and a combining mark are one name), then
    casefolded where case does not matter (Windows, macOS), and composed again, since a
    folded name may not be. Storage itself asks the volume (`case_insensitive`)."""
    composed = unicodedata.normalize("NFC", name)
    if sys.platform not in ("win32", "darwin"):
        return composed
    return unicodedata.normalize("NFC", composed.casefold())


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
    real = resolved(path)
    tail: list[str] = []  # the parts that do not exist, outermost first, as given
    cur = real
    while not _is_seen(cur) and cur != cur.parent:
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


def _is_seen(path: Path) -> bool:
    """False also where this person may not look, or where no name is that long: the folder that it
    would be in tells its place as well."""
    try:
        return path.exists()
    except OSError as exc:
        if isinstance(exc, PermissionError) or exc.errno == errno.ENAMETOOLONG:
            return False
        raise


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


def refuse_other_tenant(
    home: Path, own: str, path: Path, label: str, cache: Listing | None = None
) -> Place:
    """Where `path` (links followed) lies for tenant `own`; OTHER_TENANT_PATH, naming `label`
    (never the path), when that is another tenant's folder. Personal's folder is not refused
    to a tenant: every tenant may read personal, and its place comes back as area `tenant`,
    tenant `personal`, for the caller to keep to reading. Decided by file identity, so
    `TENANTS/Beta` on a case-insensitive volume is beta's folder."""
    place = locate(home, own, path, cache)
    if place.area == "tenant" and not (place.tenant == PERSONAL and own != PERSONAL):
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "OTHER_TENANT_PATH",
            f"{label} is in another tenant's folder",
            "Open a session in that tenant to use it (personal is read with s.personal); this "
            f"one works in {own!r}.",
        )
    return place


# -- a folder that is closed to its person ---------------------------------------------------------


def is_there(path: Path) -> bool:
    """Whether `path` is there; FOLDER_CLOSED when this person may not look (`folder_closed`)."""
    try:
        return path.exists()
    except PermissionError as exc:
        refused = folder_closed(path) or exc
    raise refused


def folder_closed(path: str | os.PathLike[str]) -> HandlerError | None:
    """FOLDER_CLOSED when this person may not read `path`, or look into a folder that it is in:
    which one that is, and the command that gives it back. What toft makes lets in its owner alone,
    and on Windows one toft in a terminal opened "as administrator" made it the administrators'
    (`give_to_its_person`). None for what is gone, or held open by another program."""
    asked, refused = Path(plain_spelling(os.fspath(path))), False
    for at in (asked, *asked.parents):
        try:
            found = long_form(at).stat()
        except PermissionError:
            refused = True  # what it is in does not let anybody look
        except OSError:
            continue
        else:
            return _closed(at, found) if refused or not _may_read(long_form(at), found) else None
    return None


def _may_read(path: Path, found: os.stat_result) -> bool:
    try:
        with os.scandir(path) if stat.S_ISDIR(found.st_mode) else path.open("rb"):
            return True
    except PermissionError as exc:
        return held_open(exc)
    except OSError:
        return True


def _closed(at: Path, found: os.stat_result) -> HandlerError:
    whole = stat.S_ISDIR(found.st_mode)
    what = f"you may not {'look into' if whole else 'read'} {at}"
    if sys.platform == "win32":  # which does not tell whose it is
        what += ": Windows gives your account no right to it"
        hint = (
            'A toft that ran in a terminal opened "as administrator" may have made it. In such a '
            f'terminal, take it back: takeown /F "{at}"{" /R" if whole else ""}'
        )
    elif found.st_uid == os.geteuid():
        hint = f"Give yourself the right to it: chmod -R u+rwX {shlex.quote(str(at))}"
    else:
        what += f": it belongs to {_name_of(found.st_uid)}"
        hint = (
            "A toft that ran with sudo may have made it. Take it back: sudo chown -R "
            f'"$(id -un)" {shlex.quote(str(at))}'
        )
    return HandlerError(ErrorCategory.PERMISSION, "FOLDER_CLOSED", what, hint)


def _name_of(uid: int) -> str:
    import pwd

    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return f"user {uid}"


class Token(Protocol):
    """Who this process is to Windows. Each may raise an OSError."""

    def user(self) -> bytes:
        """The account that runs it (a SID)."""

    def owner(self) -> bytes:
        """Whose what it makes is: that account, or for an elevated process the group of the
        administrators."""

    def give(self, sid: bytes) -> None:
        """Have what it makes from now on, and what it starts makes, belong to `sid`."""


def give_to_its_person(token: Token | None = None) -> bool:
    """Have what this process makes belong to the person who runs it, and whether that had to be
    said. Windows gives what an elevated process makes to the group of the administrators, which
    counts for nothing in an ordinary terminal: toft's folders, which let in their owner alone,
    would be closed to the very person who made them. A Windows that refuses it stops nothing."""
    if token is None:
        if sys.platform != "win32":
            return False
        token = ProcessToken()
    try:
        person = token.user()
        if token.owner() == person:
            return False
        token.give(person)
    except OSError:
        return False
    return True


class ProcessToken:
    """This process's `Token`, as Windows has it."""

    _USER, _OWNER = 1, 4  # TokenUser, TokenOwner

    def user(self) -> bytes:
        return self._sid(self._USER)

    def owner(self) -> bytes:
        return self._sid(self._OWNER)

    def give(self, sid: bytes) -> None:
        import ctypes

        held = ctypes.create_string_buffer(sid, len(sid))
        owner = ctypes.c_void_p(ctypes.addressof(held))  # a TOKEN_OWNER
        with self._open(0x0080) as (advapi32, token):  # TOKEN_ADJUST_DEFAULT
            size = ctypes.sizeof(owner)
            if not advapi32.SetTokenInformation(token, self._OWNER, ctypes.byref(owner), size):
                raise ctypes.WinError(ctypes.get_last_error())

    def _sid(self, which: int) -> bytes:
        import ctypes
        from ctypes import wintypes

        with self._open(0x0008) as (advapi32, token):  # TOKEN_QUERY
            size = wintypes.DWORD()
            advapi32.GetTokenInformation(token, which, None, 0, ctypes.byref(size))
            told = ctypes.create_string_buffer(size.value)
            if not advapi32.GetTokenInformation(token, which, told, size, ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            at = ctypes.c_void_p.from_buffer(told)  # each begins with where its SID is
            return ctypes.string_at(at, advapi32.GetLengthSid(at))

    @contextlib.contextmanager
    def _open(self, access: int) -> Iterator[tuple[Any, Any]]:
        import ctypes
        from ctypes import wintypes

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        where = ctypes.c_void_p
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, where]
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE, ctypes.c_int, where, wintypes.DWORD, where,
        ]  # fmt: skip
        advapi32.SetTokenInformation.argtypes = [
            wintypes.HANDLE, ctypes.c_int, where, wintypes.DWORD,
        ]  # fmt: skip
        advapi32.GetLengthSid.argtypes = [where]
        token, me = wintypes.HANDLE(), kernel32.GetCurrentProcess()
        if not advapi32.OpenProcessToken(me, access, ctypes.byref(token)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield advapi32, token
        finally:
            kernel32.CloseHandle(token)


def make_private_folder(path: str | os.PathLike[str], *, dir_fd: int | None = None) -> None:
    """Make the folder `path` (relative to folder handle `dir_fd`, if given) with mode 0700
    (FileExistsError if it is there). `mkdir`'s mode is masked by the umask, so the mode is
    set again once it is made."""
    os.mkdir(path, PRIVATE, dir_fd=dir_fd)
    os.chmod(path, PRIVATE, dir_fd=dir_fd)


def in_private_folder(file: str) -> Path:
    """The path `file`, in a folder that is made (0700) when it alone is missing. One that can't be
    made is not said here: whoever opens the file learns it."""
    path = Path(file)
    with contextlib.suppress(OSError):  # the usual one: it is there
        make_private_folder(path.parent)
    return path


def write_atomic(path: Path, data: bytes, *, flush: bool = False) -> None:
    """Write `data` to `path` whole, in a folder of toft's own (never a scope's: a
    `ScopedPath` writes those): to a staged file beside it, moved into place with
    `os.replace`, so a reader never sees half of it. A write that fails leaves the old file
    and no staged one. With `flush` it is on the disk before it is moved, so a power cut
    leaves the old file or the new one."""
    staged = path.with_name(f".{new_id()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(staged, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            if flush:
                fh.flush()
                os.fsync(fh.fileno())
        when_let_go(lambda: os.replace(staged, path))
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            when_let_go(lambda: os.unlink(staged))
        raise
