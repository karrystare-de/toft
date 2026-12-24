"""How a step's SQL reads the pipeline's variables: each value as what it was cut from.

**One value** is a parameter, and DuckDB gives that the type of the value alone: 19.99 is a
DECIMAL(4,2), and 7 an INTEGER. What a slice cut has its column's type (`typed`), or a new column of
it would be of another width each day, which its table refuses.

**A list** is read by `x in :ids`, which finds the values that are `x`, and none that is only close
to it (`exactly`). DuckDB's `IN` over a subquery takes one type for both sides first, and what
doesn't fit it is rounded without a word: a DECIMAL(12,4) beside a DECIMAL(38,2) loses two places, a
BIGINT beside a DOUBLE its last digits. So the list is read as the type of what stands before `in`,
and of its values only the ones that are the same number there: no other could be `x`, which is
never cast.

That type only DuckDB knows, for an expression and for a person's own SQL alike. It says so when it
refuses to compare `x` with a type that nothing goes with. So each use of a list reads a column of
that type first, and DuckDB is asked to bind the query until it refuses no more. A refusal in other
words leaves the lists so, which nothing can be compared with: an error, never other rows."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from toft.core.dsl import LIST_COLUMN, Compiled, VariableKind, variable_sql
from toft.core.sql import ident, literal
from toft.core.sql_text import DUCKDB, UnendedSql, sql_tokens

_V = ident(LIST_COLUMN)
# a use's column that nothing is compared with has the use's place as its field's name
_REFUSED = re.compile(
    r"Cannot compare values of type (.+) and STRUCT\(_in(\d+) BLOB\)\[\] in IN/ANY/ALL", re.DOTALL
)
_WHOLE = {
    "TINYINT": 3, "SMALLINT": 5, "INTEGER": 10, "BIGINT": 19, "HUGEINT": 39,
    "UTINYINT": 3, "USMALLINT": 5, "UINTEGER": 10, "UBIGINT": 20, "UHUGEINT": 39,
}  # fmt: skip
_DECIMAL = re.compile(r"DECIMAL\((\d+),(\d+)\)")
_FLOATS = ("FLOAT", "DOUBLE")
_MOST_DIGITS = 38  # of a DECIMAL
# for the types with no wider one: a value at their very end
_AT_THE_END = {
    "FLOAT": "-1e-45", "DOUBLE": "-4.9406564584124654e-324",
    "HUGEINT": str(-(2**127)), "UHUGEINT": str(2**128 - 1),
}  # fmt: skip


def typed(sql: str, types: Mapping[str, str]) -> str:
    """`sql` with each parameter that has one of `types`, by its name, read as that type."""
    parts, at, mark = [], 0, None
    try:
        for token in sql_tokens(sql, DUCKDB) if types else ():
            name = sql[token.start : token.end]
            if mark == token.start and token.kind == "word" and name in types:
                parts += [sql[at : mark - 1], f"CAST(${name} AS {types[name]})"]
                at = token.end
            mark = token.end if name == "$" else None
    except UnendedSql:  # no SELECT: DuckDB says why
        return sql
    return "".join([*parts, sql[at:]])


def exactly(
    query: Compiled,
    files: Mapping[str, Path],
    run: Callable[[str], list[Any]],
    refusal: Callable[[str], str | None],
) -> str:
    """The SQL of `query`, in which each use of a list, whose values are in one of `files`, reads
    them as the type of what they are compared with. `run` gives a statement's rows, and `refusal`
    what DuckDB says against a SELECT as it binds it, if anything."""
    names, between = _uses(query)
    lists = _Lists(files, run)
    unread = [lists.unread(n) for n in range(len(names))]
    views = [*unread]

    def sql() -> str:
        uses = zip(names, views, between[1:], strict=True)
        return between[0] + "".join(f"{_reading(*use)}{after}" for *use, after in uses)

    def reads_as_another(error: str) -> bool:
        """Whether a use whose type is not known yet can read what another one of its list does: a
        GROUP BY takes `x in :ids` for the one it names only when their texts are the same. The
        query is then refused no more, or not with this `error`."""
        for n, name in enumerate(names):
            others = {
                view for m, view in enumerate(views) if names[m] == name and view != unread[m]
            }
            for view in sorted(others) if views[n] == unread[n] else ():
                views[n] = view
                after = refusal(sql())
                if after is None or _place(after) != _place(error):
                    return True
                views[n] = unread[n]
        return False

    while (error := refusal(sql())) is not None:
        told = _REFUSED.search(error)
        if told is not None:
            views[int(told[2])] = lists.beside(names[int(told[2])], told[1])
        elif not reads_as_another(error):
            return sql()  # it is wrong in itself, and says so as it runs
    # what no refusal told of goes with any type, as JSON does
    views = [
        lists.beside(name, "") if view in unread else view
        for name, view in zip(names, views, strict=True)
    ]
    return sql()


def _uses(query: Compiled) -> tuple[list[str], list[str]]:
    """The variable of each use of a list in the SQL of `query`, and the text before, between and
    after them. The words of a use in a text or a comment are none."""
    names: list[str] = []
    between = [query.sql]
    if query.lists:
        try:
            tokens = {t.start for t in sql_tokens(query.sql, DUCKDB) if t.kind == "other"}
        except UnendedSql:  # no SELECT: DuckDB says why
            return names, between
        wanted = {variable_sql(name, VariableKind.LIST): name for name in query.lists}
        at = 0
        for found in re.finditer("|".join(map(re.escape, wanted)), query.sql):
            if found.start() in tokens:
                between[-1:] = [query.sql[at : found.start()], query.sql[found.end() :]]
                names.append(wanted[found.group()])
                at = found.end()
    return names, between


def _reading(name: str, view: str) -> str:
    """The SQL of the list `name` as its use reads it: the values of `view`."""
    return variable_sql(name, VariableKind.LIST).replace(f"read_parquet(${name})", ident(view))


def _place(error: str) -> str:
    """What DuckDB says and where, whichever views the lists are read from: their names are all of
    one length."""
    return re.sub(r"_(?:in|as)\d+", "", error)


class _Lists:
    """The views that a query's lists are read from: each list as each type it is compared with."""

    def __init__(self, files: Mapping[str, Path], run: Callable[[str], list[Any]]) -> None:
        self._run = run
        self._files = {name: f"read_parquet({literal(str(file))})" for name, file in files.items()}
        self._types: dict[str, str] = {}
        self._made: dict[tuple[str, str], str] = {}

    def unread(self, n: int) -> str:
        """The view of the `n`th use until its type is known: a column nothing is compared with."""
        view = f"_in{n:06}"
        self._run(f"CREATE VIEW {view} AS SELECT NULL::STRUCT({view} BLOB)[] AS {_V}")
        return view

    def beside(self, name: str, type_: str) -> str:
        """The view of the list `name` for a value of `type_`."""
        if name not in self._types:
            ((_, own, *_),) = self._run(f"DESCRIBE SELECT {_V} FROM {self._files[name]}")
            self._types[name] = own
        own = self._types[name]
        if type_ == own or not (_is_number(type_) and _is_number(own)):
            type_ = own  # DuckDB takes both as one, or says that they are not
        if (name, type_) not in self._made:
            view = self._made[name, type_] = f"_as{len(self._made):06}"
            self._run(f"CREATE VIEW {view} AS {self._as_numbers(name, own, type_)}")
        return self._made[name, type_]

    def _as_numbers(self, name: str, own: str, type_: str) -> str:
        """The SELECT of the list's values, of type `own`, as numbers of `type_`."""
        file = self._files[name]
        if type_ == own:
            return f"SELECT {_V} FROM {file}"
        there = f"SELECT {_V} AS o, {_cast(_V, own, type_)} AS n FROM {file}"
        same = f"SELECT n AS {_V} FROM ({there}) WHERE o IS NULL OR {_cast('n', type_, own)} = o"
        ((given, kept),) = self._run(
            f"SELECT (SELECT count(*) FROM {file}), (SELECT count(*) FROM ({same}))"
        )
        # a null is in no list with a value, and not in none: one value has to stay
        return same if kept or not given else f"SELECT {_no_value_s(type_)} AS {_V}"


def _is_number(type_: str) -> bool:
    return type_ in _WHOLE or type_ in _FLOATS or _DECIMAL.fullmatch(type_) is not None


def _cast(value: str, own: str, type_: str) -> str:
    """`value`, a number of type `own`, as one of `type_`: null where that has none like it. A
    whole DOUBLE is the number it is, and another the one it is written as, `19.99`: DuckDB's own
    casts between a DOUBLE and a DECIMAL go through a product, which is not exact."""
    if own in _FLOATS and type_ not in _FLOATS:
        whole = type_ if type_ in _WHOLE else "HUGEINT"
        return (
            f"CASE WHEN {value} = trunc({value}) THEN TRY_CAST(TRY_CAST({value} AS {whole}) AS "
            f"{type_}) ELSE TRY_CAST({value}::VARCHAR AS {type_}) END"
        )
    if type_ in _FLOATS and own not in _FLOATS:
        return f"TRY_CAST({value}::VARCHAR AS {type_})"
    return f"TRY_CAST({value} AS {type_})"


def _no_value_s(type_: str) -> str:
    """A value that nothing of `type_` is: of a wider type, one too large for it."""
    if type_ in _AT_THE_END:
        return f"CAST('{_AT_THE_END[type_]}' AS {type_})"
    found = _DECIMAL.fullmatch(type_)
    digits, places = map(int, found.groups()) if found else (_WHOLE[type_], 0)
    if digits < _MOST_DIGITS:
        return f"CAST('1{'0' * (digits - places)}' AS DECIMAL({digits + 1},{places}))"
    return f"CAST('-{'9' * (digits - places)}.{'9' * places}' AS {type_})"
