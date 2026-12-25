"""What a refused query of the lakes says: the line, the word and a sentence in plain words, and
never DuckDB's message, which can repeat a value that the query quotes.

A text DuckDB cannot read comes with its place as data (`json_serialize_sql`, which counts bytes
of UTF-8). For a name it does not know there is no place anywhere (DuckDB 2.0), so the name that
its message says is looked for in the text: that is all of the message that is used.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import Any

from toft.core.errors import HandlerError, did_you_mean
from toft.core.sql import SQL_ERROR, Stoppable, calculation_hint, ident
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
    NameOf,
    column_at,
    letters_in,
    refused_sql,
    signs_of,
    wheres_of,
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
    )
)
_SIGN = re.compile(r"[-+*/%=<>]")


def unread(con: Stoppable[Any], sql: str) -> HandlerError:
    """What is wrong with a `sql` that DuckDB cannot read."""
    rows = con.execute("SELECT json_serialize_sql(?)", [sql]).fetchall()
    position = json.loads(rows[0][0]).get("position") if rows else None
    at = letters_in(sql, int(position)) if str(position).isdigit() else None
    return refused_sql(sql, DUCKDB, NOT_READ, at)


def wrong_sql(
    con: Stoppable[Any],
    exc: BaseException,
    sql: str,
    views: Sequence[TableRef],
    columns: Iterable[str],
) -> HandlerError:
    """What is wrong with a `sql` that DuckDB read and cannot run over `views` (`exc`, a catalog
    or a binder error). `columns` are those of the tables it names."""
    said = str(exc)
    kind, _, words = said.partition(": ")
    for pattern, fault in _FAULTS:
        if found := pattern.match(words):
            parts = found.groupdict()
            name = ".".join(filter(None, (parts.get("table"), parts.get("name"))))
            at = _place(con, sql, fault, name, said) if name else None
            return refused_sql(
                sql, DUCKDB, fault, at, hint=_hint(fault, name, words, views, columns)
            )
    return refused_sql(sql, DUCKDB, _OTHER, None, kind)


def _place(con: Stoppable[Any], sql: str, fault: Fault, name: str, said: str) -> int | None:
    """The letter of `sql`, from 0, that `fault` is about; None when that is not sure."""
    if fault in (NO_COLUMN, TWO_COLUMNS, NOT_GROUPED):
        return column_at(sql, DUCKDB, name, lambda text: _said(con, text) == said)
    if _SIGN.fullmatch(name):
        signs = signs_of(sql, DUCKDB, name)
        return signs[0] if len(signs) == 1 else None
    of: NameOf = "function" if fault in (NO_FUNCTION, OTHER_TYPES) else "any"
    if fault in (_OWNER, _NO_TYPE):
        of = "type" if fault is _NO_TYPE else "owner"
    wheres = wheres_of(sql, DUCKDB, name, of)
    # what is missing is so wherever it stands; not so a function that takes no such value
    sure = wheres and (fault is not OTHER_TYPES or len(wheres) == 1)
    return wheres[0][0] if sure else None


def _said(con: Stoppable[Any], sql: str) -> str:
    """What DuckDB says of `sql` as it looks its names up, "" when it can: nothing of it runs."""
    try:
        con.run(lambda db: db.sql(sql))
    except Exception as exc:  # the driver's boundary: any error of it says that it can't
        return str(exc)
    return ""


def _hint(
    fault: Fault, name: str, words: str, views: Sequence[TableRef], columns: Iterable[str]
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
        near = _closest(name, views)
        where = (
            f"The query can read: {listed([shown(v) for v in views])}."
            if views
            else "No lake has a readable table yet."
        )
        return (
            f"{f'{near} ' if near else ''}{where} See the lakes' tables with: toft dataset tables"
        )
    return (fault is OTHER_TYPES and calculation_hint(words)) or fault.hint


def _closest(name: str, views: Sequence[TableRef]) -> str:
    """`Did you mean "a"."t"?` for the view closest to `name` (`alias.table`, or a table
    name alone: DuckDB names an unknown table without its schema), or "" for none."""
    by_name: dict[str, TableRef] = {}
    for view in views:  # the first view of a table name, by alias
        by_name.setdefault(view.name if "." in name else view.table, view)
    near = did_you_mean(name, by_name)  # `Did you mean `<name>`?`
    return f"Did you mean {shown(by_name[near.split('`')[1]])}?" if near else ""


def shown(ref: TableRef) -> str:
    """A view's name as SQL: "alias"."table"."""
    return f"{ident(ref.alias)}.{ident(ref.table)}"
