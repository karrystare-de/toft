"""What a person's own SQL, a `sql` step's text, names of the pipeline's: variables (`:since`), and
temporary tables, each by a word or a quoted name.

A name is one outside texts, quoted names and comments, as DuckDB splits the SQL
(`toft.core.sql_text`). DuckDB has colons of its own, and blanks may stand round them:
`day::date`, `{'k': v}`, `l[1 :n]`, `total: a + b`, `lambda x: x + 1`. Each follows a value or a
name, or begins a bound of a slice. So a colon is a variable's only where a value begins and
DuckDB reads no bound: after an operator, a comma, an opening bracket or a word like `and`.
Everything else goes to DuckDB as it is, also when a variable has the name after the colon.
`l[1:(:n)]` names the variable in a slice, as a `(` begins a value.

A text whose end DuckDB does not find names nothing: it is no SELECT, and the run says why.

Light: no driver."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping
from typing import NamedTuple

from toft.core.dsl import VARIABLE_NAME, Compiled, VariableKind, variable_sql
from toft.core.sql_text import DUCKDB, SqlToken, UnendedSql, sql_tokens

_NAMED = re.compile(rf":({VARIABLE_NAME.pattern})(?![\w$])")

# what a value follows, in DuckDB's grammar: the characters, and the words that are no name
_OPENING = frozenset("(,{;~!@#%^&|*+-/<>=")
_KEYWORDS = {
    "ALL", "AND", "ANY", "ARRAY", "ASYMMETRIC", "BOTH", "BY", "CASE", "DISTINCT", "ELSE", "FOR",
    "FROM", "GLOB", "HAVING", "ILIKE", "IN", "IS", "LEADING", "LIKE", "LIMIT", "NOT", "OFFSET",
    "ON", "OR", "OVERLAPS", "PLACING", "QUALIFY", "SELECT", "SOME", "SYMMETRIC", "THEN", "TO",
    "TRAILING", "WHEN", "WHERE",
}  # fmt: skip
# the words that are a name where a value begins (`select range :n`), and after one are followed
# by a value (`rows :n preceding`, `at time zone :tz`, `[x for x in l if :all]`)
_AFTER_A_VALUE = {"BETWEEN", "ESCAPE", "FIRST", "GROUPS", "IF", "NEXT", "RANGE", "ROWS", "ZONE"}

_NOTHING = [""] * 4  # as many parts as are looked at before the `in` of a list


def _tokens(sql: str) -> list[SqlToken]:
    try:
        return [token for token in sql_tokens(sql, DUCKDB) if token.kind != "comment"]
    except UnendedSql:
        return []


def _outside(sql: str, marks: str) -> Iterator[SqlToken]:
    """The parts of `sql` that no text, quoted name or comment holds, when it has one of `marks`."""
    if any(mark in sql for mark in marks):
        yield from (token for token in _tokens(sql) if token.kind == "other")


def words(sql: str) -> Iterator[str]:
    """Each word and quoted name of `sql` in upper case, but one after a dot: that is a column's
    or a field's (`o.total`), and no table's."""
    after_dot = False
    for token in _tokens(sql):
        if token.kind in ("word", "name") and not after_dot:
            yield token.text.upper()
        after_dot = token.kind == "other" and token.text == "."


class _Colon(NamedTuple):
    """A colon with a name right after it."""

    name: str
    start: int
    end: int
    variable: bool  # else it is one of DuckDB's own
    after: str  # the word or character before it


def _colons(sql: str) -> Iterator[_Colon]:
    begins = True  # whether a value may begin here
    last = before = ""  # the word or character right before here, and the one before that
    # the brackets round here, and a lambda's names; a slice's holds its colons too: `[`, `[:`
    open_: list[str] = []
    at = 0
    for token in _tokens(sql) if ":" in sql else ():
        if token.start < at:
            continue  # of a cast's `::`, or a variable's name
        text = token.text if token.kind in ("word", "other") else ""
        within = open_[-1] if open_ else ""
        if sql.startswith("::", token.start):
            at, text, begins = token.start + 2, "::", False
        elif text == ":":
            bound = last in ("[", ":") or (last == "-" and before == ":")
            own = not begins or (within in ("[", "[:") and bound) or within == "LAMBDA"
            if (found := _NAMED.match(sql, token.start)) is not None:
                yield _Colon(found[1], *found.span(), not own, last)
            if within == "LAMBDA":
                open_.pop()
            elif own and within.startswith("["):
                open_[-1] += ":"
            if found is not None and not own:
                at, text = found.end(), ""
            begins = own
        elif text and text in "([{":
            if text == "(":
                kind = "distinct on (" if (before, last) == ("DISTINCT", "ON") else "("
            else:
                kind = "[" if text == "[" and not begins else "{"  # a list's holds no bounds
            open_.append(kind)
            begins = True
        elif text and text in ")]}":
            begins = bool(open_) and open_.pop() == "distinct on ("
        elif last in (".", "::"):
            begins = False  # a field, a number's digits, or a type
        elif text == "LAMBDA":
            open_.append(text)
            begins = False
        elif text in _AFTER_A_VALUE:
            begins = not begins
        elif text != "NOT" or last == "IS":
            begins = text in _KEYWORDS or text in _OPENING
        before, last = last, text


def _variables(sql: str) -> Iterator[_Colon]:
    return (colon for colon in _colons(sql) if colon.variable)


def variables(sql: str) -> tuple[str, ...]:
    """The variables that `sql` names, each once, in the order it first does."""
    return tuple(dict.fromkeys(found.name for found in _variables(sql)))


def loose_lists(sql: str, lists: Collection[str]) -> Iterator[str]:
    """Those of `lists`, variables, that `sql` names anywhere but as all of what `in` or `not in`
    matches against. In `in (:ids, 1)` and after `=` DuckDB would take one for a single value."""
    if not lists or ":" not in sql:
        return
    tokens = _tokens(sql)
    texts = [token.text if token.kind in ("word", "other") else "" for token in tokens]
    texts = [*_NOTHING, *texts, *_NOTHING]  # so that each part has some before and after it
    places = {token.start: n for n, token in enumerate(tokens, len(_NOTHING))}
    for found in _variables(sql):
        if found.name in lists:
            before, after = places[found.start] - 1, places[found.start] + 2
            while texts[before] == "(" and texts[after] == ")":
                before, after = before - 1, after + 1
            # [x for x in :ids] and [x for x, i in :ids] go through it
            names = 4 if texts[before - 2] == "," else 2
            each = texts[before - names] == "FOR"
            if texts[before] != "IN" or each or texts[after] in ("[", ":", "."):
                yield found.name


def has_parameter(sql: str) -> bool:
    """Whether `sql` has a parameter as DuckDB writes one: `$since`, `$1` or `?`."""
    return any(token.text in ("$", "?") for token in _outside(sql, "$?"))


def with_variables(sql: str, kinds: Mapping[str, VariableKind]) -> Compiled:
    """`sql` with the SQL that stands for each variable in its place: no value is in it."""
    parts, at = [], 0
    for found in _variables(sql):
        # a blank before it: `then:n` is no `then$n`, a name
        parts += [sql[at : found.start], " ", variable_sql(found.name, kinds[found.name])]
        at = found.end
    names = variables(sql)
    return Compiled(
        "".join([*parts, sql[at:]]),
        scalars=tuple(name for name in names if kinds[name] is VariableKind.SCALAR),
        lists=tuple(name for name in names if kinds[name] is VariableKind.LIST),
    )


def unread(sql: str, names: Collection[str], message: str) -> str | None:
    """How to write the first of `names`, variables, that DuckDB took for a column in `sql`, or
    for no SQL, when that is what its error `message` is about."""
    for colon in _colons(sql):
        if colon.variable or colon.name not in names:
            continue
        name = colon.name
        if colon.after == "INTERVAL" and "syntax error" in message:
            return f"DuckDB takes a variable after `interval` in brackets: interval (:{name}) day."
        if f'"{name}"' in message:
            return (
                f"The colon of this `:{name}` is DuckDB's own, as in l[1:{name}], so `{name}` is "
                f"a column there. Write the variable as (:{name}), after that colon: "
                f"l[1:(:{name})]."
            )
    return None
