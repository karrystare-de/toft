"""A level's folder copied whole, and put back: what a backup is made of (the design, "Backup").

- The catalogs are copied as they all were at one moment (`one_moment`), through SQLite's backup
  API, which is safe while they are open: each into one file with nothing beside it, and tested
  (`PRAGMA integrity_check`).
- Files are copied while others work on them, so the folder is gone over again until nothing in
  it moved (`Copying`), with the SHA-256 of each in a listing (`files.jsonl`). What toft or a
  project's own tools make again is skipped (`Skips`), a link is never followed, and what can't
  be copied is given back by its name (`LeftOut`), so nobody takes the copy for whole.
- A Delta table is copied at one version: its log, then the files that version is made of.
- A copy goes back by its listing: each file must be what the listing says, and no path of it
  leads out of its folder. A name that this system can't hold (the copy was made on another one),
  and a file that is gone from the copy, are no damage: they are given back too (`Shortfall`).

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
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import IO, NamedTuple
from urllib.parse import unquote

from toft.core import catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import unbroken
from toft.core.names import MAX_NAME_BYTES, is_segment, name_problem, same_name_key
from toft.core.paths import (
    LAKE_LOCKS,
    TEMP,
    Seen,
    folder_closed,
    held_open,
    is_full,
    long_form,
    make_private_folder,
    same_path,
    seen,
    while_held,
)
from toft.core.scoped_paths import final_path_of_file, open_shared
from toft.core.sql import ident

CHUNK = 1024 * 1024
ROUNDS = 3  # how often what moves while it is copied is copied again
TRIES = 3  # how often a lake's table is copied, and a file that is swapped is opened
MOVED = f"it moved or changed again after {ROUNDS} tries to copy it"
SPARE = ".copying"  # a file that is copied again, beside the copy until it is whole
LOCK_MS = 50  # how long one catalog's lock is waited for while others are held
SUFFIX = ".sqlite"
DELTA_LOG, LAST_CHECKPOINT = "_delta_log", "_last_checkpoint"
RUNTIME_TOML = "runtime.toml"
# no toft here reads it again, or it is gone: a restore, which replaces it, goes on without it
UNREADABLE = frozenset({"CATALOG_CORRUPT", "CATALOG_TOO_NEW", "LEVEL_MISSING"})
# what SQLite says of a file that another program holds, or that this user may not open: no damage
_REFUSED = frozenset(
    {
        sqlite3.SQLITE_CANTOPEN,
        sqlite3.SQLITE_READONLY,
        sqlite3.SQLITE_IOERR_LOCK,
        sqlite3.SQLITE_IOERR_TRUNCATE,  # its -shm file, which another process maps
    }
)
REBUILT = frozenset({".venv", "node_modules", "__pycache__"})  # in a project: its tools make them
_WINDOWS = sys.platform == "win32"
_SHA256 = re.compile(r"[0-9a-f]{64}")
# what SQLite's test says, or raises, of a search index; and what it says beside that, as a table of
# one that is gone leaves its pages to nobody
_OF_AN_INDEX = re.compile(
    r"fts5: |(malformed|unable to validate the) inverted index for FTS5 table |"
    r"invalid fts5 file format |vtable constructor failed: "
)
_BESIDE_ONE = re.compile(
    rf"{_OF_AN_INDEX.pattern}|\*\*\* in database main \*\*\*$|Page \d+: never used$"
)

# what Windows allows in no name; a device's name, or a dot at the end, the long form holds
_NOT_ON_WINDOWS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

type Report = Callable[[int], None]  # told of each piece of bytes that is copied


def disk_full(what: str, where: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "DISK_FULL",
        f"the disk has no room for {what}",
        f"Free space on the disk that holds {where}, then try again.",
    )


@contextlib.contextmanager
def needs_room(what: str, where: str) -> Iterator[None]:
    """DISK_FULL, for `what`, when the disk that holds `where` fills up in the `with` block."""
    try:
        yield
    except OSError as exc:
        if is_full(exc):
            raise disk_full(what, where) from None
        raise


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


class Moment:
    """The catalogs of a folder as they all were at one moment (`one_moment`)."""

    def __init__(self, readers: Mapping[Path, sqlite3.Connection]) -> None:
        self._readers = readers

    def check(self) -> None:
        """CATALOG_CORRUPT when one of them is damaged: before hours of copying, not after."""
        for path, reader in self._readers.items():
            _attempt(path, partial(_refuse_damaged, reader))

    def copy(self, target: Path, report: Report = lambda _: None) -> tuple[CatalogCopy, ...]:
        """Copy each into folder `target`: one file, with nothing beside it. CATALOG_CORRUPT for
        one that can't be read, or fails SQLite's own test."""
        copies = []
        for path, reader in self._readers.items():
            made = target / path.name
            version = _attempt(path, partial(_copy_out, reader, made))
            copies.append(_described(made, version))
            report(copies[-1].bytes)
        return tuple(copies)


def _copy_out(reader: sqlite3.Connection, made: Path) -> int:
    with contextlib.closing(sqlite3.connect(made)) as new:
        reader.backup(new)
        new.execute("PRAGMA journal_mode = DELETE")
    return verify_catalog(made)


@contextlib.contextmanager
def one_moment(folder: Path) -> Iterator[Moment]:
    """Each catalog of `folder` as it is at one moment, for the `with` block, whoever has it
    open.

    Every catalog is locked for writers only while a read of each is begun, some milliseconds; a
    writer waits that long, and goes on. One that another program does not let go of is not
    locked: it is read as it was before that write, or, where nobody may write it (Windows), as
    it is. CATALOG_CORRUPT for one that is damaged, CATALOG_UNAVAILABLE for one that can't be
    opened."""
    with contextlib.ExitStack() as opened:

        def connect(path: Path, wait_ms: int) -> sqlite3.Connection:
            uri = _writable_uri(path)
            made = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=wait_ms / 1000)
            return opened.enter_context(contextlib.closing(made))

        writers, readers = {}, {}
        for path in [folder / f"{name}{SUFFIX}" for name in catalog_names(folder)]:
            with catalog.held_to_write(path):  # what is opened to read only locks nobody out
                writers[path] = _attempt(path, partial(connect, path, LOCK_MS))
                readers[path] = _attempt(path, partial(connect, path, catalog.BUSY_TIMEOUT_MS))
        locked = _lock_all(writers)
        for path, reader in readers.items():
            _attempt(path, partial(_begin_reading, reader))
        for writer in locked:
            writer.execute("ROLLBACK")
        yield Moment(readers)


def _begin_reading(reader: sqlite3.Connection) -> None:
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM sqlite_schema").fetchone()  # the first read is what counts


def _lock_all(writers: Mapping[Path, sqlite3.Connection]) -> list[sqlite3.Connection]:
    """Hold the write lock of every catalog at once, but for one that stays busy for as long as a
    call waits. One that was busy is asked for first in the next try, before any is held: nobody
    is made to wait for what this waits for."""
    until, wanted = time.monotonic() + catalog.BUSY_TIMEOUT_MS / 1000, dict(writers)
    while True:
        locked: list[sqlite3.Connection] = []
        for path, writer in wanted.items():
            try:
                begin = partial(writer.execute, "BEGIN IMMEDIATE")
                _attempt(path, partial(catalog.once_it_died, begin))
            except HandlerError as exc:
                if exc.code != "CATALOG_BUSY":
                    raise
                break
            locked.append(writer)
        else:
            return locked
        for held in locked:
            held.execute("ROLLBACK")
        if time.monotonic() >= until:
            del wanted[path]
        else:
            wanted = {path: wanted.pop(path), **wanted}
        time.sleep(LOCK_MS / 1000)


def _attempt[T](path: Path, work: Callable[[], T]) -> T:
    """`work()`, with what SQLite raises about the catalog at `path` said by `_catalog_failed`."""
    try:
        return work()
    except sqlite3.Error as exc:
        failed = _catalog_failed(path, exc)
    raise failed  # outside the handler, so SQLite's error is chained to nothing


def _refuse_damaged(con: sqlite3.Connection) -> None:
    """A sqlite3.Error when SQLite finds the catalog damaged. A search index that is broken, and
    nothing else, is no damage: it holds nothing of its own, and its module's doctor makes it again
    from the rows. So each table but the index's is tested by itself then."""
    try:
        said = [
            line for (row,) in con.execute("PRAGMA integrity_check") for line in row.split("\n")
        ]
    except sqlite3.DatabaseError as exc:  # an index that does not open ends the whole test
        if not _OF_AN_INDEX.match(str(exc)):
            raise
        said = [str(exc)]
    if said == ["ok"]:
        return
    if any(map(_OF_AN_INDEX.match, said)) and all(map(_BESIDE_ONE.match, said)):
        tables = "SELECT name FROM pragma_table_list WHERE schema = 'main' AND type = 'table'"
        tests = [f"PRAGMA integrity_check({ident(name)})" for (name,) in con.execute(tables)]
        if all(con.execute(test).fetchall() == [("ok",)] for test in tests):
            return
    raise sqlite3.DatabaseError("integrity_check")


def _described(path: Path, version: int) -> CatalogCopy:
    """The catalog at `path`, one file now, flushed to disk."""
    flush(path)
    name, size = path.name.removesuffix(SUFFIX), path.stat().st_size
    return CatalogCopy(name=name, bytes=size, sha256=sha256_of(path), version=version)


def verify_catalog(path: Path) -> int:
    """The number of migrations the catalog at `path` has, once `PRAGMA integrity_check` finds
    nothing wrong; it is not changed. A sqlite3.Error for one that is damaged."""
    uri = catalog.read_only_uri(path.absolute(), immutable=True)
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as con:
        _refuse_damaged(con)
        return int(con.execute("PRAGMA user_version").fetchone()[0])


def settle_catalog(folder: Path, name: str) -> CatalogCopy:
    """Catalog `name` of `folder`, which nobody has open, described as a copy of it would be: what
    is still in its -wal file is put into its own first, so that it is one file from now on.
    CATALOG_CORRUPT when it is damaged, or fails SQLite's own test; CATALOG_UNAVAILABLE when it
    can't be opened."""
    path = folder / f"{name}{SUFFIX}"
    return _described(path, _attempt(path, partial(catalog.once_it_died, partial(_one_file, path))))


def _one_file(path: Path) -> int:
    with catalog.held_to_write(path):
        opened = sqlite3.connect(_writable_uri(path), uri=True)
    with contextlib.closing(opened) as con:
        con.execute(f"PRAGMA busy_timeout = {catalog.BUSY_TIMEOUT_MS}")
        con.execute("PRAGMA journal_mode = DELETE")
    return verify_catalog(path)


def _writable_uri(path: Path) -> str:
    """Opens the catalog at `path` and never makes one: rw, as what a killed process left in its
    -wal file is part of it."""
    return catalog.read_only_uri(path.absolute()).replace("?mode=ro", "?mode=rw")


def _is_refused(exc: sqlite3.Error) -> bool:
    """Whether `exc` is a file that SQLite was refused, not one it found damaged."""
    code = getattr(exc, "sqlite_errorcode", None) or 0
    return code in _REFUSED or code & 0xFF in _REFUSED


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
    if _is_refused(exc):
        return HandlerError(
            ErrorCategory.RESOURCE,
            "CATALOG_UNAVAILABLE",
            f"{path.name} can't be opened: another program holds it open, or you may not write to "
            "it",
            "Try again in a moment: a virus scanner or a backup program lets go of it soon. If "
            "that does not help, close the program that holds it, or see that you may write to "
            f"{path}.",
        )
    return HandlerError(
        ErrorCategory.RESOURCE,
        "CATALOG_CORRUPT",
        f"{path.name} is damaged, so a copy of it would restore nothing",
        f"See first whether its doctor can mend it: toft doctor. If not, move {path} aside, and "
        f"with it {path.name}-wal and {path.name}-shm where they are there; then restore the last "
        "good backup (toft backup list shows them).",
    )


def put_catalog_back(source: Path, held: CatalogCopy, target: Path) -> None:
    """Copy catalog `held` of a backup's folder `source` into folder `target`: BACKUP_DAMAGED
    unless it is the very file that was backed up, and SQLite finds nothing wrong in it;
    BACKUP_IN_USE when another program holds it, or the copy."""
    file = f"{held.name}{SUFFIX}"
    failed = damaged(f"its {held.name} catalog is not the one that was backed up")
    try:
        with open_plain(long_form(source / file)) as old:
            digest, _ = _stream(old, target / file, lambda _: None)
        if digest == held.sha256 and verify_catalog(target / file) == held.version:
            return
    except (sqlite3.Error, OSError) as exc:
        if isinstance(exc, OSError) and is_full(exc):
            raise
        failed = not_read(exc, file, failed)
    raise failed  # outside the handler, so SQLite's error is chained to nothing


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
    has rows to hand over. Where today has none, what the backup says of `temp/` holds only for what
    is there (`Catalog.forget_gone`). Returns the names of today's that can't be read."""
    temp = today.parent / TEMP
    unread, staged, there = [], catalog_names(folder), catalog_names(today)
    for name, cls in sorted(classes.items()):
        if cls.carry_over is catalog.Catalog.carry_over or name not in {*staged, *there}:
            continue
        with cls(folder / f"{name}{SUFFIX}") as new:
            if name not in there:
                new.carry_over(None)
                new.forget_gone(temp)
                continue
            try:
                with cls(today / f"{name}{SUFFIX}") as old:
                    new.carry_over(old)
            except HandlerError as exc:  # in one transaction, so it took nothing over
                if exc.code not in UNREADABLE:
                    raise
                unread.append(name)
                new.carry_over(None)
                new.forget_gone(temp)
    return unread


# -- files: what is copied, and what is not -------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Skips:
    """The scopes a copy treats apart, each by its name (its folder under `files/`): of a
    runtime only `runtime.toml` is copied; of the package store its folder alone; of a project all
    but what its own tools make again (`REBUILT`), at any depth; of a lake all but toft's locks,
    which whoever writes to a table holds; and nothing of the folders `made_again`, which modules
    have in their own scopes (`ModuleSpec.made_again`)."""

    runtimes: frozenset[str] = frozenset()
    stores: frozenset[str] = frozenset()
    projects: frozenset[str] = frozenset()
    lakes: frozenset[str] = frozenset()
    made_again: frozenset[str] = frozenset()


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
class _TableAt:
    """A folder with a Delta table in it, and whether it is in a project."""

    path: str
    at: str
    project: bool


@dataclass(frozen=True)
class _Skipped:
    path: str


type Found = _Folder | _File | _TableAt | _Skipped | LeftOut


def _walk(root: Path, skips: Skips, *, tables: bool = False) -> Iterator[Found]:
    """What is in folder `root`, a folder before what is in it. With `tables`, a Delta table's
    folder is one thing, for the caller to look into (`_log`, `_beside_log`)."""
    if root.is_dir():
        yield from _in_folder(str(root), "", skips, project=False, tables=tables)


def _in_folder(
    at: str, inside: str, skips: Skips, *, project: bool, tables: bool
) -> Iterator[Found]:
    log = os.path.join(at, DELTA_LOG)
    if not inside or not os.path.isdir(log) or _is_link(log):
        prefix = f"{inside}/" if inside else ""
        yield from _entries(at, prefix, skips, project=project, tables=tables)
        return
    table = _TableAt(inside, at, project)
    if tables:
        yield table
    else:
        yield from _log(table, skips)
        yield from _beside_log(table, skips)


def _log(table: _TableAt, skips: Skips) -> Iterator[Found]:
    """A table's log, lazily: `_last_checkpoint` first, before the checkpoint it names is
    listed."""
    log, folder = os.path.join(table.at, DELTA_LOG), f"{table.path}/{DELTA_LOG}"
    yield _Folder(folder)
    last = os.path.join(log, LAST_CHECKPOINT)
    with contextlib.suppress(OSError):
        size = os.lstat(last).st_size
        yield _File(f"{folder}/{LAST_CHECKPOINT}", last, size)
    but = frozenset({LAST_CHECKPOINT})
    yield from _entries(log, f"{folder}/", skips, project=table.project, tables=False, but=but)


def _beside_log(table: _TableAt, skips: Skips) -> Iterator[Found]:
    """What is in a table's folder but for its log."""
    prefix, but = f"{table.path}/", frozenset({DELTA_LOG})
    yield from _entries(table.at, prefix, skips, project=table.project, tables=False, but=but)


def _entries(
    at: str,
    prefix: str,
    skips: Skips,
    *,
    project: bool,
    tables: bool,
    but: frozenset[str] = frozenset(),
) -> Iterator[Found]:
    try:
        with os.scandir(at) as listing:
            entries = sorted((e for e in listing if e.name not in but), key=lambda e: e.name)
    except FileNotFoundError:
        return  # deleted since its own folder was listed
    except OSError as exc:
        why = f"its folder can't be read ({type(exc).__name__})"
        if folder_closed(at) is not None:
            why = "you may not look into its folder (toft storage doctor says how to open it)"
        yield LeftOut(prefix.rstrip("/"), why)
        return
    skipped = {f"{lake}/{LAKE_LOCKS}" for lake in skips.lakes} | skips.made_again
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
            elif (project and entry.name in REBUILT) or name in skipped:
                yield _Skipped(name)
            else:
                yield _Folder(name)
                inside = project or name in skips.projects
                yield from _in_folder(entry.path, name, skips, project=inside, tables=tables)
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


# -- names ----------------------------------------------------------------------------------------


class _Names:
    """The paths of a level, each folder before what is in it, held to what a system takes for a
    name: `problem` says what is wrong with one, and names with one `key` are one name there. What
    it can't hold is in `out`, a folder for all that is in it."""

    def __init__(
        self, problem: Callable[[str], str | None], key: Callable[[str], str | None]
    ) -> None:
        self._problem, self.key = problem, key
        self._first: dict[str, str] = {}
        self._below: set[str] = set()  # each folder that is out, and those in it
        self.out: dict[str, LeftOut] = {}

    def take(self, path: str) -> bool:
        """Whether the system can hold `path`, each name of it."""
        if path.rpartition("/")[0] in self._below:
            self._below.add(path)
            return False
        why = next((w for name in path.split("/") if (w := self._problem(name))), None)
        if why is None and (key := self.key(path)) is not None:
            first = self._first.setdefault(key, path)
            why = None if first == path else f"its name is taken for that of {first}"
        if why is not None:
            self.refuse(path, why)
        return why is None

    def refuse(self, path: str, why: str) -> None:
        self.out[path] = LeftOut(path, why)
        self._below.add(path)

    def free(self, path: str) -> None:
        """Let the next name that is one with that of `path` have its place."""
        self._first.pop(self.key(path) or "", None)


def _here() -> _Names:
    """What this system takes for a name."""
    if _WINDOWS:
        return _Names(_not_on_windows, os.path.normcase)
    return _Names(_not_on_posix, same_name_key if sys.platform == "darwin" else lambda _: None)


def _anywhere() -> _Names:
    """What each system that toft runs on takes for a name."""
    return _Names(lambda name: f"its name {why}" if (why := name_problem(name)) else None,
                  same_name_key)  # fmt: skip


def _not_on_windows(name: str) -> str | None:
    found = _NOT_ON_WINDOWS.search(name)
    if found is None:
        return None
    which = f"`{found[0]}`" if found[0].isprintable() else "a control character"
    return f"Windows allows no name with {which}"


def _not_on_posix(name: str) -> str | None:
    try:
        size = len(os.fsencode(name))
    except UnicodeEncodeError:
        return "its name holds half a character, which no name can have here"
    if size <= MAX_NAME_BYTES or sys.platform == "darwin":  # a Mac's disk counts letters
        return None
    return f"its name takes {size} bytes, and {MAX_NAME_BYTES} is the most here"


# -- a lake's table --------------------------------------------------------------------------------

_COMMIT = re.compile(r"(\d{20})\.json")
_CHECKPOINT = re.compile(r"(\d{20})\.checkpoint(\.\d{10}\.\d{10})?\.parquet")


@dataclass(frozen=True)
class _Version:
    """A version of a Delta table, and the files it is made of, by their paths in its folder."""

    number: int
    files: frozenset[str]


def _version(log: Path) -> _Version | None:
    """The version that a table's copied `log` ends at. None when that can't be told: a log of
    another form (a checkpoint of Delta's second kind, after its commits were cleaned up), or a
    damaged one."""
    commits: set[int] = set()
    checkpoints: dict[int, list[Path]] = {}
    files: set[str] = set()
    try:
        for path in log.iterdir():
            if commit := _COMMIT.fullmatch(path.name):
                commits.add(int(commit[1]))
            elif checkpoint := _CHECKPOINT.fullmatch(path.name):
                checkpoints.setdefault(int(checkpoint[1]), []).append(path)
        first = last = max(commits)
        while first - 1 in commits:
            first -= 1
        if first > 0:  # its older commits were cleaned up: a checkpoint has what they said
            begun = max(n for n in checkpoints if first - 1 <= n <= last)
            files, first = _of_checkpoint(checkpoints[begun]), begun + 1
        for number in range(first, last + 1):
            _replay(log / f"{number:020}.json", files)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        return None
    return _Version(last, frozenset(files))


def _replay(commit: Path, files: set[str]) -> None:
    """What a commit adds to a table's `files`, and takes from them."""
    with open(commit, "rb") as fh:
        actions = [json.loads(line) for line in fh]
        if not actions:
            raise ValueError  # no commit is empty
        for action in actions:
            if (gone := action.get("remove")) is not None:
                files.discard(unquote(gone["path"]))
            if (new := action.get("add")) is not None:
                files.add(unquote(new["path"]))


def _of_checkpoint(parts: Sequence[Path]) -> set[str]:
    import pyarrow.parquet as pq

    files: set[str] = set()
    for part in parts:
        with open(part, "rb") as checkpoint:
            adds = pq.read_table(checkpoint, columns=["add.path"])["add"].to_pylist()
        files |= {unquote(add["path"]) for add in adds if add is not None and add["path"]}
    return files


# -- files: out ------------------------------------------------------------------------------------


@dataclass
class Files:
    """What a copy of a level's files holds, or would hold. `only_here`: what of it has a name
    that some other system can't hold."""

    files: int = 0
    bytes: int = 0
    skipped: list[str] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)
    only_here: list[LeftOut] = field(default_factory=list)


def measure_files(root: Path, skips: Skips, *, opened: bool = False) -> Files:
    """What `Copying` would copy now, and what it would leave out for being a link; nothing is
    read or written. With `opened` each file is opened as it would be copied, so one that another
    program locks, or that has other names, is told too."""
    held, names = Files(), _anywhere()
    for found in _walk(long_form(root), skips):
        if isinstance(found, _File):
            if opened:
                try:
                    open_to_copy(Path(found.at)).close()
                except FileNotFoundError:
                    continue
                except CantCopyError as exc:
                    held.left_out.append(LeftOut(found.path, str(exc)))
                    continue
            held.files, held.bytes = held.files + 1, held.bytes + found.bytes
            names.take(found.path)
        elif isinstance(found, _Folder):
            names.take(found.path)
        elif isinstance(found, _Skipped):
            held.skipped.append(found.path)
        elif isinstance(found, LeftOut):
            held.left_out.append(found)
    held.only_here = list(names.out.values())
    return held


class _Line(NamedTuple):
    """What a copy knows of a file it has: its line in the listing, but for the path, and what the
    file was when what was read last of it began to be read."""

    bytes: int
    sha256: str
    modified_ns: int
    mode: int
    seen: Seen

    def listed(self) -> dict[str, int | str]:
        return {name: value for name, value in self._asdict().items() if name != "seen"}


type _Lines = dict[str, _Line | None]  # by path; None for a folder


@dataclass
class _Table:
    """What a copy has of a lake's table: its log, the rest, and whether that is one version of
    it, whole."""

    log: _Lines = field(default_factory=dict)
    rest: _Lines = field(default_factory=dict)
    whole: bool = False


class Copying:
    """Folder `root` of a level on its way into the new folder `target`, while others go on
    working in it. A `round` goes over all of `root` and copies what the copy has not, or has as
    it was before: after a round that found nothing to do, the copy is `root` as that round saw
    it. What still moves after the last one, `look` names.

    A lake's table is copied at one version: its log first, then what that version is made of.
    One that others go on writing to is whole all the same, without their later versions.

    Without a `target` nothing is copied: each file is only read, for its line in the listing."""

    def __init__(
        self, root: Path, target: Path | None, skips: Skips, report: Report = lambda _: None
    ) -> None:
        self._root, self._skips, self._report = long_form(root), skips, report
        self._target = None if target is None else long_form(target)
        self._lines: _Lines = {}
        self._tables: dict[str, _Table] = {}
        self._skipped: dict[str, None] = {}
        self._left_out: dict[str, LeftOut] = {}
        if self._target is not None:
            make_private_folder(self._target)

    # -- what it has -----------------------------------------------------------------------------

    def files(self) -> Files:
        every, names = self._all(), _anywhere()
        for path in sorted(every):
            names.take(path)
        lines = [line for line in every.values() if line is not None]
        size = sum(line.bytes for line in lines)
        left_out, only_here = list(self._left_out.values()), list(names.out.values())
        return Files(len(lines), size, list(self._skipped), left_out, only_here)

    def write(self, listing: IO[str]) -> None:
        """The listing: a line of JSON for each file and folder, a folder before what is in it."""
        for path, line in sorted(self._all().items()):
            entry = {"folder": True} if line is None else line.listed()
            # ASCII only: a name that is no text survives too
            listing.write(json.dumps({"path": path, **entry}) + "\n")

    def _all(self) -> _Lines:
        every = dict(self._lines)
        for table in self._tables.values():
            every |= {**table.log, **table.rest}
        return every

    # -- going over the folder -------------------------------------------------------------------

    def round(self, *, last: bool = False) -> bool:
        """Copy what is new or changed since the round before, and drop what went; whether
        anything had moved. The `last` one drops nothing: what went a moment ago may be on its way
        to where this round has been already. A disk with no room raises: nothing more fits."""
        found = self._look_over()
        gone = [path for path in self._tables if path not in _tables(found)]
        moved = False
        if not last:
            for path in gone:
                table = self._tables.pop(path)
                self._drop(table.rest, frozenset())
                self._drop(table.log, frozenset())
            moved = self._drop(self._lines, _there(found)) or bool(gone)
        for one in found:
            if isinstance(one, _TableAt):
                moved |= self._table(self._tables.setdefault(one.path, _Table()), one)
            else:
                moved |= self._take(self._lines, one)
        return moved

    def look(self) -> None:
        """Name what moved or changed again since the last round: the copy has it as that round
        did, or not at all."""
        before = self._left_out
        for one in self._look_over():
            if isinstance(one, _TableAt):
                self._look_at_table(self._tables.get(one.path) or _Table(), one, before)
            elif not self._note(one) and not self._stays(self._lines, one):
                self._leave(one.path, before[one.path].why if one.path in before else MOVED)

    def _look_over(self) -> list[Found]:
        """What is in the folder now. What is skipped and what can't be copied is noted anew."""
        self._skipped, self._left_out = {}, {}
        return list(_walk(self._root, self._skips, tables=self._target is not None))

    def _take(self, lines: _Lines, found: Found) -> bool:
        """Copy what was found, unless `lines` have it as it is; whether it had moved."""
        if self._note(found) or self._stays(lines, found):
            return False
        if isinstance(found, _File):
            return self._file(lines, found)
        self._folder(lines, found.path)
        return True

    def _note(self, found: Found) -> bool:
        """Note what is not to be copied; whether it is that."""
        if isinstance(found, LeftOut):
            self._left_out[found.path] = found
        elif isinstance(found, _Skipped):
            self._skipped[found.path] = None
        return isinstance(found, LeftOut | _Skipped)

    def _stays(self, lines: _Lines, found: Found) -> bool:
        """Whether the copy has the file or folder as it is now. Windows' list of a folder is late
        with a file that is still open, so the file itself is asked. One that went since it was
        listed does not stay: it may have been saved first, and be somewhere else by now."""
        if not isinstance(found, _File):
            return found.path in lines
        line = lines.get(found.path)
        if line is None:
            return False
        try:
            now = seen(partial(os.lstat, found.at))
            if line.seen.moved(now):
                return False
            return line.seen.surely(now) or self._reads_the_same(lines, found, line)
        except (OSError, CantCopyError):
            return False

    def _reads_the_same(self, lines: _Lines, found: _File, line: _Line) -> bool:
        """Whether a file whose time can't say so has the bytes that were copied: it was saved
        just before it was read, say, and may have been saved again within the same tick."""
        with open_to_copy(Path(found.at)) as source:
            now = seen(partial(os.fstat, source.fileno()))
            digest, _ = _stream(source, None, lambda _: None)
        if digest != line.sha256:
            return False
        lines[found.path] = line._replace(seen=now)  # at rest by now, its time tells from here on
        return True

    def _drop(self, lines: _Lines, there: Collection[tuple[str, bool]]) -> bool:
        """Drop from the copy each of `lines` that is not `there` any more, as the file or the
        folder it was; whether there was any."""
        gone = [(path, line) for path, line in lines.items() if (path, line is None) not in there]
        for path, line in sorted(gone, key=lambda one: one[0], reverse=True):  # a folder last
            if self._target is not None:
                place = _below(self._target, path)
                with contextlib.suppress(OSError):
                    os.rmdir(place) if line is None else _forget(place)
            del lines[path]
        return bool(gone)

    def _leave(self, path: str, why: str) -> None:
        self._left_out[path] = LeftOut(path, why)

    # -- a folder and a file -----------------------------------------------------------------------

    def _folder(self, lines: _Lines, path: str) -> None:
        try:
            if self._target is not None:
                os.mkdir(_below(self._target, path))
        except FileExistsError:
            pass  # another folder's name but for the case, on a disk that tells none apart
        except OSError as exc:
            if is_full(exc):
                raise
            self._leave(path, f"it can't be copied ({type(exc).__name__})")
        lines[path] = None

    def _file(self, lines: _Lines, found: _File) -> bool:
        """Copy a file that is new, or not as the copy has it; whether it had moved. What the copy
        has of it stays until there is a whole new one."""
        try:
            source = open_to_copy(Path(found.at))
        except FileNotFoundError:
            return True  # wherever it went, the next round finds it there
        except CantCopyError as exc:
            self._leave(found.path, str(exc))
            return False
        with source:
            before = seen(partial(os.fstat, source.fileno()))
            to = self._place(found.path, again=found.path in lines)
            try:
                digest, size = _stream(source, to, self._report)
            except OSError as exc:
                if is_full(exc):
                    raise
                if not isinstance(exc, FileExistsError):  # another file's, but for the case
                    _forget(to)
                self._leave(found.path, f"it can't be copied ({type(exc).__name__})")
                return False
            after = os.fstat(source.fileno())
        if (after.st_size, after.st_mtime_ns) != (before.size, before.modified_ns):
            _forget(to)
            self._leave(found.path, "it changed while it was copied, each time")
            return True
        if to is not None and self._target is not None:
            place = _below(self._target, found.path)
            if to != place and not _put_over(to, place):
                self._leave(found.path, "it can't be copied over an earlier try")
                return False
            _dress(place, after.st_mtime_ns, after.st_mode)
        mode = stat.S_IMODE(after.st_mode)
        lines[found.path] = _Line(size, digest, after.st_mtime_ns, mode, before)
        self._left_out.pop(found.path, None)  # an earlier try of this round
        return True

    def _place(self, path: str, *, again: bool) -> Path | None:
        """Where the bytes of the file at `path` go: beside the copy when it has one of them."""
        if self._target is None:
            return None
        return self._target.with_name(SPARE) if again else _below(self._target, path)

    # -- a lake's table --------------------------------------------------------------------------

    def _table(self, table: _Table, found: _TableAt) -> bool:
        """Copy a lake's table as its log has it now, unless the copy has a version of it whole;
        whether anything had moved. One that is overwritten and vacuumed meanwhile loses files
        that its copied log names: then the log is copied again."""
        moved = False
        if table.whole and self._log_stays(table, found):
            for one in self._not_in_a_version(found):
                moved |= self._take(table.rest, one)
            return moved
        table.whole, tried = False, None
        for _ in range(TRIES):
            log = []
            for one in _log(found, self._skips):  # lazily: see there
                log.append(one)
                moved |= self._take(table.log, one)
            moved |= self._drop(table.log, _there(log))
            version = self._version(found)
            needed = version.files if version is not None else frozenset()
            rest = list(_beside_log(found, self._skips))
            moved |= self._drop(table.rest, _there(rest) | {(path, False) for path in needed})
            for one in rest:
                moved |= self._take(table.rest, one)
            missing = needed - table.rest.keys()
            if version is None or any((path, False) in _there(rest) for path in missing):
                return moved  # it can't be told, or a file is there and can't be copied (named)
            # the same version once more: it lacks them in the level too
            if not missing or version.number == tried:
                table.whole = True
                return moved
            tried = version.number
        self._leave(found.path, "a lake's table that is written faster than it can be copied")
        return True

    def _version(self, found: _TableAt) -> _Version | None:
        """The version the copied log ends at, its files by their paths in the copy."""
        if self._target is None:
            return None
        version = _version(_below(self._target, f"{found.path}/{DELTA_LOG}"))
        if version is None:
            return None
        return _Version(version.number, frozenset(f"{found.path}/{f}" for f in version.files))

    def _log_stays(self, table: _Table, found: _TableAt) -> bool:
        """Whether the table's log only went on since it was copied: each commit the copy has is
        there as it was, or was cleaned up. Another table may have its name by now."""
        log = f"{found.path}/{DELTA_LOG}/"
        commits = (
            _File(path, os.path.join(found.at, DELTA_LOG, name), 0)
            for path in table.log
            if (name := path.removeprefix(log)) != path and name != LAST_CHECKPOINT
        )
        return all(not os.path.lexists(one.at) or self._stays(table.log, one) for one in commits)

    def _not_in_a_version(self, found: _TableAt) -> Iterator[Found]:
        """What is in the table's folder that no version of it is made of, and what holds it."""
        for one in _beside_log(found, self._skips):
            if not (isinstance(one, _File) and one.path.endswith(".parquet")):
                yield one

    def _look_at_table(self, table: _Table, found: _TableAt, before: Mapping[str, LeftOut]) -> None:
        if found.path in before:
            self._leave(found.path, before[found.path].why)
        if table.whole and self._log_stays(table, found):
            files = [(table.rest, one) for one in self._not_in_a_version(found)]
        else:
            files = [(table.log, one) for one in _log(found, self._skips)]
            files += [(table.rest, one) for one in _beside_log(found, self._skips)]
        for lines, one in files:
            if not self._note(one) and isinstance(one, _File) and not self._stays(lines, one):
                left = before.get(one.path) or LeftOut(found.path, MOVED)
                self._left_out.setdefault(left.path, left)


def _there(found: Iterable[Found]) -> set[tuple[str, bool]]:
    """What `Copying._drop` leaves: each file and folder found, and whether it is a folder."""
    kinds = (_File, _Folder)
    return {(one.path, isinstance(one, _Folder)) for one in found if isinstance(one, kinds)}


def _tables(found: Iterable[Found]) -> set[str]:
    return {one.path for one in found if isinstance(one, _TableAt)}


HELD = "it can't be read (another program holds it open)"  # why a file that is there is left out


class CantCopyError(Exception):
    """Why a file is left out of a copy, in words."""


def open_to_copy(path: Path) -> IO[bytes]:
    """The file at `path`, open to be copied: CantCopyError for one that no copy can have, and a
    FileNotFoundError when it went."""
    try:
        source = open_plain(path)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise CantCopyError(
            HELD if held_open(exc) else f"it can't be read ({type(exc).__name__})"
        ) from None
    if (not_ours := _not_ours(os.fstat(source.fileno()))) is not None:
        source.close()
        raise CantCopyError(not_ours)
    return source


def _not_ours(found: os.stat_result) -> str | None:
    """Why an open file is not one to copy, or None."""
    if not stat.S_ISREG(found.st_mode):
        return "neither a file nor a folder"
    if found.st_nlink > 1:
        return "it has other names (it is hard-linked): toft reads none such"
    return None


def _below(folder: Path, path: str) -> Path:
    return folder.joinpath(*path.split("/"))


def _put_over(new: Path, place: Path) -> bool:
    """Put the file `new` in place of the one at `place`, read-only or not; whether it went."""
    try:
        os.chmod(place, 0o600)
        while_held(lambda: os.replace(new, place))
    except OSError:  # a folder has that name
        _forget(new)
        return False
    return True


def _forget(target: Path | None) -> None:
    if target is None:
        return
    with contextlib.suppress(OSError):
        os.chmod(target, 0o600)  # Windows deletes no read-only file
        target.unlink()


@unbroken  # half way, nothing would close it: Windows lets nobody move its folder until then
def open_plain(path: Path) -> IO[bytes]:
    """The file at `path` itself, open to read, as others may go on using it: no link is
    followed, whether it is swapped in for the file or for a folder above it. A
    FileNotFoundError when it went while it was opened."""
    if not _WINDOWS:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        if os.path.realpath(path) == os.path.abspath(path):  # O_NOFOLLOW is about its last part
            return os.fdopen(fd, "rb")
        os.close(fd)
        raise PermissionError(errno.EACCES, "it leads somewhere else")
    for _ in range(TRIES):
        fd = open_shared(path)
        if same_path(final_path_of_file(fd), path):
            return os.fdopen(fd, "rb")
        os.close(fd)  # renamed right after it was opened, or never the file of this name
    if os.path.lexists(path):
        raise PermissionError(errno.EACCES, "it leads somewhere else")
    raise FileNotFoundError(errno.ENOENT, "it went while it was opened")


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


def backup_in_use(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "BACKUP_IN_USE",
        f"the backup is in use: {why}",
        "Wait for the other toft call to end, or close what works in the backup's folder, then "
        "try again.",
    )


def held_by_a_program(file: str) -> HandlerError:
    """BACKUP_IN_USE for `file` of a backup, which nobody else can open now."""
    return backup_in_use(f"another program holds its {file} open")


def not_read(exc: OSError | sqlite3.Error, file: str, failed: HandlerError) -> HandlerError:
    """Why `file` of a backup can't be read: `failed`, but for one that another program holds,
    as nothing is wrong with the backup then."""
    held = _is_refused(exc) if isinstance(exc, sqlite3.Error) else held_open(exc)
    return held_by_a_program(file) if held else failed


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


@dataclass(frozen=True)
class Shortfall:
    """What of a copy does not go back, though nothing of it is damaged: what is `gone` from it
    since it was made, and what `unheld` names this system can't hold, each folder for all that is
    in it."""

    gone: tuple[LeftOut, ...] = ()
    unheld: tuple[LeftOut, ...] = ()


GONE = "it is no longer in the backup's folder"


def look_through(source: Path, listing: Iterable[Listed]) -> Shortfall:
    """What `put_back` would not bring back, by a look at the names alone: which files are in a
    backup's folder `source`, and not what is in them."""
    names, there = _here(), _There(long_form(source))
    gone = tuple(
        LeftOut(entry.path, GONE)
        for entry in listing
        if names.take(entry.path) and not entry.folder and not there.has(entry.path)
    )
    return Shortfall(gone, tuple(names.out.values()))


class _There:
    """Which files are in a folder, each folder in it listed once. What can't be told, as a folder
    can't be listed or is a link, which is never followed, is said to be there."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._names: dict[str, dict[str, bool] | None] = {}  # by folder; whether each is a link

    def has(self, path: str) -> bool:
        folder, _, name = path.rpartition("/")
        names = self._in(folder)
        return names is None or same_name_key(name) in names

    def _in(self, folder: str) -> dict[str, bool] | None:
        if folder not in self._names:
            self._names[folder] = self._listed(folder)
        return self._names[folder]

    def _listed(self, folder: str) -> dict[str, bool] | None:
        if folder:
            above, _, name = folder.rpartition("/")
            names = self._in(above)
            if names is None or names.get(same_name_key(name)):
                return None
            if same_name_key(name) not in names:
                return {}
        try:
            with os.scandir(_below(self._root, folder) if folder else self._root) as found:
                return {same_name_key(e.name): e.is_symlink() or e.is_junction() for e in found}
        except OSError:
            return None


def _is_listed(entry: Listed) -> bool:
    numbers = (entry.bytes, entry.modified_ns, entry.mode)
    if not isinstance(entry.path, str) or any(type(n) is not int for n in numbers):
        return False
    if not entry.folder and not (isinstance(entry.sha256, str) and _SHA256.fullmatch(entry.sha256)):
        return False
    # one that is a path to this system alone (`C:`, `a\\b`) is a name to another: `_here`
    return not any(p in ("", ".", "..") or "\0" in p for p in entry.path.split("/"))


def put_back(
    source: Path, listing: Iterable[Listed], target: Path, report: Report = lambda _: None
) -> Shortfall:
    """Copy the files of a backup's folder `source` into the new folder `target` by its
    listing (gone over twice), but for what is gone or can't be named here, which it gives back.
    BACKUP_DAMAGED for one that is a link, or is not what the listing says, and BACKUP_IN_USE for
    one that another program holds; `target` is then the caller's to remove."""
    source, target = long_form(source), long_form(target)
    make_private_folder(target)
    names, gone, there = _here(), [], _There(source)
    twins = _twins(listing, names.key)
    for entry in listing:
        if not names.take(entry.path):  # first: here it may be a path, and lead anywhere
            continue
        place = _below(target, entry.path)
        try:
            if entry.folder:
                os.mkdir(place)
                continue
            with open_plain(_below(source, entry.path)) as held:
                digest, size = _stream(held, place, report)
        except FileExistsError:
            names.refuse(entry.path, "this disk takes its name for another's")
            continue
        except OSError as exc:
            if is_full(exc):
                raise
            if isinstance(exc, FileNotFoundError) and not there.has(entry.path):
                gone.append(LeftOut(entry.path, GONE))
                continue
            failed = damaged(f"{entry.path} can't be read or put back ({type(exc).__name__})")
            raise not_read(exc, entry.path, failed) from None
        if (size, digest) != (entry.bytes, entry.sha256):
            if (size, digest) in twins.get(names.key(entry.path) or "", ()):
                _forget(place)
                names.refuse(entry.path, "the backup's folder has another one under its name")
                names.free(entry.path)
                continue
            raise damaged(f"{entry.path} is not the file that was backed up")
        _dress(place, entry.modified_ns, entry.mode)
    return Shortfall(tuple(gone), tuple(names.out.values()))


def _twins(
    listing: Iterable[Listed], key: Callable[[str], str | None]
) -> dict[str, set[tuple[int, str]]]:
    """What the files are whose names are one here, by the `key` of that name. The disk that a
    backup was copied to kept one of them, whichever came first or last."""
    first: dict[str, tuple[int, str]] = {}
    twins: dict[str, set[tuple[int, str]]] = {}
    for entry in listing:
        if entry.folder or (name := key(entry.path)) is None:
            continue
        held = (entry.bytes, entry.sha256)
        if (other := first.setdefault(name, held)) is not held:
            twins.setdefault(name, {other}).add(held)
    return twins


def sha256_of(path: Path) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def flush(path: Path) -> None:
    """Have the file at `path` on the disk before whatever counts on it is written."""
    if catalog.SYNCHRONOUS != "OFF":
        with open(path, "r+b") as fh:
            os.fsync(fh.fileno())
