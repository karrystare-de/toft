"""Whether a query's SQL holds a password or a token: a saved query is kept in the clear, listed
and shown, so its save refuses one.

Only what is a credential beyond doubt counts, since a person can't say that it is none: what
`holds_unmistakable_credential` finds in any text (a URL with a login, a whole connection
string, a token known by its shape, a private key), and where SQL holds a password: after
`IDENTIFIED BY` or PostgreSQL's `PASSWORD`, and in a string or a comment as `user/password@host`
or `password=...`. A placeholder (`:pw`, `&pw`, `***`) or a pattern (`password=%`) is none."""

from __future__ import annotations

import re

from toft.core.redact import holds_unmistakable_credential
from toft.core.sql_text import UnendedSql, sql_tokens

# a password's first character: no placeholder's, no pattern's
_FIRST = r"""[^\s'"/;,:&$%{}<>*?|()]"""
_LOGIN = (
    r"(?<![\w$#./@:-])[A-Za-z][\w$#.]{0,127}/" + _FIRST + r"""[^\s'"<>/]{0,127}@"""
    r"[A-Za-z0-9][\w.-]{0,253}"
)
_DDL = (
    r"\b(?:(?:CREATE|ALTER)\s{1,9}USER|CONNECT\s{1,9}TO)\s{1,9}\S{1,130}\s{1,9}IDENTIFIED\s{1,9}BY"
    r"""\s{1,9}(?:"|""" + _FIRST + ")"
)
_PAIR = r"(?<![\w.-])(?:\w{1,64}_)?(?:password|passwd|pwd)='{0,2}" + _FIRST
_IN_STRING = re.compile(f"{_LOGIN}|{_DDL}|{_PAIR}", re.IGNORECASE)
# a comment is prose too (`sales/bi@corp.com knows`): a login there has a port, a service or
# the command it is for
_IN_COMMENT = re.compile(
    rf"{_LOGIN}(?::\d|/\w)|\b(?:sqlplus|sqlcl|conn|connect)\s(?:-\S{{1,40}}\s{{1,9}}){{0,4}}{_LOGIN}"
    f"|{_DDL}",
    re.IGNORECASE,
)


def holds_credential(sql: str, engine: str) -> bool:
    """Whether `sql`, as `engine` reads it, holds a password or a token. A string or a comment that
    is not ended yet (`UnendedSql`), in a text that is still typed, is read to the text's end."""
    if holds_unmistakable_credential(sql):
        return True
    before = last = ""  # the two words before a part, when nothing else is between them
    end = 0  # of the last part
    try:
        for token in sql_tokens(sql, engine):
            part, end = sql[token.start : token.end], token.end
            if token.kind == "comment":
                if _IN_COMMENT.search(part):
                    return True
                continue
            if token.kind == "string" and (last == "PASSWORD" or _IN_STRING.search(part)):
                return True
            if (before, last) == ("IDENTIFIED", "BY") and token.kind != "other":
                return True
            before, last = last, token.text if token.kind == "word" else ""
    except UnendedSql:
        rest = sql[end:].lstrip()  # it begins with what opens the string or the comment
        if rest.startswith("/*"):
            return bool(_IN_COMMENT.search(rest))
        is_name = rest[0] in '"`['
        if (last == "PASSWORD" and not is_name) or (before, last) == ("IDENTIFIED", "BY"):
            return rest.strip("'\"") != ""
        return bool(_IN_STRING.search(rest))
    return False
