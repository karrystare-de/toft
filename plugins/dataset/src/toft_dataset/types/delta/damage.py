"""Why a lake table can't be read, as an error that says what to do about it.

The drivers can't say it. deltalake, Arrow and DuckDB give a missing, a locked and a damaged
file the same few exception types, not the same ones on every system, and their text holds
paths and values. So the table's files are looked at: each one's name and size before a read
(`refuse_lost_files`), which opens none of them, and the files themselves only once a read has
failed (`why_unread`), or the log's files once it did not open (`why_unopened`).

An error says how many files, and names none: a partition's value is in the name of its folder.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import held_open, really_within
from toft.core.scoped_paths import ReadOnlyPath, ScopedPath
from toft_dataset.refs import DELTA_LOG, MAKE_READABLE, Located, is_there, log_denied
from toft_dataset.types.delta import commits

UNREADABLE = "TABLE_UNREADABLE"
_OLDER = (
    "Without one, an older version may still be whole: toft dataset history {name} lists them, "
    "and a fetch of {name}@N reads version N."
)
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")  # how one begins, and `order:id=1/part-0.parquet`
_WINDOWS = sys.platform == "win32"
_LINK = 0x20000000  # in Windows' reparse tag: it leads elsewhere, as a link or a junction does


@dataclass(frozen=True)
class _Fault:
    """What is wrong with a file: `one` and `more` end "a data file of X ..." and "N data files
    of X ..."; `hint` may name the table and its lake's scope."""

    category: ErrorCategory
    one: str
    more: str
    hint: str


_LINKED = _Fault(
    ErrorCategory.EXTERNAL,
    "is behind a link that leads out of the table's folder",
    "are behind a link that leads out of the table's folder",
    "A folder of the table was replaced by a link. toft reads and writes nothing outside the "
    "table's own folder: put the folder itself back in the link's place.",
)
_MISSING = _Fault(
    ErrorCategory.EXTERNAL,
    "is missing",
    "are missing",
    "The table's folder was changed outside toft: put its files back from a backup, "
    "or read a version whose files are all there (toft dataset history {name}).",
)
_VACUUMED = (  # the hint of an older version's missing files
    "A vacuum takes away the files that only older versions have (the dataset README says how to "
    "run one): read the newest version, toft dataset fetch-all {name}, or another that toft "
    "dataset history {name} lists. If nobody ran one, the table's folder was changed outside "
    "toft: put its files back from a backup."
)
_RESIZED = _Fault(
    ErrorCategory.EXTERNAL,
    "does not have the size its log says",
    "do not have the size their log says",
    "It was cut short or changed outside toft: put the table's files back from a backup. " + _OLDER,
)
_DAMAGED = _Fault(
    ErrorCategory.EXTERNAL,
    "can't be read",
    "can't be read",
    "It was changed or cut short outside toft, or its disk fails: put the table's files back "
    "from a backup. " + _OLDER,
)
_LOCKED = _Fault(
    ErrorCategory.RESOURCE,
    "is held open by another program",
    "are held open by another program",
    "Close the program that has it open (one that shows, copies or scans the lake's files), "
    "then run it again.",
)
_DENIED = _Fault(
    ErrorCategory.PERMISSION,
    "can't be opened: you may not read it",
    "can't be opened: you may not read them",
    MAKE_READABLE,
)
_AWAY = (_MISSING, _LINKED)
LOOKED_THROUGH = 64 * 2**20  # bytes of a table's log, for which of its versions can still be read
_WORST_FIRST = (_LINKED, _MISSING, _RESIZED, _DAMAGED, _LOCKED, _DENIED)


def refuse_lost_files(found: Located, table: Any) -> None:
    """TABLE_UNREADABLE when a data file the opened version names is not in the table's folder,
    or not of the size its log says: one look at each file, and none is opened. A read the log's
    statistics prune opens no file, so it would find nothing wrong: a `not_null` check of a
    table whose files are gone would pass.

    A log that names a file outside the table's folder is refused before any is looked at:
    Arrow follows a `..`, and deltalake one before a backslash on Windows, and in a merge a root
    too. So is a file behind a link that leads out of it."""
    files = _files(found, table)
    outside = sum(1 for _, name, _ in files if name is None)
    if outside:
        raise _outside(found, table, outside)
    folder = _Folder(found.path)
    seen = [(path, folder.seen(name, size)) for path, name, size in files if name is not None]
    faults = Counter(fault for _, fault in seen if fault is not None)
    if not faults:
        return
    if faults[_MISSING]:
        if not is_there(found) or commits.is_another(found.path, table):
            raise _gone(found)
        if away := [path for path, fault in seen if fault is _MISSING and _like_a_place(path)]:
            raise _outside(found, table, len(away))
    raise _worst(found, table, faults)


def readable(found: Located, versions: Sequence[int]) -> dict[int, bool | None]:
    """Which of the table's `versions`, the newest first, can still be read, by what a vacuum and a
    cleaned-up log take: an entry of the log, or a data file that a later one of them let go. None
    where that takes too long to tell. The files that the first one has are not looked at: a read
    does that, and with one of those missing it is the table that is damaged."""
    told: dict[int, bool | None] = dict.fromkeys(versions)
    lost = commits.made_of_gone(found.path, versions)
    log, folder = (found.path / DELTA_LOG).os_path_to_read(), _Folder(found.path)
    seen: dict[str, bool] = {}
    missing: set[str] = set()  # those of the version that `at` is the next one of
    left, at = LOOKED_THROUGH, max(versions, default=0)
    for version in versions:
        while at > version and left > 0 and version not in lost:
            entry = log / f"{at:020}.json"
            try:
                left -= entry.stat().st_size
            except FileNotFoundError:  # a checkpoint stands for it, which does not say this
                return told
            added, let_go = commits.files_changed(entry)
            for path in let_go - seen.keys():
                name = _name(path)
                seen[path] = name is not None and folder.seen(name, None) not in _AWAY
            missing = (missing - added) | {path for path in let_go if not seen[path]}
            at -= 1
        if version in lost:
            told[version] = False
        elif at == version:
            told[version] = not missing
    return told


def like_a_url(path: str) -> bool:
    """Whether a file's path in the table begins as a URL does: a partition column's name may."""
    return _URL.match(path) is not None


def refuse_unmergeable(found: Located, table: Any) -> None:
    """TABLE_NOT_WRITTEN for a merge into a table whose files' paths begin like URLs, as those
    partitioned by a column `order:id` do: deltalake's merge takes them for such, and fails, or
    looks for a `file:` one outside the table's folder."""
    if any(like_a_url(path) for path, _, _ in _files(found, table)):
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "TABLE_NOT_WRITTEN",
            f"no row can be merged into {found.ref.name}: there is a `:` in the name of its "
            "partition column",
            "deltalake takes the paths of its files for URLs then, in a merge only. Append the "
            "rows or overwrite the table, or make it again with another name for that column.",
        )


def _outside(found: Located, table: Any, count: int) -> HandlerError:
    name = found.ref.name
    return HandlerError(
        ErrorCategory.EXTERNAL,
        UNREADABLE,
        f"the log of {name} (version {table.version()}) names {count} data "
        f"{'file' if count == 1 else 'files'} outside the table's folder",
        "The log was changed outside toft: put the table back from a backup, or read a "
        f"version from before that (toft dataset history {name}).",
    )


def _gone(found: Located) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TABLE_GONE",
        f"{found.ref.name} was dropped or replaced while it was read",
        "Run it again to read the table that has its name now, if there is one. The one that was "
        "read is in the trash, if toft dropped it: toft storage trash-list shows it, and toft "
        "dataset restore TRASH_ID brings it back.",
    )


def why_unread(found: Located, table: Any, exc: BaseException) -> HandlerError:
    """The error for a read of the opened version that `exc` ended. What no look at the files
    explains is told by the exception's type: a damaged page, or what is over by now."""
    name, kind = found.ref.name, type(exc).__name__
    try:
        if not is_there(found):
            return _gone(found)
        refuse_lost_files(found, table)
    except HandlerError as known:
        return known
    root = found.path.os_path_to_read()
    names = (name for _, name, _ in _files(found, table) if name is not None)
    faults = Counter(filter(None, (_footer_fault(root / name) for name in names)))
    if faults:
        return _worst(found, table, faults, kind)
    version = f"{name} (version {table.version()})"
    if isinstance(exc, MemoryError):
        return HandlerError(
            ErrorCategory.RESOURCE,
            UNREADABLE,
            f"there was no memory to read {version} ({kind})",
            f"Close other programs, or read it in batches: toft dataset fetch-many {name}. If "
            "there is memory enough, a data file is damaged: put the table's files back from a "
            "backup.",
        )
    return HandlerError(
        ErrorCategory.EXTERNAL,
        UNREADABLE,
        f"a data file of {version} can't be read ({kind})",
        "Run it again. If it fails again, the file was changed outside toft, or its disk fails: "
        "put the table's files back from a backup. " + _OLDER.format(name=name),
    )


def refuse_emptied(found: Located, version: int, since: int | None = None) -> None:
    """TABLE_UNREADABLE when an entry of the log has no bytes, of those `version` is made of (or
    of those later than `since`). deltalake passes it over, and with it the rows it wrote."""
    try:
        empty = commits.emptied(found.path, version, since)
    except OSError as exc:
        raise why_unopened(found, exc) from None
    if empty is None:
        return
    name = found.ref.name
    raise HandlerError(
        ErrorCategory.EXTERNAL,
        UNREADABLE,
        f"the Delta log of {name} has an entry of no bytes ({empty:020}.json): what version "
        f"{empty} wrote is lost with it",
        "It was cut short outside toft, or its disk fails: put that file, or the whole table, "
        "back from a backup."
        + (f" The versions below {empty} may still be read: {name}@{empty - 1}." if empty else ""),
    )


def why_unopened(found: Located, exc: BaseException) -> HandlerError:
    """The error for a Delta log that `exc` kept from being read."""
    name, kind = found.ref.name, type(exc).__name__
    try:
        if not is_there(found):
            return _gone(found)
    except HandlerError as known:
        return known
    faults = set(_log_faults(found))
    if _LOCKED in faults:
        return HandlerError(
            _LOCKED.category, UNREADABLE, f"the Delta log of {name} {_LOCKED.one}", _LOCKED.hint
        )
    if _DENIED in faults:
        return log_denied(found)
    return HandlerError(
        ErrorCategory.EXTERNAL,
        UNREADABLE,
        f"the Delta log of {name} could not be read ({kind})",
        "If the lake's folder was changed outside toft, put the table back from a "
        "backup; otherwise report it with the run id.",
    )


def unsupported(found: Located, exc: BaseException) -> HandlerError:
    """The error for a table that uses more of Delta than Arrow reads."""
    return HandlerError(
        ErrorCategory.EXTERNAL,
        UNREADABLE,
        f"{found.ref.name} uses a feature of Delta that toft can't read ({type(exc).__name__})",
        "Another tool turned it on (deletion vectors or column mapping, say). Have that tool "
        "copy the table's rows to a table without it, and read that one.",
    )


def _worst(
    found: Located, table: Any, faults: Counter[_Fault], kind: str | None = None
) -> HandlerError:
    """The error for the worst of the files' `faults`, with how many files have it. `kind`: the
    type of what ended the read."""
    fault = next(fault for fault in _WORST_FIRST if fault in faults)
    count, name = faults[fault], found.ref.name
    old = fault is _MISSING and _is_old(found, table)
    # a file that is gone is counted; the others are what a look could tell
    some = f"{count} data files" if count > 1 else "1 data file" if fault is _MISSING else None
    why = f" ({kind})" if fault is _DAMAGED and kind is not None else ""
    return HandlerError(
        fault.category,
        UNREADABLE,
        f"{some or 'a data file'} of {name} (version {table.version()}) "
        f"{fault.one if count == 1 else fault.more}{why}",
        (_VACUUMED if old else fault.hint).format(name=name, scope=found.scope),
    )


def _is_old(found: Located, table: Any) -> bool:
    """Whether the table has a newer version than the opened one, as far as its log can be seen."""
    try:
        return table.version() < commits.newest(found.path)
    except OSError:
        return False


def _files(found: Located, table: Any) -> list[tuple[str, str | None, int | None]]:
    """Each data file of the opened version: its path as the log has it, its name in the table's
    folder (None: it is outside), and its size by the log."""
    adds = table.get_add_actions(flatten=True)
    paths, sizes = (adds.column(name).to_pylist() for name in ("path", "size_bytes"))
    return [(path, _name(path), size) for path, size in zip(paths, sizes, strict=True)]


def _name(path: str) -> str | None:
    """Where in the table's folder deltalake reads a path of the log; None for one outside it. A
    folder's name escapes its partition's value, and the log every path once more, all but the
    `:` in a column's name: Windows takes none in a file's, so there deltalake escapes it on the
    disk. It writes no path that begins at a root, which its merge follows."""
    if path.startswith(("/", "\\")):
        return None
    name = unquote(path)
    if _WINDOWS:
        name = name.replace("\\", "/").replace(":", "%3A")
    if name.startswith("/") or "//" in name or ".." in name:
        parts = [part for part in name.split("/") if part]
        return None if ".." in parts else "/".join(parts)
    return name


def _like_a_place(path: str) -> bool:
    """Whether a path of the log, whose file is not in the table's folder, is one of another
    place: a URL, a drive's, or one with a `..` as another system writes it. The name of a
    partition's folder (`order:id=1`) is none."""
    names = re.split(r"[/\\]", unquote(path))
    return names[0] == "" or ".." in names or (bool(_URL.match(names[0])) and "=" not in names[0])


class _Folder:
    """The table's folder, and what a look at a file in it tells."""

    def __init__(self, path: ScopedPath) -> None:
        self._root = path.os_path_to_read()
        self._out = {"": False}  # which of its folders are behind a link that leads out of it
        self._plain = not _holds_a_link(path)

    def seen(self, name: str, size: int | None) -> _Fault | None:
        """What is wrong with a data file by its folder's word. One that has grown is refused
        with one cut short: which of its bytes are read is not the same on every system."""
        file = self._root / name
        try:
            there = file.lstat()
            if self._is_out(name.rpartition("/")[0]) or self._leads_out(file, there):
                return _LINKED
            if stat.S_ISLNK(there.st_mode):
                there = file.stat()
        except (FileNotFoundError, NotADirectoryError, ValueError):  # ValueError: a null in it
            return _MISSING
        except OSError as exc:
            return _refused(exc)
        if not stat.S_ISREG(there.st_mode):  # a folder at its name
            return _MISSING
        return _RESIZED if size is not None and there.st_size != size else None

    def _is_out(self, name: str) -> bool:
        if name not in self._out:
            above, folder = name.rpartition("/")[0], self._root / name
            linked = bool(above) or not self._plain  # a listing told it of the first ones
            self._out[name] = self._is_out(above) or (
                linked and self._leads_out(folder, folder.lstat())
            )
        return self._out[name]

    def _leads_out(self, path: ReadOnlyPath, itself: os.stat_result) -> bool:
        """Whether `path`, whose own `lstat` this is, is a link to a place outside the table."""
        if not stat.S_ISLNK(itself.st_mode) and not getattr(itself, "st_reparse_tag", 0) & _LINK:
            return False
        return not really_within(path, self._root)


def _holds_a_link(folder: ScopedPath) -> bool:
    """Whether the folder holds a link, or may: one can be a folder to go through, not to list."""
    try:
        with os.scandir(folder.os_path_to_read()) as entries:
            return any(entry.is_symlink() or entry.is_junction() for entry in entries)
    except OSError:
        return True


def _footer_fault(file: ReadOnlyPath) -> _Fault | None:
    """What is wrong with a data file by its first byte and its footer."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    try:
        with file.open("rb") as raw:
            raw.read(1)
            _ = pq.ParquetFile(raw).schema_arrow
    except FileNotFoundError:  # it went after `_seen`
        return _MISSING
    except (OSError, pa.ArrowException) as exc:
        return _refused(exc)
    return None


def _log_faults(found: Located) -> Iterator[_Fault]:
    """What keeps the log's files from being opened, whatever is in them."""
    log = found.path / DELTA_LOG
    try:
        names = [entry.name for entry in log.iterdir()]
    except OSError as exc:
        yield _refused(exc)
        return
    for name in names:
        # not by a scoped path of its own, as in `commits.made_by`
        entry = log.os_path_to_read() / name
        try:
            with entry.open("rb") as raw:
                raw.read(1)
        except OSError as exc:
            if not entry.is_dir():  # Windows gives access denied for a folder
                yield _refused(exc)


def _refused(exc: BaseException) -> _Fault:
    """The fault of a file that `exc` kept from being opened or read. A file that opened and
    then may not be read has a part another program locked: that error names no file."""
    if not isinstance(exc, PermissionError):
        return _DAMAGED
    return _LOCKED if exc.filename is None or held_open(exc) else _DENIED
