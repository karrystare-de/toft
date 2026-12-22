"""What a fetch or a download runs of the caller's own SQL: one query, its binds apart (light:
no driver).

`refuse_writes` is the first guard, run while the call is planned in main and again in the
runtime: the SQL must start with a word that starts a query (`SELECT` or `WITH`; `VALUES`
and PostgreSQL's `TABLE` too), after any comments and opening brackets; on Oracle a `WITH`
may not declare PL/SQL (`WITH FUNCTION ...`). Anything else is READ_ONLY_SQL before it
reaches a server. It is not the only guard, since text can't say all a query does: each
engine runs the query on a connection that refuses writes (the design, db: "The connection
refuses changes itself"), and only a login whose role may only read stops a function that
writes in a transaction of its own.

`check_binds` keeps a call's binds to values a ticket can carry: each named like an
identifier, with text, a number, true/false or null. Messages name a bind, never its value.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft_db.configs import ORACLE, POSTGRES

READ_ONLY_SQL = "READ_ONLY_SQL"
# the words a query may start with, by platform (SQLite's are the default)
_STARTS = {
    ORACLE: ("SELECT", "WITH"),
    POSTGRES: ("SELECT", "WITH", "VALUES", "TABLE"),
}
_DEFAULT_STARTS = ("SELECT", "WITH", "VALUES")
# words a statement that is no query starts with: a refusal names one of these, never another
# word, which could be a value typed in the wrong place
_STATEMENTS = frozenset({
    "ALTER", "ANALYZE", "ATTACH", "AUDIT", "BEGIN", "CALL", "CHECKPOINT", "CLUSTER", "COMMENT",
    "COMMIT", "COPY", "CREATE", "DEALLOCATE", "DECLARE", "DELETE", "DETACH", "DISCARD", "DO",
    "DROP", "EXEC", "EXECUTE", "EXPLAIN", "FLASHBACK", "GRANT", "IMPORT", "INSERT", "LISTEN",
    "LOAD", "LOCK", "MERGE", "NOTIFY", "PRAGMA", "PREPARE", "PURGE", "REFRESH", "REINDEX",
    "RELEASE", "RENAME", "REPLACE", "RESET", "REVOKE", "ROLLBACK", "SAVEPOINT", "SECURITY",
    "SET", "SHOW", "START", "TRUNCATE", "UNLISTEN", "UPDATE", "UPSERT", "VACUUM"
})  # fmt: skip
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_$#]*")
_BIND_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
_ONE_QUERY = (
    "A fetch or a download runs one query: SELECT ... or WITH ... SELECT ..., nothing that "
    "changes, sets or calls anything. Change data with the database's own tools."
)


def refuse_writes(sql: str, platform: str) -> None:
    """READ_ONLY_SQL unless `sql` starts like a query on `platform` (see the module)."""
    words = _words(sql, nested=platform == POSTGRES)
    first = next(words, None)
    starts = _STARTS.get(platform, _DEFAULT_STARTS)
    if first is None:
        raise _refused("the SQL is empty, or holds comments only")
    if first not in starts:
        said = f"starts with {first}" if first in _STATEMENTS else "is not a query"
        raise _refused(f"the SQL {said}: only a query ({' or '.join(starts)} ...) may run here")
    if platform == ORACLE and first == "WITH":
        declared, after = next(words, None), next(words, None)
        if declared in ("FUNCTION", "PROCEDURE") and after != "AS":
            raise _refused(f"the SQL's WITH declares a PL/SQL {declared.lower()}, which may write")


def check_binds(binds: Mapping[str, Any]) -> None:
    """INVALID_PARAMS for a bind whose name is not an identifier, or whose value is not
    text, a number, true/false or null (a ticket carries JSON values only)."""
    for name, value in binds.items():
        if not isinstance(name, str) or not _BIND_NAME.fullmatch(name):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"bind {str(name)[:40]!r} is not a name of letters, digits and _",
                "Name each bind as the SQL does (:region on Oracle and SQLite, %(region)s on "
                "PostgreSQL): binds={'region': 'EU'}.",
            )
        if value is not None and not isinstance(value, str | int | float | bool):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"bind `{name}` is a {type(value).__name__}: a bind is text, a number, "
                "true/false or null",
                "Pass a date or a decimal as text and convert it in the query, e.g. "
                "TO_DATE(:day, 'YYYY-MM-DD') on Oracle or CAST(%(day)s AS date) on PostgreSQL.",
            )


def _refused(why: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, READ_ONLY_SQL, why, _ONE_QUERY)


def _words(sql: str, *, nested: bool) -> Iterator[str]:
    """The SQL's words in upper case, from the start, skipping blanks, comments (`--` to the
    end of the line; `/* */`, nested when `nested`, as PostgreSQL reads them) and brackets. It
    stops at anything else (a quote, a number, an operator): only the first words matter."""
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace() or ch == "(":
            i += 1
        elif sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end < 0 else end + 1
        elif sql.startswith("/*", i):
            i = _comment_end(sql, i, nested)
        elif found := _WORD.match(sql, i):
            yield found.group().upper()
            i = found.end()
        else:
            return


def _comment_end(sql: str, start: int, nested: bool) -> int:
    """Where the `/* ... */` comment at `start` ends (the end of the SQL when it never does)."""
    depth, i = 0, start
    while i < len(sql):
        if sql.startswith("/*", i) and (nested or depth == 0):
            depth, i = depth + 1, i + 2
        elif sql.startswith("*/", i):
            depth, i = depth - 1, i + 2
            if depth == 0:
                return i
        else:
            i += 1
    return len(sql)
