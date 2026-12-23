"""What the ops of this package share: how an op is put together, how an arg that names columns is
refused, and the pieces of SQL that several steps write.

Names of columns are matched as they are written, in their case, as an expression's are. Two
columns of one step may not differ in case alone: DuckDB and a lake take them for one.

A refusal says where a name stands and never repeats it, as a value may have been typed there; the
input's own columns are in its hint."""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import Any

from toft.core.dsl import Compiled, VariableKind, to_sql
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.params import Params
from toft.core.sql import RaisedError, ident
from toft_pipeline._common import expression_at, place_of
from toft_pipeline.ops import Columns, Input, Op, OpKind, Select, register

_SHOWN = 20  # the most columns a hint lists
ITS_INPUT = "its input"


def sql_op(
    name: str,
    args: type[Params],
    columns: Callable[[Any, tuple[Columns, ...]], Columns],
    select: Callable[[Any, tuple[Input, ...]], Compiled],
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
    **more: Any,
) -> Op:
    """`sql_op` for one whose args hold expressions (`expressions`): its `select` is told the kind
    of each variable they may name."""

    def refusing(
        given: Any, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
    ) -> Compiled:
        columns(given, tuple(frozenset(rows.columns) for rows in inputs))
        return select(given, inputs, kinds)

    return register(Op(name, OpKind.SQL, args, columns=columns, select=refusing, **more))


def same_columns(args: Any, inputs: tuple[Columns, ...]) -> Columns:
    """The `columns` of an op whose output has its input's, whatever its args are."""
    return inputs[0]


# -- refusing args ----------------------------------------------------------------------------


def bad_args(problem: str, hint: str) -> HandlerError:
    """INVALID_PARAMS for a step's args. A pipeline that is saved with them is INVALID_PIPELINE,
    by the step's name (`_common.refused`)."""
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", problem, hint)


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


def refuse_odd_number(where: str, value: object) -> None:
    """Refuse a number that a column of numbers has no type for."""
    if isinstance(value, float) and not math.isfinite(value):
        raise bad_args(f"{where}: that is no finite number", "Give a number, or null for none.")
    if isinstance(value, int) and not -(2**63) <= value < 2**63:
        raise bad_args(f"{where}: that number is too large", "Give one a BIGINT holds, or a text.")


def is_column_name(name: str) -> bool:
    """Whether a column can be called `name`: it shows, and a file can hold it."""
    return bool(name.strip()) and "\0" not in name and _is_text(name)


def _is_text(name: str) -> bool:
    """Whether every character of it is one: half of a pair is in no file."""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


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


def text_columns(arg: str, names: Sequence[str] | None, rows: Input) -> list[str]:
    """The columns `names` says, each of which must hold text; every text column when None."""
    if names is None:
        return [name for name, type_ in rows.columns.items() if type_ == "VARCHAR"]
    for n, name in enumerate(names, 1):
        if rows.columns[name] != "VARCHAR":
            raise bad_args(
                f"column {n} of `{arg}` holds {rows.columns[name]}, and this step works on text",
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
        self._columns, self._kinds = frozenset(rows.columns), kinds
        self._parts: list[Compiled] = []
        self._raises: list[RaisedError] = []

    def expression(self, text: str, place: str) -> str:
        """The SQL of the expression at `place`, which its errors begin with."""
        with expression_at(place):
            part = to_sql(text, self._columns, variables=self._kinds, place=place)
        self._parts.append(part)
        return part.sql

    def error(self, code: str, message: str, hint: str) -> str:
        """SQL that fails the step with this error, for a branch of a CASE."""
        raised = RaisedError(code, message, hint)
        self._raises.append(raised)
        return raised.sql

    def compiled(self, sql: str) -> Compiled:
        raised = [*self._raises, *(error for part in self._parts for error in part.raises)]
        return Compiled(
            sql,
            scalars=_once(name for part in self._parts for name in part.scalars),
            lists=_once(name for part in self._parts for name in part.lists),
            raises=_once(raised),
        )


def _once[T](items: Iterable[T]) -> tuple[T, ...]:
    return tuple(dict.fromkeys(items))
