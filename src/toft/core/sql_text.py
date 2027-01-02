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
| DuckDB (a query over the lakes) | `$region`, in any case | `:region`, `day::date`, `l[1:n]` |

A text whose binds can't be read is refused with SQL_UNREADABLE: a quote, a quoted name or a
comment that never ends; a bind with no plain name (`?`, `:1`, `:"Region"`, `%s`,
`%(order-id)s`), which no call can give a value; on PostgreSQL, in a text with binds, any other `%`
(`has_stray_percent`), since psycopg then reads each one as a bind's start, in strings and comments
too; and over the lakes a `$` with no name right after it (`$ region`), and a letter that is not
ASCII right after a bind, which DuckDB reads as a part of its name.

`match_binds` holds a call's binds against the ones its SQL declares, and `refuse_other_platform`
a saved query's platform against its profile's: before a server is asked anything.

`refused_sql` is what a database's refusal of a text is told as: the line and the word it is
about, and a sentence in plain words (`Fault`), never the driver's message. A driver gives the
place in letters, in bytes (`letters_in`), or only the name that is wrong (`names_of`, `is_name`).

So the module has two jobs, reading a text and saying where one is wrong. They stay together as a
refusal needs the splitter: a place is said by the word that stands there.

Light: no driver. A message never holds the text's own words, but for a name that is no more than
a word of it: a string, a number and a quoted name may be a value.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Literal, NamedTuple

from toft.core.errors import ErrorCategory, HandlerError, Place
from toft.core.redact import redact

ORACLE = "oracle"
POSTGRES = "postgres"
SQLITE = "sqlite"
DUCKDB = "duckdb"  # the SQL toft runs itself; no server's
LAKES = "lakes"  # what a saved query over the lake tables is written for: DuckDB's SQL too
SQL_UNREADABLE = "SQL_UNREADABLE"
PROFILE_REQUIRED = "PROFILE_REQUIRED"
_CLOSE = "Close it: what follows it is read as part of it."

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
_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_\u0080-\U0010ffff][A-Za-z0-9_\u0080-\U0010ffff]*)?\$")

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


# PostgreSQL and SQLite take any letter that is not ASCII in a word, and signs too; a blank of
# another kind (a no-break space) is left a blank, as in what is pasted it is none of a name's
_ANY_WORD = re.compile(r"(?:[^\W\d]|[^\x00-\x7f\s])(?:[\w$]|[^\x00-\x7f\s])*")

_DIALECTS = {
    ORACLE: _Dialect(
        re.compile(r"[^\W\d_][\w$#]*"),
        {'"': '"'},
        bind=re.compile(r':\s*(?P<name>[\w$#]+|")'),
        q_quotes=True,
    ),
    POSTGRES: _Dialect(
        _ANY_WORD,
        {'"': '"'},
        line_end=re.compile(r"[\r\n]"),
        nested_comments=True,
        e_strings=True,
        dollar_quotes=True,
    ),
    DUCKDB: _Dialect(  # PostgreSQL's parser once, with quoted names of its own
        re.compile(r"[^\W\d][\w$]*"),
        {'"': '"', "`": "`"},
        bind=re.compile(r"\$(?P<name>\w+)|(?P<unnamed>\?)"),
        line_end=re.compile(r"[\r\n]"),
        nested_comments=True,
        e_strings=True,
        dollar_quotes=True,
    ),
}
_DIALECTS[LAKES] = _DIALECTS[DUCKDB]
_ANY_CASE = frozenset({ORACLE, DUCKDB, LAKES})  # where `region` and `REGION` are one bind
_SQLITE = _Dialect(
    _ANY_WORD,
    {'"': '"', "`": "`", "[": "]"},
    bind=re.compile(r"[:@$](?P<name>(?:[\w$]|::)+)|(?P<unnamed>\?)"),
)


class UnendedSql(Exception):
    """A quote, a quoted name or a comment runs to the end of the SQL, from `start`."""

    def __init__(self, what: str, start: int) -> None:
        super().__init__(what)
        self.what = what
        self.start = start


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
            i = _string_end(sql, i, i, backslash=False)
        elif ch in dialect.names:
            text, i = _quoted_name(sql, i, dialect.names[ch])
            kind = "name"
        elif dialect.dollar_quotes and (tag := _DOLLAR_TAG.match(sql, i)):
            i = sql.find(tag.group(), tag.end())
            if i < 0:
                raise UnendedSql("a $-quoted string", start)
            i += len(tag.group())
        elif found := dialect.word.match(sql, i):
            word, i = found.group().upper(), found.end()
            if sql.startswith("'", i) and dialect.q_quotes and word in ("Q", "NQ"):
                i = _q_quote_end(sql, i, start)
            elif sql.startswith("'", i) and dialect.e_strings and word == "E":
                i = _string_end(sql, i, start, backslash=True)
            else:
                kind, text = "word", word
        else:
            i += 1
            kind, text = "other", ch
        yield SqlToken(kind, text, start, i)


def sql_words(text: str, platform: str) -> list[str]:
    """The words of `text`, in upper case, as `platform` reads a word: what a comment holds."""
    return [w.upper() for w in _DIALECTS.get(platform, _SQLITE).word.findall(text)]


def without_end(sql: str, platform: str) -> str:
    """`sql` without what a person ends a statement with: a `;`, and on Oracle a line that holds
    only `/`, with the blanks and the comments after it. An engine that runs one statement refuses
    some of these, and toft puts brackets round some queries, where none can stand."""
    end, ended = 0, False
    try:
        for token in sql_tokens(sql, platform):
            if token.kind == "other" and (
                token.text == ";" or (platform == ORACLE and _is_slash(sql, token))
            ):
                ended = True
            elif token.kind != "comment":
                end, ended = token.end, False
    except UnendedSql:
        return sql
    return sql[:end] if ended else sql.rstrip()


def _is_slash(sql: str, token: SqlToken) -> bool:
    """Whether `token` is a `/` alone on its line, which runs what stands before it in SQL*Plus."""
    if token.text != "/":
        return False
    line_end = sql.find("\n", token.end)
    line = sql[sql.rfind("\n", 0, token.start) + 1 : len(sql) if line_end < 0 else line_end]
    return line.strip() == "/"


def bind_names(sql: str, platform: str) -> tuple[str, ...]:
    """The binds `sql` declares on `platform`, each once, in the order it first uses them (see
    the module for what a bind is, and for SQL_UNREADABLE)."""
    try:
        if platform == POSTGRES:
            names = _psycopg_names(sql)
        else:
            names = [*_marked_binds(sql, platform).values()]
    except UnendedSql as exc:
        refused = _unreadable(
            f"the SQL holds {exc.what} that never ends",
            _CLOSE,
        )
        raise placed(refused, sql, platform, exc.start) from None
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
    """What makes two bind names one: Oracle and DuckDB read them in any case, the others as
    written."""
    return name.upper() if platform in _ANY_CASE else name


def bind_label(name: object, place: int) -> str:
    """bind `region` for a name run history would keep; bind 2 for any other, which a caller
    may have typed a value in."""
    plain = isinstance(name, str) and BIND_NAME.fullmatch(name) and redact(name) == name
    return f"bind `{name}`" if plain else f"bind {place}"


def match_binds(
    declared: Iterable[str], given: Mapping[str, Any], *, platform: str, of: str
) -> dict[str, Any]:
    """The given values under the names the SQL of `of` declares them by (Oracle and DuckDB take a
    name in any case). BIND_MISMATCH when they are not exactly the declared ones: it names binds,
    never a value, and a given name that is no bind's, which may be a value typed in its place, by
    its place."""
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
        case = ", in any case" if platform in _ANY_CASE else ""
        hint = f"Give a value for each bind and no other: its SQL declares {listed}{case}."
    else:
        hint = "Leave binds out: its SQL declares none."
    if unknown and platform == POSTGRES:
        hint += " On PostgreSQL a bind is written %(name)s: `:name` is none."
    if unknown and platform in (DUCKDB, LAKES):
        hint += " Over the lakes a bind is written $name: `:name` is none."
    return hint


def needs_profile(query: str, engine: str, profile: str | None) -> bool:
    """Whether `query`, written for `engine`, runs with a profile: each does but one over the
    lakes. Refused when it needs one and has none (PROFILE_REQUIRED), and when it is given one that
    it would not use (ENGINE_MISMATCH)."""
    if engine == LAKES and profile is not None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "ENGINE_MISMATCH",
            f"the query `{query}` reads the lakes, and was given a profile",
            "Leave the profile out: it runs on this level's own lake tables. For a database, save "
            "its SQL under another name, with the platform as its engine.",
        )
    if engine != LAKES and profile is None:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            PROFILE_REQUIRED,
            f"the query `{query}` is written for {engine}, and runs with a profile on it",
            "Give it one. The profiles there are: toft vault list",
        )
    return engine != LAKES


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
    """Oracle's, SQLite's and DuckDB's binds: a mark, then the name right after it. Each name, by
    the place of its mark."""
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
        of_ours = platform in (DUCKDB, LAKES)
        if found is None and of_ours and _is(token, "$"):
            raise placed(_unreadable(*_BARE_DOLLAR), sql, platform, token.start, with_word=False)
        if found is not None:
            name = found["name"]
            plain = name is not None and BIND_NAME.fullmatch(name)
            if not plain or (platform == ORACLE and name.startswith("_")):
                such = "?, $1 ..." if of_ours else '?, :1, :"Region" ...'
                raise _unreadable(
                    f"the SQL holds a bind with no plain name ({such}), so no call can give it a "
                    "value",
                    "Name each bind with a letter, then letters, digits and _: "
                    f"{'$' if of_ours else ':'}region.",
                )
            names[token.start] = name
            past = found.end()
            if of_ours and not sql[past : past + 1].isascii():
                raise placed(_glued(sql[past]), sql, platform, token.start)
    return names


_BARE_DOLLAR = (  # a refusal's message and hint
    "a bind's name does not stand right after its $",
    "Write them as one word: WHERE region = $region.",
)


def _glued(letter: str) -> HandlerError:
    """What DuckDB would say is that no value is given for a bind, whose name looks right."""
    name, code = unicodedata.name(letter, "").lower(), f"U+{ord(letter):04X}"
    article = "an" if name.startswith(("a", "e", "i", "o", "u")) else "a"
    said = f"{article} {name} ({code})" if name else f"the letter {code}"
    return _unreadable(
        f"{said} stands right after it, and DuckDB reads that as a part of the bind's name",
        "Put a plain space there instead: text that is copied from a page has such letters.",
    )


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


# -- where in a text an error is --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Fault:
    """What is wrong with a SQL text, in plain words that read on after the place."""

    code: str
    why: str
    hint: str


_LOOK = "Look at that word and at the one before it"
NO_COLUMN = Fault(
    "NO_SUCH_COLUMN",
    "there is no such column",
    "Look for a letter too many, or for the table's short name before it. A text stands in "
    "single quotes: 'EU'.",
)
NO_TABLE = Fault(
    "NO_SUCH_TABLE",
    "there is no such table or view",
    "Look at how it is written, and whether it needs its schema before it.",
)
NO_FUNCTION = Fault(
    "NO_SUCH_FUNCTION",
    "there is no such function",
    "Look at how it is written, and at the values it is given.",
)
TWO_COLUMNS = Fault(
    "COLUMN_AMBIGUOUS",
    "more than one table has such a column",
    "Write the table's name or its short name before it: o.id.",
)
NOT_READ = Fault(
    "SQL_NOT_READ",
    "the SQL cannot be read on from here",
    f"{_LOOK}: one is spelled wrong, or something is missing between them or too much.",
)
TOO_SHORT = Fault(
    "SQL_NOT_READ",
    "the SQL ends too early",
    "Something is missing at its end.",
)
NO_BRACKET = Fault(
    "BRACKET_MISSING",
    "a closing bracket is missing",
    "Each `(` needs its `)`.",
)
NOT_GROUPED = Fault(
    "NOT_GROUPED",
    "it is neither in GROUP BY nor inside a sum, a count or the like",
    "Add it to GROUP BY, or put it inside an aggregate: max(region).",
)
MISPLACED = Fault(
    "AGGREGATE_MISPLACED",
    "a sum, a count or the like cannot stand here",
    "Test it in HAVING, not in WHERE, or take it from a subquery.",
)
OTHER_VALUES = Fault(
    "ARGUMENTS_DO_NOT_FIT",
    "the function takes another number of values",
    "Count what stands between its brackets.",
)
OTHER_WIDTHS = Fault(
    "COLUMNS_DO_NOT_FIT",
    "the queries that are joined give different numbers of columns",
    "Give each SELECT of a UNION, and a subquery that is compared, the columns the other has.",
)
OTHER_TYPES = Fault(
    "TYPES_DO_NOT_FIT",
    "the types of these values do not fit together",
    "Change one of them to the other's type first: CAST(amount AS INTEGER).",
)

_ONE_STATEMENT = Fault(
    NOT_READ.code,
    "only one statement runs at a time",
    "Take out the `;` and what follows it, and run that on its own.",
)

# what a condition holds besides names: no column is called so without quotes
_CONDITION_WORDS = frozenset({
    "all", "and", "any", "as", "asc", "between", "by", "case", "cast", "cross", "desc", "distinct",
    "else", "end", "escape", "exists", "false", "from", "full", "group", "having", "ilike", "in",
    "inner", "is", "join", "left", "like", "limit", "not", "null", "offset", "on", "or", "order",
    "outer", "right", "select", "then", "true", "union", "using", "when", "where",
})  # fmt: skip
_WORD_MOST = 128  # letters of a word that a message says
_NAMES = ("word", "name")
_SIGNS = frozenset("(),;=<>+-*/|%.:[]{}!&^~?@#")


def refused_sql(
    sql: str,
    platform: str,
    fault: Fault,
    at: int | None,
    said: str = "",
    hint: str = "",
    name: str = "",
) -> HandlerError:
    """`fault`, the refusal of `sql` as `platform` reads it: `at` is the letter it is about, from
    0, or None when no place is known; then `name`, the one that is wrong, is said without a line,
    when it is a word of `sql`. `said` is the database's own code, and `hint` stands for
    the fault's. A text that can't be read is told of the bracket it misses, or that it holds
    two statements."""
    if fault.code in (NOT_READ.code, NO_BRACKET.code):
        second = _second_statement(sql, platform)
        if second is not None:
            fault, at = _ONE_STATEMENT, second if at is None else at
        fault = _bracket(sql, platform) or fault
        unended = _unended(sql, platform)
        if unended is not None:
            fault = Fault(NOT_READ.code, f"{unended.what} never ends", _CLOSE)
            at = unended.start
    why = f"{fault.why} ({said})" if said else fault.why
    if at is None:
        why = f"{_before(_written(sql, platform, name) or 'the SQL was refused')}{why}"
    error = HandlerError(ErrorCategory.INVALID_INPUT, fault.code, why, hint or fault.hint)
    return error if at is None else placed(error, sql, platform, at)


def placed(
    error: HandlerError, sql: str, platform: str, at: int, *, with_word: bool = True
) -> HandlerError:
    """`error` about letter `at` of `sql`, from 0: its message says the line and the word first
    (`line 14: REGIN: ...`), or the line alone where no name can stand (`with_word`)."""
    where, place = _where(sql, platform, at)
    if not with_word:
        where = f"line {place.line}: "
    return HandlerError(error.category, error.code, f"{where}{error.message}", error.hint, at=place)


def starts_at(sql: str, platform: str, at: int) -> bool:
    """Whether a part of `sql`, a word or a sign, starts at letter `at`."""
    return any(token.start == at for token in _tokens(sql, platform))


def psycopg_at(sql: str, at: int) -> int:
    """The letter of `sql` that letter `at` of what psycopg sends for it is, when it is run with
    binds: `$1` stands there for `%(region)s`, by a bind's first use, and `%` for `%%`."""
    names: list[str] = []
    past = sent = 0  # how far `sql` is read, and how many letters are sent for that
    for found in _PSYCOPG_PERCENT.finditer(sql):
        sent += found.start() - past
        if at < sent:
            return at - sent + found.start()
        name = found["name"]
        if name is not None and name not in names:
            names.append(name)
        sent += 1 if name is None else len(f"${names.index(name) + 1}")
        if at < sent:
            return found.start()
        past = found.end()
    return min(past + at - sent, len(sql))


def letters_in(sql: str, size: int) -> int | None:
    """How many letters of `sql` its first `size` bytes of UTF-8 are, for a driver that counts
    those; None when that is no place between two letters of it."""
    whole = sql.encode("utf-8", "surrogatepass")
    if not 0 <= size <= len(whole):
        return None
    try:
        return len(whole[:size].decode("utf-8", "surrogatepass"))
    except UnicodeDecodeError:
        return None


class SqlName(NamedTuple):
    """A name of a SQL text with those a dot joins to it: `o.regin`."""

    parts: tuple[str, ...]  # each folded and without its quotes
    start: int
    end: int
    called: bool  # a `(` follows it: a function's
    plain: bool  # none of it stands in quotes


def names_of(sql: str, platform: str) -> list[SqlName]:
    """The names and the words of `sql`, in their order: none in a string or a comment."""
    return _names_in(sql, _tokens(sql, platform))


def _names_in(sql: str, tokens: list[SqlToken]) -> list[SqlName]:
    found, i = [], 0
    while i < len(tokens):
        path = _path(tokens, i)
        i += max(len(path), 1)
        if path:
            parts = tuple(sql_name(sql, part).casefold() for part in path[::2])
            called = i < len(tokens) and tokens[i].text == "("
            plain = all(token.kind != "name" for token in path)
            found.append(SqlName(parts, path[0].start, path[-1].end, called, plain))
    return found


# -- the tables that a query over the lakes reads ---------------------------------------------


class LakeTables(NamedTuple):
    """The lake tables that a query over the lakes names: `ones`, each as the lake's alias and the
    table, folded and with no version; `others`: it may read another one too, as it gives one of
    DuckDB's functions a table's name, or a whole query, as a value."""

    ones: frozenset[tuple[str, str]]
    others: bool


# DuckDB's functions that stand in a FROM and make their rows of values alone
MAKE_ROWS = frozenset({"range", "generate_series", "unnest", "json_each", "json_tree"})
_TABLE_FOLLOWS = frozenset({"FROM", "JOIN", "LATERAL", "PIVOT", "UNPIVOT"})
_ENDS_TABLES = frozenset(
    {"SELECT", "WHERE", "GROUP", "HAVING", "ORDER", "LIMIT", "OFFSET", "WINDOW", "QUALIFY"}
    | {"UNION", "INTERSECT", "EXCEPT"}
)
_HAS_A_FROM = frozenset({"EXTRACT", "SUBSTRING", "TRIM", "OVERLAY"})  # extract(year FROM day)


def lake_tables(sql: str) -> LakeTables:
    """The tables that `sql`, a query over the lakes, names, told from its text alone. A column
    that is written as a table is (`sales.orders`, of a table called `sales` there) counts too:
    who asks what uses a table is better told one too many.

    So is a function in a FROM that is given a text, a bind or what another one makes: it may be a
    table's name (`query_table($t)`, `histogram('sales.orders', id)`), and a list of those that
    read one would miss the next that DuckDB has."""
    tokens = _tokens(sql, LAKES)
    names = _names_in(sql, tokens)
    ones = {(lake, t.partition("@")[0]) for name in names for lake, t in pairwise(name.parts)}
    called = (end for _, end in _in_a_from(tokens) if end < len(tokens) and _is(tokens[end], "("))
    return LakeTables(frozenset(ones), any(_given_a_value(tokens, i) for i in called))


def tables_in_a_from(sql: str) -> list[str]:
    """The lake tables that stand in a FROM or a JOIN of `sql`, a query over the lakes, as it writes
    them (`sales.orders`), each once. None of its columns is among them, as `lake_tables` may have
    it; nor is a table that a function is given by its name."""
    tokens = _tokens(sql, LAKES)
    found: dict[str, str] = {}
    for start, end in _in_a_from(tokens):
        names = [sql_name(sql, part) for part in tokens[start:end:2]]
        if len(names) == 2 and not (end < len(tokens) and _is(tokens[end], "(")):
            name = ".".join(names)
            found.setdefault(name.casefold(), name)
    return list(found.values())


def _in_a_from(tokens: list[SqlToken]) -> Iterator[tuple[int, int]]:
    """Where each name begins and ends that stands where a table may: a table's, or a function's
    (a `(` follows it), but for those of `MAKE_ROWS`."""
    follows = False  # a table may stand next
    lists = [False]  # of each bracket that is open: a comma in it stands between tables
    calls = [""]  # and what is called there
    before, i = "", 0  # the word before this one
    while i < len(tokens):
        start, token, path = i, tokens[i], _path(tokens, i)
        i += max(len(path), 1)
        word = token.text if token.kind == "word" and len(path) == 1 else ""
        if path:
            is_called = i < len(tokens) and _is(tokens[i], "(")
            if word == "FROM" and (before == "DISTINCT" or calls[-1] in _HAS_A_FROM):
                follows = False  # a IS DISTINCT FROM b
            elif word in _TABLE_FOLLOWS:
                follows = True
                lists[-1] = lists[-1] or word == "FROM"
            elif word in _ENDS_TABLES:
                follows = lists[-1] = False
            elif follows and i < len(tokens) and _is(tokens[i], ":"):
                i += 1  # its alias, written before it
            else:
                if follows and not (is_called and path[-1].text.casefold() in MAKE_ROWS):
                    yield start, i
                follows = False
        elif _is(token, "("):
            lists.append(False)
            calls.append(before)
        elif _is(token, ")"):
            follows = False
            if len(lists) > 1:
                lists.pop()
                calls.pop()
        else:
            follows = lists[-1] and _is(token, ",")
        before = word


def _given_a_value(tokens: list[SqlToken], i: int) -> bool:
    """Whether what is called at the `(` that token `i` is gets a text, a bind, or what another
    function makes. A quoted name with a dot in it (`"sales.orders"`) is a text there too."""
    depth = 0
    for n in range(i, len(tokens)):
        token = tokens[n]
        depth += _is(token, "(") - _is(token, ")")
        if depth == 0:
            return False
        if token.kind == "string" or (token.kind == "name" and "." in token.text):
            return True
        if _is(token, "$") or _is(token, "?"):
            return True
        if n > i and _is(token, "(") and tokens[n - 1].kind in _NAMES:
            return True
    return True  # it never ends, so nobody can tell


def _is(token: SqlToken, sign: str) -> bool:
    return token.kind == "other" and token.text == sign


def condition_names(text: str) -> list[SqlName] | None:
    """The names that a condition asks about, as it is copied out of a query of any platform
    (`o.customer_id = 1 and region is null`); None when `text` is no condition. A value is none of
    them, in quotes, a number or a bind; nor is a function or a word of SQL."""
    tokens = _tokens(text, SQLITE)  # which takes each kind of quotes
    names = _names_in(text, tokens)
    has_sign = any(token.kind == "other" and token.text in "=<>" for token in tokens)
    if not has_sign and not any(_compares(text, names, i) for i in range(len(names))):
        return None
    return [
        name
        for name in names
        if not (name.called or _is_value(text, name))
        and not (name.plain and name.parts[0] in _CONDITION_WORDS)
    ]


def _compares(text: str, names: list[SqlName], i: int) -> bool:
    """Whether name `i` is a word that compares, with what stands after one: `in (`, `is null`,
    `like '...'`, `between 1`."""
    then = [name.parts for name in names[i + 1 : i + 3]]
    match names[i].parts:
        case ("in",):
            return names[i].called
        case ("is",):
            return then[:1] == [("null",)] or then == [("not",), ("null",)]
        case ("like" | "ilike" | "between",):
            follows = _after(text, names[i])
            is_word = follows[:1].isalpha() or follows[:1] in ('"', "_")
            return bool(follows) and (not is_word or (bool(then) and _is_value(text, names[i + 1])))
    return False


def _is_value(text: str, name: SqlName) -> bool:
    """Whether `name` is the word of a value: of a bind (`:region`, `%(region)s`), of a number
    (`0xFF`) or before a string (`date '2026-12-01'`)."""
    before = text[max(name.start - 2, 0) : name.start]
    return (
        before.endswith((":", "@", "$", "&", "{", "%(", ")"))
        or before[-1:].isdigit()
        or (before[-1:] == "." and before[:1].isdigit())
        or _after(text, name).startswith("'")
    )


def _after(text: str, name: SqlName) -> str:
    """The first letters after `name`, past a few spaces."""
    return text[name.end : name.end + 9].lstrip()


def name_at(sql: str, platform: str, at: int | None) -> SqlName | None:
    """The name that starts at letter `at` of `sql`, if one does."""
    return next((name for name in names_of(sql, platform) if name.start == at), None)


def is_name(name: SqlName, said: str) -> bool:
    """Whether a database that says `said` (`o.regin`, `regin`) may mean `name`: it can leave out
    what stands before a name."""
    return f".{'.'.join(name.parts)}".endswith(f".{said.casefold()}")


def sql_name(sql: str, token: SqlToken) -> str:
    """A word or a quoted name as it is written, without its quotes."""
    return sql[token.start : token.end] if token.kind == "word" else token.text


def _where(sql: str, platform: str, at: int) -> tuple[str, Place]:
    """`line 14: REGIN: ` and its place, for the word that stands at `at` or next after it."""
    tokens = _tokens(sql, platform)
    i = next((i for i, token in enumerate(tokens) if token.end > at), None)
    if i is None:
        start, end = _last_word(sql, platform, tokens)
        return f"line {_place(sql, end, end).line}, at the end: ", _place(sql, start, end)
    token = tokens[i]
    name = name_at(sql, platform, token.start)
    word = _bind_at(sql, platform, token.start) or (_sayable(sql, name) if name else "")
    end = name.end if name else token.start + len(word) if word else _end_of(sql, token)
    if not word and token.kind == "other" and token.text in _SIGNS and end == token.end:
        word = f"`{token.text}`"
    place = _place(sql, token.start, end)
    return f"line {place.line}: {_before(word) if word else ''}", place


def _before(word: str) -> str:
    """`word` as a sentence about it begins: in backticks when it is a secret's name, or what
    keeps secrets out of a run takes the sentence for its value (token: <redacted> is no ...)."""
    return f"{word}: " if redact(f"{word}: x") == f"{word}: x" else f"`{word}`: "


def _last_word(sql: str, platform: str, tokens: list[SqlToken]) -> tuple[int, int]:
    """Where the last word or sign of `sql` stands, all of a name with dots; (0, 0) for none."""
    if not tokens:
        return 0, 0
    names = names_of(sql, platform)
    end = tokens[-1].end
    return (names[-1].start if names and names[-1].end == end else tokens[-1].start), end


def _end_of(sql: str, token: SqlToken) -> int:
    """Just past `token`, and past the number that starts with it."""
    number = _NUMBER.match(sql, token.start) if token.kind == "other" else None
    return number.end() if number else token.end


def _tokens(sql: str, platform: str) -> list[SqlToken]:
    """The parts of `sql` without its comments, whatever is wrong with it: a quote that never
    ends is a string to its end."""
    tokens = []
    try:
        for token in sql_tokens(sql, platform):
            if token.kind != "comment":
                tokens.append(token)
    except UnendedSql as exc:
        tokens.append(SqlToken("string", "", exc.start, len(sql)))
    return tokens


def _path(tokens: list[SqlToken], i: int) -> list[SqlToken]:
    """The name that starts at token `i` with the names a dot joins to it (`o`, `.`, `regin`);
    [] when none does."""
    if tokens[i].kind not in _NAMES:
        return []
    end = i + 1
    while end + 1 < len(tokens) and _is(tokens[end], ".") and tokens[end + 1].kind in _NAMES:
        end += 2
    return tokens[i:end]


def _bind_at(sql: str, platform: str, at: int) -> str:
    """The bind that starts at `at`, as it is written, or "": a call names it in the open."""
    form = _PSYCOPG_PERCENT if platform == POSTGRES else _DIALECTS.get(platform, _SQLITE).bind
    found = form.match(sql, at) if form else None
    name = found and found["name"]
    return found[0] if found and name and BIND_NAME.fullmatch(name) else ""


def _written(sql: str, platform: str, said: str) -> str:
    """The name that a database says as `said`, as `sql` writes it, when that may be said."""
    names = names_of(sql, platform) if said else []
    return next((_sayable(sql, name) for name in names if is_name(name, said) and name.plain), "")


def _sayable(sql: str, name: SqlName) -> str:
    """The name as an error may say it, which run history keeps: never a value."""
    word = sql[name.start : name.end]
    return word if name.plain and len(word) <= _WORD_MOST and redact(word) == word else ""


_LINE_END = re.compile(r"\r\n?|\n")
_NUMBER = re.compile(r"0[xX]\w+|\.?\d(?:[eE][+-](?=\d)|[\w.])*")


def _place(sql: str, start: int, end: int) -> Place:
    lines = [line.end() for line in _LINE_END.finditer(sql, 0, start)]
    return Place(len(lines) + 1, start - (lines[-1] if lines else 0) + 1, end - start)


def _unended(sql: str, platform: str) -> UnendedSql | None:
    try:
        for _ in sql_tokens(sql, platform):
            pass
    except UnendedSql as exc:
        return exc
    return None


def _second_statement(sql: str, platform: str) -> int | None:
    """Where a statement starts after a `;`, if one does."""
    ended = False
    for token in _tokens(sql, platform):
        is_end = token.kind == "other" and token.text == ";"
        if ended and not is_end:
            return token.start
        ended = ended or is_end
    return None


def _bracket(sql: str, platform: str) -> Fault | None:
    """What is missing when `sql` has more of one bracket than of the other."""
    signs = [token.text for token in _tokens(sql, platform) if token.kind == "other"]
    opened, closed = signs.count("("), signs.count(")")
    if opened == closed:
        return None
    which = "a closing" if opened > closed else "an opening"
    why = f"{which} bracket is missing: it has {opened} `(` and {closed} `)`"
    return Fault(NO_BRACKET.code, why, NO_BRACKET.hint)


def _quoted_name(sql: str, start: int, closing: str) -> tuple[str, int]:
    """The quoted name that opens at `start`, and just past it ("a""b" is a"b)."""
    opening, parts, i = sql[start], [], start
    while True:
        end = sql.find(closing, i + 1)
        if end < 0:
            raise UnendedSql("a quoted name", start)
        parts.append(sql[i + 1 : end])
        i = end + 1
        if not (opening == closing and sql.startswith(closing, i)):
            return closing.join(parts), i


def _string_end(sql: str, quote: int, start: int, *, backslash: bool) -> int:
    """Just past the string whose first quote is at `quote` ('it''s'; with `backslash`,
    E'it\\'s' too); `start` is where what stands before that quote does."""
    i = quote + 1
    while i < len(sql):
        if backslash and sql[i] == "\\" or sql.startswith("''", i):
            i += 2
        elif sql[i] == "'":
            return i + 1
        else:
            i += 1
    raise UnendedSql("a quote", start)


def _q_quote_end(sql: str, quote: int, start: int) -> int:
    """Just past Oracle's q'<delimiter>...<delimiter>' whose first quote is at `quote`."""
    if quote + 1 >= len(sql):
        raise UnendedSql("a quote", start)
    opening = sql[quote + 1]
    end = sql.find(_Q_CLOSE.get(opening, opening) + "'", quote + 2)
    if end < 0:
        raise UnendedSql("a quote", start)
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
    raise UnendedSql("a comment", start)


def _unreadable(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, SQL_UNREADABLE, message, hint)
