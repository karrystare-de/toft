"""The `sqlite` engine: Python's own sqlite3 on an SQLite profile's database file.

The file comes as an outside path (`db.sqlite`'s `database`) and is someone else's, so it is
read and nothing beside it is made or changed: it is opened through its read form, read-only
and immutable (`mode=ro&immutable=1`, then `query_only`), and an authorizer on the connection
refuses every statement but a read, so no SQL run on it can turn either off, ATTACH another
file or change a setting. SQLite then makes no -wal or -shm
file and takes no lock, at a cost: it reads the file alone, so writes another program still
holds in a -wal or -journal file beside it are not read (DB_WRITES_NOT_READ says so), and a
file that changes during the read is refused (DB_CHANGED), as its pages could mix old and
new. A file has one schema, `main`; DDL is the SQL SQLite keeps for each object. Ported from
debox (dc3289409f21, src/debox/modules/database/types/sqlite/: adapter.py, catalog.py).
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
import stat
from collections.abc import Iterator
from pathlib import Path

from toft.contracts import Issue
from toft.core.catalog import read_only_uri
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import OutsidePath
from toft.core.shell import word
from toft_db.engines import Access, Column, DbObject
from toft_db.errors import Refusal, refused

SCHEMA = "main"
_LISTED = ("table", "view", "trigger")
_WITH_COLUMNS = ("table", "view")
# where SQLite keeps writes beside a file until it copies them in: WAL mode, rollback mode
_BESIDE = ("-wal", "-journal")
# what SQL on the connection may do (`_refuse_changes`): read, and nothing else
_READS = frozenset(
    {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,  # load_extension stays refused: extensions are never enabled
        sqlite3.SQLITE_RECURSIVE,
        sqlite3.SQLITE_TRANSACTION,
        sqlite3.SQLITE_SAVEPOINT,
    }
)
# pragmas that only read: these take an object's name; _READ_SETTINGS are read bare only
_READ_PRAGMAS = frozenset(
    {"table_info", "table_xinfo", "table_list", "index_list", "index_info", "index_xinfo"}
    | {"foreign_key_list"}
)
_READ_SETTINGS = frozenset(
    {"database_list", "collation_list", "encoding", "page_size", "page_count"}
    | {"freelist_count", "user_version", "application_id", "schema_version", "data_version"}
    | {"query_only"}
)


@contextlib.contextmanager
def opened(database: OutsidePath, profile: str) -> Iterator[SqliteDatabase]:
    """Open profile `profile`'s database file read-only and immutable; it closes however the
    block ends. A file changed by the time the block is done is DB_CHANGED, whatever the
    block made of it: a page read mid-write can look damaged, or hide an object."""
    path = database.os_path_to_read()
    before = _stamp(path)
    try:
        conn = sqlite3.connect(read_only_uri(path, immutable=True), uri=True)
    except sqlite3.Error as exc:
        raise _refused(profile, exc) from None
    try:
        conn.execute("PRAGMA query_only = ON")
        conn.set_authorizer(_refuse_changes)  # a plain PRAGMA turns query_only off
        yield SqliteDatabase(conn)
    except (sqlite3.Error, HandlerError) as exc:
        if _stamp(path) != before:
            raise _changed(profile) from None
        if isinstance(exc, HandlerError):
            raise
        raise _refused(profile, exc) from None
    finally:
        conn.close()
    if _stamp(path) != before:
        raise _changed(profile)


def writes_not_read(database: OutsidePath, profile: str) -> Issue | None:
    """DB_WRITES_NOT_READ when a -wal or -journal file beside the file holds anything: the
    writes of a program that has it open, which a read of the file alone does not see."""
    path = database.os_path_to_read()
    if not any(_size(path.with_name(f"{path.name}{suffix}")) for suffix in _BESIDE):
        return None
    return Issue(
        "DB_WRITES_NOT_READ",
        f"another program has the database file of profile {profile!r} open, and writes it "
        "has not yet copied into the file (kept in its -wal or -journal file) are not read",
        "Run it again once that program has closed the file, or has copied its writes in "
        "(PRAGMA wal_checkpoint in WAL mode).",
    )


def _refuse_changes(
    action: int, arg1: str | None, arg2: str | None, _db: str | None, _trigger: str | None
) -> int:
    """SQLite's authorizer for the connection: it allows reading and nothing else, so no SQL
    run on it changes the file or reaches another (ATTACH, which VACUUM INTO is too), turns
    query_only off or changes a setting. An action not named here is refused."""
    if action == sqlite3.SQLITE_PRAGMA:
        reads = arg1 in _READ_PRAGMAS or (arg1 in _READ_SETTINGS and arg2 is None)
        return sqlite3.SQLITE_OK if reads else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK if action in _READS else sqlite3.SQLITE_DENY


def _changed(profile: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "DB_CHANGED",
        f"the database file of profile {profile!r} changed while it was read, so what was "
        "read may mix old and new",
        "Run it again once the program writing it is done.",
    )


def _stamp(path: Path) -> tuple[int, int, int, int] | None:
    """The file's identity, size and last change: another write changes one of them."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_dev, found.st_ino, found.st_size, found.st_mtime_ns


def _size(path: Path) -> int:
    """The size of SQLite's own file `path` beside the database; 0 when there is none. Its
    entry alone is read, never where a link there leads: SQLite makes no link."""
    try:
        found = os.lstat(path)
    except OSError:
        return 0
    return found.st_size if stat.S_ISREG(found.st_mode) else 0


class SqliteDatabase:
    """An open SQLite file, as the db operations ask of it."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @property
    def connection(self) -> sqlite3.Connection:
        """The open connection, which refuses every change itself (`_refuse_changes`): a
        caller's SQL runs on it."""
        return self._conn

    def access(self) -> Access:
        # the one trivial call reads the file's header: a file that is no database fails here
        self._conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        (version,) = self._conn.execute("SELECT sqlite_version()").fetchone()
        return Access(f"SQLite {version}", None, SCHEMA, ("read",))

    def fold(self, name: str) -> str:
        return name  # SQLite matches names in any case: `show` falls back to that

    def default_schema(self) -> str:
        return SCHEMA

    def schemas(self) -> list[str]:
        return [SCHEMA]

    def objects(self, schema: str | None) -> list[DbObject]:
        if schema is not None and schema.casefold() != SCHEMA:  # any case, as SQLite reads it
            return []
        listed = ", ".join(f"'{t}'" for t in _LISTED)
        rows = self._conn.execute(
            f"SELECT name, type FROM sqlite_master WHERE type IN ({listed}) "
            "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name, type"
        ).fetchall()
        return [DbObject(SCHEMA, name, kind) for name, kind in rows]

    def columns(self, obj: DbObject) -> list[Column]:
        if obj.type not in _WITH_COLUMNS:
            return []
        rows = self._conn.execute(f"PRAGMA main.table_xinfo({_quoted(obj.name)})").fetchall()
        return [
            Column(cid + 1, name, declared or "", not notnull and not pk, default)
            for cid, name, declared, notnull, default, pk, hidden in rows
            if hidden != 1  # a virtual table's hidden column
        ]

    def ddl(self, obj: DbObject) -> str:
        (own,) = self._conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = ? AND type = ?", (obj.name, obj.type)
        ).fetchone()
        texts = [own]
        if obj.type == "table":  # its indexes and triggers come with it
            texts += [
                sql
                for (sql,) in self._conn.execute(
                    "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN "
                    "('index', 'trigger') AND sql IS NOT NULL ORDER BY type, name",
                    (obj.name,),
                )
            ]
        return "".join(f"{text.rstrip().rstrip(';')};\n" for text in texts if text)


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _refused(profile: str, exc: sqlite3.Error) -> HandlerError:
    # only sqlite3's words are read, to tell the failure; its message goes no further
    text = str(exc).lower()
    if "not a database" in text or "malformed" in text:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NOT_A_DATABASE",
            f"the file of profile {profile!r} is not an SQLite database, or is damaged",
            f"Point the profile at an SQLite file: toft vault edit {word(profile)} --settings "
            "path=FILE",
        )
    if "unable to open" in text:
        return HandlerError(
            ErrorCategory.RESOURCE,
            "DB_NOT_OPENED",
            f"the database file of profile {profile!r} could not be opened",
            "Check that this account may read the file and its folder.",
        )
    return refused(Refusal.OTHER, profile, type(exc).__name__, "the call failed")
