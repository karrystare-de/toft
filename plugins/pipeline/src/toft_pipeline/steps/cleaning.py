"""The steps that clean values and rows: `trim`, `blank_to_null`, `fill_null`,
`standardize_case`, `dedupe` and `drop_empty_rows`.

Light: no driver."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from toft.core.dsl import Compiled
from toft.core.params import Params
from toft.core.sql import VALUE_NOT_TAKEN, ident, literal
from toft_pipeline._common import bad_args, place_of
from toft_pipeline.ops import Columns, Input
from toft_pipeline.steps.shared import (
    Parts,
    changed,
    free_name,
    named,
    numbered,
    refuse_list,
    refuse_odd_number,
    refuse_unknown,
    same_columns,
    sql_op,
    text_columns,
)
from toft_pipeline.steps.types import ONLY_NULLS, is_a, own_type, read, said, stripped, written

_ALL_TEXT = "All columns of text when left out."


# -- texts ------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class TrimArgs(Params):
    """Take white space off both ends of texts: spaces, tabs, line breaks, no-break spaces."""

    columns: tuple[str, ...] | None = field(
        default=None, metadata={"help": f"The columns to trim. {_ALL_TEXT}"}
    )

    def __post_init__(self) -> None:
        _refuse_list(self.columns)


@dataclass(frozen=True, kw_only=True)
class BlankToNullArgs(Params):
    """Make texts that are empty, or white space alone, null."""

    columns: tuple[str, ...] | None = field(
        default=None, metadata={"help": f"The columns to look at. {_ALL_TEXT}"}
    )

    def __post_init__(self) -> None:
        _refuse_list(self.columns)


@dataclass(frozen=True, kw_only=True)
class StandardizeCaseArgs(Params):
    """Write texts in one case."""

    columns: tuple[str, ...] = field(metadata={"help": "The columns to change."})
    case: Literal["upper", "lower", "title"] = field(
        metadata={
            "help": "upper, lower, or title: each word's first letter in upper case and the rest "
            "in lower. A word begins with a letter or a digit, and has apostrophes in it."
        }
    )

    def __post_init__(self) -> None:
        _refuse_list(self.columns)


type _TextArgs = TrimArgs | BlankToNullArgs | StandardizeCaseArgs


def _refuse_list(columns: tuple[str, ...] | None) -> None:
    if columns is not None:
        refuse_list("columns", columns, 'columns=["name"]')


def _same_texts(args: _TextArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("columns", args.columns or (), inputs[0])
    return same_columns(args, inputs)


def _trim(args: TrimArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    columns = text_columns("columns", args.columns, rows)
    return Compiled(changed(rows, {name: stripped(ident(name)) for name in columns}))


def _blank_to_null(args: BlankToNullArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    columns = {
        name: f"CASE WHEN {stripped(ident(name))} <> '' THEN {ident(name)} END"
        for name in text_columns("columns", args.columns, rows)
    }
    return Compiled(changed(rows, columns))


# each word, from its first letter or digit, and each run of what is between two
_WORDS = r"[\pL\pN][\pL\pM\pN'’]*|[^\pL\pN]+"


def _standardize_case(args: StandardizeCaseArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    word = ident(free_name("_word", rows))

    def written(value: str) -> str:
        if args.case != "title":
            return f"{args.case}({value})"
        return (
            f"array_to_string(list_transform(regexp_extract_all(lower({value}), "
            f"{literal(_WORDS)}), lambda {word}: upper(left({word}, 1)) || substr({word}, 2)), '')"
        )

    columns = text_columns("columns", args.columns, rows)
    return Compiled(changed(rows, {name: written(ident(name)) for name in columns}))


# -- nulls ------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class FillNullArgs(Params):
    """Put a value in place of each null of a column."""

    columns: Mapping[str, str | int | float | bool] = field(
        metadata={
            "help": 'Each column and its value: {"region": "unknown", "qty": 0}. A date is '
            'written "2026-03-01".'
        }
    )

    def __post_init__(self) -> None:
        refuse_list("columns", self.columns, 'columns={"qty": 0}')
        for n, (name, value) in enumerate(self.columns.items(), 1):
            refuse_odd_number(place_of("columns", n, name), value)


def _filled_columns(args: FillNullArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("columns", args.columns, inputs[0])
    return same_columns(args, inputs)


def _fill_null(args: FillNullArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    parts, columns = Parts(rows), {}
    for n, (name, value) in enumerate(args.columns.items(), 1):
        where, type_ = place_of("columns", n, name), rows.columns[name]
        if type_ == ONLY_NULLS:
            type_ = own_type(value)
        if not is_a(value, type_):
            raise bad_args(
                f"{where}: {_word(value)} is no value of a {said(type_)} column",
                "Give a number for a column of numbers, true or false for a BOOLEAN one, and "
                'text for any other: a date is "2026-03-01". Or `cast` the column first.',
            )
        error = parts.error(
            VALUE_NOT_TAKEN,
            f"{where}: the value is none a {said(type_)} column can hold",
            "Give one of the column's type, with no more digits than it keeps, or `cast` the "
            "column first.",
        )
        text = written(value, type_)
        given = "NULL" if text is None else read(literal(text), type_)
        # so in every row, and not only on the day that one is null
        columns[name] = (
            f"CASE WHEN {given} IS NULL THEN {error} ELSE coalesce({ident(name)}, {given}) END"
        )
    return parts.compiled(changed(rows, columns))


def _word(value: str | int | float | bool) -> str:
    if isinstance(value, bool):
        return "true or false"
    return "text" if isinstance(value, str) else "a number"


# -- rows -------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class DedupeArgs(Params):
    """Keep one row of those that have the same keys. Two nulls are the same key. The rows left
    are in the order they came in."""

    keys: tuple[str, ...] = field(
        metadata={"help": "The columns that say which rows are the same one."}
    )
    keep: Literal["first", "last"] = field(
        default="first",
        metadata={
            "help": "Which row stays: the first or the last by `order_by`. first without it is "
            "the one that came in first; last needs it."
        },
    )
    order_by: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "The columns that order the rows of a key, lowest first. A null comes before "
            "nothing: a row with one stays only when no other has a value. Of two rows that "
            "are equal, first takes the one that came in first, and last the other."
        },
    )

    def __post_init__(self) -> None:
        refuse_list("keys", self.keys, 'keys=["order_id"]')
        if self.order_by:
            refuse_list("order_by", self.order_by, 'order_by=["updated_at"]')
        elif self.keep == "last":
            raise bad_args(
                'keep="last" needs `order_by`: rows have no last one until something orders them',
                'Name the columns that do, such as order_by=["updated_at"], or keep="first".',
            )


def _deduped(args: DedupeArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("keys", args.keys, inputs[0])
    refuse_unknown("order_by", args.order_by, inputs[0])
    return same_columns(args, inputs)


def _dedupe(args: DedupeArgs, inputs: tuple[Input, ...]) -> Compiled:
    """The rows to keep are found by their numbers first, over the keys alone, so DuckDB holds and
    spills no other column to find them."""
    (rows,) = inputs
    row, place = free_name("_row", rows), free_name("_place", rows)
    source, keys = numbered(rows, row), named(args.keys)
    if args.order_by:
        way = "ASC" if args.keep == "first" else "DESC"
        order = ", ".join(f"{ident(name)} {way} NULLS LAST" for name in args.order_by)
        kept = (
            f"SELECT {ident(row)} FROM (SELECT {ident(row)}, row_number() OVER (PARTITION BY "
            f"{keys} ORDER BY {order}, {ident(row)} {way}) AS {ident(place)} FROM {source}) "
            f"WHERE {ident(place)} = 1"
        )
    else:
        kept = f"SELECT min({ident(row)}) FROM {source} GROUP BY {keys}"
    return Compiled(
        f"SELECT {named(rows.columns)} FROM {source} WHERE {ident(row)} IN ({kept}) "
        f"ORDER BY {ident(row)}"
    )


@dataclass(frozen=True, kw_only=True)
class DropEmptyRowsArgs(Params):
    """Leave out the rows that hold nothing: every column is null, or text that is blank."""


def _drop_empty_rows(args: DropEmptyRowsArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    holds = (
        f"{stripped(ident(name))} <> ''" if type_ == "VARCHAR" else f"{ident(name)} IS NOT NULL"
        for name, type_ in rows.columns.items()
    )
    return Compiled(f"SELECT * FROM {rows.view} WHERE {' OR '.join(holds)}")


# -- the ops ----------------------------------------------------------------------------------

sql_op("trim", TrimArgs, _same_texts, _trim)
sql_op("blank_to_null", BlankToNullArgs, _same_texts, _blank_to_null)
sql_op("fill_null", FillNullArgs, _filled_columns, _fill_null)
sql_op("standardize_case", StandardizeCaseArgs, _same_texts, _standardize_case)
sql_op("dedupe", DedupeArgs, _deduped, _dedupe)
sql_op("drop_empty_rows", DropEmptyRowsArgs, same_columns, _drop_empty_rows)
