"""The `sqlite` engine: Python's own sqlite3 on an SQLite profile's database file.

The file comes as an outside path (`db.sqlite`'s `database`) and is someone else's, so it is
read and nothing beside it is made or changed: it is opened through its read form, read-only
and immutable (`mode=ro&immutable=1`, then `query_only`), and an authorizer on the connection
refuses every statement but a read, so no SQL run on it can turn either off, ATTACH another
file or change a setting. SQLite then makes no -wal or -shm
file and takes no lock, at a cost: it reads the file alone, so writes another program still
holds in a -wal or -journal file beside it are not read (DB_WRITES_NOT_READ says so), and a
file that changes during the read is refused (DB_CHANGED), as its pages could mix old and
new. A file has one schema, `main`; DDL is the SQL SQLite keeps for each object.

A query's rows (`SqliteRows`) are typed by what the rows hold, as SQLite keeps any value in
any column: the query is read once first for each column's storage classes, so it runs
twice. Integers are int64, integers and reals float64, text text, blobs bytes; a column of
mixed classes is read as text (SQLITE_MIXED_TYPES).

A text SQLite cannot read is told by its line and its word. Python's sqlite3 gives no place
(SQLite's own sqlite3_error_offset is not in it), so `_place` finds it: SQLite is asked about the
text cut short after each word, or about the name that its message says is wrong.

Ported from debox (dc3289409f21,
src/debox/modules/database/types/sqlite/: adapter.py, catalog.py, extract.py).
"""

from __future__ import annotations

import contextlib
import os
import re
import sqlite3
import stat
from bisect import bisect_left
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.catalog import read_only_uri
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import unbroken
from toft.core.scoped_paths import OutsidePath
from toft.core.shell import word
from toft.core.sql_text import (
    MISPLACED,
    NO_COLUMN,
    NO_FUNCTION,
    NO_TABLE,
    NOT_READ,
    OTHER_VALUES,
    SQLITE,
    TOO_SHORT,
    TWO_COLUMNS,
    Fault,
    UnendedSql,
    column_at,
    sql_tokens,
    wheres_of,
)
from toft_db import rows as arrow
from toft_db.engines import Access, DbObject, TableColumn, fetch_size
from toft_db.errors import Refusal, refused, wrong_sql

if TYPE_CHECKING:
    import pyarrow as pa

SCHEMA = "main"
_LISTED = ("table", "view", "trigger")
_WITH_COLUMNS = ("table", "view")
# where SQLite keeps writes beside a file until it copies them in: WAL mode, rollback mode
_BESIDE = ("-wal", "-journal")
# what is wrong with a caller's SQL, by the words SQLite has for it; `name` is the wrong one
_FAULTS: tuple[tuple[re.Pattern[str], Fault], ...] = tuple(
    (re.compile(words, re.DOTALL), fault)
    for words, fault in (
        (r'no such column: "?(?P<name>[^" ]+)"?(?: - should this be .*)?', NO_COLUMN),
        (r"no such table: (?P<name>.+)", NO_TABLE),
        (r"no such function: (?P<name>.+)", NO_FUNCTION),
        (r"ambiguous column name: (?P<name>.+)", TWO_COLUMNS),
        (r"misuse of aggregate(?: function|:) (?P<name>.+)\(\)", MISPLACED),
        (r"wrong number of arguments to function (?P<name>.+)\(\)", OTHER_VALUES),
        (r"incomplete input", TOO_SHORT),
        (r"near .+: syntax error|unrecognized token: .+", NOT_READ),
    )
)
_FUNCTIONS = (NO_FUNCTION, MISPLACED, OTHER_VALUES)  # a `(` follows the name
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


FETCH_ROWS = 10_000  # rows read at a time: SQLite has no arraysize to set


@contextlib.contextmanager
def opened(database: OutsidePath, profile: str) -> Iterator[SqliteDatabase]:
    """Open profile `profile`'s database file read-only and immutable; it closes however the
    block ends. A file changed by the time the block is done is DB_CHANGED, whatever the
    block made of it: a page read mid-write can look damaged, or hide an object."""
    watch = _Watch(database, profile)
    conn = _connect(database, profile)
    try:
        yield SqliteDatabase(conn)
    except (sqlite3.Error, HandlerError) as exc:
        raise watch.failed(exc) from None
    finally:
        conn.close()
    watch.check()


class _Watch:
    """Profile `profile`'s database file, stamped (`_stamp`) when a read of it starts: a
    failure or the read's end that finds it changed is DB_CHANGED, as what was read may mix
    old and new pages. `opened` and `SqliteRows` share it."""

    def __init__(self, database: OutsidePath, profile: str) -> None:
        self.path = database.os_path_to_read()
        self.profile = profile
        self._before = _stamp(self.path)

    def check(self) -> None:
        """DB_CHANGED when the file changed since the read started."""
        if _stamp(self.path) != self._before:
            raise _changed(self.profile)

    def failed(self, exc: sqlite3.Error | HandlerError) -> HandlerError:
        """What a read's failure is: DB_CHANGED when the file changed, else the error
        itself, or SQLite's turned into the call's (`_refused`)."""
        if _stamp(self.path) != self._before:
            return _changed(self.profile)
        return exc if isinstance(exc, HandlerError) else _refused(self.profile, exc)


class _Whole(sqlite3.Connection):
    """A connection where a Ctrl-C waits until a statement is begun. As it begins, SQLite asks the
    authorizer (`_refuse_changes`), drops what is raised there, and would say that the SQL asks
    for more than a read."""

    execute = unbroken(sqlite3.Connection.execute)


def _connect(
    database: OutsidePath, profile: str, *, any_thread: bool = False
) -> sqlite3.Connection:
    """The file, open read-only and immutable, with the authorizer that refuses changes.
    `any_thread`: the connection may be used from another thread than this one (one at a
    time), as a lake write reads a fetch's rows on a thread of its own."""
    try:
        conn = sqlite3.connect(
            read_only_uri(database.os_path_to_read(), immutable=True),
            uri=True,
            check_same_thread=not any_thread,
            factory=_Whole,
        )
    except sqlite3.Error as exc:
        raise _refused(profile, exc) from None
    try:
        conn.execute("PRAGMA query_only = ON")
        conn.set_authorizer(_refuse_changes)  # a plain PRAGMA turns query_only off
    except sqlite3.Error as exc:
        conn.close()
        raise _refused(profile, exc) from None
    return conn


class SqliteRows:
    """The rows of a caller's query on profile `profile`'s file, open until `close()`, which
    whoever holds it must call (it is a context manager): `db.sqlite`'s value for `fetch`,
    which its caller owns. Making it opens the file and reads the query's column names (a
    file that is no database, or SQL that does not parse, fails then); `batches()` types
    the columns and reads the rows. A read to its end that finds the file changed is
    DB_CHANGED. Closing it early interrupts the query; closing twice does nothing."""

    def __init__(
        self, database: OutsidePath, profile: str, sql: str, binds: Mapping[str, Any]
    ) -> None:
        self._watch = _Watch(database, profile)
        self._binds = dict(binds)
        self._sql = sql.rstrip().rstrip(";")
        self._conn: sqlite3.Connection | None = _connect(database, profile, any_thread=True)
        try:
            self._names = self._named()
        except sqlite3.Error as exc:
            wrong = _wrong_sql(self._conn, profile, exc, self._sql)
            self.close()
            raise self._watch.failed(wrong or exc) from None
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> SqliteRows:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def batches(self, warnings: list[Issue], first: int | None = None) -> Iterator[pa.RecordBatch]:
        """The columns as a batch of no rows, then the rows, FETCH_ROWS at a time (no more than
        `first`). Each column's type comes from the storage classes of the rows the
        call reads first (`first`; every row when None), read before the rows are; a column
        of mixed classes is text (SQLITE_MIXED_TYPES, added to `warnings`)."""
        assert self._conn is not None, "batches() after close()"
        done = False
        try:
            select, columns = self._typed(first, warnings)
            yield arrow.columns_batch(columns)
            cur, size = self._conn.execute(select, self._binds), fetch_size(FETCH_ROWS, first)
            while fetched := cur.fetchmany(size):
                yield arrow.batch_of(fetched, columns)
            done = True
        except sqlite3.Error as exc:
            raise self._watch.failed(exc) from None
        finally:
            if not done and self._conn is not None:
                self._conn.interrupt()  # an early close: stop the query where it is
        self._watch.check()

    def close(self) -> None:
        if self._conn is not None:
            conn, self._conn = self._conn, None
            conn.close()

    def _named(self) -> list[str]:
        """The query's column names as it gives them: read from a subquery, SQLite renames
        a second `id` to `id:1`, so a duplicate would pass unseen (DUPLICATE_COLUMNS)."""
        import pyarrow as pa

        assert self._conn is not None
        described = self._conn.execute(self._sql, self._binds)
        names = [d[0] for d in described.description or ()]
        described.close()
        arrow.schema_of([arrow.ResultColumn(n, pa.null()) for n in names])
        return names

    def _typed(
        self, first: int | None, warnings: list[Issue]
    ) -> tuple[str, list[arrow.ResultColumn]]:
        """The SELECT that reads the query's rows, and its columns, typed from the storage
        classes of its first `first` rows (every row when None)."""
        import pyarrow as pa

        assert self._conn is not None
        source = f"(\n{self._sql}\n)"  # a line of its own: a comment on its last line ends there
        scanned = source if first is None else f"(SELECT * FROM {source} LIMIT {int(first)})"
        names = self._names
        probe = ", ".join(f"group_concat(DISTINCT typeof({_quoted(n)}))" for n in names)
        seen = self._conn.execute(f"SELECT {probe} FROM {scanned}", self._binds).fetchone()
        select, columns = [], []
        for name, classes in zip(names, seen or [None] * len(names), strict=True):
            kinds = set((classes or "").split(",")) - {"", "null"}
            kind, as_text = _kind(pa, kinds)
            if kind is None:
                kind, as_text = pa.large_string(), True
                warnings.append(_mixed(name, kinds))
            q = _quoted(name)
            select.append(f"CAST({q} AS TEXT) AS {q}" if as_text else q)
            columns.append(arrow.ResultColumn(name, kind, float if kind == pa.float64() else None))
        return f"SELECT {', '.join(select)} FROM {source}", columns


def _kind(pa: Any, kinds: set[str]) -> tuple[Any, bool]:
    """(Arrow type, read as text) for a column's storage classes; (None, True) for a mix."""
    if not kinds:
        return pa.large_string(), True
    if kinds == {"integer"}:
        return pa.int64(), False
    if kinds <= {"integer", "real"}:
        return pa.float64(), False
    if kinds == {"text"}:
        return pa.large_string(), False
    if kinds == {"blob"}:
        return pa.large_binary(), False
    return None, True


def _mixed(name: str, kinds: set[str]) -> Issue:
    return Issue(
        "SQLITE_MIXED_TYPES",
        f"{name}: holds {', '.join(sorted(kinds))} values, so it is read as text",
        f"Cast it in the query to the type you want, e.g. CAST({name} AS REAL).",
    )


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

    def columns(self, obj: DbObject) -> list[TableColumn]:
        if obj.type not in _WITH_COLUMNS:
            return []
        rows = self._conn.execute(f"PRAGMA main.table_xinfo({_quoted(obj.name)})").fetchall()
        return [
            TableColumn(cid + 1, name, declared or "", not notnull and not pk, default)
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


def _wrong_sql(
    conn: sqlite3.Connection, profile: str, exc: sqlite3.Error, sql: str
) -> HandlerError | None:
    """What is wrong with the caller's `sql`, when `exc` says so in words toft knows. Only they
    are read, and the name in them, to look for in `sql`: the message goes no further."""
    said = str(exc)
    for words, fault in _FAULTS:
        if found := words.fullmatch(said):
            at = _place(conn, sql, fault, found.groupdict().get("name"))
            return wrong_sql(sql, SQLITE, profile, fault, at)
    return None


def _place(conn: sqlite3.Connection, sql: str, fault: Fault, name: str | None) -> int | None:
    """The letter of `sql`, from 0, that `fault` is about; None when that is not sure."""
    if fault is TOO_SHORT:
        return len(sql)
    if name is None:
        return _unread(conn, sql)
    if fault in (NO_COLUMN, TWO_COLUMNS):
        said = _said(conn, sql)
        return column_at(sql, SQLITE, name, lambda text: _said(conn, text) == said)
    wheres = wheres_of(sql, SQLITE, name, "function" if fault in _FUNCTIONS else "any")
    # a table or a function that is missing is so wherever it stands; not so what is misused
    sure = wheres and (fault in (NO_TABLE, NO_FUNCTION) or len(wheres) == 1)
    return wheres[0][0] if sure else None


def _unread(conn: sqlite3.Connection, sql: str) -> int | None:
    """Where SQLite stops reading `sql`: it reads from left to right, so the text up to there is
    only too short, and with one word more it is refused."""
    starts, ends = [], []  # of each word or sign
    joined = False
    with contextlib.suppress(UnendedSql):  # it ends where a quote starts that never ends
        for part in sql_tokens(sql, SQLITE):
            if part.kind == "comment":
                continue
            if joined:
                ends[-1] = part.end
            else:
                starts.append(part.start)
                ends.append(part.end)
            joined = part.kind == "other" and part.text in _HALF

    def refused(end: int) -> bool:
        return _fault_of(_said(conn, sql[:end])) is NOT_READ

    first = bisect_left(ends, True, key=refused)
    if first < len(starts):
        return starts[first]
    rest = sql[ends[-1] :] if ends else sql  # what comes after the last whole word
    return len(sql) - len(rest.lstrip()) if rest.strip() else None


_HALF = frozenset("!:@$")  # a sign that says nothing alone: `!=`, `:region`


def _fault_of(said: str) -> Fault | None:
    return next((fault for words, fault in _FAULTS if words.fullmatch(said)), None)


def _said(conn: sqlite3.Connection, sql: str) -> str:
    """What SQLite says of `sql` as it reads it, "" when it can: EXPLAIN runs nothing of it."""
    try:
        conn.execute(f"EXPLAIN {sql}").close()
    except sqlite3.OperationalError as exc:
        return str(exc)
    except sqlite3.Error:  # it could, and has binds that no value is given for here
        pass
    return ""


def _refused(profile: str, exc: sqlite3.Error) -> HandlerError:
    # only sqlite3's words are read, to tell the failure; its message goes no further
    text = str(exc).lower()
    if "not authorized" in text:  # the authorizer refused it
        return refused(Refusal.READ_ONLY, profile, None, "it asked for more than a read")
    if "one statement at a time" in text:
        return refused(Refusal.READ_ONLY, profile, None, "it holds more than one statement")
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
