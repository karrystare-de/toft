"""The steps that pick rows, or put them in order: `filter`, `sort`, `limit`, `top_n` and
`sample`. Each gives the same rows for the same input, and says which of two that tie comes first.

Light: no driver."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from toft.core.dsl import Compiled, VariableKind
from toft.core.params import Params
from toft.core.sql import ident
from toft_pipeline.ops import Columns, Input
from toft_pipeline.steps.shared import (
    Parts,
    free_name,
    named,
    numbered,
    refuse_list,
    refuse_unknown,
    refused,
    same_columns,
    sql_op,
)

_ROW_COUNT = "Give a whole number, 0 or more."
_HASHES = 2**64  # how many numbers a hash can be


def _at_most(n: int) -> int:
    """`n` as a count DuckDB takes: it counts in a BIGINT, and no file has more rows."""
    return min(n, 2**63 - 1)


def _refuse_count(n: int | None) -> None:
    if n is not None and n < 0:
        raise refused("`n` is less than 0", _ROW_COUNT)


# -- filter -----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class FilterArgs(Params):
    """Keep the rows an expression is true for."""

    expr: str = field(metadata={"help": "The condition, such as amount > 100 and status == 'new'."})


def _filter(
    args: FilterArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    (rows,) = inputs
    parts = Parts(rows, kinds)
    where = parts.expression(args.expr, "`expr`")
    return parts.compiled(f"SELECT * FROM {rows.view} WHERE {where}")


# -- order ------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class SortArgs(Params):
    """Put the rows in order. Rows that are equal in every column named stay as they stood, and a
    null comes last either way."""

    by: tuple[str, ...] = field(metadata={"help": "The columns to sort by, the first one first."})
    descending: bool | tuple[bool, ...] = field(
        default=False,
        metadata={
            "help": "Whether the highest comes first: true or false for all, or one for each "
            "column of `by`."
        },
    )

    def __post_init__(self) -> None:
        refuse_list("by", self.by, 'by=["day"]')
        if not isinstance(self.descending, bool) and len(self.descending) != len(self.by):
            raise refused(
                f"`descending` says {len(self.descending)} and `by` names {len(self.by)}",
                "Give one true or false for all, or one for each column of `by`.",
            )


def _sorted_columns(args: SortArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("by", args.by, inputs[0])
    return same_columns(args, inputs)


def _sort(args: SortArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]) -> Compiled:
    (rows,) = inputs
    row, down = free_name("_row", rows), args.descending
    ways = [down] * len(args.by) if isinstance(down, bool) else down
    order = ", ".join(_ordered(name, way) for name, way in zip(args.by, ways, strict=True))
    return Compiled(
        f"SELECT {named(rows.columns)} FROM {numbered(rows, row)} ORDER BY {order}, {ident(row)}"
    )


def _ordered(name: str, descending: bool) -> str:
    return f"{ident(name)} {'DESC' if descending else 'ASC'} NULLS LAST"


# -- some of them -----------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class LimitArgs(Params):
    """Keep the first rows, in the order they come in: sort them first when it matters which. A
    lake table has no order of its own."""

    n: int = field(metadata={"help": "How many rows at most."})

    def __post_init__(self) -> None:
        _refuse_count(self.n)


def _limit(
    args: LimitArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    return Compiled(f"SELECT * FROM {inputs[0].view} LIMIT {_at_most(args.n)}")


@dataclass(frozen=True, kw_only=True)
class TopNArgs(Params):
    """Keep the rows with the highest values, highest first, of all rows or of each group."""

    n: int = field(metadata={"help": "How many rows at most, of each group when `per` is given."})
    by: tuple[str, ...] = field(
        metadata={
            "help": "The columns to compare, the first one first. A null is lower than any value, "
            "and of two rows that are equal the one that came in first is kept."
        }
    )
    per: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "The columns that say which group a row is in; the groups come out in their "
            "order. Null is a group too."
        },
    )

    def __post_init__(self) -> None:
        _refuse_count(self.n)
        refuse_list("by", self.by, 'by=["amount"]')
        if self.per:
            refuse_list("per", self.per, 'per=["region"]')


def _topped(args: TopNArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("by", args.by, inputs[0])
    refuse_unknown("per", args.per, inputs[0])
    return same_columns(args, inputs)


def _top_n(
    args: TopNArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    (rows,) = inputs
    row, place = free_name("_row", rows), free_name("_place", rows)
    source, columns = numbered(rows, row), named(rows.columns)
    highest = ", ".join([*(_ordered(name, True) for name in args.by), ident(row)])
    if not args.per:
        return Compiled(
            f"SELECT {columns} FROM {source} ORDER BY {highest} LIMIT {_at_most(args.n)}"
        )
    groups = ", ".join(_ordered(name, False) for name in args.per)
    placed = (
        f"SELECT {ident(row)}, row_number() OVER (PARTITION BY {named(args.per)} ORDER BY "
        f"{highest}) AS {ident(place)} FROM {source}"
    )
    kept = f"SELECT {ident(row)} FROM ({placed}) WHERE {ident(place)} <= {_at_most(args.n)}"
    return Compiled(
        f"SELECT {columns} FROM {source} WHERE {ident(row)} IN ({kept}) "
        f"ORDER BY {groups}, {highest}"
    )


@dataclass(frozen=True, kw_only=True)
class SampleArgs(Params):
    """Keep some rows at random, in the order they came in. The same input and `seed` give the
    same rows each time, with one version of DuckDB."""

    n: int | None = field(
        default=None, metadata={"help": "How many rows, exactly; all of them when there are fewer."}
    )
    fraction: float | None = field(
        default=None,
        metadata={"help": "Which part of the rows, about: 0.1 keeps some one in ten."},
    )
    seed: int = field(default=0, metadata={"help": "Another number picks other rows."})

    def __post_init__(self) -> None:
        if (self.n is None) == (self.fraction is None):
            both = "both `n` and `fraction`" if self.n is not None else "neither"
            raise refused(
                f"it takes `n` or `fraction`, and was given {both}",
                "Give n=1000 for so many rows, or fraction=0.1 for one in ten.",
            )
        _refuse_count(self.n)
        if self.fraction is not None and not 0 < self.fraction <= 1:
            raise refused("`fraction` is not above 0 and at most 1", "Give 0.1 for one in ten.")
        if not 0 <= self.seed < _HASHES // 2:
            raise refused("`seed` is less than 0 or too large", "Give a whole number such as 1.")


def _sample(
    args: SampleArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    """By a hash of each row's number: DuckDB's own samples are not the same twice on several
    threads. Hashed again, as the numbers of two seeds side by side go together."""
    (rows,) = inputs
    row = free_name("_row", rows)
    source, number = numbered(rows, row), ident(row)
    chance = f"hash(hash({number}, {args.seed}::BIGINT))"
    select = f"SELECT {named(rows.columns)} FROM {source}"
    if args.fraction is not None:
        most = min(int(args.fraction * _HASHES), _HASHES - 1)
        return Compiled(f"{select} WHERE {chance} <= {most}::UBIGINT")
    picked = f"SELECT {number} FROM {source} ORDER BY {chance}, {number} LIMIT {_at_most(args.n)}"
    return Compiled(f"{select} WHERE {number} IN ({picked}) ORDER BY {number}")


# -- the ops ----------------------------------------------------------------------------------

sql_op("filter", FilterArgs, same_columns, _filter, expressions=("expr",))
sql_op("sort", SortArgs, _sorted_columns, _sort)
sql_op("limit", LimitArgs, same_columns, _limit)
sql_op("top_n", TopNArgs, _topped, _top_n)
sql_op("sample", SampleArgs, same_columns, _sample)
