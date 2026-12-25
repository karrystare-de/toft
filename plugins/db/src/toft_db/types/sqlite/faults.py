"""What a refused query of an SQLite file says: the line, the word and a sentence in plain words.

Python's sqlite3 gives no place (SQLite's own sqlite3_error_offset is not in it), so it is asked
for: SQLite reads a word and a name in any case, and its message repeats the one that is wrong as
the text writes it. So the places of that word are told apart by its letters: the one whose
letters SQLite says back is the one it means. A sign has no letters: there the text is cut short
after each. An answer that fits no place, as for a name inside a view, is no place, and then the
word is said and no line. Nothing of a text that is asked about runs (EXPLAIN), and nothing of a
message is kept.
"""

from __future__ import annotations

import re
import sqlite3
import string
from bisect import bisect_left
from collections.abc import Sequence

from toft.core.errors import HandlerError
from toft.core.sql_text import (
    MISPLACED,
    NO_COLUMN,
    NO_FUNCTION,
    NO_TABLE,
    NOT_READ,
    OTHER_VALUES,
    SQLITE,
    TOO_SHORT,
    TWO_COLUMNS,
    Fault,
    UnendedSql,
    is_name,
    names_of,
    sql_tokens,
)
from toft_db.errors import wrong_sql

# what is wrong with a caller's SQL, by the words SQLite has for it; `name` is the wrong one
_FAULTS: tuple[tuple[re.Pattern[str], Fault], ...] = tuple(
    (re.compile(words, re.DOTALL), fault)
    for words, fault in (
        (r'no such column: "(?P<name>.+)" - should this be .+', NO_COLUMN),
        (r"no such column: (?P<name>.+)", NO_COLUMN),
        (r"no such table: (?P<name>.+)", NO_TABLE),
        (r"no such function: (?P<name>.+)", NO_FUNCTION),
        (r"ambiguous column name: (?P<name>.+)", TWO_COLUMNS),
        (r"misuse of aggregate(?: function|:) (?P<name>.+)\(\)", MISPLACED),
        (r"wrong number of arguments to function (?P<name>.+)\(\)", OTHER_VALUES),
        (r"incomplete input", TOO_SHORT),
        (r'near "(?P<name>.+)": syntax error', NOT_READ),
        (r'unrecognized token: "(?P<name>.+)"', NOT_READ),
    )
)
_OTHER_CASE = str.maketrans(
    string.ascii_letters, string.ascii_uppercase + string.ascii_lowercase
)  # of the letters that SQLite reads in any case
type _Where = tuple[int, int]  # from the first letter to past the last


def refused_sql(
    conn: sqlite3.Connection, profile: str, exc: sqlite3.Error, sql: str
) -> HandlerError | None:
    """What is wrong with the caller's `sql`, when `exc` says so in words toft knows."""
    fault, name = _read(str(exc))
    if fault is None:
        return None
    if fault is TOO_SHORT:
        return wrong_sql(sql, SQLITE, profile, fault, len(sql))
    at = _place(conn, sql, fault, name)
    # a word that can't be read may be a value, or a part of one
    return wrong_sql(sql, SQLITE, profile, fault, at, name="" if fault is NOT_READ else name)


def _read(said: str) -> tuple[Fault | None, str]:
    """The fault that a message of SQLite's is, and the name in it."""
    for words, fault in _FAULTS:
        if found := words.fullmatch(said):
            return fault, found.groupdict().get("name") or ""
    return None, ""


def _place(conn: sqlite3.Connection, sql: str, fault: Fault, name: str) -> int | None:
    """The letter of `sql`, from 0, where the `name` stands that `fault` is about; None when that
    is not sure."""
    if fault is NOT_READ:
        wheres = _words(sql, name)
        if name.translate(_OTHER_CASE) == name:
            return _cut_short(conn, sql, wheres)
    else:
        wheres = [(n.start, n.end) for n in names_of(sql, SQLITE) if is_name(n, name)]
    return _by_letters(conn, sql, wheres, fault, name)


def _by_letters(
    conn: sqlite3.Connection, sql: str, wheres: Sequence[_Where], fault: Fault, name: str
) -> int | None:
    """Which of `wheres`, the places of `name`, SQLite means: each question writes half of those
    that are left in the other case, and SQLite says it in the case it stands in."""
    other = name.translate(_OTHER_CASE)

    def is_among(few: Sequence[_Where]) -> bool:
        return _read(_said(conn, _in_other_case(sql, few))) == (fault, other)

    if other == name or not is_among(wheres):  # none of them: it stands in a view
        return None
    while len(wheres) > 1:
        half = wheres[: len(wheres) // 2]
        wheres = half if is_among(half) else wheres[len(half) :]
    return wheres[0][0] if is_among(wheres) else None


def _in_other_case(sql: str, wheres: Sequence[_Where]) -> str:
    text, past = [], 0
    for start, end in wheres:
        text += [sql[past:start], sql[start:end].translate(_OTHER_CASE)]
        past = end
    return "".join([*text, sql[past:]])


def _cut_short(conn: sqlite3.Connection, sql: str, wheres: Sequence[_Where]) -> int | None:
    """Which of `wheres`, the places of a sign or a number, SQLite cannot read on from: it reads
    from left to right, so a text that ends there is refused in the same words as all of it, and
    one that ends before is not."""
    said = _said(conn, sql)
    first = bisect_left(wheres, True, key=lambda where: _said(conn, sql[: where[1]]) == said)
    return wheres[first][0] if first < len(wheres) else None


def _words(sql: str, word: str) -> list[_Where]:
    """Where `word`, a word or a sign as SQLite reads one, stands in `sql`."""
    found, past = [], 0
    try:
        for part in sql_tokens(sql, SQLITE):
            if part.kind == "comment" or part.start < past:
                continue
            if sign := _LONG_SIGN.match(sql, part.start):
                past = sign.end()  # its letters are no signs of their own
            end = part.start + len(word)
            whole = past <= end and not (_IN_A_WORD.match(word[-1]) and _IN_A_WORD.match(sql, end))
            if whole and sql.startswith(word, part.start):
                found.append((part.start, end))
    except UnendedSql:  # a quote that never ends: what stands before it
        pass
    return found


_IN_A_WORD = re.compile(r"[\w$]")
_LONG_SIGN = re.compile(r"->>?|\|\||<[<=>]|>[>=]|==|!=")


def _said(conn: sqlite3.Connection, sql: str) -> str:
    """What SQLite says of `sql` as it reads it, "" when it can: EXPLAIN runs nothing of it."""
    try:
        conn.execute(f"EXPLAIN {sql}").close()
    except sqlite3.OperationalError as exc:
        return str(exc)
    except sqlite3.Error:  # it could, and has binds that no value is given for here
        pass
    return ""
