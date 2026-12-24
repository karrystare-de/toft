"""A caller's own SQL as text: how a platform's parser splits it, and the binds it declares.

`sql_tokens` splits a text into words, quoted names, strings and comments the way `platform`
(`ORACLE`, `POSTGRES`, `DUCKDB`; SQLite's rules for any other) does, so a word in a string is
never taken for SQL. The db plugin reads it to refuse what is no query, and the pipeline's `sql`
step to find its variables; `bind_names` reads it to say which binds a text needs on a server's
platform, outside strings, comments and quoted names:

| Platform | A bind | Not a bind |
|---|---|---|
| Oracle | `:region`, in any case, and `: region` | a colon after a string: `JSON_OBJECT('id':id)` |
| PostgreSQL | `%(region)s` (or `b`, `t`): psycopg's form | `:region`, `day::date`, `a[1:2]` |
| SQLite | `:region`, `@region`, `$region` | `day::date` |

A text whose binds can't be read is refused with SQL_UNREADABLE: a quote, a quoted name or a
comment that never ends; a bind with no plain name (`?`, `:1`, `:"Region"`, `%s`,
`%(order-id)s`), which no call can give a value; and on PostgreSQL, in a text with binds, any
other `%` (`has_stray_percent`), since psycopg then reads each one as a bind's start, in strings
and comments too.

`match_binds` holds a call's binds against the ones its SQL declares, and `refuse_other_platform`
a saved query's platform against its profile's: before a server is asked anything.

Light: no driver. A message never holds the text's own words.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.redact import redact

ORACLE = "oracle"
POSTGRES = "postgres"
SQLITE = "sqlite"
DUCKDB = "duckdb"  # the SQL toft runs itself; no server's
SQL_UNREADABLE = "SQL_UNREADABLE"

BIND_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
_NAMED = 10  # binds a message names at most, of those missing and of those it does not know
# psycopg reads each % of a query with binds: %% is one %, %(name)s (or b, t) a bind (a name
# longer than a bind's is none, so a text of many "%(" is not searched to its end each time),
# %s one with no name, and any other an error
_PSYCOPG_PERCENT = re.compile(
    r"%(?:(?P<one>%)|\((?P<name>[^)]{0,128})\)[sbt]|(?P<unnamed>[sbt])(?![\w$]))?"
)
STRAY_PERCENT = (  # a refusal's message and hint
    "the SQL holds a % that is no bind: with binds, psycopg reads each % as a bind's start, in "
    "strings and comments too",
    "Write each % that is no bind as %%: WHERE name LIKE 'A%%' AND region = %(region)s.",
)
_Q_CLOSE = {"[": "]", "{": "}", "<": ">", "(": ")"}
_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")

TokenKind = Literal["word", "name", "string", "comment", "other"]


class SqlToken(NamedTuple):  # not a dataclass: a text of 1 MB is a million of them
    kind: TokenKind
    text: str  # a word in upper case; a quoted name's or a comment's text; else its character
    start: int  # `sql[start:end]` is the part itself
    end: int


@dataclass(frozen=True, slots=True)
class _Dialect:
    """How one platform's parser splits SQL."""

    word: re.Pattern[str]
    names: Mapping[str, str]  # a quoted name's opening character, and its closing one
    bind: re.Pattern[str] | None = None  # a bind that starts with a character of its own
    line_end: re.Pattern[str] = re.compile(r"\n")  # what ends a comment after --
    nested_comments: bool = False  # PostgreSQL, DuckDB: /* /* */ */ is one comment
    q_quotes: bool = False  # Oracle: q'[...]', nq'{...}'
    e_strings: bool = False  # PostgreSQL, DuckDB: E'it\'s'
    dollar_quotes: bool = False  # PostgreSQL, DuckDB: $$ ... $$, $tag$ ... $tag$


_DIALECTS = {
    ORACLE: _Dialect(
        re.compile(r"[A-Za-z][A-Za-z0-9_$#]*"),
        {'"': '"'},
        bind=re.compile(r':\s*(?P<name>[\w$#]+|")'),
        q_quotes=True,
    ),
    POSTGRES: _Dialect(
        re.compile(r"[A-Za-z_][A-Za-z0-9_$]*"),
        {'"': '"'},
        line_end=re.compile(r"[\r\n]"),
        nested_comments=True,
        e_strings=True,
        dollar_quotes=True,
    ),
    DUCKDB: _Dialect(  # PostgreSQL's parser once, with quoted names of its own
        re.compile(r"[^\W\d][\w$]*"),
        {'"': '"', "`": "`"},
        line_end=re.compile(r"[\r\n]"),
        nested_comments=True,
        e_strings=True,
        dollar_quotes=True,
    ),
}
_SQLITE = _Dialect(
    re.compile(r"[A-Za-z_][A-Za-z0-9_$]*"),
    {'"': '"', "`": "`", "[": "]"},
    bind=re.compile(r"[:@$](?P<name>(?:[\w$]|::)+)|(?P<unnamed>\?)"),
)


class UnendedSql(Exception):
    """A quote, a quoted name or a comment runs to the end of the SQL."""

    def __init__(self, what: str) -> None:
        super().__init__(what)
        self.what = what


def sql_tokens(sql: str, platform: str) -> Iterator[SqlToken]:
    """`sql` as `platform`'s parser splits it, blanks left out (see `UnendedSql`)."""
    dialect = _DIALECTS.get(platform, _SQLITE)
    i, n = 0, len(sql)
    while i < n:
        ch, start = sql[i], i
        if ch.isspace():
            i += 1
            continue
        kind: TokenKind = "string"
        text = ""
        if sql.startswith("--", i):
            ended = dialect.line_end.search(sql, i)
            i = n if ended is None else ended.start()
            kind, text = "comment", sql[start + 2 : i]
        elif sql.startswith("/*", i):
            i = _comment_end(sql, i, dialect.nested_comments)
            kind, text = "comment", sql[start + 2 : i - 2]
        elif ch == "'":
            i = _string_end(sql, i, backslash=False)
        elif ch in dialect.names:
            text, i = _quoted_name(sql, i, dialect.names[ch])
            kind = "name"
        elif dialect.dollar_quotes and (tag := _DOLLAR_TAG.match(sql, i)):
            i = sql.find(tag.group(), tag.end())
            if i < 0:
                raise UnendedSql("a $-quoted string")
            i += len(tag.group())
        elif found := dialect.word.match(sql, i):
            word, i = found.group().upper(), found.end()
            if sql.startswith("'", i) and dialect.q_quotes and word in ("Q", "NQ"):
                i = _q_quote_end(sql, i)
            elif sql.startswith("'", i) and dialect.e_strings and word == "E":
                i = _string_end(sql, i, backslash=True)
            else:
                kind, text = "word", word
        else:
            i += 1
            kind, text = "other", ch
        yield SqlToken(kind, text, start, i)


def sql_words(text: str, platform: str) -> list[str]:
    """The words of `text`, in upper case, as `platform` reads a word: what a comment holds."""
    return [w.upper() for w in _DIALECTS.get(platform, _SQLITE).word.findall(text)]


def bind_names(sql: str, platform: str) -> tuple[str, ...]:
    """The binds `sql` declares on `platform`, each once, in the order it first uses them (see
    the module for what a bind is, and for SQL_UNREADABLE)."""
    try:
        if platform == POSTGRES:
            names = _psycopg_names(sql)
        else:
            names = [*_marked_binds(sql, platform).values()]
    except UnendedSql as exc:
        raise _unreadable(
            f"the SQL holds {exc.what} that never ends",
            "Close it: what follows it is read as part of it.",
        ) from None
    first: dict[str, str] = {}
    for name in names:
        first.setdefault(bind_key(name, platform), name)
    return tuple(first.values())


def certain_binds(sql: str) -> frozenset[str]:
    """The names that `:name` declares in `sql`, for a caller who does not know its platform: each
    is a bind on Oracle and on SQLite, and stands in none of PostgreSQL's texts, where such a colon
    is an error. A text that one of them can't read has none."""
    try:
        oracle, sqlite = _marked_binds(sql, ORACLE), _marked_binds(sql, SQLITE)
        colons = [t.start for t in sql_tokens(sql, POSTGRES) if t.kind == "other"]
    except (HandlerError, UnendedSql):
        return frozenset()
    return frozenset(oracle[place] for place in colons if place in oracle and place in sqlite)


def bind_key(name: str, platform: str) -> str:
    """What makes two bind names one: Oracle reads them in any case, the others as written."""
    return name.upper() if platform == ORACLE else name


def bind_label(name: object, place: int) -> str:
    """bind `region` for a name run history would keep; bind 2 for any other, which a caller
    may have typed a value in."""
    plain = isinstance(name, str) and BIND_NAME.fullmatch(name) and redact(name) == name
    return f"bind `{name}`" if plain else f"bind {place}"


def match_binds(
    declared: Iterable[str], given: Mapping[str, Any], *, platform: str, of: str
) -> dict[str, Any]:
    """The given values under the names the SQL of `of` declares them by (Oracle takes a name in
    any case). BIND_MISMATCH when they are not exactly the declared ones: it names binds, never a
    value, and a given name that is no bind's, which may be a value typed in its place, by its
    place."""
    names = {bind_key(name, platform): name for name in declared}
    values: dict[str, Any] = {}
    wrong: list[str] = []
    for place, (given_name, value) in enumerate(given.items(), start=1):
        name = names.get(bind_key(given_name, platform)) if isinstance(given_name, str) else None
        if name is None:
            wrong.append(f"{bind_label(given_name, place)} is not in its SQL")
        elif name in values:
            wrong.append(f"{bind_label(given_name, place)} is given twice")
        else:
            values[name] = value
    missing = [f"`{name}`" for name in names.values() if name not in values]
    if not missing and not wrong:
        return values
    what = [*_first(wrong)]
    if missing:
        what.append(f"no value is given for {', '.join(_first(missing))}")
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BIND_MISMATCH",
        f"the binds of {of} do not match its SQL: {'; '.join(what)}",
        _match_hint(list(names.values()), platform, unknown=bool(wrong)),
    )


def _first(texts: list[str]) -> list[str]:
    more = len(texts) - _NAMED
    return texts if more <= 0 else [*texts[:_NAMED], f"and {more} more"]


def _match_hint(names: list[str], platform: str, *, unknown: bool) -> str:
    if names:
        listed = ", ".join(_first([f"`{name}`" for name in names]))
        case = ", in any case" if platform == ORACLE else ""
        hint = f"Give a value for each bind and no other: its SQL declares {listed}{case}."
    else:
        hint = "Leave binds out: its SQL declares none."
    if unknown and platform == POSTGRES:
        hint += " On PostgreSQL a bind is written %(name)s: `:name` is none."
    return hint


def refuse_other_platform(query: str, engine: str, profile: str, platform: str) -> None:
    """ENGINE_MISMATCH: SQL written for one platform, sent to another, gives its driver's errors
    at best."""
    if platform != engine:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "ENGINE_MISMATCH",
            f"the query `{query}` is written for {engine}, and the profile `{profile}` is on "
            f"{platform}",
            f"Run it with a profile on {engine} (toft vault list), or save its text for "
            f"{platform} under another name.",
        )


def _marked_binds(sql: str, platform: str) -> dict[int, str]:
    """Oracle's and SQLite's binds: a mark, then the name right after it. Each name, by the place
    of its mark."""
    dialect = _DIALECTS.get(platform, _SQLITE)
    assert dialect.bind is not None
    names: dict[int, str] = {}
    past = 0  # where the last bind ended: its name is a token too
    after_string = False  # the part before this one is a string, comments left out
    colon_ends = -1  # where a colon that is no JSON one ended: a second one there is a cast
    for token in sql_tokens(sql, platform):
        if token.kind == "comment" or token.start < past:
            continue
        found = dialect.bind.match(sql, token.start) if token.kind == "other" else None
        if after_string and platform == ORACLE:
            found = None  # JSON_OBJECT('id':id): no string has a bind right after it
        elif token.text == ":" and token.kind == "other":
            if colon_ends == token.start:
                found = None  # day::date: PostgreSQL's cast, an error here, and no bind
            colon_ends = token.end
        after_string = token.kind == "string"
        if found is not None:
            name = found["name"]
            plain = name is not None and BIND_NAME.fullmatch(name)
            if not plain or (platform == ORACLE and name.startswith("_")):
                raise _unreadable(
                    'the SQL holds a bind with no plain name (?, :1, :"Region" ...), so no '
                    "call can give it a value",
                    "Name each bind with a letter, then letters, digits and _: :region.",
                )
            names[token.start] = name
            past = found.end()
    return names


def _psycopg_names(sql: str) -> list[str]:
    """PostgreSQL's binds. A text with none of them is sent as it is, so there each % is
    itself; in one with a bind, any other % is refused (see the module). Outside quotes `%s`
    and `%(order-id)s` are binds, though no call can fill them: a modulo of a column `s` is
    refused for it, and a space after its % says what it is."""
    quoted = [t for t in sql_tokens(sql, POSTGRES) if t.kind not in ("word", "other")]
    starts = [t.start for t in quoted]

    def in_quotes(at: int) -> bool:
        place = bisect_right(starts, at) - 1
        return place >= 0 and at < quoted[place].end

    names, other = [], False
    for found in _PSYCOPG_PERCENT.finditer(sql):
        name = found["name"]
        if (name is None and found["unnamed"] is None) or in_quotes(found.start()):
            other = other or not found["one"]
        elif name is not None and BIND_NAME.fullmatch(name):
            names.append(name)
        else:
            raise _unreadable(
                "the SQL holds a bind with no plain name (%s, %(order-id)s ...), so no call can "
                "give it a value",
                "Name each bind with a letter, then letters, digits and _: %(region)s. When the "
                "% is a modulo, write a space after it: a % s.",
            )
    if names and other:
        raise _unreadable(*STRAY_PERCENT)
    return names


def has_stray_percent(sql: str) -> bool:
    """Whether psycopg, given binds, would fail on a % of `sql`: one that is neither `%%` nor a
    bind with a name."""
    return any(
        not found["one"] and found["name"] is None for found in _PSYCOPG_PERCENT.finditer(sql)
    )


def _quoted_name(sql: str, start: int, closing: str) -> tuple[str, int]:
    """The quoted name that opens at `start`, and just past it ("a""b" is a"b)."""
    opening, parts, i = sql[start], [], start
    while True:
        end = sql.find(closing, i + 1)
        if end < 0:
            raise UnendedSql("a quoted name")
        parts.append(sql[i + 1 : end])
        i = end + 1
        if not (opening == closing and sql.startswith(closing, i)):
            return closing.join(parts), i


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
    raise UnendedSql("a quote")


def _q_quote_end(sql: str, quote: int) -> int:
    """Just past Oracle's q'<delimiter>...<delimiter>' whose first quote is at `quote`."""
    if quote + 1 >= len(sql):
        raise UnendedSql("a quote")
    opening = sql[quote + 1]
    end = sql.find(_Q_CLOSE.get(opening, opening) + "'", quote + 2)
    if end < 0:
        raise UnendedSql("a quote")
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
    raise UnendedSql("a comment")


def _unreadable(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, SQL_UNREADABLE, message, hint)
