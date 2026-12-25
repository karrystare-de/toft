"""What a fetch or a download runs of the caller's own SQL: one query, its binds apart (light:
no driver).

`screen_sql` reads the SQL as the platform's parser would split it (`toft.core.sql_text`), while
the call is planned in main and again in the runtime. It refuses with READ_ONLY_SQL, before the
SQL reaches a server:
- SQL that does not start with a word a query starts with (`SELECT`, `WITH`; `VALUES` and
  PostgreSQL's `TABLE` too), after any comments and opening brackets;
- on Oracle, PL/SQL declared in the query (`WITH FUNCTION`, `WITH PROCEDURE`, at any depth),
  and the `WITH_PLSQL` hint, in the SQL or in a comment: a function declared there may write
  in a transaction of its own, which a read-only transaction does not stop;
- a sequence's `NEXTVAL`, outside strings and comments: it advances the sequence;
- a quote, a quoted name or a comment that never ends, which would hide what follows.

It is not the only guard, since text can't say all a query does: each engine runs the query
where the server refuses writes (the design, db: "The connection refuses changes itself"),
and only a login that may only read stops what a function the query calls does on its own.

`validate_binds` keeps a call's binds to values a ticket can carry: each named like an
identifier, with text, a number, true/false or null. A message names a bind by its name when
run history would keep that name, else by its place (`bind 2`): a key typed wrong can be a
value.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql_text import (
    BIND_NAME,
    ORACLE,
    POSTGRES,
    STRAY_PERCENT,
    SqlToken,
    UnendedSql,
    bind_label,
    has_stray_percent,
    placed,
    sql_tokens,
    sql_words,
)
from toft_db.errors import read_only_sql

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
_PLSQL = frozenset({"FUNCTION", "PROCEDURE"})


def screen_sql(sql: str, platform: str) -> None:
    """READ_ONLY_SQL for SQL `platform` would run as something other than a plain query (see
    the module). Messages name the words that refused it, never the SQL's other text."""
    try:
        tokens = list(sql_tokens(sql, platform))
    except UnendedSql as exc:
        error = read_only_sql(f"the SQL holds {exc.what} that never ends")
        raise placed(error, sql, platform, exc.start) from None
    code = [t for t in tokens if t.kind != "comment"]
    _refuse_first(code, sql, platform)
    if platform == ORACLE:
        _refuse_plsql([t.text if t.kind == "word" else None for t in code], "the SQL")
        for comment in (t for t in tokens if t.kind == "comment"):
            _refuse_plsql(sql_words(comment.text, platform), "a comment in the SQL")
    if advances := next((t for t in code if _advances(t, platform)), None):
        error = read_only_sql("the SQL reads a sequence's NEXTVAL, which advances the sequence")
        raise placed(error, sql, platform, advances.start, with_word=False)


def validate_binds(binds: Mapping[str, Any], *, sql: str | None, platform: str) -> None:
    """INVALID_PARAMS for a bind whose name is not an identifier, or whose value is not text,
    a number, true/false or null (a ticket carries JSON values only); on PostgreSQL, for a %
    in SQL with binds that psycopg would read as a bind."""
    for place, (name, value) in enumerate(binds.items(), start=1):
        label = bind_label(name, place)
        if not isinstance(name, str) or not BIND_NAME.fullmatch(name):
            raise _invalid(
                f"{label} is not named with letters, digits and _",
                "Name each bind as the SQL does (:region on Oracle and SQLite, %(region)s on "
                "PostgreSQL): binds={'region': 'EU'}.",
            )
        if value is not None and not isinstance(value, str | int | float | bool):
            raise _invalid(
                f"{label} is a {type(value).__name__}: a bind is text, a number, true/false "
                "or null",
                "Pass a date or a decimal as text and convert it in the query, e.g. "
                "TO_DATE(:day, 'YYYY-MM-DD') on Oracle or CAST(%(day)s AS date) on PostgreSQL.",
            )
    if platform == POSTGRES and binds and sql is not None and has_stray_percent(sql):
        raise _invalid(*STRAY_PERCENT)


def _refuse_first(code: list[SqlToken], sql: str, platform: str) -> None:
    first = next((t for t in code if t.text != "("), None)
    starts = _STARTS.get(platform, _DEFAULT_STARTS)
    if first is None:
        raise read_only_sql("the SQL is empty, or holds comments only")
    if first.kind != "word" or first.text not in starts:
        named = first.kind == "word" and first.text in _STATEMENTS
        said = f"starts with {first.text}" if named else "is not a query"
        error = read_only_sql(f"the SQL {said}: only a query ({' or '.join(starts)} ...) may run")
        raise placed(error, sql, platform, first.start, with_word=False)


def _refuse_plsql(words: Sequence[str | None], where: str) -> None:
    """Oracle's PL/SQL in a query: WITH FUNCTION or WITH PROCEDURE (not a WITH that names a
    subquery `function`: WITH function AS (...)), and the WITH_PLSQL hint. `words` has None for
    a part that is no word."""
    for i, word in enumerate(words):
        if word == "WITH_PLSQL":
            raise read_only_sql(f"{where} holds the WITH_PLSQL hint, which lets it declare PL/SQL")
        declared = words[i + 1] if i + 1 < len(words) else None
        after = words[i + 2] if i + 2 < len(words) else None
        if word == "WITH" and declared in _PLSQL and after != "AS":
            raise read_only_sql(
                f"{where} declares a PL/SQL {declared.lower()} (WITH {declared}), which can write"
            )


def _advances(token: SqlToken, platform: str) -> bool:
    """A sequence's NEXTVAL: the word, or on Oracle the quoted name "NEXTVAL", which is it."""
    if token.kind == "word":
        return token.text == "NEXTVAL"
    return platform == ORACLE and token.kind == "name" and token.text == "NEXTVAL"


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
