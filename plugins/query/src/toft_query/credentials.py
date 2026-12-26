"""Whether a query's texts hold a password or a token: they are kept in the clear, listed and
shown, so a save refuses one, and so does what keeps a text that is still typed. Both ask
`with_credentials`, so neither keeps what the other refuses.

What stands beside the SQL (a name, a description) is asked what every artifact's description is
(`toft.core.descriptions`). In the SQL only what is a credential beyond doubt counts, since a
person can't say that it is none: what `holds_unmistakable_credential` finds in any text (a URL
with a login, a whole connection string, a token known by its shape, a private key, and the
password that a statement sets, `ALTER USER a IDENTIFIED BY x`, in a string and a comment too), and
where SQL holds a password: in a string or a comment as `user/password@host` or `password=...`.
A placeholder (`:pw`, `&pw`, `***`) or a pattern (`password=%`) is none.

Read as SQL, `IDENTIFIED BY` and PostgreSQL's `PASSWORD` need no statement before them: outside a
string and a comment no word there is English. So the half of a statement is refused as well, which
core's rule, for a text of any kind, can't tell. Such a text is only ever here: run history keeps
none of a query's own."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Iterable, Iterator

from toft.core.descriptions import looks_secret
from toft.core.redact import holds_unmistakable_credential, unmistakable_credentials
from toft.core.sql_text import UnendedSql, sql_tokens

# a password's first character: no placeholder's, no pattern's
_FIRST = r"""[^\s'"/;,:&$%{}<>*?|()]"""
_LOGIN = (
    r"(?<![\w$#./@:-])[A-Za-z][\w$#.]{0,127}/" + _FIRST + r"""[^\s'"<>/]{0,127}@"""
    r"[A-Za-z0-9][\w.-]{0,253}"
)
_PAIR = r"(?<![\w.-])(?:\w{1,64}_)?(?:password|passwd|pwd)='{0,2}" + _FIRST
_IN_STRING = re.compile(f"{_LOGIN}|{_PAIR}", re.IGNORECASE)
# a comment is prose too (`sales/bi@corp.com knows`): a login there has a port, a service or
# the command it is for
_IN_COMMENT = re.compile(
    rf"{_LOGIN}(?::\d|/\w)|\b(?:sqlplus|sqlcl|conn|connect)\s(?:-\S{{1,40}}\s{{1,9}}){{0,4}}{_LOGIN}",
    re.IGNORECASE,
)
# a password whose quote is not ended yet, to the end of its line
_OPENED = re.compile(r"""['"]*\s*[^\n]*""")


def with_credentials(
    sql: str | None, engine: str | None, beside: Iterable[tuple[str, str | None]] = ()
) -> list[str]:
    """Which of a query's texts hold a password or a token: `sql`, as `engine` reads it, and those
    `beside` it, each with its name."""
    found = ["sql"] if sql is not None and holds_credential(sql, engine or "") else []
    return found + [
        name
        for name, text in beside
        if text is not None and (looks_secret(text) or holds_unmistakable_credential(text))
    ]


def holds_credential(sql: str, engine: str) -> bool:
    """Whether `sql`, as `engine` reads it, holds a password or a token."""
    return next(_credentials(sql, engine), None) is not None


def credential_lines(sql: str, engine: str) -> list[int]:
    """The lines of `sql`, from 1, that a password or a token stands on."""
    ends = [m.start() for m in re.finditer("\n", sql)]
    lines: set[int] = set()
    for start, end in _credentials(sql, engine):
        first, last = bisect_left(ends, start), bisect_left(ends, max(start, end - 1))
        lines.update(range(first + 1, last + 2))
    return sorted(lines)


def _credentials(sql: str, engine: str) -> Iterator[tuple[int, int]]:
    """Where each one begins, and a place on the last line of it. A string or a comment that is not
    ended yet (`UnendedSql`), in a text that is still typed, is read to the text's end."""
    yield from unmistakable_credentials(sql)
    before = last = ""  # the two words before a part, when nothing else is between them
    end = 0  # of the last part
    try:
        for token in sql_tokens(sql, engine):
            part, end = sql[token.start : token.end], token.end
            if token.kind == "comment":
                yield from _found(_IN_COMMENT, part, token.start)
                continue
            is_password = token.kind == "string" and last == "PASSWORD"
            if is_password or ((before, last) == ("IDENTIFIED", "BY") and token.kind != "other"):
                yield token.start, token.end
            elif token.kind == "string":
                yield from _found(_IN_STRING, part, token.start)
            before, last = last, token.text if token.kind == "word" else ""
    except UnendedSql:
        rest = sql[end:].lstrip()  # it begins with what opens the string or the comment
        start = len(sql) - len(rest)
        is_name = rest[0] in '"`['
        if rest.startswith("/*"):
            yield from _found(_IN_COMMENT, rest, start)
        elif (last == "PASSWORD" and not is_name) or (before, last) == ("IDENTIFIED", "BY"):
            if rest.strip("'\"") and (first := _OPENED.match(rest)):
                yield start, start + first.end()
        else:
            yield from _found(_IN_STRING, rest, start)


def _found(pattern: re.Pattern[str], part: str, start: int) -> Iterator[tuple[int, int]]:
    """Where `pattern` is in `part`, which begins at `start`."""
    for m in pattern.finditer(part):
        yield start + m.start(), start + m.end()
