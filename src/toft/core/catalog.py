"""Catalogs: a module's own SQLite file, migrated in numbered steps.

A new file is made whole beside its place, flushed to disk once and moved in (`Catalog._make`),
so several processes that open a new catalog at once never wait for each other, and one killed
on the way leaves no half-made file.

`PRAGMA user_version` counts the migrations a file has. Opening reads it first and takes the
write lock only when the file is behind (an older toft made it); each missing migration then
runs in its own `BEGIN IMMEDIATE`, which reads the version again under the lock, so two
processes never apply one twice, and opening an up-to-date file never waits for a writer. A
process that finds the file behind while another migrates it waits until that one is done.

No error a catalog raises quotes SQLite's text: SQLite puts values in some of its messages
(an FTS5 query, a JSON path, a trigger's `RAISE`), so each error names the file and SQLite's
error code instead, and the error SQLite raised is chained to nothing.
"""

from __future__ import annotations

import contextlib
import errno
import functools
import os
import sqlite3
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path, PurePath
from typing import IO, Any, Protocol, Self, overload

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import surrounds, unbroken
from toft.core.locks import MAKE_TRIES, NoLocks, drop, lock_or_say, try_lock, unlock
from toft.core.paths import DENIED_POLL_S, DENIED_S, folder_closed, is_there, while_held
from toft.core.scoped_paths import ReadOnlyPath, move_new_file

BUSY_TIMEOUT_MS = 5000
# How long an open waits for the lock to migrate a file under. It is longer than for a write: who
# has the lock may be migrating this very file, a long run history for seconds, and a run whose
# history can't be opened has no record.
MIGRATE_WAIT_S = 60
# How hard each commit is flushed to disk (PRAGMA synchronous). FULL survives a power cut. The
# root conftest.py sets OFF: tests never need that, and the flushes were most of their time.
SYNCHRONOUS = "FULL"
# A new catalog is made in a file `.new-<id>` beside its place, while its maker holds the lock
# `.new-<id>.lock`. The OS drops the lock when the maker's process ends, so a file whose lock is
# free is what a dead one left (`_remove_abandoned`).
_NEW = ".new-"
_LOCK = ".lock"
_BEGIN_WAIT_S = 5  # how long a maker tries to lock a file that others look at each time
_FILES = ("", "-journal", "-wal", "-shm")  # a catalog's file, and what SQLite makes beside it
_BY_ANOTHER = "another toft is bringing it up to date, which takes a while in a large level"
_MIGRATED_ELSEWHERE = f"It may be that {_BY_ANOTHER}: try again when that is done."
_WINDOWS = sys.platform == "win32"
_NO_LOCKS = os.strerror(errno.ENOLCK)  # the system's name for "files can't be locked here"

type Row = dict[str, Any]
# An error's SQLite code (0 when it has none) and name (SQLITE_ERROR) to its refusal.
type Refusal = Callable[[int, str], HandlerError]

_DAMAGED = {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}
# The file or the machine cannot do the work: no permission, no memory, no space, an I/O error.
_UNAVAILABLE = {
    sqlite3.SQLITE_PERM,
    sqlite3.SQLITE_NOMEM,
    sqlite3.SQLITE_READONLY,
    sqlite3.SQLITE_IOERR,
    sqlite3.SQLITE_FULL,
    sqlite3.SQLITE_CANTOPEN,
    sqlite3.SQLITE_PROTOCOL,
    sqlite3.SQLITE_NOLFS,
    sqlite3.SQLITE_AUTH,
}
_DUPLICATE = {sqlite3.SQLITE_CONSTRAINT_UNIQUE, sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY}
# What making the file or running a statement can raise. A value SQLite cannot take raises a
# UnicodeEncodeError or an OverflowError; the UnicodeEncodeError holds the whole value.
_FAILURES = (sqlite3.Error, OSError, UnicodeError, OverflowError)


class CatalogPaths(Protocol):
    """Where a tenant keeps each module's catalog (`TenantContext` gives it)."""

    def catalog_path(self, module: str) -> Path: ...


def read_only_uri(path: PurePath, *, immutable: bool = False) -> str:
    """The SQLite URI that opens the file at absolute `path` read-only, whatever its kind:
    `file:///C:/a%20b/c.sqlite`, `file:////host/share/c.sqlite` (a UNC path), and
    `file:///home/c.sqlite`. Every character a URI gives a meaning (`%`, `?`, `#`, a space)
    and every non-ASCII one is percent-encoded.

    `immutable` also tells SQLite the file never changes, so it makes nothing beside it (no
    -wal or -shm file, which a read-only open of a WAL-mode file makes) and takes no lock: for
    a file that is someone else's. It then reads the file alone, never writes still held in
    a -wal or -journal file beside it, and the caller must check the file did not change."""
    text = path.as_posix()  # C:/a b, //host/share/a, /home/a
    lead = "" if text.startswith("/") else "/"
    flags = "?mode=ro&immutable=1" if immutable else "?mode=ro"
    return f"file://{lead}{urllib.parse.quote(text, safe='/:')}{flags}"


def _name(exc: BaseException, code: int) -> str:
    """SQLite's name for the error (`SQLITE_CONSTRAINT_UNIQUE`, or its code where Python has
    no name for it), the system's (`Permission denied`), or the Python error's type: never a
    text that could hold a value."""
    name = getattr(exc, "sqlite_errorname", None)
    if name and name != "unknown":
        return name
    if code:
        return f"SQLite code {code}"
    if isinstance(exc, OSError) and exc.strerror:
        return exc.strerror
    return type(exc).__name__


class _Held(threading.local):
    """The catalogs this thread has a transaction open on, the outermost first, those it keeps
    open between its uses (`Catalog.kept`), and how long it waits for a lock when that is not
    BUSY_TIMEOUT_MS (`brief_waits`)."""

    def __init__(self) -> None:
        self.catalogs: list[Catalog] = []
        self.kept: list[Catalog] = []
        self.wait_ms: int | None = None

    @property
    def busy_timeout_ms(self) -> int:
        return BUSY_TIMEOUT_MS if self.wait_ms is None else self.wait_ms


_held = _Held()

# the catalogs whose log holds what may not stay, as another connection was reading (`empty_log`):
# of the whole process, since most calls open a catalog of their own
_logs_due: set[Path] = set()


def held_catalog() -> str | None:
    """The file name of the catalog this thread has a transaction open on (the outermost one),
    or None. Another thread's does not count: a connection belongs to its thread."""
    # one whose connection is closed is what an interrupt between two steps left here
    return next((c.path.name for c in _held.catalogs if c._con is not None), None)


@surrounds
def brief_waits(ms: int) -> Iterator[None]:
    """For a look that is no reason to wait long: a catalog that this thread opens in the block is
    CATALOG_BUSY after `ms`, and once one was, the next that is locked is so at once. What locks one
    for readers (a backup program, a database viewer) has all of a level's at a time."""
    before = _held.wait_ms
    _held.wait_ms = ms
    try:
        yield
    finally:
        _held.wait_ms = before


def once_it_died[T](do: Callable[[], T]) -> T:
    """`do()`, tried again while a process that was killed still maps a catalog's -shm file. Windows
    frees such a process's locks before its memory, some 50 ms with a large one: whoever opens the
    catalog next may empty the file and is refused. For up to DENIED_S (less in `brief_waits`),
    then SQLite's error is raised, as any other is at once."""
    limit = DENIED_S if _held.wait_ms is None else min(DENIED_S, _held.wait_ms / 1000)
    since: float | None = None
    while True:
        try:
            return do()
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_IOERR_TRUNCATE:
                raise
            since = since or time.monotonic()
            if time.monotonic() - since >= limit:
                raise
        time.sleep(DENIED_POLL_S)


def close_kept() -> None:
    """Close what this thread keeps open (`Catalog.kept`) until its next use, which opens it again.
    For who moves a catalog's folder while its own call goes on: Windows moves none that has an
    open file, and elsewhere the next write would go to the file that was moved."""
    for catalog in _held.kept:
        catalog.close()


class Catalog:
    """One SQLite catalog file. A subclass names its module in `NAME` and adds its tables as
    `MIGRATIONS`; the base has none. The connection belongs to the thread that opened it.
    A catalog at a `ReadOnlyPath` (personal, as a tenant session reads it), or made with
    `read_only=True`, only reads an existing, up-to-date file: it never makes, migrates or
    writes it (CATALOG_MISSING, CATALOG_OUTDATED, CATALOG_READ_ONLY). One of the bytes of a file
    (`in_memory`) has no file at all."""

    NAME: str = ""
    MIGRATIONS: tuple[str, ...] = ()
    # True: deleted content is overwritten with zeros (PRAGMA secure_delete), so what a
    # catalog prunes (a run's log) can't be read back from the file's free pages
    SECURE_DELETE: bool = False

    def __init__(self, path: Path, *, read_only: bool = False) -> None:
        self.path = path
        self.read_only = read_only or isinstance(path, ReadOnlyPath)
        self._image: bytes | None = None
        self._con: sqlite3.Connection | None = None
        self._in_transaction = False

    @classmethod
    def for_tenant(cls, tenant: CatalogPaths) -> Self:
        """The subclass's catalog at the tenant's `catalogs/<NAME>.sqlite`: read-only when
        the tenant is, as its paths are."""
        if not cls.NAME:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "CATALOG_NAME_MISSING",
                f"{cls.__name__} has no NAME, so it has no file in a tenant",
                f'Set NAME on {cls.__name__} to its module\'s name, e.g. NAME = "runs".',
            )
        return cls(tenant.catalog_path(cls.NAME))

    @classmethod
    def existing(cls, tenant: CatalogPaths) -> Self | None:
        """The subclass's catalog in `tenant`, or None when it has none yet: a read makes
        nothing, so a read of personal from a tenant session, or of an archived tenant,
        leaves it as it was."""
        catalog = cls.for_tenant(tenant)
        return catalog if is_there(catalog.path) else None

    @classmethod
    def in_memory(cls, image: bytes) -> Self:
        """The subclass's catalog whose file has the bytes `image`, in memory alone: an older
        one is brought up to date there, and whatever is written to it goes with it. For a look
        into a file that is not to change by it, as a backup's. CATALOG_CORRUPT for bytes that
        are no catalog."""
        catalog = cls(Path(f"{cls.NAME}.sqlite"))
        catalog._image = image
        return catalog

    def __enter__(self) -> Self:
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def open(self) -> None:
        """Create the file if needed (folder 0700, file 0600) and apply the migrations it
        lacks; a read-only catalog only opens an up-to-date file. Opening an open catalog
        does nothing."""
        self._connection()

    def close(self) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None

    @contextmanager
    def kept(self) -> Iterator[Self]:
        """Open from its first use in the block to the block's end, for uses that other work comes
        between: to open and close it takes longer than a short statement. Between two uses it has
        no transaction, so other processes read and write it, and see each write at once."""
        _held.kept.append(self)
        try:
            yield self
        finally:
            _held.kept.remove(self)
            self.close()

    # -- a restore --------------------------------------------------------------------------

    def carry_over(self, today: Self | None) -> None:
        """What a restore does to a backup's copy of this catalog, before it takes the place of
        `today`, the level's own (None: it has none that can be read). A restore leaves the
        tenant's `temp/` and whatever runs as they are, so a catalog with rows about those
        takes them from `today`, and settles what a backup can't know. Nothing, by default."""

    def forget_gone(self, temp: Path) -> None:
        """What a restore does after `carry_over(None)`: a backup has the rows about what lay in the
        level's `temp/`, and holds none of it, so those of what is not in `temp`, the level's own
        now, go. Nothing, by default."""

    def take_rows(
        self,
        today: Self,
        table: str,
        where: str = "1",
        args: Sequence[Any] = (),
        *,
        over: bool = True,
    ) -> int:
        """Copy the rows of `today`'s `table` that `where` picks into this catalog; how many it
        picks. A row with the key of one that is here takes its place, or, not `over`, is left
        out."""
        how = "REPLACE" if over else "IGNORE"
        rows = [dict(row) for row in today.query(f"SELECT * FROM {table} WHERE {where}", args)]
        for row in rows:
            columns, marks = ", ".join(row.keys()), ", ".join("?" * len(row.keys()))
            self.execute(
                f"INSERT OR {how} INTO {table} ({columns}) VALUES ({marks})", tuple(row.values())
            )
        return len(rows)

    # -- refusals: one place decides which code an error gets ---------------------------------

    def _attempt[T](self, work: Callable[[], T], failed: Refusal) -> T:
        """`work()`, with anything it raises from SQLite or the file system turned into its
        `HandlerError`: a lock, a damaged file and an unusable file have their own codes;
        any other error is `failed(name)`."""
        try:
            return work()
        except _FAILURES as exc:
            code = getattr(exc, "sqlite_errorcode", None) or 0
            name = _name(exc, code)
            if code & 0xFF == sqlite3.SQLITE_BUSY:
                error = self._busy()
                if _held.wait_ms is not None:
                    _held.wait_ms = 0
            elif code == sqlite3.SQLITE_READONLY and self.read_only:  # a refused write only
                error = self._refused_write()
            elif code & 0xFF in _DAMAGED:
                error = self._damaged(name)
            elif code & 0xFF in _UNAVAILABLE:
                error = self._unavailable(code, name)
            else:
                error = failed(code, name)
        raise error  # outside the handler, so SQLite's error is chained to nothing

    def _busy(self, after: str | None = None, hint: str | None = None) -> HandlerError:
        waited = after or f"{_held.busy_timeout_ms} ms"
        return HandlerError(
            ErrorCategory.RESOURCE,
            "CATALOG_BUSY",
            f"{self.path.name} is still locked by another process after {waited}",
            hint or "Another toft process is writing to it: try again in a moment.",
        )

    def _refused_write(self) -> HandlerError:
        return HandlerError(
            ErrorCategory.PERMISSION,
            "CATALOG_READ_ONLY",
            f"{self.path.name} is open read-only: nothing in it can change",
            "Make the change where it can be written: personal's in a personal session.",
        )

    def _damaged(self, name: str) -> HandlerError:
        hint = (
            f"Move {self.path} aside, and with it {self.path.name}-wal and {self.path.name}-shm "
            "where they are there: SQLite would read them into a backup put in its place. Then "
            "restore the level (toft backup restore NAME; toft backup list shows the backups)."
        )
        if self._image is not None:  # the level's own is another
            hint = "It is a copy, as a backup has it: toft backup list shows the other backups."
        return HandlerError(
            ErrorCategory.RESOURCE,
            "CATALOG_CORRUPT",
            f"{self.path.name} is damaged: SQLite cannot read it ({name})",
            hint,
        )

    def _unavailable(self, code: int, name: str) -> HandlerError:
        if (closed := folder_closed(self.path)) is not None:
            return closed
        hint = f"Check the disk has space and {self.path.parent} can be written to."
        if name == _NO_LOCKS:
            hint = "Keep TOFT_HOME on a local disk: no file can be locked where it is now."
        return HandlerError(
            ErrorCategory.RESOURCE,
            "CATALOG_UNAVAILABLE",
            f"{self.path.name} cannot be opened or written ({name})",
            hint,
        )

    def _statement_failed(self, code: int, name: str) -> HandlerError:
        if code in _DUPLICATE:
            return HandlerError(
                ErrorCategory.CONFLICT,
                "CATALOG_DUPLICATE",
                f"{self.path.name} already holds a row with that key ({name})",
                "Pick another name, or change the row that is there.",
            )
        if code & 0xFF == sqlite3.SQLITE_CONSTRAINT:
            return HandlerError(
                ErrorCategory.CONFLICT,
                "CATALOG_CONSTRAINT",
                f"a write to {self.path.name} broke one of its rules ({name})",
                "A row it refers to may be missing, or a value is out of bounds: check the "
                "values given. If they are right, this is a bug in toft or a plugin.",
            )
        return HandlerError(
            ErrorCategory.INTERNAL,
            "CATALOG_STATEMENT_FAILED",
            f"a statement on {self.path.name} failed ({name})",
            "This is a bug in toft or a plugin. To see SQLite's own message, run the statement "
            "against a copy of the catalog in the sqlite3 shell.",
        )

    def _migration_failed(self, step: int) -> Refusal:
        def failed(code: int, name: str) -> HandlerError:
            return HandlerError(
                ErrorCategory.INTERNAL,
                "CATALOG_MIGRATION_FAILED",
                f"{self.path.name} migration {step} failed ({name})",
                "This is a bug in toft or a plugin: report it with this message. To see "
                "SQLite's own message, run the migration against a copy of the catalog in the "
                "sqlite3 shell.",
            )

        return failed

    # -- opening ------------------------------------------------------------------------------

    def _connection(self) -> sqlite3.Connection:
        if self._con is not None:
            return self._con
        con = self._attempt(functools.partial(once_it_died, self._opened), self._unavailable)
        self._con = con
        return con

    def _opened(self) -> sqlite3.Connection:
        con = self._connect()
        try:
            self._prepare(con)
        except BaseException:
            con.close()
            raise
        return con

    def _connect(self) -> sqlite3.Connection:
        if self._image is not None:
            return self._connect_in_memory(self._image)
        if self.read_only:
            return self._connect_read_only()
        os.makedirs(self.path.parent, mode=0o700, exist_ok=True)
        _remove_abandoned(self.path.parent)
        if not self.path.exists():
            self._make()
        with held_to_write(self.path):
            return sqlite3.connect(self.path, autocommit=True)

    def _make(self) -> None:
        """Make the new catalog: whole, in a file beside its place, flushed to disk once and
        then moved in. So no process waits for another that makes it too, none sees a half of
        it, and one killed on the way leaves none. Several may make it at once: the first one
        moved in is the catalog, and the others drop theirs."""
        # In two cases it is made in its place instead, empty first, and the others wait for it
        # under SQLite's own lock:
        # - Its name is a link that leads nowhere yet: what the link leads to is made.
        # - A -wal or -journal file stands beside it. An old catalog left it (it was moved aside
        #   alone), or another process made this catalog just now. SQLite would write an old
        #   one's pages into a whole catalog put there, and drops it for an empty one.
        if self.path.is_symlink():
            _make_private_file(Path(os.path.realpath(self.path)))
            return
        if any(os.path.exists(f"{self.path}{suffix}") for suffix in ("-wal", "-journal")):
            _make_private_file(self.path)
            return
        with _new_file(self.path.parent) as made:
            con = sqlite3.connect(made, autocommit=True)
            try:
                self._set_up(con, "OFF")  # nobody has it yet: it is flushed whole, below
                # A maker that dies leaves nothing to roll back to, and a journal's file, made
                # and deleted for each migration, takes a third of the time.
                con.execute("PRAGMA journal_mode = MEMORY")
                self._migrate(con)
                # Last, so all of it is in the one file that is moved: SQLite says nothing when
                # it can't fold a -wal file in as it closes (a full disk).
                self._use_wal(con)
            finally:
                con.close()
            if SYNCHRONOUS != "OFF":
                # Before the move: after a power cut the name leads to a whole file or to none.
                # The folder needs no flush here: the first commit to come flushes it as well,
                # as SQLite does with each -wal file it makes.
                with open(made, "r+b") as fh:
                    os.fsync(fh.fileno())
            if not _move_in(made, self.path):
                # No hard links there, and a move could replace a catalog that came a moment
                # before: it is made in its place here too.
                _make_private_file(self.path)

    def _connect_in_memory(self, image: bytes) -> sqlite3.Connection:
        con = sqlite3.connect(":memory:", autocommit=True)
        try:
            # bytes 18 and 19 say that the file uses WAL, which nothing in memory can: SQLite's
            # own documentation of sqlite3_deserialize has them set back
            con.deserialize(image[:18] + b"\x01\x01" + image[20:])
        except BaseException:
            con.close()
            raise
        return con

    def _connect_read_only(self) -> sqlite3.Connection:
        if not self.path.is_file():  # a read never makes the file
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "CATALOG_MISSING",
                f"{self.path.name} does not exist yet, and it is open read-only",
                "Nothing was recorded there yet: the first change makes it, where it can be "
                "written (personal's in a personal session).",
            )
        # mode=ro: SQLite refuses every write, and the file is never migrated or switched to
        # WAL; reading a WAL file may still leave its -wal and -shm files beside it
        return sqlite3.connect(read_only_uri(self.path.absolute()), uri=True, autocommit=True)

    def _prepare(self, con: sqlite3.Connection) -> None:
        if self._image is not None:
            self._set_up(con, "OFF")
            self._migrate(con)
            return
        if self.read_only:
            self._set_up(con, None)
            con.execute("PRAGMA query_only = ON")
            self._refuse_outdated(con)
            return
        # Before the first write, which turns WAL on: that one is flushed by this setting too.
        self._set_up(con, SYNCHRONOUS)
        self._use_wal(con)
        self._migrate(con)

    def _set_up(self, con: sqlite3.Connection, synchronous: str | None) -> None:
        """What a connection keeps for itself; `synchronous` is None for one that only reads."""
        con.row_factory = sqlite3.Row
        con.execute(f"PRAGMA busy_timeout = {_held.busy_timeout_ms}")
        con.execute("PRAGMA foreign_keys = ON")
        if synchronous is not None:
            con.execute(f"PRAGMA synchronous = {synchronous}")
            if self.SECURE_DELETE:
                con.execute("PRAGMA secure_delete = ON")

    @contextmanager
    def beside(self) -> Iterator[Self]:
        """The catalog through another connection, which only reads: the file as it is without the
        transaction that is open here, an older one before its migration. It is for what a damaged
        page may keep from being read: once a transaction read one, SQLite refuses each write
        of it."""
        other = type(self)(self.path, read_only=True)
        con = other._attempt(other._connect_read_only, other._unavailable)
        try:
            other._set_up(con, None)
            con.execute("PRAGMA query_only = ON")
            other._con = con
            yield other
        finally:
            other._con = None
            con.close()

    def _use_wal(self, con: sqlite3.Connection) -> None:
        if con.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
            return  # the mode persists: an existing catalog needs no lock to keep it
        # Switching a new file to WAL fails at once with SQLITE_BUSY while another connection
        # holds it (the busy timeout does not apply), so retry until it sticks.
        deadline = time.monotonic() + BUSY_TIMEOUT_MS / 1000
        while True:
            try:
                mode = con.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                break
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY or time.monotonic() > deadline:
                    raise
                time.sleep(0.01)
        if mode != "wal":  # SQLite keeps the old mode where it has no shared memory
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "CATALOG_WAL_UNAVAILABLE",
                f"{self.path.name} cannot use SQLite's WAL mode here",
                "Keep TOFT_HOME on a local disk: WAL needs shared memory, which a network "
                "share does not give.",
            )

    def _version(self, con: sqlite3.Connection) -> int:
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version > len(self.MIGRATIONS):
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "CATALOG_TOO_NEW",
                f"{self.path.name} is at schema version {version}; "
                f"this toft knows {len(self.MIGRATIONS)}",
                "A newer toft migrated it: upgrade toft to open it. If you did so just now, what "
                "runs since before is the older toft still: start this console or kernel again.",
            )
        return version

    def _refuse_outdated(self, con: sqlite3.Connection) -> None:
        version = self._version(con)
        if version < len(self.MIGRATIONS):
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "CATALOG_OUTDATED",
                f"{self.path.name} is at schema version {version}; this toft reads "
                f"{len(self.MIGRATIONS)}, and it is open read-only",
                "Open it once where it can be written, and toft brings it up to date "
                "(personal's in a personal session).",
            )

    def _migrate(self, con: sqlite3.Connection) -> None:
        if self._version(con) == len(self.MIGRATIONS):
            return  # up to date: no write lock, so opening never waits for a writer
        while True:
            self._lock_to_migrate(con)
            try:
                # Read again under the lock: another process may have migrated it meanwhile.
                version = self._version(con)
                if version == len(self.MIGRATIONS):
                    con.execute("COMMIT")
                    return
                # executescript adds no COMMIT in autocommit mode, so the migration and its
                # version stay inside this transaction.
                script = f"{self.MIGRATIONS[version]};\nPRAGMA user_version = {version + 1};"
                self._attempt(
                    functools.partial(con.executescript, script),
                    self._migration_failed(version + 1),
                )
                self._con, self._in_transaction = con, True  # `migrated` reads and writes in it
                self.migrated(version + 1)
                con.execute("COMMIT")
            except BaseException:
                if con.in_transaction:
                    con.execute("ROLLBACK")
                raise
            finally:
                self._con, self._in_transaction = None, False

    def _lock_to_migrate(self, con: sqlite3.Connection) -> None:
        """Take the write lock, or CATALOG_BUSY after MIGRATE_WAIT_S. Each try waits the busy
        timeout, in SQLite, where Ctrl-C is not heard. Who holds the lock for so long is almost
        always another toft in this same migration: a terminal is told once what is waited for."""
        deadline, told = time.monotonic() + MIGRATE_WAIT_S, False
        while True:
            try:
                con.execute("BEGIN IMMEDIATE")
                return
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY:
                    raise
            if time.monotonic() > deadline:
                raise self._busy(f"{MIGRATE_WAIT_S} s", _MIGRATED_ELSEWHERE)
            if not told and sys.stderr.isatty():
                print(f"waiting for {self.path.name}: {_BY_ANOTHER}", file=sys.stderr, flush=True)
            told = True

    def migrated(self, version: int) -> None:
        """What migration `version` does that SQL can't say. A subclass does it here with its own
        reads and writes: they are part of the migration's transaction. It may not count on tables
        of a later one."""

    # -- transactions, queries and writes -----------------------------------------------------

    def transaction(self) -> contextlib.AbstractContextManager[None]:
        """Run the block as one transaction: all its writes are committed, or none when it
        raises. Transactions do not nest."""
        return _Transaction(self)

    @overload
    def query(self, sql: str, args: Sequence[Any] = (), *, row: None = None) -> list[Row]: ...
    @overload
    def query[T](self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., T]) -> list[T]: ...
    def query(
        self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., Any] | None = None
    ) -> list[Any]:
        """Every row the statement gives, as dicts, or built as `row(**columns)` when a row
        type (a dataclass, a `NamedTuple`, a `Config`) is given.

        `execute` is this same call, named for a statement that changes the catalog: it gives
        the rows its `RETURNING` clause gives, or none. Outside `transaction()` a statement
        is a transaction of its own."""

        def fetch() -> list[sqlite3.Row]:
            return _all(self._connection(), sql, tuple(args))

        return _typed(self._attempt(fetch, self._statement_failed), row)

    execute = query

    @overload
    def one(self, sql: str, args: Sequence[Any] = (), *, row: None = None) -> Row | None: ...
    @overload
    def one[T](self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., T]) -> T | None: ...
    def one(
        self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., Any] | None = None
    ) -> Any:
        """The first row the statement gives, typed as `query` types it, or None."""

        def fetch() -> sqlite3.Row | None:
            return _first(self._connection(), sql, tuple(args))

        found = self._attempt(fetch, self._statement_failed)
        return None if found is None else _typed([found], row)[0]

    def empty_log(self, *, waits: bool = True) -> None:
        """Fold SQLite's write-ahead log into the file and empty it, after a transaction that
        overwrote what may not stay: the log still holds it. While another connection reads,
        SQLite waits for it, but not for ever (or not at all: `waits`), then leaves the log as it is
        and raises nothing: `log_is_due` says so, and the next time empties it."""
        if not waits:
            self.execute("PRAGMA busy_timeout = 0")
        try:
            (done,) = self.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            self.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        (_logs_due.add if done["busy"] else _logs_due.discard)(self.path)

    @property
    def log_is_due(self) -> bool:
        """Whether the log still holds what may not stay (`empty_log`)."""
        return self.path in _logs_due


class _Transaction:
    """The block of `Catalog.transaction`. In a call (`finishes`), a Ctrl-C at any step of its
    beginning or its end leaves none open: what the call's clean-up writes next would be part of
    it, and be lost with it. No `@contextmanager` can promise that: `contextlib` runs Python code
    of its own around it, where a press can come too."""

    def __init__(self, catalog: Catalog) -> None:
        self._catalog = catalog

    def __enter__(self) -> None:
        catalog = self._catalog
        self._con = catalog._connection()
        if catalog._in_transaction:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "NESTED_TRANSACTION",
                "a catalog transaction cannot start inside another",
                "Do the work inside the transaction that is already open.",
            )
        try:
            self._run("BEGIN IMMEDIATE")
            catalog._in_transaction = True
            _held.catalogs.append(catalog)
        except BaseException:
            self._leave()
            raise
        # no call from here on: a press after one would leave open what has begun

    @unbroken
    def __exit__(self, _kind: object, exc: BaseException | None, _where: object) -> None:
        try:
            if exc is None:
                self._run("COMMIT")
        finally:
            self._leave()

    def _run(self, statement: str) -> None:
        run = functools.partial(self._con.execute, statement)
        self._catalog._attempt(run, self._catalog._statement_failed)

    def _leave(self) -> None:
        """With what is not committed by now undone."""
        try:
            if self._con.in_transaction:
                self._con.execute("ROLLBACK")
        finally:
            self._catalog._in_transaction = False
            if self._catalog in _held.catalogs:
                _held.catalogs.remove(self._catalog)


# -- running a statement ----------------------------------------------------------------------

# A statement may call a function of ours (`create_function`). SQLite drops what is raised in one
# and says only that the statement failed, so a Ctrl-C waits until SQLite is done.


@unbroken
def _all(con: sqlite3.Connection, sql: str, args: tuple[Any, ...]) -> list[sqlite3.Row]:
    return con.execute(sql, args).fetchall()


@unbroken
def _first(con: sqlite3.Connection, sql: str, args: tuple[Any, ...]) -> sqlite3.Row | None:
    cursor = con.execute(sql, args)
    try:
        return cursor.fetchone()
    finally:
        cursor.close()  # an unfinished read would hold its snapshot open


# -- making a new catalog ---------------------------------------------------------------------


def _make_private_file(path: Path) -> None:
    """An empty file at `path`, unless one is there: private (0600) before SQLite writes
    anything into it, or into the files it makes beside it, which take its mode. One that is
    there is not opened: POSIX drops every lock this process has on a file, another
    connection's of SQLite too, when any handle to it closes."""
    with contextlib.suppress(FileExistsError):
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))


@contextmanager
def held_to_write(path: Path) -> Iterator[None]:
    """Hold the catalog at `path` open to write in the block, in which SQLite opens it. Windows
    refuses that while another process holds the file in a way that shares no write: who has
    just moved it into its place does so for a moment (`_move_in`), a backup program may.
    SQLite then opens it to read only and says nothing: each write to come fails, and a
    BEGIN IMMEDIATE keeps nobody out. It asks for just what this asks for, so it is not refused
    once this was not.

    A file that nobody may write is left to SQLite, which can still read it. POSIX refuses nobody,
    and a handle more would harm there (`_make_private_file`)."""
    if not _WINDOWS:
        yield
        return
    import _winapi  # Windows' own CreateFile, which keeps the Windows error

    share_read_write = 1 | 2
    access = _winapi.GENERIC_READ | _winapi.GENERIC_WRITE
    place = (str(path), access, share_read_write, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        # its own bound, also where a session's start waits for nothing: it goes on with no other
        held = while_held(lambda: _winapi.CreateFile(*place), for_s=DENIED_S)
    except OSError:
        held = None
    try:
        yield
    finally:
        if held is not None:
            _winapi.CloseHandle(held)


@contextmanager
def _new_file(beside: Path) -> Iterator[Path]:
    """A new private file in `beside` to make a catalog in, gone when the block ends unless it
    was moved. Its lock is held from before it is there until after it is gone (`_NEW`)."""
    made, lock = _begin(beside)
    try:
        _make_private_file(made)
        yield made
    finally:
        _remove(made, lock)


def _begin(beside: Path) -> tuple[Path, IO[bytes]]:
    """A new name in `beside` to make a catalog under, and the lock on it. Between a maker's open
    of the lock's file and its lock, another process may look whether that file is a leftover
    (`_remove_abandoned`): it has the lock for a moment, and takes the file away. So the maker
    tries again under another name. With many opens at once that happens several times in a
    row, and it says nothing of the folder: only a system that refuses the lock itself does."""
    refused, deadline = 0, time.monotonic() + _BEGIN_WAIT_S
    while refused < MAKE_TRIES and time.monotonic() < deadline:
        made = beside / f"{_NEW}{os.urandom(4).hex()}"
        try:
            if (lock := lock_or_say(_lock_of(made), denied_s=0)) is not None:
                return made, lock
        except NoLocks:
            refused += 1
        with contextlib.suppress(OSError):
            os.unlink(_lock_of(made))
    raise OSError(errno.ENOLCK, _NO_LOCKS)


def _lock_of(made: Path) -> Path:
    return made.with_name(made.name + _LOCK)


def _remove(made: Path, lock: IO[bytes]) -> None:
    """Delete the files a catalog was made in, and then the file of their `lock`, which the
    caller holds. If one can't go now (Windows: a virus scanner reads it), the lock's file
    stays too, for the next `_remove_abandoned`."""
    kept = False
    for suffix in _FILES:
        try:
            os.unlink(f"{made}{suffix}")
        except FileNotFoundError:
            pass
        except OSError:
            kept = True
    if kept:
        unlock(lock)
    else:
        drop(lock, _lock_of(made))


def _remove_abandoned(beside: Path) -> None:
    """Delete what each process that died while it made a catalog in `beside` left there. One
    still at work holds its lock, and keeps its files. It never raises, and never waits for
    a maker: what can't be deleted now is left for the next open."""
    with contextlib.suppress(OSError):
        for name in os.listdir(beside):
            if name.startswith(_NEW) and name.endswith(_LOCK):
                with contextlib.suppress(OSError):  # its maker is deleting it
                    if (lock := try_lock(beside / name, denied_s=0)) is not None:
                        _remove(beside / name.removesuffix(_LOCK), lock)


def _move_in(made: Path, place: Path) -> bool:
    """Move the catalog `made` to its `place`, unless another process's came first. False,
    with nothing moved, where a move can't promise to replace nothing (`move_new_file`).
    Windows refuses to move a file someone holds open, and a virus scanner reads each new one
    for a moment: it is tried again for a while. Any other refusal raises at once."""
    try:
        return while_held(lambda: move_new_file(made, place), for_s=DENIED_S)
    except FileExistsError:
        return True


def _typed(found: Sequence[sqlite3.Row], row: Callable[..., Any] | None) -> list[Any]:
    """The rows as dicts, or as `row(**columns)`. Their names are taken once: a `sqlite3.Row` looks
    for each value by its column's name, which a list of thousands feels."""
    names = found[0].keys() if found else []
    if getattr(row, "_fields", None) == tuple(names):  # a plain tuple takes them as they are
        return [row._make(one) for one in found]
    once = len(set(names)) == len(names)  # of two columns of one name the first is meant
    columns = (dict(zip(names, one, strict=True)) if once else dict(one) for one in found)
    return list(columns) if row is None else [row(**one) for one in columns]
