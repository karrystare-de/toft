"""A level's folder copied whole, and put back: what a backup is made of (the design, "Backup").

- Each catalog is copied through SQLite's backup API, which is safe while it is open, into one
  file with nothing beside it, and tested (`PRAGMA integrity_check`).
- Files are copied as they are found, with the SHA-256 of each in a listing (`files.jsonl`).
  What toft or a project's own tools make again is skipped (`Skips`), a link is never
  followed, and what can't be copied is given back by its name (`LeftOut`), so nobody takes
  the copy for whole.
- In a folder that holds a Delta table, its log is copied before the folder is listed: each
  file the copied log names was there before the copy came to it.
- A copy goes back by its listing: each file must be what the listing says, and no path of it
  leads out of its folder.

Every path here is in Windows' long form, so a copy may lie deeper than what it copies. Only
`toft-backup` and the restore (`level_swap`) use this; no handler gets a path from it."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from toft.core import catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import is_segment
from toft.core.paths import held_open, make_private_folder
from toft.core.scoped_paths import final_path_of_file, long_form, open_shared, same_path

CHUNK = 1024 * 1024
TRIES = 3  # how often a file that changes while it is read is read again
SUFFIX = ".sqlite"
DELTA_LOG, LAST_CHECKPOINT = "_delta_log", "_last_checkpoint"
RUNTIME_TOML = "runtime.toml"
UNREADABLE = frozenset({"CATALOG_CORRUPT", "CATALOG_TOO_NEW"})  # no toft here reads it again
REBUILT = frozenset({".venv", "node_modules", "__pycache__"})  # in a project: its tools make them
_WINDOWS = sys.platform == "win32"
_FULL = (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))
_NO_ROOM = (39, 112)  # Windows' ERROR_HANDLE_DISK_FULL and ERROR_DISK_FULL
_SHA256 = re.compile(r"[0-9a-f]{64}")

type Report = Callable[[int], None]  # told of each piece of bytes that is copied


def disk_full(what: str, where: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "DISK_FULL",
        f"the disk has no room for {what}",
        f"Free space on the disk that holds {where}, then try again.",
    )


def is_full(exc: OSError) -> bool:
    """Whether `exc` is a disk with no room left (or the user's share of it)."""
    return exc.errno in _FULL or getattr(exc, "winerror", None) in _NO_ROOM


# -- catalogs -----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class CatalogCopy:
    """A catalog in a copy: its name, its size, its SHA-256 and the migrations it has."""

    name: str
    bytes: int
    sha256: str
    version: int


def catalog_names(folder: Path) -> list[str]:
    """The catalogs in `folder`, by name: every `<module>.sqlite` file, whatever module is
    installed. What lies beside them (a damaged one moved aside, a -wal file) is none."""
    try:
        with os.scandir(folder) as found:
            names = [e.name for e in found if e.is_file(follow_symlinks=False)]
    except FileNotFoundError:
        return []
    ours = (n.removesuffix(SUFFIX) for n in names if n.endswith(SUFFIX))
    return sorted(n for n in ours if is_segment(n))


def copy_catalog(folder: Path, name: str, target: Path) -> CatalogCopy:
    """Copy catalog `name` of `folder` into folder `target` as it is now, whoever has it open:
    one file, with nothing beside it. CATALOG_CORRUPT when it can't be read, or fails SQLite's
    own test; CATALOG_BUSY while another process keeps it locked."""
    source, made = folder / f"{name}{SUFFIX}", target / f"{name}{SUFFIX}"
    failed: HandlerError | None = None
    try:
        with contextlib.closing(sqlite3.connect(_writable_uri(source), uri=True)) as old:
            old.execute(f"PRAGMA busy_timeout = {catalog.BUSY_TIMEOUT_MS}")
            with contextlib.closing(sqlite3.connect(made)) as new:
                old.backup(new)
                new.execute("PRAGMA journal_mode = DELETE")
        version = verify_catalog(made)
    except sqlite3.Error as exc:
        failed = _catalog_failed(source, exc)
    if failed is not None:
        raise failed
    _flush(made)
    return CatalogCopy(
        name=name, bytes=made.stat().st_size, sha256=sha256_of(made), version=version
    )


def verify_catalog(path: Path) -> int:
    """The number of migrations the catalog at `path` has, once `PRAGMA integrity_check` finds
    nothing wrong; it is not changed. A sqlite3.Error for one that is damaged."""
    uri = catalog.read_only_uri(path.absolute(), immutable=True)
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as con:
        if con.execute("PRAGMA integrity_check(1)").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("integrity_check")
        return int(con.execute("PRAGMA user_version").fetchone()[0])


def settle_catalog(folder: Path, name: str) -> CatalogCopy:
    """Catalog `name` of `folder`, which nobody has open, as `copy_catalog` would describe a copy:
    what is still in its -wal file is put into its own first, so that it is one file from now on.
    CATALOG_CORRUPT when it can't be read, or fails SQLite's own test."""
    path, failed = folder / f"{name}{SUFFIX}", None
    try:
        with contextlib.closing(sqlite3.connect(_writable_uri(path), uri=True)) as con:
            con.execute(f"PRAGMA busy_timeout = {catalog.BUSY_TIMEOUT_MS}")
            con.execute("PRAGMA journal_mode = DELETE")
        version = verify_catalog(path)
    except sqlite3.Error as exc:
        failed = _catalog_failed(path, exc)
    if failed is not None:
        raise failed
    _flush(path)
    return CatalogCopy(
        name=name, bytes=path.stat().st_size, sha256=sha256_of(path), version=version
    )


def _writable_uri(path: Path) -> str:
    """Opens the catalog at `path` and never makes one: rw, as what a killed process left in its
    -wal file is part of it."""
    return catalog.read_only_uri(path.absolute()).replace("?mode=ro", "?mode=rw")


def _catalog_failed(path: Path, exc: sqlite3.Error) -> HandlerError:
    """Why a catalog could not be copied, never in SQLite's words."""
    code = (getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF
    if code == sqlite3.SQLITE_FULL:
        return disk_full(f"a copy of {path.name}", "the copy")
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return HandlerError(
            ErrorCategory.RESOURCE,
            "CATALOG_BUSY",
            f"{path.name} is still locked by another process after {catalog.BUSY_TIMEOUT_MS} ms",
            "Another toft process is writing to it: try again in a moment.",
        )
    return HandlerError(
        ErrorCategory.RESOURCE,
        "CATALOG_CORRUPT",
        f"{path.name} is damaged, so a copy of it would restore nothing",
        f"Move {path} aside, and with it {path.name}-wal and {path.name}-shm where they are "
        "there; then restore the last good backup (toft backup list shows them).",
    )


def put_catalog_back(source: Path, held: CatalogCopy, target: Path) -> None:
    """Copy catalog `held` of a backup's folder `source` into folder `target`: BACKUP_DAMAGED
    unless it is the very file that was backed up, and SQLite finds nothing wrong in it."""
    file = f"{held.name}{SUFFIX}"
    failed = damaged(f"its {held.name} catalog is not the one that was backed up")
    try:
        with open_plain(long_form(source / file)) as old:
            digest, _ = _stream(old, target / file, lambda _: None)
        good = digest == held.sha256 and verify_catalog(target / file) == held.version
    except sqlite3.Error:
        good = False
    except OSError as exc:
        if is_full(exc):
            raise
        good = False
    if not good:
        raise failed


type Classes = Mapping[str, type[catalog.Catalog]]  # each module's catalog class, by its name


def migrate_catalogs(folder: Path, classes: Classes) -> None:
    """Bring each catalog in `folder` to this toft's migrations, by its module's own class:
    CATALOG_TOO_NEW for one that a newer toft made. One no installed module has stays as it
    is."""
    for name in catalog_names(folder):
        if name in classes:
            with classes[name](folder / f"{name}{SUFFIX}"):
                pass


def caught_running() -> HandlerError:
    """How a run that a backup caught running ended, as far as its restored level can know: what
    every catalog that keeps runs says of one (`Catalog.carry_over`)."""
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "INTERRUPTED",
        "the run was still running when the backup this level was restored from was made",
        "How it ended is in the level as it was before the restore: toft backup list shows it.",
    )


def carry_over(folder: Path, today: Path, classes: Classes) -> list[str]:
    """Let each catalog in `folder` take over what it must from today's in folder `today`
    (`Catalog.carry_over`). A module whose catalog is not in the backup gets one if today's
    has rows to hand over. Returns the names of today's that can't be read."""
    unread, staged, there = [], catalog_names(folder), catalog_names(today)
    for name, cls in sorted(classes.items()):
        if cls.carry_over is catalog.Catalog.carry_over or name not in {*staged, *there}:
            continue
        with cls(folder / f"{name}{SUFFIX}") as new:
            if name not in there:
                new.carry_over(None)
                continue
            try:
                with cls(today / f"{name}{SUFFIX}") as old:
                    new.carry_over(old)
            except HandlerError as exc:  # in one transaction, so it took nothing over
                if exc.code not in UNREADABLE:
                    raise
                unread.append(name)
                new.carry_over(None)
    return unread


# -- files: what is copied, and what is not -------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Skips:
    """The scopes a copy treats apart, each by its name (its folder under `files/`): of a
    runtime only `runtime.toml` is copied; of the package store its folder alone; and of a
    project all but what its own tools make again (`REBUILT`), at any depth."""

    runtimes: frozenset[str] = frozenset()
    stores: frozenset[str] = frozenset()
    projects: frozenset[str] = frozenset()


@dataclass(frozen=True)
class LeftOut:
    """Something of a level that is not in its copy, though it is no use to skip it."""

    path: str
    why: str


@dataclass(frozen=True)
class _Folder:
    path: str


@dataclass(frozen=True)
class _File:
    path: str
    at: str
    bytes: int


@dataclass(frozen=True)
class _Skipped:
    path: str


type Found = _Folder | _File | _Skipped | LeftOut


def _walk(root: Path, skips: Skips) -> Iterator[Found]:
    """What a copy of folder `root` meets, in the order it is to be copied: lazily, so that a
    table's log is copied before its folder is listed."""
    if root.is_dir():
        yield from _in_folder(str(root), "", skips, project=False)


def _in_folder(at: str, inside: str, skips: Skips, *, project: bool) -> Iterator[Found]:
    prefix = f"{inside}/" if inside else ""
    log = os.path.join(at, DELTA_LOG)
    logged = os.path.isdir(log) and not _is_link(log)
    if logged:
        yield _Folder(f"{prefix}{DELTA_LOG}")
        last = os.path.join(log, LAST_CHECKPOINT)
        with contextlib.suppress(OSError):  # before the checkpoint it names is listed
            size = os.lstat(last).st_size
            yield _File(f"{prefix}{DELTA_LOG}/{LAST_CHECKPOINT}", last, size)
        done = frozenset({LAST_CHECKPOINT})
        yield from _entries(log, f"{prefix}{DELTA_LOG}/", skips, project=project, done=done)
    done = frozenset({DELTA_LOG}) if logged else frozenset()
    yield from _entries(at, prefix, skips, project=project, done=done)


def _entries(
    at: str, prefix: str, skips: Skips, *, project: bool, done: frozenset[str]
) -> Iterator[Found]:
    try:
        with os.scandir(at) as listing:
            entries = sorted((e for e in listing if e.name not in done), key=lambda e: e.name)
    except FileNotFoundError:
        return  # deleted since its own folder was listed
    except OSError as exc:
        yield LeftOut(prefix.rstrip("/"), f"its folder can't be read ({type(exc).__name__})")
        return
    for entry in entries:
        name = prefix + entry.name
        if entry.is_symlink() or entry.is_junction():
            yield LeftOut(name, "a link, which a backup never follows")
        elif entry.is_dir(follow_symlinks=False):
            if name in skips.stores:
                yield _Folder(name)
                yield _Skipped(name)
            elif name in skips.runtimes:
                yield _Folder(name)
                yield from _runtime(entry.path, name)
            elif project and entry.name in REBUILT:
                yield _Skipped(name)
            else:
                yield _Folder(name)
                inside = project or name in skips.projects
                yield from _in_folder(entry.path, name, skips, project=inside)
        elif entry.is_file(follow_symlinks=False):
            with contextlib.suppress(FileNotFoundError):
                yield _File(name, entry.path, entry.stat(follow_symlinks=False).st_size)
        else:
            yield LeftOut(name, "neither a file nor a folder")


def _runtime(at: str, name: str) -> Iterator[Found]:
    """Of a runtime: its definition, which builds the rest again."""
    toml = os.path.join(at, RUNTIME_TOML)
    with contextlib.suppress(OSError):
        found = os.lstat(toml)
        if stat.S_ISREG(found.st_mode):
            yield _File(f"{name}/{RUNTIME_TOML}", toml, found.st_size)
    yield _Skipped(name)


def _is_link(path: str) -> bool:
    return os.path.islink(path) or os.path.isjunction(path)


# -- files: out ------------------------------------------------------------------------------------


@dataclass
class Files:
    """What a copy of a level's files holds, or would hold."""

    files: int = 0
    bytes: int = 0
    skipped: list[str] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)

    def report(self) -> dict[str, Any]:
        return {
            "files": self.files,
            "bytes": self.bytes,
            "skipped": self.skipped,
            "left_out": [vars(entry) for entry in self.left_out],
        }


def measure_files(root: Path, skips: Skips) -> Files:
    """What `copy_files` would copy now, and what it would leave out for being a link or no
    file; nothing is read or written."""
    held = Files()
    for found in _walk(long_form(root), skips):
        if isinstance(found, _File):
            held.files, held.bytes = held.files + 1, held.bytes + found.bytes
        elif isinstance(found, _Skipped):
            held.skipped.append(found.path)
        elif isinstance(found, LeftOut):
            held.left_out.append(found)
    return held


def copy_files(
    root: Path,
    target: Path | None,
    skips: Skips,
    listing: IO[str],
    report: Report = lambda _: None,
) -> Files:
    """Copy folder `root` into the new folder `target`, writing each file and folder to
    `listing`, a line of JSON each. What can't be copied is left out and named; a file that is
    gone when the copy comes to it was deleted, and is no loss. Without a `target` nothing is
    copied: each file is only read, for its line."""
    root = long_form(root)
    held = Files()
    if target is not None:
        target = long_form(target)
        make_private_folder(target)
    for found in _walk(root, skips):
        if isinstance(found, _Skipped):
            held.skipped.append(found.path)
        elif isinstance(found, LeftOut):
            held.left_out.append(found)
        elif isinstance(found, _Folder):
            _write_line(listing, {"path": found.path, "folder": True})
            if target is None:
                continue
            try:
                os.mkdir(_below(target, found.path))
            except FileExistsError:
                pass  # another folder's name but for the case, on a disk that tells none apart
            except OSError as exc:
                if is_full(exc):
                    raise
                held.left_out.append(
                    LeftOut(found.path, f"it can't be copied ({type(exc).__name__})")
                )
        else:
            to = None if target is None else _below(target, found.path)
            got = _copy_file(found, to, report)
            if isinstance(got, LeftOut):
                held.left_out.append(got)
            elif got is not None:
                held.files, held.bytes = held.files + 1, held.bytes + got["bytes"]
                _write_line(listing, got)
    return held


def _write_line(listing: IO[str], line: dict[str, Any]) -> None:
    listing.write(json.dumps(line) + "\n")  # ASCII only: a name that is no text survives too


def _below(folder: Path, path: str) -> Path:
    return folder.joinpath(*path.split("/"))


def _copy_file(
    found: _File, target: Path | None, report: Report
) -> dict[str, Any] | LeftOut | None:
    """Copy one file; its line in the listing, or why it is left out, or None when it is gone.
    A disk with no room raises: nothing after it would fit either."""
    for _ in range(TRIES):
        try:
            source = open_plain(Path(found.at))
        except FileNotFoundError:
            return None
        except OSError as exc:
            held = held_open(exc)
            why = "another program holds it open" if held else type(exc).__name__
            return LeftOut(found.path, f"it can't be read ({why})")
        with source:
            before = os.fstat(source.fileno())
            if not stat.S_ISREG(before.st_mode):
                return LeftOut(found.path, "neither a file nor a folder")
            if before.st_nlink > 1:
                return LeftOut(
                    found.path, "it has other names (it is hard-linked): toft reads none such"
                )
            try:
                digest, size = _stream(source, target, report)
            except OSError as exc:
                if is_full(exc):
                    raise
                if not isinstance(exc, FileExistsError):  # another file's, but for the case
                    _forget(target)
                return LeftOut(found.path, f"it can't be copied ({type(exc).__name__})")
            after = os.fstat(source.fileno())
        if (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns):
            _dress(target, after.st_mtime_ns, after.st_mode)
            return {
                "path": found.path,
                "bytes": size,
                "sha256": digest,
                "modified_ns": after.st_mtime_ns,
                "mode": stat.S_IMODE(after.st_mode),
            }
        _forget(target)
    return LeftOut(found.path, f"it changed while it was copied, {TRIES} times")


def _forget(target: Path | None) -> None:
    if target is None:
        return
    with contextlib.suppress(OSError):
        target.unlink()


def open_plain(path: Path) -> IO[bytes]:
    """The file at `path` itself, open to read, as others may go on using it: no link swapped
    in for it is followed."""
    if _WINDOWS:
        fd = open_shared(path)
        if not same_path(final_path_of_file(fd), path):
            os.close(fd)
            raise PermissionError(errno.EACCES, "it leads somewhere else")
    else:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    return os.fdopen(fd, "rb")


def _stream(source: IO[bytes], target: Path | None, report: Report) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with open(target or os.devnull, "wb" if target is None else "xb") as out:
        while chunk := source.read(CHUNK):
            out.write(chunk)
            digest.update(chunk)
            size += len(chunk)
            report(len(chunk))
    return digest.hexdigest(), size


def _dress(target: Path | None, modified_ns: int, mode: int) -> None:
    """The copied file's time and mode, where the file system takes them: neither is worth a
    copy that fails."""
    if target is None:
        return
    with contextlib.suppress(OSError):
        os.utime(target, ns=(modified_ns, modified_ns))
        os.chmod(target, stat.S_IMODE(mode) | stat.S_IRUSR)


# -- files: back -----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Listed:
    """A line of a listing: a folder, or a file with what it must be."""

    path: str
    folder: bool = False
    bytes: int = 0
    sha256: str = ""
    modified_ns: int = 0
    mode: int = 0


def damaged(what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "BACKUP_DAMAGED",
        f"the backup is not as it was made: {what}",
        "Nothing was restored. Restore another one: toft backup list shows them.",
    )


def read_listing(lines: Iterable[str]) -> Iterator[Listed]:
    """The lines of a listing, each checked: BACKUP_DAMAGED for one that is no listing's, or
    whose path could lead out of the folder it is put back in."""
    for number, line in enumerate(lines, 1):
        try:
            read = json.loads(line)
            entry = Listed(**{k: v for k, v in read.items() if k in Listed.__dataclass_fields__})
        except (ValueError, TypeError, AttributeError, RecursionError):
            raise damaged(f"line {number} of its list of files can't be read") from None
        if not _is_listed(entry):
            raise damaged(f"line {number} of its list of files is none that toft wrote")
        yield entry


def _is_listed(entry: Listed) -> bool:
    numbers = (entry.bytes, entry.modified_ns, entry.mode)
    if not isinstance(entry.path, str) or any(type(n) is not int for n in numbers):
        return False
    if not entry.folder and not (isinstance(entry.sha256, str) and _SHA256.fullmatch(entry.sha256)):
        return False
    parts = entry.path.split("/")
    if any(p in ("", ".", "..") or "\0" in p for p in parts):
        return False
    # in Windows' long form a backslash still parts names, and `C:` and `a:b` are no name of one
    return not (_WINDOWS and any("\\" in p or ":" in p for p in parts))


def put_back(
    source: Path, listing: Iterable[Listed], target: Path, report: Report = lambda _: None
) -> None:
    """Copy the files of a backup's folder `source` into the new folder `target` by its
    listing. BACKUP_DAMAGED for one that is gone, is a link, or is not what the listing says;
    `target` is then the caller's to remove."""
    source, target = long_form(source), long_form(target)
    make_private_folder(target)
    for entry in listing:
        place = _below(target, entry.path)
        try:
            if entry.folder:
                os.mkdir(place)
                continue
            with open_plain(_below(source, entry.path)) as held:
                digest, size = _stream(held, place, report)
        except OSError as exc:
            if is_full(exc):
                raise
            raise damaged(
                f"{entry.path} can't be read or put back ({type(exc).__name__})"
            ) from None
        if (size, digest) != (entry.bytes, entry.sha256):
            raise damaged(f"{entry.path} is not the file that was backed up")
        _dress(place, entry.modified_ns, entry.mode)


def sha256_of(path: Path) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def _flush(path: Path) -> None:
    if catalog.SYNCHRONOUS != "OFF":
        with open(path, "r+b") as fh:
            os.fsync(fh.fileno())
