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
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Any
from urllib.parse import unquote

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import held_open
from toft.core.scoped_paths import ReadOnlyPath
from toft_dataset.refs import DELTA_LOG, Located

UNREADABLE = "TABLE_UNREADABLE"
_OLDER = (
    "Without one, an older version may still be whole: toft dataset history {name} lists them, "
    "and toft dataset fetch-all {name}@N reads one."
)
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")  # how one begins; a log writes a name's `:` as %3A


@dataclass(frozen=True)
class _Fault:
    """What is wrong with a file: `one` and `more` end "a data file of X ..." and "N data files
    of X ..."; `hint` may name the table and its lake's scope."""

    category: ErrorCategory
    one: str
    more: str
    hint: str


_MISSING = _Fault(
    ErrorCategory.EXTERNAL,
    "is missing",
    "are missing",
    "The table's folder was changed outside toft: put its files back from a backup, "
    "or read a version whose files are all there (toft dataset history {name}).",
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
    "Make the files in the table's folder readable to you, then run it again: toft storage show "
    "{scope} gives the lake's folder.",
)
_WORST_FIRST = (_MISSING, _RESIZED, _DAMAGED, _LOCKED, _DENIED)


def refuse_lost_files(found: Located, table: Any) -> None:
    """TABLE_UNREADABLE when a data file the opened version names is not in the table's folder,
    or not of the size its log says: one look at each file, and none is opened. A read the log's
    statistics prune opens no file, so it would find nothing wrong: a `not_null` check of a
    table whose files are gone would pass.

    A log that names a file outside the table's folder is refused before any is looked at:
    Arrow follows a `..`, and deltalake one before a backslash on Windows, and in a merge a
    `file:` URL too."""
    files = _files(found, table)
    outside = sum(1 for path, _, _ in files if _leads_out(path))
    if outside:
        name = found.ref.name
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            UNREADABLE,
            f"the log of {name} (version {table.version()}) names {outside} data "
            f"{'file' if outside == 1 else 'files'} outside the table's folder",
            "The log was changed outside toft: put the table back from a backup, or read a "
            f"version from before that (toft dataset history {name}).",
        )
    faults = Counter(filter(None, (_seen(file, size) for _, file, size in files)))
    if faults:
        raise _worst(found, table, faults)


def why_unread(found: Located, table: Any, exc: BaseException) -> HandlerError:
    """The error for a read of the opened version that `exc` ended. What no look at the files
    explains is told by the exception's type: a damaged page, or what is over by now."""
    name, kind = found.ref.name, type(exc).__name__
    if not (found.path / DELTA_LOG).is_dir():
        return HandlerError(
            ErrorCategory.CONFLICT,
            "TABLE_GONE",
            f"{name} was dropped while it was read",
            "Bring it back with toft dataset restore TRASH_ID (toft storage trash-list shows the "
            "dropped tables), then read it again.",
        )
    try:
        refuse_lost_files(found, table)
    except HandlerError as known:
        return known
    faults = Counter(filter(None, (_opened(file) for _, file, _ in _files(found, table))))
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


def why_unopened(found: Located, exc: BaseException) -> HandlerError:
    """The error for a Delta log that `exc` kept from being read."""
    name, kind = found.ref.name, type(exc).__name__
    faults = set(_log_faults(found))
    for fault in (_LOCKED, _DENIED):
        if fault in faults:
            hint = fault.hint.format(name=name, scope=found.scope)
            return HandlerError(
                fault.category, UNREADABLE, f"the Delta log of {name} {fault.one}", hint
            )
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
    # a file that is gone is counted; the others are what a look could tell
    some = f"{count} data files" if count > 1 else "1 data file" if fault is _MISSING else None
    why = f" ({kind})" if fault is _DAMAGED and kind is not None else ""
    return HandlerError(
        fault.category,
        UNREADABLE,
        f"{some or 'a data file'} of {name} (version {table.version()}) "
        f"{fault.one if count == 1 else fault.more}{why}",
        fault.hint.format(name=name, scope=found.scope),
    )


def _files(found: Located, table: Any) -> list[tuple[str, ReadOnlyPath, int | None]]:
    """Each data file of the opened version: its path as the log has it, where that is, and its
    size by the log."""
    adds = table.get_add_actions(flatten=True)
    paths, sizes = (adds.column(name).to_pylist() for name in ("path", "size_bytes"))
    root = found.path.os_path_to_read()
    # a folder's name escapes its partition's value, and the log every path, once more
    return [(path, root / unquote(path), size) for path, size in zip(paths, sizes, strict=True)]


def _leads_out(path: str) -> bool:
    """Whether a path of the log is more than a name inside the table's folder: a URL, a whole
    path, or one with a `..`. Windows takes a backslash too."""
    name = unquote(path)
    return bool(
        _URL.match(path)
        or name.startswith(("/", "\\"))
        or os.path.splitdrive(name)[0]
        or (".." in name and ".." in PureWindowsPath(name).parts)
    )


def _seen(file: ReadOnlyPath, size: int | None) -> _Fault | None:
    """What is wrong with a data file by its folder's word. One that has grown is refused with
    one cut short: which of its bytes are read is not the same on every system."""
    try:
        there = file.stat()
    except (FileNotFoundError, NotADirectoryError, ValueError):  # ValueError: a null in its name
        return _MISSING
    except OSError as exc:
        return _refused(exc)
    if not stat.S_ISREG(there.st_mode):  # a folder at its name
        return _MISSING
    return _RESIZED if size is not None and there.st_size != size else None


def _opened(file: ReadOnlyPath) -> _Fault | None:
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
