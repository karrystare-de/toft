"""What every DuckDB caller shares: one SELECT only, errors safe to keep, the sandbox, and
quoting (`ident` for a name, `literal` for text).

The `sql` rule (`toft.core.rules`), dataset's DuckDB and the pipeline's steps use it. Core
imports no driver: `sandboxed` is given the driver's `connect`, `single_select` takes the
caller's connection through `Statements`, `sql_error` judges an exception by its class name,
and `sandbox_statements` is text.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from toft.core.errors import ErrorCategory, HandlerError

READ_ONLY_SQL = "READ_ONLY_SQL"
SQL_ERROR = "SQL_ERROR"
SQL_SANDBOX_REFUSED = "SQL_SANDBOX_REFUSED"
# errors about the SQL text and the schema, never about row values: their message is kept
SQL_TEXT_ERRORS = frozenset({"ParserException", "BinderException", "CatalogException"})
SANDBOX_ERROR = "PermissionException"  # DuckDB's, when the sandbox refuses an access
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


def sandboxed[C: Opened](connect: Callable[[], C], temp: Path, allowed: Sequence[Path] = ()) -> C:
    """A new connection from `connect` (the driver's, for a database in memory), locked in by
    `sandbox_statements` before anything else runs on it; closed again if a SET fails. The
    caller closes it. Every DuckDB of toft's is opened here, so all have the same lock."""
    con = connect()
    try:
        for statement in sandbox_statements(allowed, temp):
            con.execute(statement)
    except BaseException:
        con.close()
        raise
    return con


def sandbox_statements(allowed: Sequence[Path], temp: Path) -> list[str]:
    """The SETs that lock a new DuckDB connection in: UTC timestamps, no extension installed
    or loaded on its own, spill files, secrets and `~` under `temp` (never the user's own
    folders), files only in `allowed`, and no other file, extension or database. Run them in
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
        "SET enable_external_access = false",
        "SET lock_configuration = true",
    ]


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
