"""What every DuckDB caller shares: one SELECT only, errors safe to keep, the sandbox, a query
that Ctrl-C stops (`Stoppable`), and quoting (`ident` for a name, `literal` for text).

The `sql` rule (`toft.core.rules`), dataset's DuckDB and the pipeline's steps use it. Core
imports no driver: `sandboxed` is given the driver's `connect`, `single_select` takes the
caller's connection through `Statements`, `sql_error` judges an exception by its class name,
and `sandbox_statements` is text.
"""

from __future__ import annotations

import contextlib
import json
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from pathlib import Path
from queue import SimpleQueue
from typing import Any, Protocol

from toft.core.errors import ErrorCategory, HandlerError

READ_ONLY_SQL = "READ_ONLY_SQL"
SQL_ERROR = "SQL_ERROR"
SQL_SANDBOX_REFUSED = "SQL_SANDBOX_REFUSED"
# errors about the SQL text and the schema, never about row values: their message is kept
SQL_TEXT_ERRORS = frozenset({"ParserException", "BinderException", "CatalogException"})
SANDBOX_ERROR = "PermissionException"  # DuckDB's, when the sandbox refuses an access
_LOOK_S = 0.05  # how often a call that waits for a query looks for Ctrl-C
_STOP_S = 10.0  # the longest wait for a query that was asked to stop
SPILL_FOLDER = "duckdb"  # under the caller's temp folder: DuckDB's spill files
# DuckDB's error kinds that hold no value themselves. A failure while a result streams
# reaches the caller as Arrow's plain OSError whose text starts "<kind> Error: ..."; only a
# kind on this list is kept, and nothing after it.
STREAM_ERROR_KINDS = ("Conversion", "Invalid Input", "Out of Range", "Out of Memory", "IO")
_STREAM_KIND = re.compile("(" + "|".join(map(re.escape, STREAM_ERROR_KINDS)) + ") Error:")

_JSON_PATH = re.compile(r"(JSON path error)\b.*", re.DOTALL)

_ONE_SELECT = (
    "Pass exactly one SELECT statement (a WITH ... SELECT is one): no ;-joined statements, "
    "and nothing that changes, sets, loads or attaches anything."
)
# DuckDB parses a PIVOT whose values it must find first as several statements (MULTI)
_LIST_THE_VALUES = (
    "A PIVOT without IN (...) runs as more than one statement: list its values, as in "
    "PIVOT sales.orders ON status IN ('open', 'paid') USING count(*). "
)


class StatementType(Protocol):
    @property
    def name(self) -> str: ...


class Statement(Protocol):
    @property
    def type(self) -> StatementType: ...


class Cursor(Protocol):
    @property
    def description(self) -> Sequence[Sequence[Any]]: ...

    def fetchall(self) -> Sequence[Sequence[Any]]: ...

    def fetchone(self) -> Sequence[Any] | None: ...


class Statements(Protocol):
    """What `single_select` needs of a connection: a DuckDB connection has it."""

    def extract_statements(self, sql: str, /) -> Sequence[Statement]: ...

    def execute(
        self, sql: str, parameters: Sequence[Any] | Mapping[str, Any] = (), /
    ) -> Cursor: ...


class Opened(Protocol):
    """What `sandboxed` needs of a new connection."""

    def execute(self, sql: str, /) -> Any: ...

    def close(self) -> None: ...


class Running(Statements, Protocol):
    """What `Stoppable` needs of a connection: a DuckDB connection has it."""

    def register(self, view_name: str, python_object: Any, /) -> Any: ...

    def interrupt(self) -> None: ...

    def close(self) -> None: ...


# the parts DuckDB builds a SELECT of; any other (INSERT_QUERY_NODE, ...) is a WITH that
# changes data, which parses as a SELECT all the same
_SELECT_PARTS = frozenset({"SELECT_NODE", "SET_OPERATION_NODE", "RECURSIVE_CTE_NODE", "CTE_NODE"})
_CHANGES_NOTHING = (
    "A WITH ... AS (INSERT, UPDATE or DELETE ... RETURNING) changes data: write each WITH as a "
    "SELECT. "
)


def single_select(con: Statements, sql: str, *, code: str = READ_ONLY_SQL) -> None:
    """Refuse anything but exactly one SELECT, with `code` (the caller's: READ_ONLY_SQL for
    a fetch, INVALID_RULES for a rule). Blank SQL is refused before it is parsed; a parse
    error comes back through `sql_error`, but an AttributeError or TypeError (a connection
    without extract_statements, or one called wrongly) is the caller's bug and propagates.
    Messages name statement types, never the SQL."""
    if not sql.strip():
        raise HandlerError(ErrorCategory.INVALID_INPUT, code, "the SQL is empty", _ONE_SELECT)
    try:
        statements = con.extract_statements(sql)
    except (AttributeError, TypeError):  # the caller's bug, not the SQL's: let it show
        raise
    except Exception as exc:  # the driver's boundary: core cannot name its classes
        raise sql_error(exc) from None
    types = [s.type.name for s in statements]
    if types == ["SELECT"]:
        _refuse_changes(con, sql, code)
        return
    if not types:
        why = "the SQL holds no statement"
    elif len(types) == 1:
        article = "an" if types[0][:1] in "AEIOU" else "a"
        why = f"{article} {types[0]} statement cannot run here: only one SELECT may"
    else:
        why = f"the SQL holds {len(types)} statements ({', '.join(types)}): only one SELECT may run"
    hint = (_LIST_THE_VALUES if "MULTI" in types else "") + _ONE_SELECT
    raise HandlerError(ErrorCategory.INVALID_INPUT, code, why, hint)


def _refuse_changes(con: Statements, sql: str, code: str) -> None:
    """Refuse a SELECT that holds a part no SELECT is made of (a WITH whose body inserts,
    updates or deletes), from the query as DuckDB serializes it; and one DuckDB cannot
    serialize, as nothing then shows it changes nothing."""
    try:
        # read to its end: DuckDB 2 refuses other work on a connection whose last result is
        # not, and the caller's query runs on it next (a fetch's, unwrapped)
        rows = con.execute("SELECT json_serialize_sql(?)", [sql]).fetchall()
    except (AttributeError, TypeError):  # the caller's bug, not the SQL's: let it show
        raise
    except Exception as exc:  # the driver's boundary: core cannot name its classes
        raise sql_error(exc) from None
    tree = json.loads(rows[0][0]) if rows else {"error": True}
    if tree.get("error", True):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            code,
            "the SQL could not be read as one SELECT",
            _ONE_SELECT,
        )
    changes = sorted({p for p in _parts(tree) if p not in _SELECT_PARTS})
    if changes:
        word = changes[0].removesuffix("_NODE").removesuffix("_QUERY")
        article = "an" if word[:1] in "AEIOU" else "a"
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            code,
            f"a WITH that holds {article} {word} cannot run here: only one SELECT may",
            _CHANGES_NOTHING + _ONE_SELECT,
        )


def _parts(tree: Any) -> Iterator[str]:
    """Every query part's kind (`SELECT_NODE`, `INSERT_QUERY_NODE`, ...) anywhere in the
    serialized query: a subquery's and a CTE's too."""
    if isinstance(tree, dict):
        kind = tree.get("type")
        if isinstance(kind, str) and kind.endswith("_NODE"):
            yield kind
        for value in tree.values():
            yield from _parts(value)
    elif isinstance(tree, list):
        for value in tree:
            yield from _parts(value)


def sql_error(exc: BaseException) -> HandlerError:
    """A DuckDB error as a HandlerError that is safe to keep in run history. Errors about the
    SQL text and the schema keep DuckDB's words (without the query excerpt); the sandbox's
    refusal is SQL_SANDBOX_REFUSED; any other error names its type only, because DuckDB puts
    row values in conversion, constraint and range errors. A failure while a result streams
    comes as Arrow's OSError: it names DuckDB's kind instead, when that is on the allowlist."""
    kind = type(exc).__name__
    if kind in SQL_TEXT_ERRORS:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            SQL_ERROR,
            without_literals(_words(str(exc))) or kind,
            "Fix the query and run it again: the message says what DuckDB could not read.",
        )
    if kind == SANDBOX_ERROR:
        return HandlerError(
            ErrorCategory.PERMISSION,
            SQL_SANDBOX_REFUSED,
            "the query reached outside what it may read, and the SQL sandbox refused it",
            "Query the lake tables only: they are the only thing a query can read. No files "
            "(read_csv, read_text, COPY), no extensions and no attached databases.",
        )
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        SQL_ERROR,
        f"the query failed ({_stream_kind(exc) or kind}); DuckDB's message is not kept, as it "
        "can hold row values",
        "Compare the query's casts, conversions and functions with the columns' types, and "
        "narrow it to the rows that fail. If DuckDB ran out of memory or disk, read fewer "
        "rows or columns, or free disk space for the call's temp folder.",
    )


def sandboxed[C: Opened](
    connect: Callable[[], C],
    temp: Path,
    allowed: Sequence[Path] = (),
    files: Sequence[Path] = (),
) -> C:
    """A new connection from `connect` (the driver's, for a database in memory), locked in by
    `sandbox_statements` before anything else runs on it; closed again if a SET fails. The
    caller closes it. Every DuckDB of toft's is opened here, so all have the same lock."""
    con = connect()
    try:
        for statement in sandbox_statements(allowed, temp, files):
            con.execute(statement)
    except BaseException:
        con.close()
        raise
    return con


def sandbox_statements(
    allowed: Sequence[Path], temp: Path, files: Sequence[Path] = ()
) -> list[str]:
    """The SETs that lock a new DuckDB connection in: UTC timestamps, no extension installed
    or loaded on its own, spill files, secrets and `~` under `temp` (never the user's own
    folders), the files in the folders `allowed` and `files` themselves, and no other file,
    extension or database. Run them in
    order, before anything else. Turning external access off locks only the folders and
    itself; the last SET, `lock_configuration`, makes DuckDB refuse to change any setting
    after it, so a later statement cannot undo these."""
    folders = ", ".join(_quoted(p) for p in allowed)
    return [
        "SET TimeZone = 'UTC'",  # else timestamps come back in the machine's local time
        "SET autoinstall_known_extensions = false",
        "SET autoload_known_extensions = false",
        f"SET temp_directory = {_quoted(temp / SPILL_FOLDER)}",  # else <cwd>/.tmp, allowed too
        # else the user's own folders, which a query could read in a setting: DuckDB keeps
        # secrets in ~/.duckdb/stored_secrets and reads `~` in a path as the user's home
        f"SET secret_directory = {_quoted(temp / SPILL_FOLDER / 'secrets')}",
        f"SET home_directory = {_quoted(temp / SPILL_FOLDER)}",
        f"SET allowed_directories = [{folders}]",
        f"SET allowed_paths = [{', '.join(_quoted(p) for p in files)}]",
        "SET enable_external_access = false",
        "SET lock_configuration = true",
    ]


class Stoppable[C: Running]:
    """Connection `con`, whose queries stop within a second of Ctrl-C (or SIGTERM).

    DuckDB's client looks for Ctrl-C only between two of its tasks, and a long sort or group-by
    can be one task for minutes. So all that `con` does is done on one thread of its own (`run`),
    while the caller's waits and looks. It is used as `con` is; close it when done."""

    def __init__(self, con: C) -> None:
        self._con = con
        self._closed = False
        self._jobs: SimpleQueue[Callable[[], None] | None] = SimpleQueue()
        # a daemon: a query that would not stop must not keep the process alive
        self._thread = threading.Thread(
            target=_do_each, args=(self._jobs,), name="toft-duckdb", daemon=True
        )
        self._thread.start()

    def run[R](self, work: Callable[[C], R]) -> R:
        """What `work` gives of the connection. Stopped by Ctrl-C it is over before this raises
        KeyboardInterrupt, so the caller can close what the query used."""
        # closed, it has its own error for that; and its thread can't wait for itself, as when
        # Python drops there a query that nobody read to its end
        if self._closed or threading.current_thread() is self._thread:
            return work(self._con)
        ran: Future[R] = Future()
        over = threading.Event()

        def job() -> None:
            try:
                ran.set_result(work(self._con))
            except BaseException as exc:
                ran.set_exception(exc)
            finally:
                over.set()

        try:
            self._jobs.put(job)
            while not over.wait(_LOOK_S):
                pass
        except BaseException:
            # on a thread: a second Ctrl-C comes to this one only
            threading.Thread(target=self._stop, args=(over,), daemon=True).start()
            _sit_out(over)
            raise
        return ran.result()

    def _stop(self, over: threading.Event) -> None:
        # asked again and again, as one that comes before the query starts is lost
        while not over.wait(_LOOK_S) and not self._closed:
            self._con.interrupt()

    def execute(self, sql: str, /, *parameters: Any) -> Stoppable[C]:
        self.run(lambda con: con.execute(sql, *parameters))
        return self

    @property
    def description(self) -> Sequence[Sequence[Any]]:
        return self.run(lambda con: con.description)  # type: ignore[attr-defined]

    def fetchall(self) -> Sequence[Sequence[Any]]:
        return self.run(lambda con: con.fetchall())  # type: ignore[attr-defined]

    def fetchone(self) -> Sequence[Any] | None:
        return self.run(lambda con: con.fetchone())  # type: ignore[attr-defined]

    def extract_statements(self, sql: str, /) -> Sequence[Statement]:
        return self.run(lambda con: con.extract_statements(sql))

    def register(self, view_name: str, python_object: Any, /) -> Any:
        return self.run(lambda con: con.register(view_name, python_object))

    def close(self) -> None:
        """Close the connection, once what it is at is over, and end its thread."""
        if self._closed:
            return
        try:
            self.run(lambda con: con.close())
        finally:
            self._closed = True
            self._jobs.put(None)


def _do_each(jobs: SimpleQueue[Callable[[], None] | None]) -> None:
    for job in iter(jobs.get, None):
        job()
        del job  # what it holds goes now, not when the next one comes


def _sit_out(over: threading.Event) -> None:
    """Wait for `over`, whatever else is pressed meanwhile, `_STOP_S` at most."""
    until = time.monotonic() + _STOP_S
    while not over.is_set() and time.monotonic() < until:
        with contextlib.suppress(BaseException):  # one more Ctrl-C asks for what is under way
            over.wait(_LOOK_S)


def _stream_kind(exc: BaseException) -> str | None:
    """`<kind> Error` from the start of an OSError's text, for an allowlisted kind only."""
    if not isinstance(exc, OSError):
        return None
    found = _STREAM_KIND.match(str(exc))
    return f"{found.group(1)} Error" if found else None


def ident(name: str) -> str:
    """A quoted SQL identifier (a column, a view): a `"` in it is doubled."""
    return '"' + name.replace('"', '""') + '"'


def literal(text: str) -> str:
    """A quoted SQL string literal: a `'` in it is doubled."""
    return "'" + text.replace("'", "''") + "'"


def _quoted(path: Path) -> str:
    """A path as an SQL string literal."""
    return literal(str(path))


def without_literals(words: str) -> str:
    """DuckDB's words about SQL text or a schema (`SQL_TEXT_ERRORS`) with no literal of the
    query's. Only one such error repeats one, a bad JSON path (`json_get(note, '$.[')`): its
    words end where the path would start."""
    return _JSON_PATH.sub(r"\1", words)


def _words(text: str) -> str:
    """DuckDB's message on one line, without the query excerpt (`LINE 1: ...`) it adds
    after a blank line."""
    lines = []
    for line in text.strip().splitlines():
        if not line.strip() or line.startswith("LINE "):
            break
        lines.append(line.strip())
    return " ".join(lines)
