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

`refuse_changes` is for who has to know before a server is asked: the console, which asks a person
for a yes on production, and asks for none on a text that is no read (`db.screen`). It refuses what
a text shows beyond doubt and `screen_sql` leaves to the server, which refuses each too: a WITH
that inserts, updates, deletes or merges, in a part of it or as its statement; `SELECT ... INTO`;
`FOR UPDATE` and `FOR SHARE`, which lock rows; and a second statement after a `;`.

`with_days` puts the day of each date word in a call's binds (`@last-month`), as a pipeline does.
`validate_binds` keeps a call's binds to values a ticket can carry: each named like an
identifier, with text, a number, true/false or null. A message names a bind by its name when
run history would keep that name, else by its place (`bind 2`): a key typed wrong can be a
value.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any, Protocol, cast

from toft.core.days import Dated, day_given, run_day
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
from toft.dispatch import SHORTCUT_WORDS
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


def refuse_changes(sql: str, platform: str) -> None:
    """READ_ONLY_SQL for what `screen_sql` refuses, and for a text that shows, though it starts as a
    query, that it does more than read (see the module)."""
    screen_sql(sql, platform)
    code = [t for t in sql_tokens(sql, platform) if t.kind != "comment"]
    parts = [t.text if t.kind in ("word", "other") else None for t in code]
    if (found := _second(parts)) is not None:
        why = "the SQL holds more than one statement: a run is of one"
    elif (found := _change(parts)) is not None:
        why = f"the SQL holds {parts[found]}, which changes data: only a query may run"
    elif (found := _into(parts)) is not None:
        why = "the SQL holds SELECT ... INTO, which makes a table: only a query may run"
    elif (found := _lock(parts)) is not None:
        word = "SHARE" if "SHARE" in parts[found : found + 3] else "UPDATE"
        why = f"the SQL holds FOR {word}, which locks the rows it reads: only a query may run"
    if found is not None:
        raise placed(read_only_sql(why), sql, platform, code[found].start, with_word=False)


type _Parts = Sequence[str | None]  # a word in upper case, a sign, or None for a quoted part
_NAMED_SO = (".", "AS")  # what stands before a word that is a name, whatever word it is


def _second(parts: _Parts) -> int | None:
    """Where a statement after the first one begins."""
    ended = parts.index(";") if ";" in parts else len(parts)
    return next((i for i in range(ended, len(parts)) if parts[i] != ";"), None)


def _change(parts: _Parts) -> int | None:
    """The word of a WITH that changes data: DELETE FROM and UPDATE ... SET where a statement
    begins, as both words may be names; INSERT, MERGE and REPLACE wherever INTO follows, as that
    is never one."""
    # of the text and of each open bracket: whether its statement, after a WITH's parts, has begun
    begun = [parts[0] != "WITH"]
    for i, part in enumerate(parts):
        after = parts[i + 1] if i + 1 < len(parts) else None
        starts = parts[i - 1] == "(" or not begun[-1]
        if part == "(":
            begun.append(after != "WITH")
        elif part == ")" and len(begun) > 1:
            begun.pop()
        elif part in ("INSERT", "MERGE", "REPLACE"):
            if after == "INTO" or (part == "INSERT" and after == "OR"):
                return i
        elif part == "DELETE":
            if starts and after == "FROM":
                return i
        elif part == "UPDATE":
            if starts and after not in ("AS", "(") and _sets(parts, i):
                return i
        elif part in ("SELECT", "VALUES", "TABLE") and after != "AS":
            begun[-1] = True
    return None


def _sets(parts: _Parts, start: int) -> bool:
    """Whether a SET follows in the same brackets, as in every UPDATE."""
    depth = 0
    for part in parts[start:]:
        depth += (part == "(") - (part == ")")
        if depth < 0:
            return False
        if part == "SET" and not depth:
            return True
    return False


def _into(parts: _Parts) -> int | None:
    found = (i for i, part in enumerate(parts) if part == "INTO" and i)
    return next((i for i in found if parts[i - 1] not in _NAMED_SO), None)


_LOCKS = (("UPDATE",), ("SHARE",), ("NO", "KEY", "UPDATE"), ("KEY", "SHARE"))
_QUERY = ("SELECT", "WITH", "VALUES", "TABLE", "(")  # what a query in brackets begins with


def _lock(parts: _Parts) -> int | None:
    """The FOR that locks what a query reads. Another one stands in brackets that hold no query:
    `substring(name FOR share)`, `PIVOT (sum(a) FOR share IN (1, 2))`."""
    begins = [0]  # of the text and of each open bracket: its first word
    for i, part in enumerate(parts):
        if part == "(":
            begins.append(i + 1)
        elif part == ")" and len(begins) > 1:
            begins.pop()
        elif part == "FOR" and parts[i - 1] not in _NAMED_SO and parts[begins[-1]] in _QUERY:
            words = tuple(parts[i + 1 : i + 4])
            if words[:1] in _LOCKS or words[:2] in _LOCKS or words in _LOCKS:
                return i
    return None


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


class _Dated(Protocol):
    """A call with binds, and the day that their date words count from."""

    @property
    def binds(self) -> Mapping[str, Any]: ...

    @property
    def today(self) -> str | None: ...


def with_days[P: _Dated](p: P) -> tuple[P, list[Dated]]:
    """`p`, whose binds are checked (`validate_binds`), with the day of each date word in them, and
    what became of each: the same in the plan and in the job, as both have the call's day."""
    today = None if p.today is None else run_day(p.today)  # none for a call without a word
    binds, dates = {}, []
    for place, (name, value) in enumerate(p.binds.items(), start=1):
        who = f"the {bind_label(name, place)}"
        binds[name], found = day_given(name, value, today, who=who, names=SHORTCUT_WORDS)
        dates += [found] if found else []
    return cast(P, dataclasses.replace(cast(Any, p), binds=binds)), dates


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
