"""What a fetch or a download runs of the caller's own SQL: one query, its binds apart (light:
no driver).

`screen_sql` reads the SQL as the platform's parser would split it, into words, quoted names,
strings and comments, while the call is planned in main and again in the runtime. It refuses
with READ_ONLY_SQL, before the SQL reaches a server:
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

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import redact
from toft_db.configs import ORACLE, POSTGRES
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
_BIND_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
# psycopg reads each % of a query with binds: %% is one %, %(name)s (or b, t) a bind
_PSYCOPG_PERCENT = re.compile(r"%(?:%|\([^)]*\)[sbt])")
_Q_CLOSE = {"[": "]", "{": "}", "<": ">", "(": ")"}
_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")

_Kind = Literal["word", "name", "string", "comment", "other"]


@dataclass(frozen=True, slots=True)
class _Token:
    kind: _Kind
    text: str  # a word in upper case; a quoted name's or a comment's text; else its character


@dataclass(frozen=True, slots=True)
class _Dialect:
    """How one platform's parser splits SQL."""

    word: re.Pattern[str]
    names: Mapping[str, str]  # a quoted name's opening character, and its closing one
    nested_comments: bool = False  # PostgreSQL: /* /* */ */ is one comment
    q_quotes: bool = False  # Oracle: q'[...]', nq'{...}'
    e_strings: bool = False  # PostgreSQL: E'it\'s'
    dollar_quotes: bool = False  # PostgreSQL: $$ ... $$, $tag$ ... $tag$


_DIALECTS = {
    ORACLE: _Dialect(re.compile(r"[A-Za-z][A-Za-z0-9_$#]*"), {'"': '"'}, q_quotes=True),
    POSTGRES: _Dialect(
        re.compile(r"[A-Za-z_][A-Za-z0-9_$]*"),
        {'"': '"'},
        nested_comments=True,
        e_strings=True,
        dollar_quotes=True,
    ),
}
_SQLITE = _Dialect(re.compile(r"[A-Za-z_][A-Za-z0-9_$]*"), {'"': '"', "`": "`", "[": "]"})


class _Unended(Exception):
    """A quote, a quoted name or a comment runs to the end of the SQL."""

    def __init__(self, what: str) -> None:
        super().__init__(what)
        self.what = what


def screen_sql(sql: str, platform: str) -> None:
    """READ_ONLY_SQL for SQL `platform` would run as something other than a plain query (see
    the module). Messages name the words that refused it, never the SQL's other text."""
    dialect = _DIALECTS.get(platform, _SQLITE)
    try:
        tokens = list(_tokens(sql, dialect))
    except _Unended as exc:
        raise read_only_sql(f"the SQL holds {exc.what} that never ends") from None
    code = [t for t in tokens if t.kind != "comment"]
    _refuse_first(code, platform)
    if platform == ORACLE:
        _refuse_plsql(code, "the SQL")
        for comment in (t for t in tokens if t.kind == "comment"):
            words = [_Token("word", w.upper()) for w in dialect.word.findall(comment.text)]
            _refuse_plsql(words, "a comment in the SQL")
    if any(_advances(t, platform) for t in code):
        raise read_only_sql("the SQL reads a sequence's NEXTVAL, which advances the sequence")


def validate_binds(binds: Mapping[str, Any], *, sql: str | None, platform: str) -> None:
    """INVALID_PARAMS for a bind whose name is not an identifier, or whose value is not text,
    a number, true/false or null (a ticket carries JSON values only); on PostgreSQL, for a %
    in SQL with binds that psycopg would read as a bind."""
    for place, (name, value) in enumerate(binds.items(), start=1):
        label = _label(name, place)
        if not isinstance(name, str) or not _BIND_NAME.fullmatch(name):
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
    if platform == POSTGRES and binds and sql is not None and "%" in _PSYCOPG_PERCENT.sub("", sql):
        raise _invalid(
            "the SQL holds a % that is no bind: with binds, psycopg reads each % as a bind's "
            "start, in strings and comments too",
            "Write each % that is no bind as %%: WHERE name LIKE 'A%%' AND region = %(region)s.",
        )


def _label(name: object, place: int) -> str:
    """bind `region` for a name run history would keep; bind 2 for any other."""
    plain = isinstance(name, str) and _BIND_NAME.fullmatch(name) and redact(name) == name
    return f"bind `{name}`" if plain else f"bind {place}"


def _refuse_first(code: list[_Token], platform: str) -> None:
    first = next((t for t in code if t.text != "("), None)
    starts = _STARTS.get(platform, _DEFAULT_STARTS)
    if first is None:
        raise read_only_sql("the SQL is empty, or holds comments only")
    if first.kind != "word" or first.text not in starts:
        named = first.kind == "word" and first.text in _STATEMENTS
        said = f"starts with {first.text}" if named else "is not a query"
        raise read_only_sql(f"the SQL {said}: only a query ({' or '.join(starts)} ...) may run")


def _refuse_plsql(tokens: list[_Token], where: str) -> None:
    """Oracle's PL/SQL in a query: WITH FUNCTION or WITH PROCEDURE (not a WITH that names a
    subquery `function`: WITH function AS (...)), and the WITH_PLSQL hint."""
    words = [t.text if t.kind == "word" else None for t in tokens]
    for i, word in enumerate(words):
        if word == "WITH_PLSQL":
            raise read_only_sql(f"{where} holds the WITH_PLSQL hint, which lets it declare PL/SQL")
        declared = words[i + 1] if i + 1 < len(words) else None
        after = words[i + 2] if i + 2 < len(words) else None
        if word == "WITH" and declared in _PLSQL and after != "AS":
            raise read_only_sql(
                f"{where} declares a PL/SQL {declared.lower()} (WITH {declared}), which can write"
            )


def _advances(token: _Token, platform: str) -> bool:
    """A sequence's NEXTVAL: the word, or on Oracle the quoted name "NEXTVAL", which is it."""
    if token.kind == "word":
        return token.text == "NEXTVAL"
    return platform == ORACLE and token.kind == "name" and token.text == "NEXTVAL"


def _tokens(sql: str, dialect: _Dialect) -> Iterator[_Token]:
    """`sql` as `dialect`'s parser splits it, blanks left out (see `_Unended`)."""
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace():
            i += 1
        elif sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end < 0 else end
            yield _Token("comment", sql[i + 2 : end])
            i = end
        elif sql.startswith("/*", i):
            end = _comment_end(sql, i, dialect.nested_comments)
            yield _Token("comment", sql[i + 2 : end - 2])
            i = end
        elif ch == "'":
            i = _string_end(sql, i, backslash=False)
            yield _Token("string", "")
        elif ch in dialect.names:
            text, i = _quoted_name(sql, i, dialect.names[ch])
            yield _Token("name", text)
        elif dialect.dollar_quotes and (tag := _DOLLAR_TAG.match(sql, i)):
            end = sql.find(tag.group(), tag.end())
            if end < 0:
                raise _Unended("a $-quoted string")
            yield _Token("string", "")
            i = end + len(tag.group())
        elif found := dialect.word.match(sql, i):
            word, i = found.group().upper(), found.end()
            if sql.startswith("'", i) and dialect.q_quotes and word in ("Q", "NQ"):
                i = _q_quote_end(sql, i)
                yield _Token("string", "")
            elif sql.startswith("'", i) and dialect.e_strings and word == "E":
                i = _string_end(sql, i, backslash=True)
                yield _Token("string", "")
            else:
                yield _Token("word", word)
        else:
            yield _Token("other", ch)
            i += 1


def _quoted_name(sql: str, start: int, closing: str) -> tuple[str, int]:
    """The quoted name that opens at `start`, and just past it ("a""b" is a"b)."""
    opening, text, i = sql[start], "", start
    while True:
        end = sql.find(closing, i + 1)
        if end < 0:
            raise _Unended("a quoted name")
        text, i = text + sql[i + 1 : end], end + 1
        if not (opening == closing and sql.startswith(closing, i)):
            return text, i
        text += closing


def _string_end(sql: str, start: int, *, backslash: bool) -> int:
    """Just past the string that opens at `start` ('it''s'; with `backslash`, 'it\\'s' too)."""
    i = start + 1
    while i < len(sql):
        if backslash and sql[i] == "\\" or sql.startswith("''", i):
            i += 2
        elif sql[i] == "'":
            return i + 1
        else:
            i += 1
    raise _Unended("a quote")


def _q_quote_end(sql: str, quote: int) -> int:
    """Just past Oracle's q'<delimiter>...<delimiter>' whose first quote is at `quote`."""
    if quote + 1 >= len(sql):
        raise _Unended("a quote")
    opening = sql[quote + 1]
    end = sql.find(_Q_CLOSE.get(opening, opening) + "'", quote + 2)
    if end < 0:
        raise _Unended("a quote")
    return end + 2


def _comment_end(sql: str, start: int, nested: bool) -> int:
    """Just past the `/* ... */` comment at `start`."""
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
    raise _Unended("a comment")


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
