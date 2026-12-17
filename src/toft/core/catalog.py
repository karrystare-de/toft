"""Catalogs: a module's own SQLite file, migrated in numbered steps.

`PRAGMA user_version` counts the migrations applied. Each one runs in its own
`BEGIN IMMEDIATE`, which takes the write lock before the version is read again, so two
processes opening a new file never apply one twice.
"""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol, Self, overload

from toft.core.errors import ErrorCategory, HandlerError

BUSY_TIMEOUT_MS = 5000
# How hard each commit is flushed to disk (PRAGMA synchronous). FULL survives a power cut. The
# root conftest.py sets OFF: tests never need that, and the flushes were most of their time.
SYNCHRONOUS = "FULL"

type Row = dict[str, Any]

_DAMAGED = {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}


class CatalogPaths(Protocol):
    """Where a tenant keeps each module's catalog (`TenantContext` gives it)."""

    def catalog_path(self, module: str) -> Path: ...


def _primary(exc: sqlite3.Error) -> int:
    return (getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF


def _mapped(exc: sqlite3.Error, path: Path) -> HandlerError | None:
    """`CATALOG_BUSY` or `CATALOG_CORRUPT` for a lock or a damaged file, else None. The
    message names the file and never quotes SQLite's text, which a statement's values could
    reach."""
    if _primary(exc) == sqlite3.SQLITE_BUSY:
        return HandlerError(
            ErrorCategory.RESOURCE,
            "CATALOG_BUSY",
            f"{path.name} is still locked by another process after {BUSY_TIMEOUT_MS} ms",
            "Another toft process is writing to it: try again in a moment.",
        )
    if _primary(exc) in _DAMAGED:
        return HandlerError(
            ErrorCategory.RESOURCE,
            "CATALOG_CORRUPT",
            f"{path.name} is damaged: SQLite cannot read it",
            f"Move {path} aside, then restore it from a backup (toft backup restore NAME).",
        )
    return None


class Catalog:
    """One SQLite catalog file. A subclass sets `NAME` (its module) and `MIGRATIONS` (its
    tables); the base has none. The connection belongs to the thread that opened it."""

    NAME: str = ""
    MIGRATIONS: tuple[str, ...] = ()

    def __init__(self, path: Path, migrations: Sequence[str]) -> None:
        self.path = path
        self.migrations = tuple(migrations)
        self._con: sqlite3.Connection | None = None
        self._in_transaction = False

    @classmethod
    def for_tenant(cls, tenant: CatalogPaths) -> Self:
        """The subclass's catalog at the tenant's `catalogs/<NAME>.sqlite`."""
        if not cls.NAME:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "CATALOG_NAME_MISSING",
                f"{cls.__name__} has no NAME, so it has no file in a tenant",
                f'Set NAME on {cls.__name__} to its module\'s name, e.g. NAME = "runs".',
            )
        return cls(tenant.catalog_path(cls.NAME), cls.MIGRATIONS)

    def __enter__(self) -> Self:
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def open(self) -> None:
        """Create the file if needed (folder 0700, file 0600) and apply the migrations it
        lacks. Opening an open catalog does nothing."""
        self._connection()

    def close(self) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None

    def _connection(self) -> sqlite3.Connection:
        if self._con is not None:
            return self._con
        try:
            os.makedirs(self.path.parent, mode=0o700, exist_ok=True)
            if not self.path.exists():  # private before SQLite writes anything into it
                os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
            con = sqlite3.connect(self.path, autocommit=True)
        except (OSError, sqlite3.Error) as exc:
            raise self._open_error(exc) from exc
        try:
            con.row_factory = sqlite3.Row
            con.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            con.execute("PRAGMA foreign_keys = ON")
            _enable_wal(con)
            con.execute(f"PRAGMA synchronous = {SYNCHRONOUS}")
            while self._migrate_one(con):
                pass
        except sqlite3.Error as exc:
            con.close()
            raise self._open_error(exc) from exc
        except BaseException:
            con.close()
            raise
        self._con = con
        return con

    def _open_error(self, exc: OSError | sqlite3.Error) -> HandlerError:
        # Nothing is bound while a catalog opens, so SQLite's text is safe to quote here.
        mapped = _mapped(exc, self.path) if isinstance(exc, sqlite3.Error) else None
        reason = exc.strerror if isinstance(exc, OSError) else exc
        return mapped or HandlerError(
            ErrorCategory.RESOURCE,
            "CATALOG_UNAVAILABLE",
            f"cannot open {self.path.name}: {reason}",
            f"Check the disk has space and {self.path.parent} can be written to.",
        )

    def _migrate_one(self, con: sqlite3.Connection) -> bool:
        """Apply the next migration, if any. True when one was applied."""
        con.execute("BEGIN IMMEDIATE")
        try:
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version > len(self.migrations):
                raise HandlerError(
                    ErrorCategory.UNSUPPORTED,
                    "CATALOG_TOO_NEW",
                    f"{self.path.name} is at schema version {version}; "
                    f"this toft knows {len(self.migrations)}",
                    "A newer toft migrated it: upgrade toft to open it.",
                )
            if version == len(self.migrations):
                con.execute("COMMIT")
                return False
            try:
                # executescript adds no COMMIT in autocommit mode, so the migration and its
                # version stay inside this transaction.
                con.executescript(
                    f"{self.migrations[version]};\nPRAGMA user_version = {version + 1};"
                )
            except sqlite3.Error as exc:
                if _is_resource(exc):  # not the migration's fault: open() maps it
                    raise
                # A migration is code: it binds nothing, so SQLite's text is safe to quote.
                raise HandlerError(
                    ErrorCategory.INTERNAL,
                    "CATALOG_MIGRATION_FAILED",
                    f"{self.path.name} migration {version + 1} failed: {exc}",
                    "This is a bug in toft or a plugin: report it with this message.",
                ) from exc
            con.execute("COMMIT")
            return True
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise

    @contextmanager
    def _errors(self) -> Iterator[None]:
        """Turn a lock or a damaged file into its `HandlerError`; let the rest through."""
        try:
            yield
        except sqlite3.Error as exc:
            mapped = _mapped(exc, self.path)
            if mapped is None:
                raise
            raise mapped from exc

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Run the block as one transaction: all its writes are committed, or none when it
        raises. Transactions do not nest."""
        con = self._connection()
        if self._in_transaction:
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "NESTED_TRANSACTION",
                "a catalog transaction cannot start inside another",
                "Do the work inside the transaction that is already open.",
            )
        with self._errors():
            con.execute("BEGIN IMMEDIATE")
        self._in_transaction = True
        try:
            yield
            with self._errors():
                con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            self._in_transaction = False

    def _fetch(self, sql: str, args: Sequence[Any]) -> list[sqlite3.Row]:
        with self._errors():
            return self._connection().execute(sql, tuple(args)).fetchall()

    @overload
    def query(self, sql: str, args: Sequence[Any] = (), *, row: None = None) -> list[Row]: ...
    @overload
    def query[T](self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., T]) -> list[T]: ...
    def query(
        self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., Any] | None = None
    ) -> list[Any]:
        """Every row the statement gives, as dicts, or built as `row(**columns)` when a row
        type (a dataclass, a `NamedTuple`, a `Config`) is given."""
        return [_typed(r, row) for r in self._fetch(sql, args)]

    @overload
    def one(self, sql: str, args: Sequence[Any] = (), *, row: None = None) -> Row | None: ...
    @overload
    def one[T](self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., T]) -> T | None: ...
    def one(
        self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., Any] | None = None
    ) -> Any:
        """The first row the statement gives, typed as `query` types it, or None."""
        with self._errors():
            cursor = self._connection().execute(sql, tuple(args))
            try:
                found = cursor.fetchone()
            finally:
                cursor.close()  # an unfinished read would hold its snapshot open
        return None if found is None else _typed(found, row)

    @overload
    def execute(self, sql: str, args: Sequence[Any] = (), *, row: None = None) -> list[Row]: ...
    @overload
    def execute[T](
        self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., T]
    ) -> list[T]: ...
    def execute(
        self, sql: str, args: Sequence[Any] = (), *, row: Callable[..., Any] | None = None
    ) -> list[Any]:
        """Run one statement that changes the catalog, and give the rows its `RETURNING`
        clause gives, typed as `query` types them (none without one). Outside `transaction()`
        the statement is a transaction of its own."""
        return [_typed(r, row) for r in self._fetch(sql, args)]


def _typed(found: sqlite3.Row, row: Callable[..., Any] | None) -> Any:
    columns = dict(found)
    return columns if row is None else row(**columns)


def _is_resource(exc: sqlite3.Error) -> bool:
    """A lock, a damaged file, a full disk or a read-only file: SQLite reports these as other
    codes than a plain `SQLITE_ERROR` (bad SQL) or a broken constraint."""
    if _primary(exc) == sqlite3.SQLITE_BUSY or _primary(exc) in _DAMAGED:
        return True
    return isinstance(exc, sqlite3.OperationalError) and _primary(exc) != sqlite3.SQLITE_ERROR


def _enable_wal(con: sqlite3.Connection) -> None:
    # Switching a new file to WAL fails at once with SQLITE_BUSY while another connection
    # holds it (the busy timeout does not apply); the mode persists, so retry until it sticks.
    deadline = time.monotonic() + BUSY_TIMEOUT_MS / 1000
    while True:
        try:
            con.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as exc:
            if _primary(exc) != sqlite3.SQLITE_BUSY or time.monotonic() > deadline:
                raise
            time.sleep(0.01)
