"""The steps that make other rows of an input's: `group_by`, `pivot`, `unpivot` and `explode`.

What would be lost or changed without a word fails instead: a value that a pivot has no column for,
a number that the one type of several columns can't hold.

Light: no driver."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from toft.core.dsl import AGGREGATES, Compiled, VariableKind, parse
from toft.core.params import Params
from toft.core.sql import DECIMAL_DIGITS, VALUE_NOT_TAKEN, ident, item_of, literal
from toft_pipeline._common import bad_args, expression_at, place_of
from toft_pipeline.ops import Columns, Input
from toft_pipeline.over_rows import RowsCall, rows_call
from toft_pipeline.steps.aggregates import OverRows, grouped
from toft_pipeline.steps.shared import (
    Parts,
    calls_in,
    expression_op,
    free_name,
    is_column_name,
    numbered,
    refuse_clash,
    refuse_constants,
    refuse_list,
    refuse_names,
    refuse_odd_number,
    refuse_unknown,
    same_columns,
    sql_op,
)
from toft_pipeline.steps.types import ONLY_NULLS, alike, is_a, read, said, written

# -- group_by ---------------------------------------------------------------------------------

LEVEL = "level"
_MOST_SETS = 1024  # some ten keys of a cube: DuckDB groups by all sets at once, in memory
_MOST_KEYS = 63  # that a `level`, a BIGINT, has a bit for


@dataclass(frozen=True, kw_only=True)
class GroupByArgs(Params):
    """Make one row of all rows whose keys are equal, with what the aggregates give of them, such as
    sum(amount). The rows come in the order of the keys, a null key last. A null is left out of
    every aggregate; of a group with no value a count is 0 and any other null."""

    keys: tuple[str, ...] = field(
        metadata={
            "help": "The columns that say which group a row is in. Null is a group too. With none, "
            "all rows are one group."
        }
    )
    agg: Mapping[str, str] = field(
        metadata={
            "help": 'Each new column and what it is of the group\'s rows: {"total": "sum(price * '
            f'qty)", "n": "count(*)"}}. The functions are {", ".join(AGGREGATES)}.'
        }
    )
    rollup: bool = field(
        default=False,
        metadata={
            "help": "Whether to add subtotals: for each value of the first key, of the first two "
            "and so on, and a grand total. The keys they are over are null."
        },
    )
    cube: bool = field(
        default=False,
        metadata={"help": "Whether to add subtotals for every combination of the keys."},
    )
    grouping_sets: tuple[tuple[str, ...], ...] | None = field(
        default=None,
        metadata={
            "help": 'The groupings to make, each a list of keys: [["region", "month"], ["region"], '
            "[]]. [] is the grand total."
        },
    )

    def __post_init__(self) -> None:
        if self.keys:
            refuse_list("keys", self.keys, 'keys=["region"]')
        refuse_list("agg", self.agg, 'agg={"total": "sum(amount)"}')
        refuse_names("agg", self.agg)
        for name, (where, _) in self.calls.items():
            refuse_clash(where, name, self.keys, "Give it another name: that one is a key's.")
        self._refuse_sets()

    def _refuse_sets(self) -> None:
        asked = [self.rollup, self.cube, self.grouping_sets is not None]
        if sum(asked) > 1:
            raise bad_args(
                "it is given more than one of `rollup`, `cube` and `grouping_sets`", "Give one."
            )
        if not any(asked):
            return
        if not self.keys:
            raise bad_args("there are no `keys` to make subtotals of", "Name at least one key.")
        if len(self.keys) > _MOST_KEYS:
            raise bad_args(f"there are more than {_MOST_KEYS} `keys`", "Name fewer.")
        if self.cube and 2 ** len(self.keys) > _MOST_SETS:
            raise bad_args(
                f"a cube of {len(self.keys)} keys has {2 ** len(self.keys):,} groupings",
                "Give those you need as `grouping_sets`, or at most 10 keys.",
            )
        for name in (*self.keys, *self.agg):
            if name.casefold() == LEVEL:
                raise bad_args(
                    f"a column is called `{LEVEL}`, and so is the one that says which rows are "
                    "subtotals",
                    "`rename` the key before this step, or give the new column another name.",
                )
        if self.grouping_sets is not None:
            self._refuse_odd_sets(self.grouping_sets)

    def _refuse_odd_sets(self, sets: tuple[tuple[str, ...], ...]) -> None:
        example = 'Give each as a list of keys, such as [["region"], []].'
        if not sets or len(sets) > _MOST_SETS:
            raise bad_args(f"`grouping_sets` has {len(sets):,} entries", example)
        seen: dict[frozenset[str], int] = {}
        for n, names in enumerate(sets, 1):
            where = f"`grouping_sets`, entry {n}"
            if len(set(names)) < len(names) or not set(names) <= {*self.keys}:
                raise bad_args(f"{where} is no list of `keys`, each once", example)
            first = seen.setdefault(frozenset(names), n)
            if first != n:
                raise bad_args(
                    f"{where} has the keys of entry {first}",
                    "Leave one out: its rows would come twice.",
                )
        left = [n for n, key in enumerate(self.keys, 1) if not any(key in one for one in sets)]
        if left:
            raise bad_args(
                f"column {left[0]} of `keys` is in none of `grouping_sets`",
                "Put it in one, or leave it out of `keys`.",
            )

    @property
    def calls(self) -> dict[str, tuple[str, RowsCall]]:
        """The call of each new column, after where it stands."""
        return calls_in("agg", self.agg, AGGREGATES)

    @property
    def levels(self) -> bool:
        """Whether it makes subtotals, and says of each row which it is."""
        return self.rollup or self.cube or self.grouping_sets is not None


def _grouped(args: GroupByArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("keys", args.keys, inputs[0])
    refuse_constants(args.calls.values(), inputs[0])
    return frozenset((*args.keys, *args.agg, *([LEVEL] if args.levels else [])))


def _group_by(
    args: GroupByArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    work = OverRows(inputs[0], kinds)
    keys = {name: work.key(name) for name in args.keys}
    made = {
        name: work.aggregate(call, grouped, where) for name, (where, call) in args.calls.items()
    }
    named = [f"_all.{key} AS {ident(name)}" for name, key in keys.items()]
    named += [f"{made[name]} AS {ident(name)}" for name in sorted(made)]
    listed, order = [*keys.values(), *work.pieces], [f"_all.{k} NULLS LAST" for k in keys.values()]
    if args.levels:
        every = ", ".join(keys.values())
        listed += [f"GROUPING({every}) AS _level"]
        listed += [f"GROUPING({key}) AS _over{key}" for key in keys.values()]
        named += [f"_all._level AS {ident(LEVEL)}"]
        # a subtotal comes after the rows it is of, and so after those whose key is null
        order = [f"_all._over{key}, {by}" for key, by in zip(keys.values(), order, strict=True)]
    groups = f"SELECT {', '.join(listed)} FROM {work.values} AS _each{_by(args, keys)}"
    ordered = f" ORDER BY {', '.join(order)}" if order else ""
    return work.parts.compiled(f"SELECT {', '.join(named)} FROM ({groups}) AS _all{ordered}")


def _by(args: GroupByArgs, keys: Mapping[str, str]) -> str:
    """The GROUP BY, after a blank; none when all rows are one group."""
    if not keys:
        return ""
    every = ", ".join(keys.values())
    if args.grouping_sets is not None:
        sets = (f"({', '.join(keys[name] for name in names)})" for names in args.grouping_sets)
        return f" GROUP BY GROUPING SETS ({', '.join(sets)})"
    how = "ROLLUP" if args.rollup else "CUBE" if args.cube else ""
    return f" GROUP BY {how} ({every})" if how else f" GROUP BY {every}"


# -- pivot ------------------------------------------------------------------------------------

type _Value = str | int | float | bool


@dataclass(frozen=True, kw_only=True)
class PivotArgs(Params):
    """Make a column of each value of a column, `on`, with what an aggregate gives of its rows.
    There is one row for each combination of the other columns, but for those the aggregate takes;
    they come in the order of those columns, a null last. Where there is no row it is null, and 0
    for a count."""

    on: str = field(metadata={"help": "The column whose values become columns."})
    values: tuple[str | int | float | bool, ...] | Mapping[str, str | int | float | bool | None] = (
        field(
            metadata={
                "help": 'The values of `on`: ["north", "south"], or each with a name for its '
                'column, {"n": "north", "none": None}. A row with any other value fails the step.'
            }
        )
    )
    agg: str = field(
        metadata={
            "help": "What each new column holds of its rows: sum(amount), or count(*). The "
            f"functions are {', '.join(AGGREGATES)}."
        }
    )

    def __post_init__(self) -> None:
        if not self.values:
            raise bad_args("`values` has no entry", 'Give each value, such as values=["north"].')
        _ = self.call  # it is one
        seen: dict[tuple[type, _Value | None], int] = {}
        for n, (where, _, value) in enumerate(self.columns, 1):
            refuse_odd_number(where, value, most=10**DECIMAL_DIGITS)  # it is read from its text
            first = seen.setdefault((type(value), value), n)
            if first != n:
                raise bad_args(f"{where}: it is the value of entry {first}", "Give each once.")
        refuse_names("values", self.names, keys=isinstance(self.values, Mapping))

    @property
    def call(self) -> RowsCall:
        """What `agg` calls."""
        return rows_call(self.agg, "`agg`", AGGREGATES)

    @property
    def columns(self) -> list[tuple[str, str, _Value | None]]:
        """Where each new column is said, its name and its value of `on`; those of a mapping in the
        order of their names, as a saved document keeps no other."""
        if isinstance(self.values, Mapping):
            named = enumerate(self.values.items(), 1)
            every = [(place_of("values", n, name), name, value) for n, (name, value) in named]
            return sorted(every, key=lambda column: column[1])
        return [(f"`values`, entry {n}", _name(v), v) for n, v in enumerate(self.values, 1)]

    @property
    def names(self) -> list[str]:
        """What the new columns are called, in the order `values` gives them."""
        return [*self.values] if isinstance(self.values, Mapping) else [*map(_name, self.values)]


def _name(value: _Value) -> str:
    """What the column of a value is called: as JSON has it."""
    return str(value).lower() if isinstance(value, bool) else str(value)


def _beside(args: PivotArgs, known: Iterable[str]) -> list[str]:
    """The columns that say which row of the result a row goes to."""
    with expression_at("`agg`"):
        taken = () if args.call.of is None else parse(args.call.of, lookups=True).columns
    return [name for name in known if name != args.on and name not in taken]


def _pivoted(args: PivotArgs, inputs: tuple[Columns, ...]) -> Columns:
    (known,) = inputs
    refuse_unknown("on", args.on, known)
    refuse_constants([("`agg`", args.call)], known)
    if known is None:
        return None
    beside = _beside(args, known)
    for where, name, _ in args.columns:
        refuse_clash(where, name, beside, _ANOTHER_NAME)
    return frozenset((*beside, *args.names))


_ANOTHER_NAME = (
    'Give the new one another name, {"name": value}, or leave that column out with a `drop` step '
    "before this one."
)


def _pivot(
    args: PivotArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]
) -> Compiled:
    """In two steps, so that a row is looked at once however many values there are: each group of
    the rows beside and `on`, and then each of those in its column."""
    (rows,) = inputs
    work = OverRows(rows, kinds)
    keys = {name: work.key(name) for name in _beside(args, rows.columns)}
    on, call = work.key(args.on), args.call
    made = work.aggregate(call, grouped, "`agg`")
    every = ", ".join(dict.fromkeys([*keys.values(), on]))
    groups = (
        f"SELECT {', '.join([every, *work.pieces])} FROM {work.values} AS _each GROUP BY {every}"
    )
    placed = (
        f"SELECT {''.join(f'_all.{key}, ' for key in keys.values())}"
        f"{_place(args, work, rows.columns[args.on], f'_all.{on}')} AS _n, {made} AS _made "
        f"FROM ({groups}) AS _all LEFT JOIN {_places(args, work, rows.columns[args.on])} AS _at "
        f"ON _all.{on} = _at.k"
    )
    by = f" GROUP BY {', '.join(keys.values())}" if keys else ""
    numbers = ", ".join(map(str, range(1, len(args.columns) + 1)))
    wide = f"SELECT * FROM ({placed}) PIVOT (first(_made) FOR _n IN ({numbers}){by})"
    counts = call.name in ("count", "count_distinct")
    named = [f"_wide.{key} AS {ident(name)}" for name, key in keys.items()]
    named += [
        f"{f'coalesce(_wide.{ident(str(n))}, 0)' if counts else f'_wide.{ident(str(n))}'} "
        f"AS {ident(name)}"
        for n, (_, name, _) in enumerate(args.columns, 1)
    ]
    order = ", ".join(f"_wide.{key} NULLS LAST" for key in keys.values())
    ordered = f" ORDER BY {order}" if order else ""
    return work.parts.compiled(f"SELECT {', '.join(named)} FROM ({wide}) AS _wide{ordered}")


def _places(args: PivotArgs, work: OverRows, type_: str) -> str:
    """The values as a table: each as `on` has it, `k`, the place of its column, `n`, and how many
    values are the same one there, `c`."""
    texts = []
    for where, _, value in args.columns:
        if value is None:
            texts.append("NULL")
            continue
        if type_ != ONLY_NULLS and not is_a(value, type_):
            raise bad_args(
                f"{where}: that is no value of a {said(type_)} column",
                "Give a number for a column of numbers, true or false for a BOOLEAN one, and "
                'text for any other: a date is "2026-03-01".',
            )
        text = written(value, type_)
        if text is None:
            raise bad_args(f"{where}: {_NOT_HELD.format(said(type_))}", _AS_IT_IS)
        texts.append(literal(text))
    key = "_text"
    if type_ not in ("VARCHAR", ONLY_NULLS):
        error = work.parts.error(
            VALUE_NOT_TAKEN, f"`values`: {_NOT_HELD.format(said(type_))}", _AS_IT_IS
        )
        key = f"CASE WHEN _text IS NOT NULL THEN coalesce({read('_text', type_)}, {error}) END"
    listed = (
        f"SELECT unnest([{', '.join(texts)}]) AS _text, unnest(range(1, {len(texts) + 1})) AS _n"
    )
    return f"(SELECT {key} AS k, min(_n) AS n, count(*) AS c FROM ({listed}) GROUP BY ALL)"


_NOT_HELD = "a value is none a {} column can hold"
_AS_IT_IS = "Write each value as the column has it, or `cast` the column to varchar first."


def _place(args: PivotArgs, work: OverRows, type_: str, on: str) -> str:
    """The place of the column that a row with the value `on` goes to."""
    other = work.parts.error(
        "VALUE_NOT_LISTED",
        "toft pipeline: a pivot has a row whose value in `on` is none of `values`",
        'List every value, null too: {"none": None}. To leave its rows out, `filter` them '
        "before this step.",
    )
    twice = work.parts.error(
        "VALUE_TWICE",
        f"`values`: two of them are one as {said(type_)}, such as 1 and 1.0",
        "Leave one of them out.",
    )
    null = [str(n) for n, (_, _, value) in enumerate(args.columns, 1) if value is None]
    return (
        f"CASE WHEN {on} IS NULL THEN {null[0] if null else other} WHEN _at.c IS NULL THEN {other} "
        f"WHEN _at.c > 1 THEN {twice} ELSE _at.n END"
    )


# -- unpivot ----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class UnpivotArgs(Params):
    """Make a row of each of these columns for each row: the column's name, and its value. A null is
    a row too. The rows made of one come in the order the columns are named."""

    columns: tuple[str, ...] = field(
        metadata={"help": "The columns that become rows. The others are repeated in each."}
    )
    name: str = field(
        default="name", metadata={"help": "What the column with the columns' names is called."}
    )
    value: str = field(
        default="value", metadata={"help": "What the column with their values is called."}
    )

    def __post_init__(self) -> None:
        refuse_list("columns", self.columns, 'columns=["jan", "feb"]')
        for where, name in (("`name`", self.name), ("`value`", self.value)):
            if not is_column_name(name):
                raise bad_args(f"{where}: no column can be called so", "Give the column a name.")
        refuse_clash("`value`", self.value, [self.name], "Give it another name than `name`.")


def _unpivoted(args: UnpivotArgs, inputs: tuple[Columns, ...]) -> Columns:
    (known,) = inputs
    refuse_unknown("columns", args.columns, known)
    if known is None:
        return None
    others = known.difference(args.columns)
    for where, name in (("`name`", args.name), ("`value`", args.value)):
        refuse_clash(where, name, others, "Give the new column another name.")
    return others | {args.name, args.value}


def _unpivot(args: UnpivotArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    parts, types = Parts(rows), [rows.columns[name] for name in args.columns]
    kinds = [*dict.fromkeys(types)]  # each type once, as there may be thousands of columns
    for n, type_ in enumerate(kinds, 1):
        if not alike(kinds[:n]):
            raise bad_args(
                f"column {types.index(type_) + 1} of `columns` holds {said(type_)}, and one before "
                "it another kind of value",
                "Make all of them one type in a `cast` step before this one.",
            )
    hint = "Make them one type in a `cast` step before this one."
    values = parts.in_one_type([*map(ident, args.columns)], types, "all of `columns`", hint)
    turned = {*args.columns}
    others = {name: ident(name) for name in rows.columns if name not in turned}
    names = f"unnest([{', '.join(map(literal, args.columns))}])"
    made = {args.name: names, args.value: f"unnest([{', '.join(values)}])"}
    return parts.compiled(_several(rows, others | made, str(len(args.columns))))


def _several(rows: Input, columns: Mapping[str, str], count: str) -> str:
    """A SELECT that makes `count` rows of each, side by side out of each `unnest` in `columns`, in
    the order of the input's rows."""
    row = free_name("_row", rows)
    inner = "".join(f"{sql} AS _c{n}, " for n, sql in enumerate(columns.values(), 1))
    outer = ", ".join(f"_each._c{n} AS {ident(name)}" for n, name in enumerate(columns, 1))
    return (
        f"SELECT {outer} FROM (SELECT {inner}_in.{ident(row)} AS _row, unnest(range({count})) AS "
        f"_place FROM {numbered(rows, row)} AS _in) AS _each ORDER BY _each._row, _each._place"
    )


# -- explode ----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class ExplodeArgs(Params):
    """Make a row of each item of a list, in the list's order, with the other columns repeated. A
    row whose list is empty or null stays, with a null: a `filter` after this step leaves it out."""

    column: str = field(
        metadata={"help": "The column with the lists; it holds one item in each row then."}
    )


def _exploded(args: ExplodeArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("column", args.column, inputs[0])
    return same_columns(args, inputs)


def _explode(args: ExplodeArgs, inputs: tuple[Input, ...]) -> Compiled:
    (rows,) = inputs
    type_, held = rows.columns[args.column], ident(args.column)
    item = item_of(type_)
    if item is None:
        raise bad_args(
            f"`column` holds {said(type_)}, and this step takes lists",
            "Make a list of a text in an `add` step before this one: split(tags, ',').",
        )
    items = f"CASE WHEN len({held}) > 0 THEN CAST({held} AS {item}[]) ELSE [NULL] END"
    columns = {name: ident(name) for name in rows.columns} | {args.column: f"unnest({items})"}
    return Compiled(_several(rows, columns, f"len({items})"))


# -- the ops ----------------------------------------------------------------------------------

expression_op("group_by", GroupByArgs, _grouped, _group_by, calls=("agg",))
expression_op("pivot", PivotArgs, _pivoted, _pivot, calls=("agg",))
sql_op("unpivot", UnpivotArgs, _unpivoted, _unpivot)
sql_op("explode", ExplodeArgs, _exploded, _explode)
