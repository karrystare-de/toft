"""What the ops of this package share: how an op is put together, how an arg that names columns is
refused, and the pieces of SQL that several steps write.

Names of columns are matched as they are written, in their case, as an expression's are. Two
columns of one step may not differ in case alone: DuckDB and a lake take them for one.

A refusal says where a name stands and never repeats it, as a value may have been typed there; the
input's own columns are in its hint."""

from __future__ import annotations

import itertools
import json
import math
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from toft.core.dsl import Compiled, VariableKind, can_name, meant_columns, parse, to_sql
from toft.core.errors import did_you_mean
from toft.core.names import slug
from toft.core.params import Params
from toft.core.sql import TEXTS, VALUE_NOT_TAKEN, RaisedError, fitted, ident
from toft_pipeline._common import bad_args, expression_at, is_text, place_of
from toft_pipeline.names import expressions
from toft_pipeline.ops import (
    Batches,
    Columns,
    Input,
    Op,
    OpKind,
    Reading,
    Reshaped,
    Select,
    register,
)
from toft_pipeline.over_rows import RowsCall, rows_call
from toft_pipeline.steps.types import ONLY_NULLS, common, said

if TYPE_CHECKING:
    import pyarrow as pa

_SHOWN = 20  # the most columns a hint lists
ITS_INPUT = "its input"


def sql_op(
    name: str,
    args: type[Params],
    columns: Callable[[Any, tuple[Columns, ...]], Columns],
    select: Callable[[Any, tuple[Input, ...]], Compiled | Reading],
    **more: Any,
) -> Op:
    """Register an SQL op. `columns` refuses what is wrong with the args for its inputs' columns;
    `select` is asked only once it has passed, so it may rely on that."""
    return expression_op(
        name, args, columns, lambda given, inputs, _: select(given, inputs), **more
    )


def expression_op(
    name: str,
    args: type[Params],
    columns: Callable[[Any, tuple[Columns, ...]], Columns],
    select: Select,
    kind: OpKind = OpKind.SQL,
    conditions: tuple[str, ...] = (),
    **more: Any,
) -> Op:
    """`sql_op` for one whose args hold expressions (`expressions`, `calls`): its `select` is told
    the kind of each variable they may name, and a condition in them that is the same for each row
    is refused. `conditions` are the args that are a condition as a whole, as a filter's is. `kind`
    is another for one whose rows are not in the chain."""
    whole = {f"`{arg}`" for arg in conditions}  # as `expressions` says where each stands

    def known_columns(given: Any, inputs: tuple[Columns, ...]) -> Columns:
        made = columns(given, inputs)
        known = inputs[0] if len(inputs) == 1 else None
        for place, text in expressions(op, vars(given)):
            refuse_constant_conditions(place, text, known, whole=place in whole)
        return made

    def refusing(
        given: Any, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
    ) -> Compiled | Reading:
        known_columns(given, tuple(frozenset(rows.columns) for rows in inputs))
        return select(given, inputs, kinds)

    op = register(Op(name, kind, args, columns=known_columns, select=refusing, **more))
    return op


def python_op(
    name: str,
    args: type[Params],
    columns: Callable[[Any, tuple[Columns, ...]], Columns],
    batches: Batches,
) -> Op:
    """Register an op whose steps run in Python. `columns` refuses what is wrong with the args for
    its input's columns; `batches` is asked only once it has passed, as `sql_op`'s `select` is."""

    def refusing(given: Any, rows: Input, held: pa.RecordBatchReader) -> Reshaped:
        columns(given, (frozenset(rows.columns),))
        return batches(given, rows, held)

    return register(Op(name, OpKind.PYTHON, args, columns=columns, batches=refusing))


def same_columns(args: Any, inputs: tuple[Columns, ...]) -> Columns:
    """The `columns` of an op whose output has its input's, whatever its args are."""
    return inputs[0]


# -- refusing args ----------------------------------------------------------------------------


def refuse_list(arg: str, names: Collection[str], example: str) -> None:
    """Refuse a list of columns that has none, or one of them twice."""
    if not names:
        raise bad_args(f"`{arg}` names no column", f"Name at least one, such as {example}.")
    seen: dict[str, int] = {}
    for n, name in enumerate(names, 1):
        first = seen.setdefault(name, n)
        if first != n:
            raise bad_args(
                f"columns {first} and {n} of `{arg}` are the same one", "Name each column once."
            )


def refuse_unknown(
    arg: str, names: Iterable[str] | str, known: Collection[str] | None, whose: str = ITS_INPUT
) -> None:
    """Refuse the first of `names`, or the one name `arg` is, that is no column of the input
    `whose` columns are `known`; none when those are not known yet."""
    for n, name in enumerate([names] if isinstance(names, str) else names, 1):
        if known is not None and name not in known:
            where = f"`{arg}`" if isinstance(names, str) else f"column {n} of `{arg}`"
            raise bad_args(f"{where} is none of {whose}'s", hint_of(name, known, whose))


def finds(name: str, known: Collection[str]) -> bool:
    """Whether one of the columns `known` is called `name` in whatever case, as DuckDB and a lake
    find one: for an op that hands its args on to them."""
    return name.lower() in {column.lower() for column in known}


def hint_of(name: str, known: Collection[str], whose: str = ITS_INPUT) -> str:
    """The column closest to `name`, and those there are."""
    lower = {column.casefold(): column for column in known}
    same = lower.get(name.casefold())
    near = f"Did you mean `{same}`?" if same else did_you_mean(name, known)
    names = sorted(known)
    more = f" and {len(names) - _SHOWN:,} more" if len(names) > _SHOWN else ""
    listed = f"{whose[0].upper()}{whose[1:]}'s columns are {', '.join(names[:_SHOWN])}{more}."
    return f"{near} {listed}" if near else listed


def refuse_names(arg: str, names: Iterable[str], *, keys: bool = True) -> None:
    """Refuse a name that no column can have, and two that are one in another case. `keys`:
    whether they are the keys of the mapping `arg`, else its values."""
    seen: dict[str, str] = {}
    for n, name in enumerate(names, 1):
        where = place_of(arg, n, name) if keys else f"`{arg}`, entry {n}"
        if not is_column_name(name):
            raise bad_args(
                f"{where}: no column can be called so",
                "A column's name has at least one character that shows, and no NUL.",
            )
        first = seen.setdefault(name.casefold(), where)
        if first != where:
            raise bad_args(
                f"{where}: {first} gives a column of the same name",
                "Give each column its own name: `a` and `A` are one to a lake.",
            )


def calls_in(
    arg: str, texts: Mapping[str, str], functions: Collection[str]
) -> dict[str, tuple[str, RowsCall]]:
    """The call over many rows that makes each new column of the mapping `arg`, after where it
    stands; refused is one of none of `functions`."""
    places = {name: place_of(arg, n, name) for n, name in enumerate(texts, 1)}
    return {name: (at, rows_call(texts[name], at, functions)) for name, at in places.items()}


def refuse_constants(calls: Iterable[tuple[str, RowsCall]], known: Columns) -> None:
    """Refuse a call over many rows, each after where it stands, that names no column: it takes the
    same of each row. Mostly it was to take a column, whose name stands in quotes and is a text:
    `count("Unit price")` would count every row."""
    for place, call in calls:
        with expression_at(place):
            taken = None if call.of is None else parse(call.of, lookups=True)
        if taken is not None and not taken.columns:
            raise bad_args(
                f"{place}: it names no column, so it takes the same of each row",
                _unquoted(taken.texts, known, "sum(amount). How many rows there are is count(*)."),
            )


def refuse_constant_conditions(
    place: str, text: str, known: Columns, *, whole: bool = False
) -> None:
    """Refuse the expression at `place` when a condition in it is the same for each row, as it names
    no column, no variable and no lookup; `whole`: all of it is a condition. Mostly a column's name
    stands there in quotes: by `"Unit price" == 5` a `filter` would keep no row, without a word."""
    with expression_at(place):
        constant = parse(text, lookups=True).constant_conditions(whole=whole)
    if constant:
        raise bad_args(
            f"{place}: a condition names no column, so it is the same for each row",
            _unquoted([t for one in constant for t in one.texts], known, "status == 'open'."),
        )


def _unquoted(texts: Iterable[str], known: Columns, example: str) -> str:
    """How to name each column that one of `texts` is the name of; else, how one is named, as in
    `example`."""
    found = meant_columns(texts, known or ())
    if not found:
        return (
            f"Name a column of the input, without quotes: {example} A column whose name has a "
            "blank is given another first, in a step before this one: "
            'rename(columns={"Unit price": "unit_price"}).'
        )
    taken = {column.casefold() for column in known or ()}
    renames: dict[str, str] = {}
    for column in found:
        if not can_name(column):
            renames[column] = _plain(column, {*taken, *renames.values()})
    a_text = "it is a text" if len(found) == 1 else "each is a text"
    write = f"write {' and '.join(renames.get(c, c) for c in found)} without quotes."
    if not renames:
        return f"In quotes {a_text}: {write}"
    names = json.dumps(renames, ensure_ascii=False)
    that = "that name. Give the column another"
    those = "those names. Give the columns others"
    return (
        f"In quotes {a_text}, and an expression can't write {that if len(renames) == 1 else those} "
        f"in a step before this one, rename(columns={names}), and {write}"
    )


def _plain(column: str, taken: Collection[str]) -> str:
    """A name like `column` that an expression can write, and none of `taken`: `don_gia` for
    `Đơn giá`."""
    # a đ is a letter of its own to Unicode, and no d with an accent
    name = slug(re.sub("[đĐ]", "d", column)).replace("-", "_").replace(".", "_") or "column"
    name = name if can_name(name) else f"c_{name}"
    numbered_ = (f"{name}_{n}" for n in itertools.count(2))
    return next(one for one in itertools.chain([name], numbered_) if one not in taken)


def refuse_ways(arg: str, by: Sequence[str], descending: bool | Sequence[bool]) -> None:
    """Refuse a `descending` that says more or fewer ways than the arg `arg` has columns, `by`."""
    if not isinstance(descending, bool) and len(descending) != len(by):
        raise bad_args(
            f"`descending` says {len(descending)} and `{arg}` names {len(by)}",
            f"Give one true or false for all, or one for each column of `{arg}`.",
        )


def refuse_odd_number(where: str, value: object, *, most: int = 2**63) -> None:
    """Refuse a number that a column of numbers has no type for: one of `most` or more, or as far
    below 0."""
    if isinstance(value, float) and not math.isfinite(value):
        raise bad_args(f"{where}: that is no finite number", "Give a number, or null for none.")
    if isinstance(value, int) and not -most <= value < most:
        hint = "Give one a BIGINT holds, or a text."
        if most > 2**63:
            hint = f"No column of numbers holds one of more than {len(str(most)) - 1} digits."
        raise bad_args(f"{where}: that number is too large", hint)


def is_column_name(name: str) -> bool:
    """Whether a column can be called `name`: it shows, and a file can hold it."""
    return bool(name.strip()) and "\0" not in name and is_text(name)


def refuse_out(out: str) -> None:
    """Refuse the arg `out` when no column can be called so."""
    if not is_column_name(out):
        raise bad_args("`out`: no column can be called so", "Give the new column a name.")


# the hint of a new column that has another's name, but for its case
SAME_CASE = (
    "To change that column, write its name as it stands, in the same case; for a new one, give "
    "it another name."
)


def refuse_clash(where: str, name: str, others: Iterable[str], hint: str) -> None:
    """Refuse `name`, which `where` gives a column, when one of `others` is called so in any
    case: nothing is overwritten that nobody named."""
    if any(name.casefold() == other.casefold() for other in others):
        raise bad_args(f"{where}: another column has that name already", hint)


# -- types ------------------------------------------------------------------------------------


def refuse_no_text(column: str, rows: Input, what: str, hint: str) -> None:
    """Refuse the arg `column` when the step can't read `what`, JSON or XML, from it: it holds no
    text."""
    held = rows.columns[column]
    if held not in TEXTS and held != ONLY_NULLS:
        raise bad_args(f"`column` holds {said(held)}, and this step reads {what} from text", hint)


def text_columns(arg: str, names: Sequence[str] | None, rows: Input) -> list[str]:
    """The columns `names` says, each of which must hold text; every text column when None."""
    if names is None:
        return [name for name, type_ in rows.columns.items() if type_ == "VARCHAR"]
    for n, name in enumerate(names, 1):
        if rows.columns[name] != "VARCHAR":
            raise bad_args(
                f"column {n} of `{arg}` holds {said(rows.columns[name])}, and this step works on "
                "text",
                "Leave it out, or make it text in a `cast` step before this one.",
            )
    return list(names)


# -- SQL --------------------------------------------------------------------------------------


def free_name(name: str, *inputs: Input) -> str:
    """`name`, or with underscores after it, so that no column of `inputs` has it: a step's own
    helper column, and what a lambda calls its item."""
    taken = {column.casefold() for rows in inputs for column in rows.columns}
    while name.casefold() in taken:
        name += "_"
    return name


def numbered(rows: Input, row: str) -> str:
    """The input's rows with each one's place in it as the column `row`, from 1. DuckDB keeps a
    file's order through a scan, a projection and this window, and through no join, group or sort
    of rows that tie: a step that does one of those puts its rows in order by `row` again."""
    return f"(SELECT *, row_number() OVER () AS {ident(row)} FROM {rows.view})"


def several(rows: Input, columns: Mapping[str, str], count: str) -> str:
    """A SELECT that makes `count` rows of each, side by side out of each `unnest` in `columns`, in
    the order of the input's rows."""
    row = free_name("_row", rows)
    inner = "".join(f"{sql} AS _c{n}, " for n, sql in enumerate(columns.values(), 1))
    outer = ", ".join(f"_each._c{n} AS {ident(name)}" for n, name in enumerate(columns, 1))
    return (
        f"SELECT {outer} FROM (SELECT {inner}_in.{ident(row)} AS _row, unnest(range({count})) AS "
        f"_place FROM {numbered(rows, row)} AS _in) AS _each ORDER BY _each._row, _each._place"
    )


def ways(by: Sequence[str], descending: bool | Sequence[bool]) -> list[tuple[str, bool]]:
    """Each column of `by`, and whether its highest value comes first."""
    down = [descending] * len(by) if isinstance(descending, bool) else descending
    return [*zip(by, down, strict=True)]


def ordered(column: str, descending: bool) -> str:
    """The SQL of a column to put rows in order by: a null comes last either way."""
    return f"{column} {'DESC' if descending else 'ASC'} NULLS LAST"


def at_most(n: int) -> int:
    """`n` as a count DuckDB takes: it counts in a BIGINT, and no file has more rows."""
    return min(n, 2**63 - 1)


def where(tests: Iterable[str]) -> str:
    """The WHERE of a SELECT, after a blank, for the rows that each of `tests` keeps."""
    every = " AND ".join(f"({test})" for test in tests)
    return f" WHERE {every}" if every else ""


def named(names: Iterable[str], of: str = "") -> str:
    """The columns `names`, of the table `of`, as a SELECT lists them."""
    return ", ".join(f"{of}{ident(name)}" for name in names)


def made(columns: Mapping[str, str]) -> str:
    """The columns a SELECT makes: each name's SQL, under that name."""
    return ", ".join(f"{sql} AS {ident(name)}" for name, sql in columns.items())


def changed(rows: Input, columns: Mapping[str, str]) -> str:
    """A SELECT of all the input's columns, with the SQL of `columns` in place of those it has."""
    every = {name: columns.get(name, ident(name)) for name in rows.columns}
    return f"SELECT {made(every)} FROM {rows.view}"


class Parts:
    """What a step's SELECT is put together from: expressions over the columns of `rows`, and
    errors it raises itself. `compiled` gives the whole."""

    def __init__(self, rows: Input, kinds: Mapping[str, VariableKind] = {}) -> None:
        self._rows, self._kinds = rows, kinds
        self._parts: list[Compiled] = []
        self._raises: list[RaisedError] = []

    def typed(self, text: str, place: str) -> tuple[str, str]:
        """`expression`, and the DuckDB type of what it gives."""
        sql = self.expression(text, place)
        assert self._rows.type_of is not None  # wherever a step runs, DuckDB is asked
        return sql, self._rows.type_of(self._parts[-1])

    def expression(self, text: str, place: str) -> str:
        """The SQL of the expression at `place`, which its errors begin with."""
        with expression_at(place):
            part = to_sql(
                text,
                self._rows.columns,
                variables=self._kinds,
                lookups=True,
                place=place,
                type_of=self._rows.type_of,
                rows=self._rows.view,
            )
        self._parts.append(part)
        return part.sql

    def error(self, code: str, message: str, hint: str) -> str:
        """SQL that fails the step with this error, for a branch of a CASE."""
        raised = RaisedError(code, message, hint)
        self._raises.append(raised)
        return raised.sql

    def in_one_type(
        self, values: Sequence[str], types: Sequence[str], of: str, hint: str
    ) -> list[str]:
        """The SQL of each of `values`, of these `types`, as the one type for all of them, which is
        the type for `of`: each number as it is, or VALUE_NOT_TAKEN."""
        made_type = common(types)
        if made_type is None:
            return [*values]
        what = f"a number has too many digits for {made_type}, the type for {of}"
        error = self.error(VALUE_NOT_TAKEN, what, hint)
        pairs = zip(values, types, strict=True)
        return [fitted(value, type_, made_type, error) for value, type_ in pairs]

    def select(self, columns: str, tests: Iterable[str] = ()) -> Compiled:
        """The SELECT of `columns` from the rows that each of `tests` keeps, in their order. A list
        variable is read by a join, which keeps none (`numbered`)."""
        source, order = self._rows.view, ""
        if any(part.lists for part in self._parts):
            row = free_name("_row", self._rows)
            # named by its table, as a column the step makes may be called so
            source, order = f"{numbered(self._rows, row)} AS _in", f" ORDER BY _in.{ident(row)}"
        return self.compiled(f"SELECT {columns} FROM {source}{where(tests)}{order}")

    def compiled(self, sql: str) -> Compiled:
        raised = [*self._raises, *(error for part in self._parts for error in part.raises)]
        return Compiled(
            sql,
            scalars=_once(name for part in self._parts for name in part.scalars),
            lists=_once(name for part in self._parts for name in part.lists),
            lookups=_once(name for part in self._parts for name in part.lookups),
            raises=_once(raised),
        )


def _once[T](items: Iterable[T]) -> tuple[T, ...]:
    return tuple(dict.fromkeys(items))
