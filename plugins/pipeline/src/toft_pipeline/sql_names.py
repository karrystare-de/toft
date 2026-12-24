"""What a person's own SQL, a `sql` step's text, names of the pipeline's: variables (`:since`), and
temporary tables, each by a word or a quoted name.

A name is one outside texts, quoted names and comments, as DuckDB splits the SQL
(`toft.core.sql_text`). DuckDB has colons of its own, each with what it belongs to right before it:
`day::date`, `{'k':v}`, `a[1:n]`, `total: a + b`. So the colon of a variable comes after a blank, an
operator, a comma or an opening bracket, with the name right after it.

A text whose end DuckDB does not find names nothing: it is no SELECT, and the run says why.

Light: no driver."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping

from toft.core.dsl import VARIABLE_NAME, Compiled, VariableKind, variable_sql
from toft.core.sql_text import DUCKDB, SqlToken, UnendedSql, sql_tokens

_VARIABLE = re.compile(rf"""(?<![\w:"'`)\]}}$]):({VARIABLE_NAME.pattern})(?![\w$])""")


def _tokens(sql: str) -> list[SqlToken]:
    try:
        return [token for token in sql_tokens(sql, DUCKDB) if token.kind != "comment"]
    except UnendedSql:
        return []


def _outside(sql: str, marks: str) -> Iterator[SqlToken]:
    """The parts of `sql` that no text, quoted name or comment holds, when it has one of `marks`."""
    if any(mark in sql for mark in marks):
        yield from (token for token in _tokens(sql) if token.kind == "other")


def words(sql: str) -> frozenset[str]:
    """Each word and quoted name of `sql` in upper case, but one after a dot: that is a column's
    or a field's (`o.total`), and no table's."""
    found, after_dot = set(), False
    for token in _tokens(sql):
        if token.kind in ("word", "name") and not after_dot:
            found.add(token.text.upper())
        after_dot = token.kind == "other" and token.text == "."
    return frozenset(found)


def _variables(sql: str) -> Iterator[re.Match[str]]:
    for token in _outside(sql, ":"):
        if token.text == ":" and (found := _VARIABLE.match(sql, token.start)) is not None:
            yield found


def variables(sql: str) -> tuple[str, ...]:
    """The variables that `sql` names, each once, in the order it first does."""
    return tuple(dict.fromkeys(found[1] for found in _variables(sql)))


def has_parameter(sql: str) -> bool:
    """Whether `sql` has a parameter as DuckDB writes one: `$since`, `$1` or `?`."""
    return any(token.text in ("$", "?") for token in _outside(sql, "$?"))


def with_variables(sql: str, kinds: Mapping[str, VariableKind]) -> Compiled:
    """`sql` with the SQL that stands for each variable in its place: no value is in it."""
    parts, at = [], 0
    for found in _variables(sql):
        parts += [sql[at : found.start()], variable_sql(found[1], kinds[found[1]])]
        at = found.end()
    names = variables(sql)
    return Compiled(
        "".join([*parts, sql[at:]]),
        scalars=tuple(name for name in names if kinds[name] is VariableKind.SCALAR),
        lists=tuple(name for name in names if kinds[name] is VariableKind.LIST),
    )
