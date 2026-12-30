"""What every DuckDB caller shares: one SELECT only, errors safe to keep, the sandbox, a query
that Ctrl-C stops (`Stoppable`), quoting (`ident` for a name, `literal` for text), and numbers of
several types compared or made one without losing a digit (`compared`, `in_one_type`), and JSON read
in the same way, one value of it (`json_value`) or the whole (`json_whole`).

The `sql` rule (`toft.core.rules`), dataset's DuckDB and the pipeline's steps use it. Core
imports no driver: `sandboxed` is given the driver's `connect`, `single_select` takes the
caller's connection through `Statements`, `sql_error` judges an exception by its class name,
and `sandbox_statements` is text.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
import weakref
from collections.abc import Callable, Collection, Container, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from queue import SimpleQueue
from typing import TYPE_CHECKING, Any, Protocol

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.interrupts import (
    UnbrokenEvent,
    finishes,
    interruptible,
    start_thread,
    stop_if_told,
)

if TYPE_CHECKING:
    from concurrent.futures import Future

READ_ONLY_SQL = "READ_ONLY_SQL"
SQL_ERROR = "SQL_ERROR"
SQL_SANDBOX_REFUSED = "SQL_SANDBOX_REFUSED"
# errors about the SQL text and the schema, never about row values: their message is kept
SQL_TEXT_ERRORS = frozenset({"ParserException", "BinderException", "CatalogException"})
SANDBOX_ERROR = "PermissionException"  # DuckDB's, when the sandbox refuses an access
_LOOK_S = 0.05  # how often a call that waits for a query looks for Ctrl-C
_STOP_S = 10.0  # the longest wait for a query that was asked to stop
_STACK = 8 * 2**20  # bytes, for the thread of a connection: what Linux gives every thread
_STARTING = threading.Lock()
SPILL_FOLDER = "duckdb"  # under the caller's temp folder: DuckDB's spill files
# DuckDB's error kinds that hold no value themselves. A failure while a result streams
# reaches the caller as Arrow's plain OSError whose text starts "<kind> Error: ..."; only a
# kind on this list is kept, and nothing after it.
STREAM_ERROR_KINDS = ("Conversion", "Invalid Input", "Out of Range", "Out of Memory", "IO")
_STREAM_KIND = re.compile("(" + "|".join(map(re.escape, STREAM_ERROR_KINDS)) + ") Error:")
_WRONG_VALUE = frozenset({"conversion", "invalidinput", "outofrange"})
_NO_ROOM = frozenset({"outofmemory", "io"})

# how DuckDB says that `+ - * /` have no such types on their sides, and that a product of two
# decimals would need more digits after the point than a decimal has
_NO_CALCULATION = re.compile(r"""(?:argument types '|function call ")[-+*/]\(""")
_TOO_DEEP = "Max expression depth limit"  # it says to raise that, which the sandbox refuses
_TOO_FINE = "Needed scale "
_TOO_LARGE = "Out of Range Error: Overflow in "  # of a calculation or a sum: the numbers follow
NUMBER_OVERFLOW = "NUMBER_OVERFLOW"
_AS_DATA = " Error: {"  # between an error's kind and its data

_JSON_PATH = re.compile(r"(JSON path error)\b.*", re.DOTALL)
# How SQL writes a text or a long number, and what is passed over to find one: a comment, a
# name in quotes. One that is left open goes on to the end.
_PARTS = re.compile(
    r"""(?P<comment>--[^\n]*|/\*)
    | (?P<name>"(?:[^"]|"")*(?:"|$))
    | \b[eE]'(?P<escaped>(?:[^'\\]|''|\\.)*)(?:'|$)
    | '(?P<text>(?:[^']|'')*)(?:'|$)
    | (?P<tag>\$(?:[^\W\d]\w*)?\$)(?P<dollars>.*?)(?:(?P=tag)|$)
    | (?<![\w.])(?P<number>\d[\d_.]{3,})""",
    re.VERBOSE | re.DOTALL,
)
_CHUNK = re.compile(r"""[^\s"'(),]+""")
_WORD = re.compile(r"\w+")

_ONE_SELECT = (
    "Pass exactly one SELECT statement (a WITH ... SELECT is one): no ;-joined statements, "
    "and nothing that changes, sets, loads or attaches anything."
)
# DuckDB parses a PIVOT whose values it must find first as several statements (MULTI)
_LIST_THE_VALUES = (
    "A PIVOT without IN (...) runs as more than one statement: list its values, as in "
    "PIVOT sales.orders ON status IN ('open' AS open, 'paid' AS paid) USING count(*). "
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


def single_select(
    con: Statements, sql: str, *, code: str = READ_ONLY_SQL, instead: str = ""
) -> None:
    """Refuse anything but exactly one SELECT, with `code` (the caller's: READ_ONLY_SQL for
    a fetch, INVALID_RULES for a rule). `instead` ends the hint: how the caller's data is
    changed. Blank SQL is refused before it is parsed; a parse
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
        raise sql_error(exc, sql) from None
    types = [s.type.name for s in statements]
    if types == ["SELECT"]:
        _refuse_changes(con, sql, code, instead)
        return
    if not types:
        why = "the SQL holds no statement"
    elif len(types) == 1:
        article = "an" if types[0][:1] in "AEIOU" else "a"
        why = f"{article} {types[0]} statement cannot run here: only one SELECT may"
    else:
        why = f"the SQL holds {len(types)} statements ({', '.join(types)}): only one SELECT may run"
    hint = (_LIST_THE_VALUES if "MULTI" in types else "") + _ONE_SELECT + instead
    raise HandlerError(ErrorCategory.INVALID_INPUT, code, why, hint)


def names_written(con: Statements, sql: str) -> frozenset[str]:
    """Every name that `sql`, which `single_select` let through, writes itself, folded: a column's,
    an alias, a table's, a function's; and none of its constants. A column of its result called
    otherwise has a name DuckDB made up, from the expression with the literals in it."""
    return frozenset(name.casefold() for name in _names(_serialized(con, sql)))


def tables_read(con: Statements, sql: str) -> list[tuple[str, str]]:
    """The tables that `sql`, which `single_select` let through, reads by name: each one's schema
    ("" for none) and its name, as they are written and as often. A WITH of its own is one too, and
    what the text of a string names (`query_table('sales.orders')`) is none."""
    return [
        (part.get("schema_name") or "", part.get("table_name") or "")
        for part in _each(_serialized(con, sql))
        if isinstance(part, dict) and part.get("type") == "BASE_TABLE"
    ]


_MAKE_ROWS = frozenset({"range", "generate_series", "unnest", "json_each", "json_tree"})


def reads_only_named(con: Statements, sql: str, schemas: Container[str]) -> bool:
    """Whether `sql`, which `single_select` let through, can see no table but those of `schemas`
    (folded) that `tables_read` gives. False for what lists the tables (`SHOW TABLES`,
    `information_schema`), for one named in a text (`query_table`), and for anything unknown."""
    parts = [part for part in _each(_serialized(con, sql)) if isinstance(part, dict)]
    own = {one["key"].casefold() for part in parts for one in _ctes(part)}
    for part in parts:
        table = (part.get("table_name") or "").casefold()
        match part.get("type"):
            case "BASE_TABLE":
                schema = (part.get("schema_name") or "").casefold()
                known = schema in schemas if schema else table in own
            case "TABLE_FUNCTION":
                known = part["function"]["function_name"].casefold() in _MAKE_ROWS
            case "SHOW_REF":  # a DESCRIBE has what it describes in it, and no name
                known = not table
            case _:
                continue
        if not known:
            return False
    return True


def _ctes(part: dict[str, Any]) -> Iterable[dict[str, Any]]:
    return (part.get("cte_map") or {}).get("map", ())


def _names(tree: Any) -> Iterator[str]:
    for part in _each(tree, into=_names_in):
        if isinstance(part, str):
            yield part


def _names_in(part: dict[str, Any]) -> Iterable[Any]:
    return [part.get("alias")] if part.get("class") == "CONSTANT" else part.values()


def _each(
    tree: Any, into: Callable[[dict[str, Any]], Iterable[Any]] = dict.values
) -> Iterator[Any]:
    """Every part of a serialized query, in no set order; of a mapping, those that `into` gives. No
    recursion: a sum of 300 terms is as many deep."""
    left = [tree]
    while left:
        part = left.pop()
        yield part
        if isinstance(part, dict):
            left += into(part)
        elif isinstance(part, list):
            left += part


def _serialized(con: Statements, sql: str) -> dict[str, Any]:
    """`sql` as DuckDB serializes it, with a true `error` when it can't."""
    try:
        # read to its end: DuckDB 2 refuses other work on a connection whose last result is
        # not, and the caller's query runs on it next (a fetch's, unwrapped)
        rows = con.execute("SELECT json_serialize_sql(?)", [sql]).fetchall()
    except (AttributeError, TypeError):  # the caller's bug, not the SQL's: let it show
        raise
    except Exception as exc:  # the driver's boundary: core cannot name its classes
        raise sql_error(exc, sql) from None
    try:
        return json.loads(rows[0][0]) if rows else {"error": True}
    except RecursionError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            SQL_ERROR,
            "the query is nested too deeply to read",
            "Write it with fewer nested calls, brackets and terms, such as in two queries.",
        ) from None


def _refuse_changes(con: Statements, sql: str, code: str, instead: str) -> None:
    """Refuse a SELECT that holds a part no SELECT is made of (a WITH whose body inserts,
    updates or deletes), from the query as DuckDB serializes it; and one DuckDB cannot
    serialize, as nothing then shows it changes nothing."""
    tree = _serialized(con, sql)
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
            _CHANGES_NOTHING + _ONE_SELECT + instead,
        )


def _parts(tree: Any) -> Iterator[str]:
    """Every query part's kind (`SELECT_NODE`, `INSERT_QUERY_NODE`, ...) anywhere in the
    serialized query: a subquery's and a CTE's too."""
    for part in _each(tree):
        kind = part.get("type") if isinstance(part, dict) else None
        if isinstance(kind, str) and kind.endswith("_NODE"):
            yield kind


@dataclass(frozen=True)
class RaisedError:
    """An error that SQL of toft's own raises, where a value is one toft refuses. DuckDB gives
    its message back word for word, so it is known again (`sql_error`): it is toft's, and holds
    no value. SQL that a person wrote may raise any text, so nothing it raises is one of these.
    `count` is a SELECT of how many rows it is raised for, and of how many: a query ends at the
    first, and the error says them all when the caller of `sql_error` can ask."""

    code: str
    message: str
    hint: str
    count: str = ""

    @property
    def sql(self) -> str:
        """The call that raises it, for a branch of a CASE."""
        return f"error({literal(self.message)})"


# The rows that a SELECT of toft's own gives
type Look = Callable[[str], Sequence[Sequence[Any]]]


def sql_error(
    exc: BaseException,
    sql: str,
    bound: Iterable[Any] = (),
    raises: Iterable[RaisedError] = (),
    look: Look | None = None,
) -> HandlerError:
    """The DuckDB error of `sql`, run with the values `bound`, as a HandlerError that is safe
    to keep in run history. One of `raises`, which `sql` raises itself, is that error, in its
    own words, and with how many rows it is raised for when it can be asked where `sql` ran
    (`look`). Errors about the SQL text and the schema keep DuckDB's words,
    without the query excerpt and what they repeat of its texts and values
    (`without_literals`); the sandbox's refusal is SQL_SANDBOX_REFUSED, and a number that grew too
    large NUMBER_OVERFLOW; any other error names
    its type only, because DuckDB puts row values in conversion, constraint and range errors. A
    failure while a result streams comes as Arrow's OSError: it names DuckDB's kind instead,
    when that is on the allowlist."""
    kind = type(exc).__name__
    words = words_of(exc)
    for raised in raises:
        if words == f"Invalid Input Error: {raised.message}":
            message = raised.message + _of_rows(raised, look)
            return HandlerError(ErrorCategory.INVALID_INPUT, raised.code, message, raised.hint)
        sql = sql.replace(raised.sql, "error()")  # toft's words are no text of the query's to hide
    if _TOO_DEEP in words:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            SQL_ERROR,
            "the query is nested deeper than the 1,000 levels that DuckDB reads, where each `+` or "
            "`||` of a row of them is one",
            "Write it with fewer brackets, calls and terms, or work it out in two queries.",
        )
    if kind in SQL_TEXT_ERRORS:
        hint = calculation_hint(words)
        if hint is not None:  # every type `+` takes, a line each, says less than the hint
            words = words.partition("\n\tCandidate functions:")[0]
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            SQL_ERROR,
            without_literals(_words(words), sql, bound) or kind,
            hint or "Fix the query and run it again: the message says what DuckDB could not read.",
        )
    if _TOO_FINE in words:
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            NUMBER_OVERFLOW,
            "a product of two decimals would have more digits after the point than the 38 a "
            "decimal holds",
            "Cast one of them to a decimal with fewer digits after the point first, or to a "
            "double.",
        )
    if words.startswith(_TOO_LARGE):
        return HandlerError(
            ErrorCategory.INVALID_INPUT,
            NUMBER_OVERFLOW,
            "a number became too large for the type it is worked out in",
            "Cast it to a type that holds more first: a whole number to decimal(38,0), a decimal "
            "to a double when some 15 digits are enough. Or leave out the rows with the largest.",
        )
    if kind == SANDBOX_ERROR:
        return HandlerError(
            ErrorCategory.PERMISSION,
            SQL_SANDBOX_REFUSED,
            "the query reached outside what it may read, and the SQL sandbox refused it",
            "Read only the tables and views the query is given, by their names: no files "
            "(read_csv, read_text, COPY), no extensions and no attached databases.",
        )
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        SQL_ERROR,
        f"the query failed ({_stream_kind(exc) or kind}); DuckDB's message is not kept, as it "
        "can hold row values",
        _hint_of(_stream_kind(exc) or kind),
    )


def _of_rows(raised: RaisedError, look: Look | None) -> str:
    """How many rows an error is raised for, as its message ends: "" when that is not known."""
    if look is None or not raised.count:
        return ""
    try:
        ((wrong, every),) = look(raised.count)
    except Exception:  # the driver's boundary: what went wrong is told, if not how often
        return ""
    return f" ({wrong:,} of {every:,} rows)" if wrong else ""


def data_of(exc: BaseException) -> dict[str, Any]:
    """A DuckDB error as data, from a connection that gives it so (`sandboxed`'s `errors_as_data`):
    `exception_message`, `position` (bytes of UTF-8, from 0) and `location` when it knows a place,
    `name` for some of the names it doesn't know, each a text. {} for an error in words."""
    _, _, data = str(exc).partition(_AS_DATA)
    try:
        read = json.loads(f"{{{data}") if data else None
    except (ValueError, RecursionError):
        return {}
    return read if isinstance(read, dict) else {}


def words_of(exc: BaseException) -> str:
    """DuckDB's message of an error (`Binder Error: ...`), the same from a connection that gives
    its errors as data."""
    words = data_of(exc).get("exception_message")
    kind = str(exc).partition(_AS_DATA)[0]
    return str(exc) if words is None else f"{kind} Error: {words}"


def calculation_hint(words: str) -> str | None:
    """What to do when DuckDB's `words` are that `+ - * /` don't take the types they were given;
    None when they say something else."""
    if _NO_CALCULATION.search(words) is None:
        return None
    return (
        "A calculation takes numbers, or a date and an INTEGER number of days. Cast text to a "
        "number first, and a BIGINT of days to an INTEGER; join text with concat, move a "
        "timestamp with date_add, and count a condition with a case that gives 1 or 0."
    )


def _hint_of(kind: str) -> str:
    """What to do about a failure of this kind: a value in the rows, or no room for them. One of
    another kind may be either."""
    values = (
        "Compare the query's casts, conversions and functions with the columns' types, and "
        "narrow it to the rows that fail."
    )
    room = (
        "read fewer rows or columns, or free disk space for the call's temp folder, where "
        "DuckDB puts what memory does not hold."
    )
    named = kind.removesuffix("Error").removesuffix("Exception").replace(" ", "").lower()
    if named in _NO_ROOM:
        return room[0].upper() + room[1:]
    if named in _WRONG_VALUE:
        return values
    return f"{values} If DuckDB ran out of memory or disk, {room}"


_BAR = "enable_progress_bar"


def sandboxed[C: Running](
    connect: Callable[[], C],
    temp: Path | None,
    allowed: Sequence[Path] = (),
    files: Sequence[Path] = (),
    *,
    errors_as_data: bool = False,
) -> Stoppable[C]:
    """A new connection from `connect` (the driver's, for a database in memory), locked in by
    `sandbox_statements` before a query runs on it, and drawing nothing; closed again if a SET
    fails or Ctrl-C comes. The caller closes it. Every DuckDB of toft's is opened here, so all
    have the same lock. `errors_as_data`: its errors come as `data_of` reads them, for a caller
    who says where in a person's SQL one is.

    It is opened on its `Stoppable`'s own thread too. DuckDB looks for Python modules as it
    begins: it drops a Ctrl-C raised in one, and makes one raised in a SET its own error."""
    held: Stoppable[Any] = Stoppable(_NotOpen())

    def lock_in(_: Any) -> None:
        held._con = con = connect()
        if errors_as_data:  # before the lock, which refuses every SET
            con.execute("SET errors_as_json = true")
        # DuckDB draws a progress bar for a query of more than 2 s where the process has no script
        # (a prompt, a notebook). On Windows it goes to the handle that was stdout as DuckDB was
        # loaded: once that is closed, another file may have its number, and the bar is written
        # into that. In a notebook without ipywidgets it draws none, and refuses to be told so
        if con.execute(f"SELECT current_setting('{_BAR}')").fetchone() != (False,):
            con.execute(f"SET {_BAR} = false")
        for statement in sandbox_statements(allowed, temp, files):
            con.execute(statement)

    try:
        held.run(lock_in)
    except BaseException:
        held.close()
        raise
    return held


class _NotOpen:
    """What a `Stoppable` holds until `sandboxed` has opened its connection."""

    def interrupt(self) -> None: ...

    def close(self) -> None: ...


def sandbox_statements(
    allowed: Sequence[Path], temp: Path | None, files: Sequence[Path] = ()
) -> list[str]:
    """The SETs that lock a new DuckDB connection in: UTC timestamps, no extension installed or
    loaded on its own, spill files, secrets and `~` under `temp` (never the user's own
    folders), the files in the folders `allowed` and `files` themselves, and no other file,
    extension or database. With no `temp` it spills nowhere, so a query that needs more memory than
    its limit fails. Run them in order, before anything else. Turning external access off locks only
    the folders and itself; the last SET, `lock_configuration`, makes DuckDB refuse to change any
    setting after it, so a later statement cannot undo these."""
    folders = ", ".join(_quoted(p) for p in allowed)
    own = None if temp is None else temp / SPILL_FOLDER
    spill, secrets = ("''", "''") if own is None else (_quoted(own), _quoted(own / "secrets"))
    return [
        "SET TimeZone = 'UTC'",  # else timestamps come back in the machine's local time
        "SET autoinstall_known_extensions = false",
        "SET autoload_known_extensions = false",
        f"SET temp_directory = {spill}",  # else <cwd>/.tmp, allowed too
        # else the user's own folders, which a query could read in a setting: DuckDB keeps
        # secrets in ~/.duckdb/stored_secrets and reads `~` in a path as the user's home
        f"SET secret_directory = {secrets}",
        f"SET home_directory = {spill}",
        f"SET allowed_directories = [{folders}]",
        f"SET allowed_paths = [{', '.join(_quoted(p) for p in files)}]",
        "SET enable_external_access = false",
        "SET lock_configuration = true",
    ]


class Stoppable[C: Running]:
    """Connection `con`, whose queries stop within a second of Ctrl-C (or SIGTERM), or of the word
    to stop that another thread gives the call they are in (`Dispatcher.interrupt`).

    DuckDB's client looks for Ctrl-C only between two of its tasks, and a long sort or group-by
    can be one task for minutes. So all that `con` does is done on one thread of its own (`run`),
    while the caller's waits and looks. It is used as `con` is; close it when done."""

    def __init__(self, con: C) -> None:
        self._con = con
        self._closed = False
        self._jobs: SimpleQueue[Callable[[], None] | None] = SimpleQueue()
        # nobody can close this when a Ctrl-C comes before its maker has it: dropped, it ends too
        weakref.finalize(self, self._jobs.put, None).atexit = False
        # a daemon: a query that would not stop must not keep the process alive
        self._thread = threading.Thread(
            target=_do_each, args=(self._jobs,), name="toft-duckdb", daemon=True
        )
        try:
            _start_deep(self._thread)
        except BaseException:  # Ctrl-C, before anyone has this to close it
            self._end_thread()
            raise

    @finishes
    def run[R](self, work: Callable[[C], R]) -> R:
        """What `work` gives of the connection. Stopped by Ctrl-C, or told to stop, it is over
        before this raises KeyboardInterrupt, so the caller can close what the query used."""
        if self._closed or self._is_alone():  # closed, it has its own error for that
            return work(self._con)
        ran, over = self._ask(work)
        try:
            interruptible(_until)(over)
        except BaseException:
            self._stop(over)
            raise
        return ran.result()

    def _ask[R](self, work: Callable[[C], R]) -> tuple[Future[R], UnbrokenEvent]:
        """Have `work` done on the connection's thread: what it will give, and when it has."""
        # it reads the logging package too: too long for what starts with no query in mind
        from concurrent.futures import Future

        ran: Future[R] = Future()
        over = UnbrokenEvent()

        def job() -> None:
            try:
                ran.set_result(work(self._con))
            except BaseException as exc:
                ran.set_exception(exc)
            finally:
                over.set()

        self._jobs.put(job)
        return ran, over

    def _stop(self, over: UnbrokenEvent) -> None:
        """Interrupt what runs until it is `over`, `_STOP_S` at most. It is asked again and
        again: what comes before a query starts is lost."""
        until = time.monotonic() + _STOP_S
        while not over.is_set() and time.monotonic() < until:
            self._con.interrupt()
            over.wait(_LOOK_S)

    def _is_alone(self) -> bool:
        """Whether nothing would do the work but the caller. The connection's own thread can't
        wait for itself, as when Python drops there a query that nobody read to its end. And
        when the process ends, Python has stopped that thread before it drops what is left."""
        return threading.current_thread() is self._thread or sys.is_finalizing()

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

    @finishes
    def close(self) -> None:
        """Close the connection, once what it is at is over, and end its thread, which is gone
        when this returns. A query that would not stop holds it up for `_STOP_S` at most: the
        connection is then closed when the query is over."""
        if self._closed:
            return
        self._closed = True
        if self._is_alone():
            self._jobs.put(None)
            self._con.close()
            return
        ran, _ = self._ask(lambda con: con.close())
        self._end_thread()
        if ran.done():
            ran.result()

    @finishes
    def _end_thread(self) -> None:
        """It is gone when this returns, unless its query takes longer than `_STOP_S`."""
        self._jobs.put(None)
        if self._thread.is_alive():  # else it is over, or could not start
            self._thread.join(_STOP_S)


def _start_deep(thread: threading.Thread) -> None:
    """Start `thread` with room for a query of the 1,000 levels at which DuckDB refuses one: each
    `+` of a row of them is a level. In the 2 MB that Windows gives a thread it ran out some 840
    down, which ends the process and no error can tell of. Its own threads need no more. Windows
    counts the 8 MB to the process at once, but takes RAM only for what a query goes down."""
    if sys.platform == "darwin":  # Python gives each thread 16 MB there
        start_thread(thread)
        return
    with _STARTING:  # the size is the whole process's: one that starts beside it may get it too
        before = threading.stack_size(_STACK)
        try:
            start_thread(thread)
        finally:
            threading.stack_size(before)


def _until(over: UnbrokenEvent) -> None:
    stop_if_told()  # at each step: a call may make thousands of short ones, a view per table
    while not over.wait(_LOOK_S):  # in short waits: on Windows a long one hears no Ctrl-C
        stop_if_told()


def _do_each(jobs: SimpleQueue[Callable[[], None] | None]) -> None:
    for job in iter(jobs.get, None):
        job()
        del job  # what it holds goes now, not when the next one comes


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


def without_literals(words: str, sql: str, bound: Iterable[Any] = ()) -> str:
    """DuckDB's words about `sql` (`SQL_TEXT_ERRORS`), with `...` for what they repeat of its
    texts, of its numbers of four digits or more and of the values `bound`: a struct's key, a
    pattern, a table named in a text. DuckDB may give a part of one, in another case. A name
    that `sql` writes as a name stays: it says what to fix. A bad JSON path's words end where
    the path would start."""
    outside, texts = _read(sql)
    texts += [text for value in bound for text in _as_texts(value)]
    # and as DuckDB reads them: a quote is written twice, or after a backslash
    texts += [re.sub(r"\\(.)", r"\1", text.replace("''", "'")) for text in texts]
    names = {word.casefold() for word in _WORD.findall(outside)}
    said = kept = _JSON_PATH.sub(r"\1", words)
    for text in sorted(set(texts), key=len, reverse=True):
        if text.casefold() in said.casefold() and text.casefold() not in names:
            kept = re.sub(rf"(?<!\w){re.escape(text)}(?!\w)", "...", kept, flags=re.IGNORECASE)
    held = "\0".join(texts).casefold()
    whole = set(_WORD.findall(held))

    def repeats(word: str) -> bool:
        return word not in names and (word in whole or (len(word) > 3 and word in held))

    def looked_at(chunk: re.Match[str]) -> str:
        return "..." if any(map(repeats, _WORD.findall(chunk[0].casefold()))) else chunk[0]

    kept = _CHUNK.sub(looked_at, kept)
    return kept if kept == said else f"{kept} (... is a text of the query's, which is not kept)"


def _read(sql: str) -> tuple[str, list[str]]:
    """`sql` in two: what it writes outside its texts and comments, and those texts."""
    outside, texts, at = [], [], 0
    while part := _PARTS.search(sql, at):
        outside.append(sql[at : part.start()])
        at = part.end()
        if part["comment"] == "/*":
            at = _comment_end(sql, at)
        elif part["name"]:
            outside.append(part["name"])
        elif not part["comment"]:
            found = (part["escaped"], part["text"], part["dollars"], part["number"])
            texts += filter(None, found)
    outside.append(sql[at:])
    return " ".join(outside), texts


def _comment_end(sql: str, at: int) -> int:
    """Where the comment whose text starts at `at` ends: DuckDB reads one inside another."""
    depth = 1
    for mark in re.finditer(r"/\*|\*/", sql[at:]):
        depth += 1 if mark[0] == "/*" else -1
        if not depth:
            return at + mark.end()
    return len(sql)


def _as_texts(value: Any) -> list[str]:
    if isinstance(value, list | tuple):
        return [text for one in value for text in _as_texts(one)]
    if value is None or isinstance(value, bool):  # a word of DuckDB's own
        return []
    text = str(value)
    return [text] if isinstance(value, str) or len(text) > 3 else []


def _words(text: str) -> str:
    """DuckDB's message on one line, without the query excerpt (`LINE 1: ...`) it adds
    after a blank line."""
    lines = []
    for line in text.strip().splitlines():
        if not line.strip() or line.startswith("LINE "):
            break
        lines.append(line.strip())
    return " ".join(lines)


# -- numbers of several types -----------------------------------------------------------------

# DuckDB makes one type of two before it compares them or takes one of them, and rounds what
# doesn't fit it without a word: a DECIMAL(12,4) beside a DECIMAL(38,2) loses two places, a BIGINT
# beside a DOUBLE its last digits. What toft writes keeps every digit, or fails: an expression
# (`toft.core.dsl`), a rule and a pipeline's step make their SQL of the pieces here, and leave to
# DuckDB what can lose none.

VALUE_NOT_TAKEN = "VALUE_NOT_TAKEN"
DECIMAL_DIGITS = 38  # the most a DECIMAL has
WHOLE = {  # the most digits of a whole number's type
    "TINYINT": 3, "SMALLINT": 5, "INTEGER": 10, "BIGINT": 19, "HUGEINT": 39,
    "UTINYINT": 3, "USMALLINT": 5, "UINTEGER": 10, "UBIGINT": 20, "UHUGEINT": 39,
}  # fmt: skip
SIGNED = frozenset({"TINYINT", "SMALLINT", "INTEGER", "BIGINT"})
UNSIGNED = frozenset({"UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT"})
FLOATS = {"FLOAT": 6, "DOUBLE": 15}  # a number of so many digits is the same one there and back
_NUMBER = re.compile(rf"DECIMAL\((\d+),(\d+)\)|\b(?:{'|'.join([*WHOLE, *FLOATS])})\b")
TEXTS = frozenset({"VARCHAR", "JSON"})
NO_TYPE = '"NULL"'  # what DuckDB calls the type of NULL
_WITH_ANY = frozenset({NO_TYPE, "BOOLEAN"})  # what DuckDB makes one of any number's type
_FLIPPED = {"=": "=", "<>": "<>", "<": ">", "<=": ">=", ">": "<", ">=": "<="}


@dataclass(frozen=True)
class Value:
    """A value as SQL, with its DuckDB type. `held` is a narrower type of numbers that has it too:
    `5` is an INTEGER, and fits a DECIMAL(3,2). `given`: it is written out or a parameter, so a text
    takes the type of what it stands beside. `name` is its column's."""

    sql: str
    type: str
    held: str = ""
    given: bool = False
    name: str | None = None

    @property
    def digits(self) -> str:
        """The type that says how many digits it has."""
        return self.held or self.type


def wide_type(number: object) -> str | None:
    """The type to read `number` as when it is a whole one that a BIGINT can't hold: DuckDB makes it
    a HUGEINT, which a file has not. A decimal of its own digits, so that a column made with it
    stays what DuckDB's rules for two decimals ever made it. None for any other number, and for one
    of more than 38 digits, which stays a HUGEINT or a DOUBLE (an old rule may have it)."""
    if type(number) is not int or -(2**63) <= number < 2**63 or abs(number) >= 10**DECIMAL_DIGITS:
        return None
    return f"DECIMAL({len(str(abs(number)))},0)"


def number_value(sql: str, number: int | float) -> Value:
    """A finite number that a person wrote out, whose SQL is `sql`, as DuckDB reads it."""
    if isinstance(number, float):
        whole, _, places = repr(abs(number)).partition(".")
        if not places.isdigit():  # 1e-05, 1.5e+300
            return Value(sql, "DOUBLE", given=True)
        return Value(sql, f"DECIMAL({len(whole + places)},{len(places)})", given=True)
    digits, bits = len(str(abs(number))), number.bit_length()
    if bits >= 128:
        return Value(sql, "DOUBLE", given=True)
    fits = -(2**63) <= number < 2**63  # one more below 0 than above
    type_ = "INTEGER" if bits < 32 else "BIGINT" if fits else "HUGEINT"
    held = f"DECIMAL({digits},0)" if digits <= DECIMAL_DIGITS else ""
    return Value(sql, type_, held, given=True)


def is_number(type_: str) -> bool:
    """Whether a DuckDB type is one of numbers."""
    return _NUMBER.fullmatch(type_) is not None


def digits_of(type_: str) -> tuple[int, int]:
    """The most digits before and after the point of a type of exact numbers."""
    found = _NUMBER.fullmatch(type_)
    if found is None or found[1] is None:
        return WHOLE[type_], 0
    return int(found[1]) - int(found[2]), int(found[2])


_LIST_OF = re.compile(r"\[\d*\]$")
_PIECE = re.compile(r"""[(),]|"(?:[^"]|"")*"|'(?:[^']|'')*'|[^"'(),]+""")
_FIELD = re.compile(r'(?:"((?:[^"]|"")+)"|([^\s("]+)) (.+)', re.DOTALL)


def _inside(type_: str) -> tuple[str, dict[str, str]]:
    """What a type is, `[]`, `STRUCT` or `MAP`, and the types it holds: a list's under no name, a
    struct's under its fields' and a map's under `key` and `value`. "" for one that holds none."""
    if _LIST_OF.search(type_):
        return "[]", {"": _LIST_OF.sub("", type_)}
    kind, _, held = type_.partition("(")
    if kind not in ("STRUCT", "MAP"):
        return "", {}
    parts, depth = [""], 0
    for piece in _PIECE.findall(held[:-1]):
        depth += (piece == "(") - (piece == ")")
        if piece == "," and not depth:
            parts.append("")
        else:
            parts[-1] += piece
    parts = [part.strip() for part in parts]
    if kind == "MAP":
        return kind, dict(zip(("key", "value"), parts, strict=True))
    fields = [found for part in parts if (found := _FIELD.fullmatch(part))]
    return kind, {(f[1] or "").replace('""', '"') or f[2]: f[3] for f in fields}


def _by_name(types: Iterable[str]) -> dict[str, list[str]]:
    """The types that several of one kind hold under each name, which DuckDB reads in any case."""
    held: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    for type_ in types:
        for name, of in _inside(type_)[1].items():
            held.setdefault(names.setdefault(name.lower(), name), []).append(of)
    return held


def one_type(types: Iterable[str]) -> str:
    """The type for numbers of all these types: with a FLOAT or a DOUBLE a DOUBLE, else a decimal
    with the most places of any and, before them, as many digits as 38 leave. `fitted` refuses a
    number that has more."""
    held = set(types)
    if len(held) == 1:
        return held.pop()
    if held & FLOATS.keys():
        return "DOUBLE"
    digits = [digits_of(type_) for type_ in held]
    places = max(after for _, after in digits)
    whole = max(before for before, _ in digits)
    return f"DECIMAL({min(whole + places, DECIMAL_DIGITS)},{places})"


def as_number(value: str, held: str, made: str) -> str:
    """The SQL of `value`, a number of the type `held`, as the closest one of `made`: null where
    that has none. A whole DOUBLE is the number it is, and another the one it is written as,
    `19.99`: DuckDB's own casts between a DOUBLE and a DECIMAL go through a product, which is not
    exact."""
    if held in FLOATS and made not in FLOATS:
        whole = made if made in WHOLE else "HUGEINT"
        return (
            f"CASE WHEN {value} = trunc({value}) THEN TRY_CAST(TRY_CAST({value} AS {whole}) AS "
            f"{made}) ELSE TRY_CAST(CAST({value} AS VARCHAR) AS {made}) END"
        )
    if made in FLOATS and held not in FLOATS:
        return f"TRY_CAST(CAST({value} AS VARCHAR) AS {made})"
    return f"TRY_CAST({value} AS {made})"


def _converted(value: str, held: str, made: str, depth: int = 0) -> str:
    """`as_number`, and the same for each number inside a list, a struct or a map. In a DOUBLE too,
    the fraction in a FLOAT is the one it is written as: 19.99, and not 19.989999771118164."""
    if held == made:
        return value
    if is_number(held) and is_number(made):
        cast = as_number(value, held, made)
        if (held, made) != ("FLOAT", "DOUBLE"):
            return cast
        written = f"CAST(CAST({value} AS VARCHAR) AS DOUBLE)"
        return f"CASE WHEN {value} = trunc({value}) THEN {cast} ELSE {written} END"
    (kind, parts), (other, to) = _inside(held), _inside(made)
    if not kind or kind != other:
        return f"TRY_CAST({value} AS {made})"
    one = f"_in{depth}"
    if kind == "[]":
        return (
            f"list_transform({value}, "
            f"lambda {one}: {_converted(one, parts[''], to[''], depth + 1)})"
        )
    names = {name.lower(): name for name in parts}
    fields = []
    for name, type_ in to.items():
        part, mine = "NULL", names.get(name.lower())
        if mine is not None:
            part = f"struct_extract({one}, {literal(mine)})"
            part = _converted(part, parts[mine], type_, depth + 1)
        fields.append(f"{ident(name)} := CAST({part} AS {type_})")
    struct = f"struct_pack({', '.join(fields)})"
    if kind == "MAP":  # one whose keys are not all kept is none
        entries = f"list_transform(map_entries({value}), lambda {one}: {struct})"
        return f"TRY(map_from_entries({entries}))"
    whole = f"CASE WHEN {one} IS NOT NULL THEN {struct} END"
    return f"list_transform([{value}], lambda {one}: {whole})[1]"


def fitted(value: str, held: str, made: str, error: str) -> str:
    """The SQL of `value`, of the type `held`, as one of `made` (`one_type` of it and others): the
    same number, or `error`, the SQL of one."""
    if _always_fits(held, made):
        return f"CAST({value} AS {made})"
    cast, same = _cast_and_same(value, held, made)
    return f"CASE WHEN {value} IS NULL OR {same} THEN {cast} ELSE {error} END"


def the_same(value: str, held: str, made: str) -> str:
    """The SQL of `value`, of the type `held`, as one of `made`: null when that has none that is
    the same number. A text that is no number fails, as it does in DuckDB's own cast."""
    cast, same = _cast_and_same(value, held, made)
    return f"CASE WHEN {same} THEN {cast} END"


def _cast_and_same(value: str, held: str, made: str) -> tuple[str, str]:
    """The SQL of `value` as one of `made`, and of whether it is the same one there."""
    if held in TEXTS:
        return f"CAST({value} AS {made})", f"({_loses(value, made)}) IS NOT TRUE"
    cast = _converted(value, held, made)
    if not (is_number(held) and is_number(made)):
        return cast, f"{_converted(cast, made, held)} IS NOT DISTINCT FROM {value}"
    if not {held, made} & FLOATS.keys() and digits_of(held)[1] <= digits_of(made)[1]:
        return cast, f"{cast} IS NOT NULL"
    return cast, f"{as_number(cast, made, held)} = {value}"


def _loses(text: str, made: str) -> str:
    """The SQL of whether a text says a number with more digits than `made` keeps of it; null for
    one that says none. It is the digits that are compared, as nothing else changes: `1.50` is
    `1.5`, and `1e3` is `1000`. A number in another base, `0x1F`, is whole and has none to lose. A
    whole DOUBLE is written with fewer digits than it has, and has both: `3.602879701896397e+16`."""
    text = f"CAST({text} AS VARCHAR)"
    there = f"TRY_CAST({text} AS {made})"
    kept = f"CAST({there} AS VARCHAR)"
    both = [text, kept]
    if made in FLOATS:
        both.append(f"coalesce(CAST(TRY_CAST({there} AS HUGEINT) AS VARCHAR), {kept})")
    said, *kept_too = (
        f"trim(regexp_replace({one}, '[eE].*$|[^0-9]', '', 'g'), '0')" for one in both
    )
    return (
        f"{said} NOT IN ({', '.join(kept_too)}) AND NOT regexp_matches({text}, '^\\s*[-+]?0[xXbB]')"
    )


def _always_fits(held: str, made: str) -> bool:
    """Whether every value of the type `held` is one of `made`, `one_type` of it and others."""
    if held in (made, NO_TYPE):
        return True
    if is_number(held) and is_number(made):
        if held in FLOATS:
            return True
        before, after = digits_of(held)
        return before + after <= FLOATS[made] if made in FLOATS else before <= digits_of(made)[0]
    (kind, parts), (other, to) = _inside(held), _inside(made)
    if not kind or kind != other:
        return False
    fields = {name.lower(): type_ for name, type_ in to.items()}
    return all(_always_fits(type_, fields[name.lower()]) for name, type_ in parts.items())


def _one_type_of(types: Sequence[str]) -> str:
    """`one_type`, of lists, structs or maps too: for the numbers that they have in one place."""
    of = [type_ for type_ in dict.fromkeys(types) if type_ not in _WITH_ANY] or [*types]
    if len(of) == 1:
        return of[0]
    if all(map(is_number, of)):
        of_a_kind = set(of) <= SIGNED or set(of) <= UNSIGNED
        return max(of, key=lambda type_: WHOLE[type_]) if of_a_kind else one_type(of)
    kind = _inside(of[0])[0]
    made = {name: _one_type_of(held) for name, held in _by_name(of).items()}
    if kind == "[]":
        return f"{made['']}[]"
    if kind == "MAP":
        return f"MAP({made['key']}, {made['value']})"
    if kind == "STRUCT":
        return f"STRUCT({', '.join(f'{ident(name)} {type_}' for name, type_ in made.items())})"
    return of[0]  # two dates and the like: a value it has not is found when it is made one


def loses_digits(values: Iterable[Value]) -> bool:
    """Whether the type that DuckDB makes of all these to compare them may round one of them. Types
    that don't go together it refuses itself."""
    types = {value.digits for value in values}
    if types & TEXTS and any(map(is_number, types)):
        return True
    return _rounds(types, _kept)


def _rounds(types: Iterable[str], kept: Callable[[set[str]], bool]) -> bool:
    """Whether DuckDB's one type of these, or of what they hold in one place, has not all that
    `kept` says."""
    of = {type_ for type_ in types if type_ not in _WITH_ANY}
    if all(map(is_number, of)):
        return len(of) > 1 and not kept(of)
    kinds = {_inside(type_)[0] for type_ in of}
    if len(kinds) > 1 or "" in kinds:
        return False
    return any(_rounds(held, kept) for held in _by_name(of).values())


def _kept(held: set[str]) -> bool:
    """Whether DuckDB's one type for numbers of these types has every digit of each."""
    if held <= WHOLE.keys():
        return True
    digits = [digits_of(type_) for type_ in held - FLOATS.keys()]
    if held & FLOATS.keys():
        sure = max(FLOATS[type_] for type_ in held & FLOATS.keys())
        return all(before + after <= sure for before, after in digits)
    return max(before for before, _ in digits) + max(after for _, after in digits) <= DECIMAL_DIGITS


def _kept_in_a_file(held: set[str]) -> bool:
    """`_kept`, also once it is written: a file has no HUGEINT, which DuckDB makes of a UBIGINT and
    a number that may be negative, and writes as a DOUBLE."""
    huge = held <= WHOLE.keys() and ("HUGEINT" in held or ("UBIGINT" in held and held & SIGNED))
    return _kept(held) and not huge


def in_one_type(values: Sequence[Value], error: Callable[[Value, str], str]) -> list[str]:
    """The SQL of each of `values`, of which one is taken, with all its digits: of their one type
    where DuckDB's own would lose some. `error` gives the SQL of the error for a value that the type
    has not."""
    texts = [value for value in values if value.type in TEXTS]
    others = [value for value in values if value.type not in TEXTS | _WITH_ANY]
    if texts and not (others and all(is_number(value.type) for value in others)):
        return [value.sql for value in values]  # no number, or what DuckDB refuses to mix
    if texts and not all(text.given for text in texts):
        return [value.sql for value in values]
    if loses_digits(others) or _rounds({_whole_type(value) for value in others}, _kept_in_a_file):
        to, taken = _one_type_of([value.digits for value in others]), [*others, *texts]
    else:  # each text made one of the numbers' type, which it would be rounded to
        to, taken = _type_beside(others) if texts else "", texts
    return [
        _taken(value, to, error) if value in taken and value.type != to else value.sql
        for value in values
    ]


def _taken(value: Value, to: str, error: Callable[[Value, str], str]) -> str:
    """The SQL of `value` as one of `to`. A step keeps a FLOAT's own digits in a DOUBLE (`fitted`),
    and an expression those it is written with, as it compares it."""
    if "FLOAT" in value.type and _always_fits(value.type, to):
        return _converted(value.sql, value.type, to)
    return fitted(value.sql, value.digits, to, error(value, to))


def _whole_type(value: Value) -> str:
    """The type of a value; of a whole number that is written out and not negative, the smallest,
    which goes with an unsigned one as it is."""
    literal_ = value.held and value.type in SIGNED and not value.sql.startswith("-")
    return "UTINYINT" if literal_ else value.type


def _type_beside(numbers: Sequence[Value]) -> str:
    """The type that DuckDB makes of `numbers`, which loses no digit of theirs."""
    types = {value.type for value in numbers}
    if types <= WHOLE.keys():
        return max(types, key=lambda type_: WHOLE[type_])
    if types & FLOATS.keys():
        return max(types & FLOATS.keys(), key=lambda type_: FLOATS[type_])
    return one_type(value.digits for value in numbers)


def compared(one: Value, op: str, other: Value, unsure: Callable[[Value, Value], str]) -> str:
    """The SQL of `one op other` (`=`, `<>`, `<`, `<=`, `>` or `>=`), each number the one it is.
    Which of a text and a number, or of two lists, comes first can't be told when they differ only
    in digits that their one type has not: that is `unsure`'s, the SQL of an error for the two."""
    plain = f"{one.sql} {op} {other.sql}"
    if not loses_digits([one, other]):
        return plain
    if is_number(one.type) and is_number(other.type):
        floats = [value.type in FLOATS for value in (one, other)]
        if floats == [True, False] or (
            not any(floats) and digits_of(one.digits)[0] < digits_of(other.digits)[0]
        ):
            one, op, other = other, _FLIPPED[op], one
        return (_beside_a_float if any(floats) else _of_decimals)(one, op, other)
    if is_number(one.type) or is_number(other.type):
        return _beside_a_text(one, op, other, unsure)
    differ = {"=": "false", "<>": "true"}.get(op) or unsure(one, other)
    made = _one_type_of([one.type, other.type])
    pairs = [_cast_and_same(value.sql, value.type, made) for value in (one, other)]
    left, right = (cast for cast, _ in pairs)
    same = " AND ".join(same for _, same in pairs)
    null = f"{one.sql} IS NULL OR {other.sql} IS NULL"
    return f"CASE WHEN {null} THEN NULL WHEN {same} THEN {left} {op} {right} ELSE {differ} END"


def _beside_a_text(one: Value, op: str, other: Value, unsure: Callable[[Value, Value], str]) -> str:
    """`compared`, of a text and a number, in either order. DuckDB makes the text one of the
    number's type, and that tells unless the two are then equal and the text had more digits. It is
    not equal then, and read with more places to say which comes first."""
    text, number = (other, one) if is_number(one.type) else (one, other)
    close = f"TRY_CAST({text.sql} AS {number.type}) = {number.sql}"
    differ = {"=": "false", "<>": "true"}.get(op)
    if differ is None:
        places = 0 if number.type in FLOATS else digits_of(number.type)[1]
        finer = f"DECIMAL({DECIMAL_DIGITS},{max(places, DECIMAL_DIGITS // 2)})"
        read = Value(f"TRY_CAST({text.sql} AS {finer})", finer)
        sides = (read, number) if text is one else (number, read)
        differ = (
            f"CASE WHEN ({_loses(text.sql, finer)}) IS NOT FALSE THEN {unsure(one, other)} "
            f"ELSE {compared(sides[0], op, sides[1], unsure)} END"
        )
    return (
        f"CASE WHEN {_loses(text.sql, number.type)} AND {close} THEN {differ} "
        f"ELSE {one.sql} {op} {other.sql} END"
    )


def _beside_a_float(exact: Value, op: str, other: Value) -> str:
    """`compared`, of a number that is kept digit by digit and a FLOAT or a DOUBLE. The closest one
    to the first tells unless it is the second: then the two are compared as the first's type has
    them, and a second too large for that is the larger one."""
    close = as_number(exact.sql, exact.digits, other.type)
    there = as_number(other.sql, other.type, exact.digits)
    beyond = {"=": "false", "<>": "true", "<": f"{other.sql} > 0", ">": f"{other.sql} < 0"}
    return (
        f"CASE WHEN {close} = {other.sql} "
        f"THEN coalesce({exact.sql} {op} {there}, {beyond.get(op) or beyond[op[0]]}) "
        f"ELSE {close} {op} {other.sql} END"
    )


def _of_decimals(one: Value, op: str, other: Value) -> str:
    """`compared`, of two numbers that are kept digit by digit. `one` may have more digits before
    the point than are left beside the other's places: then it is further from 0 than any other."""
    made = one_type([one.digits, other.digits])
    cast = f"TRY_CAST({one.sql} AS {made})"
    beyond = {"=": "false", "<>": "true", "<": f"{one.sql} < 0", ">": f"{one.sql} > 0"}
    return (
        f"CASE WHEN {one.sql} IS NOT NULL AND {other.sql} IS NOT NULL AND {cast} IS NULL "
        f"THEN {beyond.get(op) or beyond[op[0]]} ELSE {cast} {op} {other.sql} END"
    )


def among(one: Value, values: Sequence[Value], unsure: Callable[[Value, Value], str]) -> str:
    """The SQL of whether `one` is one of `values`, as `compared` has two of them equal. Those that
    DuckDB compares without a loss are in one `IN`. So are the others beside a number, each as the
    same number of its type: a value written out is made one once, and not for each row."""
    kept: dict[str, Value] = {one.digits: one}  # a value of each type of theirs
    together, alone = [], []
    for value in values:
        if loses_digits([*kept.values(), value]):
            alone.append(value)
        else:
            kept.setdefault(value.digits, value)
            together.append(value.sql)
    tests = [f"{one.sql} IN ({', '.join(together)})"] if together else []
    if alone and is_number(one.type):
        same = ", ".join(the_same(value.sql, value.digits, one.type) for value in alone)
        null = " OR ".join(f"{value.sql} IS NULL" for value in (one, *alone))
        tests.append(
            f"CASE WHEN {one.sql} IN ({same}) THEN true WHEN {null} THEN NULL ELSE false END"
        )
    else:
        tests += [f"({compared(one, '=', value, unsure)})" for value in alone]
    return " OR ".join(tests)


def item_of(type_: str) -> str | None:
    """The type of a list's items; None for a type that is no list."""
    return _inside(type_)[1].get("") if _LIST_OF.search(type_) else None


def list_has(function: str, values: Value, of: str, one: Value) -> str:
    """The SQL of DuckDB's `function` (`list_contains`) for a list `values`, whose items are of the
    type `of`, and `one`, which it makes one of them: false when that type has no such number."""
    same = the_same(one.sql, one.digits, of)
    return (
        f"CASE WHEN {values.sql} IS NOT NULL AND {one.sql} IS NOT NULL AND ({same}) IS NULL "
        f"THEN false ELSE {function}({values.sql}, {same}) END"
    )


# -- JSON in a text ---------------------------------------------------------------------------

# DuckDB reads the JSON, and takes without a word what is looked for here: a number with a point or
# an exponent, which it makes a DOUBLE and so rounds; `NaN`, `Infinity` and a comma after the last
# value, which JSON has not; and a key that an object has twice, of which it gives the first and
# other readers the last. What a text may have of these one pattern finds, so most are read as fast
# as DuckDB reads them; only a text that has it is gone over.
_BEFORE_A_VALUE = r"(?:^|[:,\[])\s*"
_TEXT_BEGINS = r'"(?:[^"\\]|\\.)*'
_OUT_OF_TEXTS = rf'^(?:[^"]|{_TEXT_BEGINS}")*'  # all of a text of JSON up to there
_MAY_BE_LAX = rf"{_BEFORE_A_VALUE}-?(?i:nan|inf)|,\s*[\]}}]"
_LAX = rf"{_OUT_OF_TEXTS}(?:(?i:nan|inf)|,\s*[\]}}])"
# the numbers that a DOUBLE may not hold: of 16 signs and more, or with an exponent past its range
_LONG = r"-?[0-9.]{16,}(?:[eE][-+]?[0-9]+)?|-?[0-9.]+[eE][-+]?[0-9]{3,}"
_MAY_BE_LONG = rf"{_BEFORE_A_VALUE}(?:{_LONG})"
_VALUE_LONG = rf"({_BEFORE_A_VALUE})({_LONG})"
_TEXT_OR_LONG = rf'({_TEXT_BEGINS}")|({_LONG})'
_LONG_IN_A_TEXT = rf"{_OUT_OF_TEXTS}{_TEXT_BEGINS}[:,\[]\s*(?:{_LONG})"
# how a DOUBLE begins as DuckDB writes it, and a list or an object, which may have one in it
_MAY_BE_ROUNDED = r"^(?:-?[0-9]+[.eE]|[\[{])"
_LONGEST_PATTERN = 2_000  # signs: with some 10,000 a pattern takes a hundred times as long
# a key that stands in a text of JSON as it is, or with a `\u` in it
_PLAIN_KEY = re.compile(r'[^"\\/\x00-\x1f]{1,200}')
_PATH_PART = re.compile(
    r"""\.(?P<plain>[^.\[\]"*\\\0]+) | \."(?P<quoted>(?:[^"\\\0]|\\["\\])+)" | \[\#?-?[0-9]+\]""",
    re.VERBOSE,
)


def json_is_valid(text: str) -> str:
    """The SQL of whether `text` is JSON as the standard has it: null for a null. DuckDB's own
    `json_valid` takes `NaN`, `Infinity` and a comma after the last value too."""
    return f"(json_valid({text}) AND NOT {_matches(text, _LAX)})"


def keys_of_path(path: str) -> list[tuple[str, str]] | None:
    """Each key on DuckDB's way along `path`, after the path of the object it is in: `$.a.b` goes
    through `a` in `$` and `b` in `$.a`. None for a path that this can't be said of: one with a
    `*`, a JSON pointer, or what DuckDB refuses."""
    if path and path[0] not in "$/":  # the whole of it is one key, `a.b` too
        return None if set(path) & {'"', "\\", "\0"} else [("$", path)]
    keys: list[tuple[str, str]] = []
    at = len(path[:1])
    while at < len(path):
        part = _PATH_PART.match(path, at)
        if part is None or path[0] == "/":
            return None
        if key := part["plain"] or re.sub(r"\\(.)", r"\1", part["quoted"] or ""):
            keys.append((path[:at], key))
        at = part.end()
    return keys


def json_key_twice(text: str, keys: Sequence[tuple[str, str]] | None) -> str:
    """The SQL of whether an object in the JSON `text` has one of `keys` (`keys_of_path`) twice, or,
    when they are not known, any key: true, or else false, and null for a null."""
    if keys is None:
        objects = f"list_concat([json_keys({text})], json_keys({text}, '$..*'))"
        return f"len(list_filter({objects}, lambda x: len(x) <> len(list_distinct(x)))) > 0"
    if not keys:
        return "false"
    places, names = (", ".join(map(literal, some)) for some in zip(*keys, strict=True))
    same = f"list_filter(x, lambda key: key = [{names}][n])"
    objects = f"json_keys({text}, [{places}])"  # in one go: each call reads the text again
    return f"len(list_filter({objects}, lambda x, n: len({same}) > 1)) > 0"


def json_value(
    text: str,
    path: str,
    keys: Sequence[tuple[str, str]] | None,
    item: str,
    *,
    many: bool,
    broken: str,
    twice: str,
) -> str:
    """The SQL of the value at `path`, SQL too, in the JSON `text`, as a text with every digit; a
    list of them when `many`, as for a path with a `*`. `broken` is the SQL of the error for a text
    that is no JSON (`json_is_valid`), and `twice` of that for a key that is there twice
    (`json_key_twice`). `item` is what the names of a lambda's parameters may begin with.

    Each JSON function reads the text again, and holds what it read of some 2,000 rows. So the value
    is taken first, once, and what else there is to ask is asked only of the rows that may need it:
    for most that is nothing."""
    plain, value = f"json_extract_string({text}, {path})", f"{item}_value"
    lax, two = _matches(text, _LAX), json_key_twice(text, keys)
    exact = f"WHEN {_rounded(text, value, many)} THEN {_exact(text, path, item, many)}"
    looked = f"WHEN {lax} THEN {broken} WHEN {two} THEN {twice} {exact}"
    if keys is not None and all(_PLAIN_KEY.fullmatch(key) for _, key in keys):
        # an object with a key twice has it twice in its text, or one of the two with a \u in it
        names = dict.fromkeys(re.escape(key) for _, key in keys)
        pairs = "|".join([rf'"{name}"(?s:.*)"{name}"' for name in names] + [r"\\u"] * bool(names))
        if len(pairs) <= _LONGEST_PATTERN:
            two = f"{_matches(text, pairs)} AND {two}" if pairs else two
            odd = _matches(text, "|".join(filter(None, (_MAY_BE_LAX, _MAY_BE_LONG, pairs))))
            looked = (
                f"WHEN {odd} THEN (CASE WHEN {lax} THEN {broken} WHEN {two} THEN {twice} {exact} "
                f"ELSE {value} END)"
            )
    # TRY gives null for a text that is no JSON, but for a wrong path too. One that is worked out
    # for each row can still be wrong here, and DuckDB says so when it is asked again.
    value_or_error = value if keys is not None else f"coalesce({value}, {plain})"
    return (
        f"list_transform([TRY({plain})], lambda {value}: CASE "
        f"WHEN {value} IS NULL AND NOT json_valid({text}) THEN {broken} {looked} "
        f"ELSE {value_or_error} END)[1]"
    )


def json_value_of_ours(text: str, path: str, item: str, *, many: bool) -> str:
    """`json_value` of a `text` that DuckDB wrote itself (`to_json`), in which only the digits of a
    number can be lost as it is read again."""
    plain, value = f"json_extract_string({text}, {path})", f"{item}_value"
    exact = f"WHEN {_rounded(text, value, many)} THEN {_exact(text, path, item, many)}"
    return f"list_transform([{plain}], lambda {value}: CASE {exact} ELSE {value} END)[1]"


def json_whole(text: str, item: str, *, broken: str = "") -> str:
    """The SQL of the whole JSON `text` as DuckDB's `json` writes it, which leaves the blanks out,
    but with every digit: a number that DuckDB would round stands as it is written. `broken` is as
    in `json_value`, and "" for a text that DuckDB wrote itself (`to_json`). `item` is what the
    names of the lambdas' parameters may begin with.

    As there, the text is read once and first, and looked at after that. What it gives is right as
    it is for most texts with a long number too, as a program writes a float with no more digits
    than it needs. So that is asked before the text is gone over, which takes memory."""
    read, value = f"json({text})", f"{item}_value"
    kept = f"WHEN {_is_rounded(text, item)} THEN {_whole_exact(text, item)}"
    if broken:
        odd = _matches(text, f"{_MAY_BE_LAX}|{_MAY_BE_LONG}")
        read = f"TRY({read})"
        kept = (
            f"WHEN {value} IS NULL AND {text} IS NOT NULL THEN {broken} WHEN {odd} THEN "
            f"(CASE WHEN {_matches(text, _LAX)} THEN {broken} {kept} ELSE {value} END)"
        )
    return f"list_transform([{read}], lambda {value}: CASE {kept} ELSE {value} END)[1]"


def json_not_finite(text: str) -> str:
    """The SQL of whether a number in the JSON `text`, which DuckDB wrote itself (`to_json`), is a
    NaN or an infinite one: it writes both, and no JSON has them."""
    return f"CASE WHEN {_matches(text, _MAY_BE_LAX)} THEN {_matches(text, _LAX)} ELSE false END"


def holds_json(type_: str) -> bool:
    """Whether a value of the DuckDB type `type_` is JSON, or a list, a struct or a map with JSON in
    it: DuckDB's `to_json` reads that again, and rounds. A map's keys it writes as texts."""
    return _holds(type_, {"JSON"})


def may_be_not_finite(type_: str) -> bool:
    """Whether a value of the DuckDB type `type_` may be, or hold, a NaN or an infinite number,
    which `to_json` writes as a number: JSON that DuckDB made of one has it too."""
    return _holds(type_, {"JSON", *FLOATS})


def _holds(type_: str, wanted: Collection[str]) -> bool:
    kind, held = _inside(type_)
    values = [held["value"]] if kind == "MAP" else [*held.values()]
    return type_ in wanted or any(_holds(value, wanted) for value in values)


def json_written(value: str, type_: str, item: str) -> str:
    """The SQL of `value`, SQL too, of the DuckDB type `type_`, as DuckDB's `to_json` writes it, but
    with every digit of the JSON in it: as `json_whole` has it. `value` is named again and again.
    `item` is as in `json_whole`."""
    if type_ == "JSON":
        return json_whole(value, item)
    if not holds_json(type_):
        return f"to_json({value})"
    kind, held = _inside(type_)
    one = f"{item}_in"

    def text(part: str, of: str) -> str:
        return f"coalesce(CAST({json_written(part, of, one)} AS VARCHAR), 'null')"

    def joined(values: str, each: str) -> str:
        parts = f"list_transform({values}, lambda {one}: {each})"
        return f"coalesce(list_aggregate({parts}, 'string_agg', ','), '')"

    if kind == "[]":
        opened, inside, closed = "[", joined(value, text(one, held[""])), "]"
    elif kind == "MAP":
        key = f"to_json(CAST({one}.key AS VARCHAR))"
        each = f"{key} || ':' || {text(f'{one}.value', held['value'])}"
        opened, inside, closed = "{", joined(f"map_entries({value})", each), "}"
    else:
        fields = [
            f"to_json({literal(name)}) || ':' || {text(f'{value}[{literal(name)}]', of)}"
            for name, of in held.items()
        ]
        opened, inside, closed = "{", " || ',' || ".join(fields), "}"
    whole = f"CAST('{opened}' || {inside} || '{closed}' AS JSON)"
    return f"CASE WHEN {value} IS NOT NULL THEN {whole} END"


def _is_rounded(text: str, item: str) -> str:
    """Whether DuckDB rounds a number in the JSON `text`. A text that the JSON holds may have what
    only looks like one. Where DuckDB can't read that, TRY gives a null, which is not counted; else
    it may be counted, and the text is gone over for nothing."""
    part, written = f"{item}_part", f"{item}_written"
    long = f"regexp_extract_all({text}, {literal(_VALUE_LONG)}, 2)"
    other = (
        f"list_transform([TRY(CAST(json({part}) AS VARCHAR))], lambda {written}: "
        f"NOT ({_same_number(part, written)}))[1]"
    )
    return f"len(list_filter({long}, lambda {part}: {other})) > 0"


def _whole_exact(text: str, item: str) -> str:
    """The JSON `text` as DuckDB writes it, but for the numbers that it would round. Each number
    that may be one comes out of `json_marked` as it is written. The text is cut there, so each is
    asked about on its own, and one that loses no digit is as DuckDB writes it."""
    mark, part, written = f"{item}_mark", f"{item}_part", f"{item}_written"
    whole = f"CAST(json({json_marked(text, mark)}) AS VARCHAR)"
    bare = f"replace(replace({whole}, '\"' || {mark}, {mark}), {mark} || '\"', {mark})"
    number = (
        f"list_transform([CAST(json({part}) AS VARCHAR)], lambda {written}: "
        f"CASE WHEN {_same_number(part, written)} THEN {written} ELSE {part} END)[1]"
    )
    parts = (
        f"list_transform(string_split({bare}, {mark}), "
        f"lambda {part}, n: CASE WHEN n % 2 = 0 THEN {number} ELSE {part} END)"
    )
    # not array_to_string, which is a macro that works its list out twice
    joined = f"list_aggregate({parts}, 'string_agg', '')"
    return f"list_transform([md5({text})], lambda {mark}: {joined})[1]"


def _same_number(number: str, written: str) -> str:
    """Whether `written` is the same number as `number`, of which DuckDB made it. It wrote the
    DOUBLE that is nearest, which is never ten times as large: so they are the same when their
    digits are, from the first to the last that is no 0. Two easier questions go first, as a text
    can have thousands of numbers: whether it wrote the same, as it does most of them, and, without
    an exponent, whether it left out only zeros at the end."""

    def digits(one: str) -> str:
        return f"trim(replace(regexp_extract({one}, '[0-9.]+'), '.', ''), '0')"

    return (
        f"CASE WHEN {number} = {written} THEN true "
        f"WHEN {_matches(f'{number} || {written}', '[eE]')} "
        f"THEN {digits(number)} = {digits(written)} "
        f"ELSE starts_with({number}, {written}) "
        f"AND ltrim(substr({number}, length({written}) + 1), '0') = '' END"
    )


def _matches(text: str, pattern: str) -> str:
    return f"regexp_matches({text}, {literal(pattern)})"


def json_has_long(text: str) -> str:
    """The SQL of whether the JSON `text` may have a number that a DOUBLE rounds."""
    return _matches(text, _MAY_BE_LONG)


def json_marked(text: str, mark: str) -> str:
    """The SQL of the JSON `text` with each long number in it in quotes, so DuckDB reads it as the
    text it is written as, between two of `mark`, by which `json_unmarked` takes the quotes off
    again. The mark is the text's own MD5, and nobody knows how to write a text that holds its own:
    it stands in no text of the JSON's."""
    opened, closed = f"'\"' || {mark}", f"{mark} || '\"'"

    def quoted(pattern: str) -> str:
        """The text with quotes and marks round the second group of `pattern`, after the first."""
        return (
            f"regexp_replace({text}, {literal(pattern)}, "
            rf"'\1' || {opened} || '\2' || {closed}, 'g')"
        )

    # A text in the JSON may have such a number after a comma of its own. Then the texts are gone
    # over as wholes, each with both marks behind it, which takes some five times as long.
    whole = f"replace({quoted(_TEXT_OR_LONG)}, {opened} || {closed}, '')"
    held = _matches(text, _LONG_IN_A_TEXT)
    return f"CASE WHEN {held} THEN {whole} ELSE {quoted(_VALUE_LONG)} END"


def json_unmarked(value: str, mark: str) -> str:
    """The SQL of `value`, a text that came out of `json_marked`, with no mark left in it."""
    bare = f"replace(replace({value}, '\"' || {mark}, ''), {mark} || '\"', '')"
    return f"replace({bare}, {mark}, '')"


def _rounded(text: str, value: str, many: bool) -> str:
    """Whether DuckDB may have rounded a number in `value`, which it took out of the JSON `text`."""
    long = json_has_long(text)
    return long if many else f"{_matches(value, _MAY_BE_ROUNDED)} AND {long}"


def _exact(text: str, path: str, item: str, many: bool) -> str:
    """What is at `path` in the JSON `text`, with each digit. The mark is worked out once, not for
    each value of `many`."""
    mark = f"{item}_mark"
    taken = f"json_extract_string({json_marked(text, mark)}, {path})"
    value = json_unmarked(taken, mark)
    if many:
        value = f"list_transform({taken}, lambda {item}: {json_unmarked(item, mark)})"
    return f"list_transform([md5({text})], lambda {mark}: {value})[1]"
