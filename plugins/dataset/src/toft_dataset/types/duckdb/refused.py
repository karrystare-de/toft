"""What a refused query of the lakes says: the line, the word and a sentence in plain words, and
never DuckDB's message, which can repeat a value that the query quotes.

The place is DuckDB's own: with `errors_as_json` an error has it as data, in bytes of UTF-8, for a
text it cannot read and for most of what it cannot run (DuckDB 2.0). The word is taken from the
query at that place. Of the message only the kind of mistake and the wrong name are read: a place
where that name does not stand is none, as DuckDB writes some functions of its own with others
(`list_max`) and then gives a place in that text. With no place, no line is said.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from toft.core.errors import HandlerError, did_you_mean
from toft.core.redact import redact
from toft.core.sql import (
    SQL_ERROR,
    Stoppable,
    calculation_hint,
    data_of,
    ident,
    sql_error,
    words_of,
)
from toft.core.sql_text import (
    DUCKDB,
    MISPLACED,
    NO_COLUMN,
    NO_FUNCTION,
    NO_TABLE,
    NOT_GROUPED,
    NOT_READ,
    OTHER_TYPES,
    OTHER_WIDTHS,
    TWO_COLUMNS,
    Fault,
    letters_in,
    name_at,
    names_of,
    refused_sql,
    sql_tokens,
)
from toft_dataset.refs import TableRef, listed

# a table whose name stands before a column's: `x` of `x.id`
_OWNER = replace(NO_TABLE, why="the query reads no table or view of this name")
_NO_TYPE = Fault(
    "NO_SUCH_TYPE",
    "there is no such type",
    "Look at how it is written: VARCHAR, INTEGER, DECIMAL(12, 2), DATE, TIMESTAMP.",
)
_OTHER = Fault(
    SQL_ERROR,
    "DuckDB cannot run it as it is written",
    "Run a smaller part of it to find what is wrong. DuckDB's own words are not kept, as they can "
    "repeat a value of the query's.",
)
_NO_TRAVEL = Fault(
    SQL_ERROR,
    "a lake table has no `AT`",
    'An older version has a name of its own, in quotes: "sales"."orders@3".',
)
_DEPTH = "Max expression depth limit"  # of its own, however a query is written: `sql_error` says it
# DuckDB's words for what is wrong, from the start of its message; `name` is the wrong one
_FAULTS: tuple[tuple[re.Pattern[str], Fault], ...] = tuple(
    (re.compile(words), fault)
    for words, fault in (
        (r'Referenced column "(?P<name>.+?)" (?:was )?not found', NO_COLUMN),
        (
            r'(?:Table|Values list) "(?P<table>.+?)" does not have a column named "(?P<name>.+?)"',
            NO_COLUMN,
        ),
        (r'Column "(?P<name>.+?)" (?:in EXCLUDE list not found|does not exist on)', NO_COLUMN),
        (r'Table with name "?(?P<name>[^"!]+?)"? does not exist', NO_TABLE),
        (r'Referenced table "(?P<name>.+?)" not found', _OWNER),
        (
            r'\w+ Function with name "?(?P<name>[^"\s!]+)"? (?:does not exist|is not in)',
            NO_FUNCTION,
        ),
        (r'Type with name "?(?P<name>[^"\s!]+)"? does not exist', _NO_TYPE),
        (r'Ambiguous reference to column name "(?P<name>.+?)"', TWO_COLUMNS),
        (r'column "(?P<name>.+?)" must appear in the GROUP BY', NOT_GROUPED),
        (r"\w+ clause cannot contain aggregates|aggregate function calls cannot be", MISPLACED),
        (r"No function matches the given name and argument types '(?P<name>[^(]+)\(", OTHER_TYPES),
        (r"Could not choose a best candidate function .+? \"(?P<name>[^(]+)\(", OTHER_TYPES),
        (r"Cannot (?:compare|mix) values of type", OTHER_TYPES),
        (r"Set operations can only apply|Subquery returns \d+ columns", OTHER_WIDTHS),
        (r"Catalog type does not support time travel", _NO_TRAVEL),
    )
)
_SIGN = re.compile(r"\W+")
# what DuckDB calls the functions that a query writes in words or signs of another kind
_WRITTEN_AS = {
    "~~": "LIKE",
    "!~~": "LIKE",
    "~~*": "ILIKE",
    "!~~*": "ILIKE",
    "date_part": "EXTRACT",
    "regexp_full_match": "SIMILAR",
    "regexp_matches": "~",
    "array_extract": "[",
}
_MACROS = "SELECT DISTINCT function_name FROM duckdb_functions() WHERE function_type LIKE '%macro'"
_ASKED = "EXPLAIN "
_VERSION = re.compile(r"@\d{1,19}")  # of a table, as it follows the table's name
_COLON_BIND = re.compile(r":[A-Za-z_]")
_VERSION_AT_END = re.compile(r"(.*?)(@\d{1,19})?", re.DOTALL)


def unread(exc: BaseException, sql: str) -> HandlerError:
    """What is wrong with a `sql` that DuckDB cannot read (`exc`, a parser error). It is called
    misspelled only where DuckDB says at which place."""
    at = _letter(sql, data_of(exc).get("position"))
    if at is not None:
        hint = _unquoted_version(sql, at) or _other_bind(sql, at)
        return refused_sql(sql, DUCKDB, NOT_READ, at, hint=hint)
    if _DEPTH in words_of(exc):
        return sql_error(exc, sql)
    kind = words_of(exc).partition(": ")[0]
    return refused_sql(sql, DUCKDB, _OTHER, None, kind)


def _unquoted_version(sql: str, at: int) -> str:
    """A hint where a version is named as the command line names it (`sales.orders@3`), which SQL
    can't read; "" elsewhere. It has the names where those are plain words, as any refusal says."""
    version = _VERSION.match(sql, at)
    table = next((name for name in names_of(sql, DUCKDB) if name.end == at), None)
    if version is None or table is None:
        return ""
    written = sql[table.start : at]
    said = table.plain and len(table.parts) == 2 and redact(written) == written
    alias, name = table.parts if said else ("sales", "orders")
    view = shown(TableRef(alias, f"{name}{version[0]}"))
    escaped = view.replace('"', '\\"')
    return (
        f"An older version is named in quotes, its @ inside them: {view}. Windows PowerShell 5.1 "
        f"and cmd take such quotes away on their way here: write {escaped} there."
    )


def _other_bind(sql: str, at: int) -> str:
    """A hint where a bind is written as on a database (`:region`); "" elsewhere."""
    if _COLON_BIND.match(sql, at) is None:
        return ""
    return "Over the lakes a bind is written with a $: WHERE region = $region."


def wrong_version(error: HandlerError, alias: str) -> HandlerError:
    """`error` about a version that a query names, its hint with the name as SQL writes it: what
    it says of the command line and of Python (`sales.orders@3`) is no name in a query."""
    if not error.code.startswith("TABLE_VERSION_"):
        return error
    in_sql = re.compile(rf"\b{re.escape(alias)}\.([a-z0-9_-]+@\d+)")
    hint = in_sql.sub(lambda name: f"{ident(alias)}.{ident(name[1])}", error.hint)
    return HandlerError(error.category, error.code, error.message, hint)


def wrong_sql(
    con: Stoppable[Any],
    exc: BaseException,
    sql: str,
    binds: Mapping[str, Any],
    views: Sequence[TableRef],
    columns: Iterable[str],
) -> HandlerError:
    """What is wrong with a `sql` that DuckDB read and cannot run over `views` with the values
    `binds` (`exc`, a catalog or a binder error). `columns` are those of the tables it names."""
    asked = _asked(con, sql, binds)
    if type(asked) is type(exc):
        exc = asked
    if _DEPTH in words_of(exc):
        return sql_error(exc, sql)
    kind, _, words = words_of(exc).partition(": ")
    data = data_of(exc)
    for pattern, fault in _FAULTS:
        if found := pattern.match(words):
            parts = found.groupdict()
            wrong = data.get("name") or parts.get("name") or ""
            at = _place(con, sql, data, wrong)
            # `x.id`, where DuckDB says the table and the column apart
            name = ".".join(filter(None, (parts.get("table"), wrong)))
            lake = _lake_at(sql, at) if fault is NO_TABLE else ""
            hint = _hint(fault, name, words, views, columns, lake)
            return refused_sql(sql, DUCKDB, fault, at, name=wrong, hint=hint)
    return refused_sql(sql, DUCKDB, _OTHER, _place(con, sql, data, ""), kind)


def _lake_at(sql: str, at: int | None) -> str:
    """The lake that `sql` writes before the table at `at`: DuckDB says the table's name alone."""
    there = None if at is None else name_at(sql, DUCKDB, at)
    return there.parts[-2] if there and len(there.parts) > 1 else ""


def _asked(con: Stoppable[Any], sql: str, binds: Mapping[str, Any]) -> BaseException | None:
    """DuckDB's refusal of `sql` with its place, None when it takes it. It gives none to a query
    that is asked for as rows are (a relation). Nothing of it runs: only its plan is asked for."""
    try:
        con.execute(f"{_ASKED}{sql}", *([dict(binds)] if binds else []))
    except Exception as exc:  # the driver's boundary: any error of it is an answer
        return exc
    return None


def _place(con: Stoppable[Any], sql: str, data: Mapping[str, Any], name: str) -> int | None:
    """The letter of `sql`, from 0, that DuckDB's error is about: where `data` says, when what
    stands there is `name`, the one that is wrong. With no name to hold it against, a place in a
    query that calls a macro of DuckDB's may be one in the macro's own text, and is none."""
    start, size = _location(data)
    if start is None:
        return None
    at, end = _letter(sql, start - len(_ASKED)), _letter(sql, start - len(_ASKED) + size)
    if at is None or end is None:
        return None
    if not name:
        return at if not _calls_a_macro(con, sql) else None
    written = _WRITTEN_AS.get(name.casefold(), name)
    if _SIGN.fullmatch(written):  # its place, or that of all it stands in: `id % note`
        return _sign(sql, written, at, end)
    there = name_at(sql, DUCKDB, at)
    # of `o.regin` it says `regin`, and of `x.id` that there is no `x`
    named = there and f".{written.casefold()}." in f".{'.'.join(there.parts)}."
    return at if named else None


def _sign(sql: str, sign: str, start: int, end: int) -> int | None:
    """Where `sign` (`-`, `//`) stands in `sql` from letter `start`: there, or else the one time
    that it does before `end`."""
    signs = [token.start for token in sql_tokens(sql, DUCKDB) if token.kind == "other"]
    found = [at for at in signs if sql.startswith(sign, at) and (at == start or start < at < end)]
    return found[0] if start in found or len(found) == 1 else None


def _location(data: Mapping[str, Any]) -> tuple[int | None, int]:
    """The first byte of what an error is about, and how many there are."""
    try:
        start, size = json.loads(data["location"])
        return int(start), int(size)
    except (KeyError, TypeError, ValueError):
        return None, 0


def _letter(sql: str, size: Any) -> int | None:
    return letters_in(sql, int(size)) if str(size).isdecimal() else None


def _calls_a_macro(con: Stoppable[Any], sql: str) -> bool:
    macros = {str(name).casefold() for (name,) in con.execute(_MACROS).fetchall()}
    return any(name.parts[-1] in macros for name in names_of(sql, DUCKDB))


def _hint(
    fault: Fault,
    name: str,
    words: str,
    views: Sequence[TableRef],
    columns: Iterable[str],
    lake: str,
) -> str:
    if fault is NO_COLUMN:
        near = did_you_mean(name.rpartition(".")[2], columns)
        see = "See a table's columns with: toft dataset show alias.table"
        return f"{near or fault.hint} {see}"
    if fault is NO_FUNCTION:
        return (
            "The function is not available in the SQL sandbox: it loads no extension and reads "
            "no file (delta_scan, read_csv and the like), so only DuckDB's built-in functions "
            "run, over the lakes' views."
        )
    if fault in (NO_TABLE, _OWNER):
        near = _closest(name, views, lake)
        where = (
            f"The query can read: {listed([shown(v) for v in views])}."
            if views
            else "No lake has a readable table yet."
        )
        return (
            f"{f'{near} ' if near else ''}{where} See the lakes' tables with: toft dataset tables"
        )
    return (fault is OTHER_TYPES and calculation_hint(words)) or fault.hint


def _closest(name: str, views: Sequence[TableRef], lake: str) -> str:
    """`Did you mean "a"."t"?` for the view closest to `name` (`alias.table`, or a table
    name alone: DuckDB names an unknown table without its schema), or "" for none. A version
    that `name` ends with (`@3`) stays: the table as it is now is another one. A table of `lake`,
    the one written before it, or of the lake closest to that comes before another lake's."""
    name, version = _VERSION_AT_END.fullmatch(name).groups("")
    aliases = {view.alias: view.alias for view in views}
    meant = lake if lake in aliases else _near(lake, aliases)
    for these in ([view for view in views if view.alias == meant], views):
        by_name: dict[str, TableRef] = {}
        for view in these:  # the first view of a table name, by alias
            by_name.setdefault(view.name if "." in name else view.table, view)
        if (view := _near(name, by_name)) is not None:
            return f"Did you mean {shown(TableRef(view.alias, view.table + version))}?"
    return ""


def _near[Found](name: str, by_name: Mapping[str, Found]) -> Found | None:
    near = did_you_mean(name, by_name)  # `Did you mean `<name>`?`
    return by_name[near.split("`")[1]] if near else None


def shown(ref: TableRef) -> str:
    """A view's name as SQL: "alias"."table"."""
    return f"{ident(ref.alias)}.{ident(ref.table)}"
