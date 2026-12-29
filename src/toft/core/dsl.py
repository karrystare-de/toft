"""The expression language: conditions and calls over named columns and variables.

An expression is read in three steps, each with one job: names that Unicode normalization
would change are refused (Python reads ``ｔｒｉｍ`` as ``trim``), each variable's ``:`` is
noted and dropped (``:since`` reads as the name ``since`` at a place noted as a variable's),
and the tree ``ast`` makes of it (``mode="eval"``) is checked node by node. Only these nodes
are accepted: a literal (text, a number, ``None``, or a negative number), a name (a column),
a variable, a call to one of ``FUNCTIONS`` (positional arguments only), a calculation
(``+ - * /`` and ``-x``), a comparison (``== != < <= > >=``, one per pair of operands, and
``in`` / ``not in`` a tuple, a list or a list variable), and ``and``, ``or`` and ``not``.
Nothing is evaluated: there is no ``eval``, no attribute access and no subscripts. A valid
expression compiles to DuckDB SQL (``to_sql``); every call in it is written from its
``FUNCTIONS`` entry, never from the text a person wrote. A calculation that divides by zero or
overflows fails the query with toft's own words (``Compiled.raises``), where DuckDB would give
an infinite number or its own words with the values. A variable's value is never in the SQL:
a scalar is the DuckDB parameter ``$name``, and a list is a subquery over its Parquet file,
whose path is ``$name``. ``parse`` reads the syntax only; column and variable names are matched
to the caller's when the expression compiles.

DuckDB rounds one of two numbers to the other's type before it compares them or takes one. A caller
that runs the SQL gives ``type_of``, which asks DuckDB what a part of it is, and then no digit is
lost: the numbers are compared as they are, and one that the type of several has not fails. A value
that ``json_get`` takes out of a text has all its digits too, as has all that ``parse_json`` gives
and all JSON that ``to_json`` writes, and a text that is no JSON fails in toft's words, as does a
NaN or an infinite number that would be written as JSON.

Where the caller reads lookups (``lookups=True``: a pipeline's steps), ``lookup('vat_rate')`` is
the value of the lookup of that name. The name is a text literal, so an expression says before
it runs which lookups it reads, and no variable or column can change that. Its value is bound
too, as the parameter ``lookup_parameter`` gives.
"""

from __future__ import annotations

import ast
import functools
import hashlib
import io
import keyword
import math
import operator
import re
import tokenize
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum
from typing import TypeGuard

from toft.core.errors import ErrorCategory, HandlerError, close_names
from toft.core.sql import (
    DECIMAL_DIGITS,
    FLOATS,
    NO_TYPE,
    NUMBER_OVERFLOW,
    TEXTS,
    VALUE_NOT_TAKEN,
    WHOLE,
    WIDE_WHOLE,
    RaisedError,
    Value,
    among,
    compared,
    digits_of,
    holds_json,
    ident,
    in_one_type,
    is_number,
    is_wide,
    item_of,
    json_is_valid,
    json_key_twice,
    json_not_finite,
    json_value,
    json_value_of_ours,
    json_whole,
    json_written,
    keys_of_path,
    list_has,
    literal,
    loses_digits,
    may_be_not_finite,
    number_value,
)

EXPRESSION_INVALID = "EXPRESSION_INVALID"


class ExpressionError(HandlerError):
    """The expression is not in the language. The message is safe to show."""

    def __init__(self, message: str, hint: str) -> None:
        super().__init__(ErrorCategory.INVALID_INPUT, EXPRESSION_INVALID, message, hint)

    def __reduce__(self) -> tuple[type[ExpressionError], tuple[str, str | None]]:
        return (type(self), (self.message, self.hint))


# -- the functions ----------------------------------------------------------------------------

# the units date_trunc, date_diff and date_add take, and the parts extract takes too
UNITS = ("year", "quarter", "month", "week", "day", "hour", "minute", "second")
PARTS = (*UNITS, "dayofweek", "dayofyear", "epoch")
# ASCII digits and spaces only: `\d` and `\s` would take ١٢ and an em space
CAST_TYPE = re.compile(
    r"varchar|integer|bigint|double|boolean|date|timestamp"
    r"|decimal\((?P<width>[0-9]{1,2}), ?(?P<scale>[0-9]{1,2})\)"
)
_WIDEST_DECIMAL = 38  # DuckDB's, in digits
CAST_TYPES = (
    "Types: varchar, integer, bigint, double, boolean, date, timestamp, "
    f"decimal(p,s) with p from 1 to {_WIDEST_DECIMAL} and s from 0 to p."
)


def cast_type(text: str) -> str | None:
    """The type `text` names as DuckDB writes it, None when a cast makes no such type."""
    found = CAST_TYPE.fullmatch(text.lower())
    return text.upper() if found is not None and _decimal_fits(found) else None


def _text(node: ast.expr) -> str | None:
    """The text of a string literal, else None."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


@dataclass(frozen=True)
class _Unit:
    """A unit, as text: one of `choices`, written from the list in lower case."""

    choices: tuple[str, ...]

    def word(self, function: str, node: ast.expr) -> str:
        text = (_text(node) or "").lower()
        if text not in self.choices:
            raise ExpressionError(
                f"{function}: the unit must be a text literal it knows",
                f"Units: {', '.join(self.choices)}.",
            )
        return text

    def sql(self, word: str) -> str:
        return literal(word)


@dataclass(frozen=True)
class _Text:
    """Any text literal, such as a format."""

    what: str
    example: str

    def word(self, function: str, node: ast.expr) -> str:
        text = _text(node)
        if text is None:
            raise ExpressionError(
                f"{function}: the {self.what} must be a text literal", f"Write {self.example}."
            )
        return text

    def sql(self, word: str) -> str:
        return literal(word)


@dataclass(frozen=True)
class _Group:
    """A regular expression's group: a whole number literal, 0 or more."""

    def word(self, function: str, node: ast.expr) -> str:
        if not (isinstance(node, ast.Constant) and type(node.value) is int):
            raise ExpressionError(
                f"{function}: the group must be a whole number literal, 0 or more",
                "Write regexp_extract(code, '([A-Z]+)-', 1).",
            )
        return str(node.value)

    def sql(self, word: str) -> str:
        return word


@dataclass(frozen=True)
class _CastType:
    """A type a cast makes (`cast_type`)."""

    def word(self, function: str, node: ast.expr) -> str:
        made = cast_type(_text(node) or "")
        if made is None:
            raise ExpressionError(
                f"{function}: the type must be a literal such as 'decimal(12,2)'", CAST_TYPES
            )
        return made

    def sql(self, word: str) -> str:
        return literal(word)


def _decimal_fits(found: re.Match[str]) -> bool:
    if found["width"] is None:
        return True  # not a decimal
    width, scale = int(found["width"]), int(found["scale"])
    return 1 <= width <= _WIDEST_DECIMAL and scale <= width


_Literal = _Unit | _Text | _Group | _CastType
# a call's SQL from its arguments' SQL and its literal argument's word ("" when not given)
Writer = Callable[[list[str], str], str]


@dataclass(frozen=True)
class Function:
    """One function of the language: how many arguments it takes (`most` None: any number),
    the argument that must be a literal (its index and kind), its SQL: the DuckDB name it
    is renamed to, a `Writer`, or None for its own name; and whether it gives true or false."""

    least: int
    most: int | None
    sql: str | Writer | None = None
    literal: tuple[int, _Literal] | None = None
    condition: bool = False


def _case(args: list[str], _: str) -> str:
    whens = " ".join(f"WHEN {c} THEN {v}" for c, v in zip(args[::2], args[1::2], strict=False))
    otherwise = f" ELSE {args[-1]}" if len(args) % 2 else ""
    return f"(CASE {whens}{otherwise} END)"


_FORMAT = "format"
# By group, as the core README's "Expressions" lists them.
FUNCTIONS: dict[str, Function] = {
    # strings
    "trim": Function(1, 1),
    "upper": Function(1, 1),
    "lower": Function(1, 1),
    "lpad": Function(3, 3),
    "rpad": Function(3, 3),
    "replace": Function(3, 3),
    "regexp_extract": Function(2, 3, literal=(2, _Group())),
    "regexp_replace": Function(
        3, 4, literal=(3, _Text("options", "regexp_replace(col, 'a', 'b', 'g')"))
    ),
    "split": Function(2, 2, "string_split"),
    "concat": Function(1, None),
    "length": Function(1, 1),
    "substr": Function(2, 3),
    "starts_with": Function(2, 2, condition=True),
    "ends_with": Function(2, 2, condition=True),
    "contains": Function(2, 2, condition=True),
    "slice": Function(3, 3, "array_slice"),
    # numbers
    "round": Function(1, 2),
    "floor": Function(1, 1),
    "ceil": Function(1, 1),
    "abs": Function(1, 1),
    "safe_divide": Function(
        2, 2, lambda a, _: f"(CASE WHEN {a[1]} = 0 THEN NULL ELSE {a[0]} / {a[1]} END)"
    ),
    "power": Function(2, 2),
    "sqrt": Function(1, 1),
    "ln": Function(1, 1),
    "log10": Function(1, 1),
    "exp": Function(1, 1),
    # types and dates
    "cast": Function(2, 2, lambda a, kind: f"CAST({a[0]} AS {kind})", (1, _CastType())),
    "parse_date": Function(
        2,
        2,
        lambda a, _: f"CAST(strptime({a[0]}, {a[1]}) AS DATE)",
        (1, _Text(_FORMAT, "parse_date(col, '%Y%m%d')")),
    ),
    "parse_timestamp": Function(
        2, 2, "strptime", (1, _Text(_FORMAT, "parse_timestamp(col, '%Y%m%d')"))
    ),
    "strftime": Function(2, 2, literal=(1, _Text(_FORMAT, "strftime(col, '%Y-%m')"))),
    "date_trunc": Function(2, 2, literal=(0, _Unit(UNITS))),
    "date_add": Function(
        3,
        3,
        lambda a, unit: f"date_add({a[0]}, INTERVAL ({a[1]}) {unit.upper()})",
        (2, _Unit(UNITS)),
    ),
    "date_diff": Function(3, 3, literal=(0, _Unit(UNITS))),
    "extract": Function(2, 2, "date_part", (0, _Unit(PARTS))),
    # conditions (with `in` and `not in`)
    "case": Function(2, None, _case),
    "coalesce": Function(1, None),
    "nullif": Function(2, 2),
    "between": Function(3, 3, lambda a, _: f"({a[0]} BETWEEN {a[1]} AND {a[2]})", condition=True),
    "is_null": Function(1, 1, lambda a, _: f"({a[0]} IS NULL)", condition=True),
    # hashing
    "md5": Function(1, 1),
    "sha256": Function(1, 1),
    # JSON
    "json_get": Function(2, 2, "json_extract_string"),
    "json_valid": Function(1, 1, condition=True),
    "to_json": Function(1, 1),
    "parse_json": Function(1, 1, "json"),
    # lists (and `slice`)
    "list_contains": Function(2, 2, condition=True),
    "list_distinct": Function(1, 1),
    "len": Function(1, 1),
}

# What takes many rows, and so is no function of an expression, which reads one: a pipeline's step
# writes each as a call of its own (`outer_call`), with an expression for what it takes
AGGREGATES = (
    "sum", "avg", "min", "max", "count", "count_distinct", "median", "geomean", "product",
)  # fmt: skip
WINDOW_FUNCTIONS = (
    "row_number", "rank", "dense_rank", "lag", "lead", "first", "last", "cumsum", "cumcount",
    "cummin", "cummax", "cumprod", "moving_avg",
)  # fmt: skip


# -- variables --------------------------------------------------------------------------------

LIST_COLUMN = "v"  # the one column of a list variable's Parquet file
# the file's name in its subquery, so `v` is the file's column or an error, never the table's;
# no toft name starts with `_`, so no table around it takes this one
_LIST_ALIAS = "_list"
VARIABLE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
# where an operand starts, so that a `:` there is a variable's, not Python's own
_OPERAND_AFTER = frozenset(
    {"(", "[", ",", "==", "!=", "<", "<=", ">", ">=", "in", "not", "and", "or"}
    | {"+", "-", "*", "/"}
)


class VariableKind(StrEnum):
    """What a variable holds: one value (bound as a parameter), or a list of values in a
    Parquet file (read as a subquery)."""

    SCALAR = "scalar"
    LIST = "list"


@dataclass(frozen=True)
class Compiled:
    """An expression as DuckDB SQL. `sql` holds no variable's value, only parameters: bind
    each name in `scalars` (the scalar variables it uses, in the order it first uses them,
    each once) to its value as `$name`, and each name in `lists` (the same, for list
    variables) to its Parquet file's path as `$name`, whose one column is `v`. A list is read
    as `(SELECT "_list"."v" FROM read_parquet($name) AS "_list")`: the SQL around it names no
    table `_list`. `lookups` are the lookups it reads, each to bind as `lookup_parameter(name)`.
    `raises` holds the errors the SQL may raise itself, for `sql_error` to know them again."""

    sql: str
    scalars: tuple[str, ...] = ()
    lists: tuple[str, ...] = ()
    lookups: tuple[str, ...] = ()
    raises: tuple[RaisedError, ...] = ()

    @property
    def values(self) -> tuple[str, ...]:
        """The parameters that take one value each: the scalars, and the lookups."""
        return (*self.scalars, *map(lookup_parameter, self.lookups))


# What DuckDB says the type of a part of an expression is, over the columns the whole one reads:
# `toft.core.sql.Stoppable` or a connection of the caller's describes it, with the values it binds
type TypeOf = Callable[[Compiled], str]


@dataclass(frozen=True)
class Expression:
    """An expression whose syntax is the language's (`parse`). Its names are not matched to
    columns or variables yet: `to_sql` does that."""

    tree: ast.expr
    # where each variable's name starts, as `ast` counts (line, UTF-8 column) -> the name
    marks: Mapping[tuple[int, int], str]

    @property
    def variables(self) -> tuple[str, ...]:
        """The variables it names, each once, in the order they are written."""
        return tuple(dict.fromkeys(self.marks[at] for at in sorted(self.marks)))

    @property
    def lookups(self) -> tuple[str, ...]:
        """The lookups it reads, each once, in the order they are written."""
        calls = [node for node in ast.walk(self.tree) if _is_lookup(node)]
        calls.sort(key=lambda node: (node.lineno, node.col_offset))
        return tuple(dict.fromkeys(_lookup_name(node) for node in calls))

    @property
    def texts(self) -> tuple[str, ...]:
        """The text literals in it that stand where a value may, each once, in the order they are
        written: no unit, no type and no lookup's name. One may hold a value: no message
        repeats it."""
        words = {id(word) for node in ast.walk(self.tree) for word in _words_of(node)}
        texts = [
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Constant) and _text(node) and id(node) not in words
        ]
        texts.sort(key=lambda node: (node.lineno, node.col_offset))
        return tuple(dict.fromkeys(node.value for node in texts))

    @property
    def columns(self) -> tuple[str, ...]:
        """The names it takes for columns, each once, in the order they are written."""
        calls = {id(node.func) for node in ast.walk(self.tree) if isinstance(node, ast.Call)}
        names = [
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Name) and id(node) not in calls and not self.variable(node)
        ]
        names.sort(key=lambda node: (node.lineno, node.col_offset))
        return tuple(dict.fromkeys(node.id for node in names))

    def variable(self, node: ast.AST) -> str | None:
        """The variable `node` is, else None."""
        if isinstance(node, ast.Name):
            return self.marks.get((node.lineno, node.col_offset))
        return None

    def constant_conditions(self, *, whole: bool = False) -> tuple[Expression, ...]:
        """The conditions in it that are the same for each row, as they name no column, no variable
        and no lookup: `'Unit price' > 5`, which compares a text. A condition is a comparison, a
        call that gives true or false, and all that `and`, `or`, `not` and `case` take as one;
        with `whole` it is one itself. Of one inside another only the outer is told."""
        nodes = [self.tree]  # each before what it holds
        for node in nodes:
            nodes.extend(_parts(node))
        naming: set[int] = set()
        for node in reversed(nodes):
            own = isinstance(node, ast.Name) or _is_lookup(node)
            if own or any(id(part) in naming for part in _parts(node)):
                naming.add(id(node))
        found: list[Expression] = []
        tested: set[int] = {id(self.tree)} if whole else set()
        told: set[int] = set()
        for node in nodes:
            tested.update(map(id, _tested_by(node)))
            inner = id(node) in told
            constant = id(node) not in naming and (id(node) in tested or _is_condition(node))
            if constant and not inner:
                found.append(Expression(node, {}))
            if constant or inner:
                told.update(map(id, _parts(node)))
        return tuple(found)


def _parts(node: ast.expr) -> list[ast.expr]:
    """The expressions that `node`, one the language has, is made of: all but a call's name."""
    if isinstance(node, ast.Call):
        return node.args
    return [part for part in ast.iter_child_nodes(node) if isinstance(part, ast.expr)]


def _words_of(node: ast.AST) -> list[ast.expr]:
    """The arguments of a call that are words of the language or a name: a unit, a type, a format
    or a lookup's name."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return []
    if _is_lookup(node):
        return node.args
    word = FUNCTIONS[node.func.id].literal
    return [] if word is None else node.args[word[0] : word[0] + 1]


def _tested_by(node: ast.expr) -> list[ast.expr]:
    """What `node` takes as true or false."""
    if isinstance(node, ast.BoolOp):
        return node.values
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return [node.operand]
    if isinstance(node, ast.Call) and not _is_lookup(node) and _called(node) == "case":
        return node.args[: len(node.args) // 2 * 2 : 2]
    return []


def _is_condition(node: ast.expr) -> bool:
    """Whether `node` gives true or false by itself: `and`, `or` and `not` do by what they take
    (`_tested_by`)."""
    if isinstance(node, ast.Call):
        return not _is_lookup(node) and FUNCTIONS[_called(node)].condition
    return isinstance(node, ast.Compare)


# -- lookups ----------------------------------------------------------------------------------

LOOKUP = "lookup"
_LOOKUP_HINT = "Write lookup('vat_rate'), with the lookup's name as a text literal."


def variable_sql(name: str, kind: VariableKind) -> str:
    """The SQL that stands for the variable `name`, in an expression and in a person's own SELECT:
    the parameter `$name`, or for a list the subquery over the file whose path is bound so."""
    if kind is VariableKind.SCALAR:
        return f"${name}"
    alias = ident(_LIST_ALIAS)
    return f"(SELECT {alias}.{ident(LIST_COLUMN)} FROM read_parquet(${name}) AS {alias})"


def lookup_parameter(name: str) -> str:
    """The DuckDB parameter a lookup's value is bound to. No variable has its name: that starts
    with a letter."""
    return f"_{LOOKUP}_{hashlib.sha256(name.encode('utf-8', 'surrogatepass')).hexdigest()[:32]}"


def _is_lookup(node: ast.AST) -> TypeGuard[ast.Call]:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == LOOKUP


def _lookup_name(node: ast.Call) -> str:
    """The name a `lookup` call reads; refused unless a text literal says it."""
    name = _text(node.args[0]) if len(node.args) == 1 and not node.keywords else None
    if name is None or not name.strip():
        raise ExpressionError(f"{LOOKUP} takes one name, as a text literal", _LOOKUP_HINT)
    return name


def rename_lookups(expr: str, renamed: Callable[[str], str]) -> str:
    """`expr` with each lookup it reads called what `renamed` gives for its name, and all the rest
    as it was written. One that `parse` refuses is refused."""
    tree = parse(expr, lookups=True, stored=True).tree
    named = [(_lookup_name(node), node.args[0]) for node in ast.walk(tree) if _is_lookup(node)]
    text = _source(expr).encode("utf-8")  # `ast` counts a line, and in it a UTF-8 column
    lines = [0, *(n for n, byte in enumerate(text, 1) if byte == ord("\n"))]
    changed = [
        (lines[at.lineno - 1] + at.col_offset, lines[at.end_lineno - 1] + at.end_col_offset, new)
        for name, at in named
        if (new := renamed(name)) != name and at.end_lineno and at.end_col_offset
    ]
    for start, end, new in sorted(changed, reverse=True):
        text = text[:start] + repr(new).encode("utf-8") + text[end:]
    return text.decode("utf-8") if changed else expr


# -- reading ----------------------------------------------------------------------------------

_OPS = {
    ast.Eq: "=", ast.NotEq: "<>", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
}  # fmt: skip
_ARITHMETIC = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}
# every other operator Python reads, as it is written
_NO_OPERATORS = {
    ast.Mod: "%", ast.FloorDiv: "//", ast.Pow: "**", ast.MatMult: "@", ast.BitOr: "|",
    ast.BitAnd: "&", ast.BitXor: "^", ast.LShift: "<<", ast.RShift: ">>", ast.Invert: "~",
    ast.UAdd: "+ before a value",
}  # fmt: skip
_SHAPE_HINT = (
    "An expression is a column name, a literal, a :variable, a call such as trim(name), a "
    "calculation with + - * /, or a comparison joined by and, or, not; the calls are "
    + ", ".join(FUNCTIONS)
    + "."
)
_RENAME_FIRST = (
    "An expression can't write a column's name with a blank or a sign in it, and in quotes it is a "
    "text. In a pipeline, give the column another name in a step before this one: "
    'rename(columns={"Unit price": "unit_price"}).'
)
_VARIABLE_HINT = "A variable is : and a name of a-z, 0-9 and _ that starts with a letter: :since."
# SQL's words a person may write in upper case: the language's, like Python's, are lower case
_SQL_WORDS = frozenset({"in", "not", "and", "or", "is"})


def _not_too_deep[**P, R](read: Callable[P, R]) -> Callable[P, R]:
    """`read`, with an expression nested past Python's recursion limit refused as one too
    deep to read, never a RecursionError."""

    @functools.wraps(read)
    def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return read(*args, **kwargs)
        except RecursionError:
            raise _too_deep() from None

    return guarded


def _too_deep() -> ExpressionError:
    return ExpressionError(
        "the expression is nested too deeply to read",
        "Write it with fewer nested calls, brackets and nots.",
    )


@_not_too_deep
def parse(expr: str, *, lookups: bool = False, stored: bool = False) -> Expression:
    """`expr` read, refused unless its syntax is the language's. Column and variable names
    are matched later (`to_sql`). `lookups`: whether it may name lookups, for a caller that
    reads them (`Expression.lookups`). `stored`: it was let through before, by this toft or an
    older one, and means what it meant then: a number with more digits than Python keeps of it,
    which is refused in new text, is read as it always was."""
    expression = _read(expr, stored)
    _Reader(expression, lookups).accept(expression.tree)
    return expression


def can_name(column: str) -> bool:
    """Whether an expression can write the name `column`: one that can't, such as `Unit price`, is
    given another name first."""
    try:
        tree = parse(column).tree
    except ExpressionError:
        return False
    return isinstance(tree, ast.Name) and tree.id == column


def meant_columns(texts: Iterable[str], columns: Iterable[str]) -> tuple[str, ...]:
    """The `columns` that `texts`, those of an expression, are the names of, each once: in quotes a
    name is a text. They are found in whatever case, and with an accent as a letter of its own or
    not, as a file's heading may have either."""

    def folded(name: str) -> str:
        return unicodedata.normalize("NFC", name).casefold()

    by_name = {folded(column): column for column in columns}
    return tuple(dict.fromkeys(by_name[folded(t)] for t in texts if folded(t) in by_name))


@_not_too_deep
def to_sql(
    expr: str | Expression,
    columns: Collection[str],
    *,
    variables: Mapping[str, VariableKind] = {},
    lookups: bool = False,
    place: str = "",
    type_of: TypeOf | None = None,
    rows: str = "",
) -> Compiled:
    """`expr`, a text or what `parse` gave for one, as DuckDB SQL over `columns`, with
    `variables` (name -> kind; its text, `scalar` or `list`, is taken too) as parameters, and
    the lookups a text may name when the caller reads them (`lookups`). Their values are never
    given here: they are bound when the SQL runs (`Compiled`). `place` is where the expression
    stands, for the errors its SQL raises; messages keep it.

    The SQL is to run only where `type_of` says what DuckDB makes of its parts, with `columns` a
    mapping of each one's name to its type: two numbers of which DuckDB's one type would round one
    are then compared as they are, and one of several keeps all its digits or is VALUE_NOT_TAKEN.
    Without it the SQL says whether the names are right, and no more. `rows` is what the SQL runs
    over, as SQL has it: an error of a text that is no JSON then says how many there are."""
    kinds = _kinds(variables)
    expression = expr if isinstance(expr, Expression) else parse(expr, lookups=lookups)
    types = dict(columns) if isinstance(columns, Mapping) else {}
    compiler = _Compiler(expression, frozenset(columns), kinds, place, types, type_of, rows)
    return compiler.compiled()


@dataclass(frozen=True)
class OuterCall:
    """A text that is one call: the name it calls, and each argument as it is written, an
    expression of its own or a `*`."""

    name: str
    args: tuple[str, ...]


_ONE_CALL = (
    "Write one call and nothing around it, such as sum(price * qty). Calculate with what it gives "
    "in a step after this one."
)
_CLOSES = {")": "(", "]": "[", "}": "{"}
_BLANK = frozenset(
    {tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT}
    | {tokenize.ENDMARKER}
)


def outer_call(expr: object) -> OuterCall:
    """`expr` as the one call it is, for a caller that has functions of its own: whether there is
    one of that name, and what it takes, is the caller's to say. An argument is not read here, but
    for a call over many rows in it: that is of no use in another one."""
    text = _source(expr)
    tokens = [token for token in _tokens(text) if token.type not in _BLANK]
    starts = [0]
    for line in io.StringIO(text).readlines():  # the lines tokenize read: split at \n only
        starts.append(starts[-1] + len(line))

    def at(place: tuple[int, int]) -> int:
        return starts[place[0] - 1] + place[1]

    opened: list[str] = []
    begins, args = 0, []
    for n, token in enumerate(tokens):
        mark = token.string if token.type == tokenize.OP else ""
        if (n == 0 and token.type != tokenize.NAME) or (n == 1 and mark != "("):
            break
        if mark == "(" and n > 1:
            _refuse_inner(tokens[n - 1])
        if mark and mark in "([{":
            opened.append(mark)
            begins = begins or at(token.end)
        elif mark in _CLOSES and opened.pop() != _CLOSES[mark]:
            raise ExpressionError(
                "a bracket is closed by one of another kind", "Close ( with ), and [ with ]."
            )
        if (mark == "," and len(opened) == 1) or (n > 1 and not opened):
            args.append(_one_line(text[begins : at(token.start)]))
            begins = at(token.end)
        if n > 1 and not opened:
            if n + 1 < len(tokens):
                break
            return OuterCall(tokens[0].string, () if args == [""] else tuple(args))
    raise ExpressionError("that is not one call of a function", _ONE_CALL)


def _refuse_inner(before: tokenize.TokenInfo) -> None:
    """Refuse a call, whose bracket `before` stands before, of a function over many rows."""
    name = before.string
    if before.type == tokenize.NAME and name in (*AGGREGATES, *WINDOW_FUNCTIONS):
        raise ExpressionError(
            f"{name} takes the values of many rows, and stands inside another call that does",
            f"Work out the {name} in a step before this one, and name here the column it gives.",
        )


def _one_line(text: str) -> str:
    """An argument as an expression of its own: in brackets when it is on several lines, as the
    brackets of the call were what kept them together."""
    text = text.strip()
    return f"({text}\n)" if "\n" in text else text


def _source(expr: object) -> str:
    """The text of an expression as Python reads one."""
    if not isinstance(expr, str) or not expr.strip():
        raise ExpressionError("the expression must be non-empty text", _SHAPE_HINT)
    # Python reads \r\n and \r as \n in source; the marks count lines as it does
    return expr.strip().replace("\r\n", "\n").replace("\r", "\n")


def _read(expr: object, stored: bool) -> Expression:
    text = _source(expr)
    tokens = _tokens(text)
    source, marks = _mark_variables(text, tokens)
    _refuse_look_alikes(tokens)
    if not stored:
        _refuse_lost_digits(tokens)
    try:
        tree = ast.parse(source, mode="eval").body
    except SyntaxError as exc:
        raise _not_valid(exc.msg, tokens) from None
    except MemoryError:  # what Python's parser raises when its own stack is full
        raise _too_deep() from None
    return Expression(tree, marks)


def _tokens(text: str) -> list[tokenize.TokenInfo]:
    try:
        return list(tokenize.generate_tokens(io.StringIO(text).readline))
    except tokenize.TokenError as exc:
        raise _not_valid(str(exc.args[0]), []) from None
    except SyntaxError as exc:
        raise _not_valid(exc.msg, []) from None


def _not_valid(why: str, tokens: list[tokenize.TokenInfo]) -> ExpressionError:
    hint = _sql_word_hint(tokens) or (_RENAME_FIRST if _two_words(tokens) else None)
    hint = hint or "Close every bracket and quote. " + _SHAPE_HINT
    return ExpressionError(f"the expression is not valid: {why}", hint)


def _two_words(tokens: list[tokenize.TokenInfo]) -> bool:
    """Whether two names follow each other, as `Unit price` does: no expression has that."""
    names = [t.type == tokenize.NAME and not keyword.iskeyword(t.string) for t in tokens]
    return any(map(operator.and_, names, names[1:]))


def _sql_word_hint(tokens: list[tokenize.TokenInfo]) -> str | None:
    """How to write the first SQL word written in another case than the language's."""
    for tok in tokens:
        word = tok.string.lower()
        if tok.type != tokenize.NAME or word not in _SQL_WORDS or tok.string == word:
            continue
        if word == "is":
            return "Write x == None, not x IS NULL, and x != None, not x IS NOT NULL."
        return f"Write {word}, not {tok.string}: the language's words are lower case."
    return None


def _refuse_look_alikes(tokens: list[tokenize.TokenInfo]) -> None:
    """Refuse each name Unicode normalization would change: Python reads `ｔｒｉｍ` as `trim`,
    so a look-alike could name another column or call."""
    for tok in tokens:
        if tok.type == tokenize.NAME and unicodedata.normalize("NFKC", tok.string) != tok.string:
            raise ExpressionError(
                f"the name {tok.string!r} is not allowed",
                "Write names in plain letters: Python reads a look-alike letter as another one "
                "(a fullwidth ｔｒｉｍ is trim), so it could name another column or call.",
            )


def _refuse_lost_digits(tokens: list[tokenize.TokenInfo]) -> None:
    """Refuse a number with more digits than Python keeps of it: it reads
    `0.12345678901234567890` as another number, without a word."""
    for tok in tokens:
        if tok.type != tokenize.NUMBER or tok.string[-1] in "jJ":
            continue
        try:
            value = ast.literal_eval(tok.string)
        except (SyntaxError, ValueError):  # what Python's parser says of it is said next
            continue
        if isinstance(value, int):
            if abs(value) >= 10**_WIDEST_DECIMAL:
                raise _too_many_digits(f"more than {_WIDEST_DECIMAL} digits")
        elif math.isfinite(value) and Decimal(tok.string) != Decimal(repr(value)):
            raise _too_many_digits("more digits than a number written so keeps")


def _too_many_digits(what: str) -> ExpressionError:
    return ExpressionError(
        f"a number in the expression has {what}",
        "Write it as text and cast it: cast('0.10', 'decimal(38,20)') keeps every digit.",
    )


def _mark_variables(
    text: str, tokens: list[tokenize.TokenInfo]
) -> tuple[str, dict[tuple[int, int], str]]:
    """`text` with each variable (`:name` where an operand starts) the plain name and a
    space, and where each variable's name then starts, as `ast` counts: its line and its
    UTF-8 column. Each takes as many characters as before, so later columns hold."""
    found: dict[int, list[tuple[int, str, str]]] = {}  # by row: its column, name and new text
    before: tokenize.TokenInfo | None = None
    for tok, after in zip(tokens, tokens[1:], strict=False):
        if _starts_variable(tok, before, after):
            if not VARIABLE_NAME.fullmatch(after.string):
                raise ExpressionError(f"':{after.string}' is not a variable name", _VARIABLE_HINT)
            (row, col), name = tok.start, after.string
            if before is not None and before.type == tokenize.NAME and before.end == tok.start:
                written = " " + name  # `in:ids`: kept apart from the word before
            else:
                written = name + " "  # `:ids` first would be an indent as ` ids`
            found.setdefault(row, []).append((col, name, written))
        if tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT):
            before = tok
    lines = io.StringIO(text).readlines()  # the lines tokenize read: split at \n only
    marks: dict[tuple[int, int], str] = {}
    for row, variables in found.items():  # each line is written once, however many it holds
        line, pieces, done, width = lines[row - 1], [], 0, 0
        for col, name, written in variables:
            kept = line[done:col]
            pieces += (kept, written)
            width += len(kept.encode("utf-8"))  # the UTF-8 column `written` starts at
            marks[(row, width + written.index(name))] = name
            width += len(written)  # a variable's name is ASCII
            done = col + len(written)
        lines[row - 1] = "".join(pieces) + line[done:]
    return "".join(lines), marks


def _starts_variable(
    tok: tokenize.TokenInfo, before: tokenize.TokenInfo | None, after: tokenize.TokenInfo
) -> bool:
    return (
        tok.type == tokenize.OP
        and tok.string == ":"
        and after.type == tokenize.NAME
        and after.start == tok.end  # `:name`, nothing between
        and (before is None or before.string in _OPERAND_AFTER)
    )


class _Reader:
    """Checks a tree node by node: the language's nodes only."""

    def __init__(self, expression: Expression, lookups: bool) -> None:
        self.expression, self.lookups = expression, lookups

    def accept(self, node: ast.AST) -> None:
        if isinstance(node, ast.Constant):
            _accept_constant(node)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            self.accept(node.operand)
        elif isinstance(node, ast.BinOp | ast.UnaryOp):
            self.calculation(node)
        elif isinstance(node, ast.BoolOp):
            for value in node.values:
                self.accept(value)
        elif isinstance(node, ast.Compare):
            self.compare(node)
        elif isinstance(node, ast.Name):
            _plain_name(node.id)
        elif isinstance(node, ast.Call):
            self.call(node)
        elif isinstance(node, ast.Tuple | ast.List):
            raise ExpressionError(
                f"a {type(node).__name__.lower()} is only allowed after in",
                "Write x in (1, 2) or x in :ids. " + _SHAPE_HINT,
            )
        else:
            raise ExpressionError(
                f"{type(node).__name__} is not allowed in the expression", _SHAPE_HINT
            )

    def calculation(self, node: ast.BinOp | ast.UnaryOp) -> None:
        if type(node.op) in _NO_OPERATORS:
            raise ExpressionError(
                f"the operator {_NO_OPERATORS[type(node.op)]} is not in the language",
                "The operators are + - * /. Write floor(a / b) for a whole division and "
                "power(a, b) for a power; a remainder takes SQL.",
            )
        operands = [node.left, node.right] if isinstance(node, ast.BinOp) else [node.operand]
        for operand in operands:
            if _text(operand) is not None:
                raise ExpressionError(
                    "a calculation takes numbers and dates, and no text",
                    "Join text with concat(a, b), and cast a number or a date that is text: "
                    f"cast(amount, 'double'). {_RENAME_FIRST}",
                )
            if isinstance(operand, ast.Compare | ast.BoolOp) or (
                isinstance(operand, ast.UnaryOp) and isinstance(operand.op, ast.Not)
            ):
                raise ExpressionError(
                    "a calculation takes numbers and dates, and no condition",
                    "Write what it counts as: case(amount > 0, 1, 0).",
                )
            self.accept(operand)
        if isinstance(node.op, ast.Div) and _is_zero(operands[-1]):
            raise ExpressionError("the expression divides by 0", _DIVIDE_SAFELY)

    def compare(self, node: ast.Compare) -> None:
        if len(node.ops) != 1 or type(node.ops[0]) not in (*_OPS, ast.In, ast.NotIn):
            raise ExpressionError(
                "only one comparison at a time is allowed in the expression",
                "Compare with == != < <= > >= or in, and join comparisons with and, or, not.",
            )
        self.accept(node.left)
        right = node.comparators[0]
        if not isinstance(node.ops[0], ast.In | ast.NotIn):
            self.accept(right)
        elif isinstance(right, ast.Tuple | ast.List):
            if not right.elts:
                raise ExpressionError("in () has nothing to match", "Write x in (1, 2).")
            for value in right.elts:
                self.accept(value)
        elif self.expression.variable(right) is None:
            raise _in_takes()

    def call(self, node: ast.Call) -> None:
        if _is_lookup(node):
            if not self.lookups:
                raise ExpressionError(
                    f"{LOOKUP} reads a value only in a saved pipeline's step, not here",
                    "Write the value itself: toft lookups get NAME shows it.",
                )
            _lookup_name(node)
            return
        name = _called(node)
        if node.keywords or any(isinstance(a, ast.Starred) for a in node.args):
            raise ExpressionError(
                f"{name}: positional arguments only", f"Write {name}(a, b), not {name}(x=a)."
            )
        function = FUNCTIONS[name]
        least, most = function.least, function.most
        if len(node.args) < least or (most is not None and len(node.args) > most):
            count = (
                f"{least}"
                if least == most
                else f"{least} to {most}"
                if most
                else f"at least {least}"
            )
            raise ExpressionError(f"{name}: wrong number of arguments", f"{name} takes {count}.")
        if function.literal is not None and function.literal[0] < len(node.args):
            index, kind = function.literal
            kind.word(name, node.args[index])
        for arg in node.args:
            self.accept(arg)


def _accept_constant(node: ast.Constant) -> None:
    if not isinstance(node.value, str | int | float | type(None)) or isinstance(node.value, bool):
        kind = type(node.value).__name__  # never the value: it may be what a person hides
        raise ExpressionError(f"a {kind} literal is not allowed in the expression", _SHAPE_HINT)
    _finite(node.value)


def _finite(value: object) -> None:
    # repr(inf) is `inf`, which SQL would read as a column name no column list ever matched
    if isinstance(value, float) and not math.isfinite(value):
        raise ExpressionError(
            "a number in the expression is too large to use",
            "Use a number that fits a double, such as 1e300.",
        )


def _is_number(node: ast.AST) -> bool:
    """Whether `node` is a number as a person writes one: `-2.5` too."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node = node.operand
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def _is_zero(node: ast.expr) -> bool:
    return _is_number(node) and float(ast.literal_eval(node)) == 0


def _plain_name(name: str) -> None:
    # a variable's name starts with a letter, so a dunder is always a column's or a call's
    if name.startswith("__") and name.endswith("__"):
        raise ExpressionError(
            f"the name {name!r} is not allowed", "Use a column name: " + _SHAPE_HINT
        )


def _in_takes() -> ExpressionError:
    return ExpressionError(
        "in takes a tuple, a list or a list variable", "Write x in (1, 2) or x in :ids."
    )


def _called(node: ast.Call) -> str:
    """The name of the function `node` calls, refused unless it is one of `FUNCTIONS`."""
    if not isinstance(node.func, ast.Name):
        raise ExpressionError(
            "this call is not allowed in the expression",
            f"Call a function by its name. The functions are {', '.join(FUNCTIONS)}.",
        )
    name = node.func.id
    if name in AGGREGATES or name in WINDOW_FUNCTIONS:
        step, arg = ("window", "outputs") if name in WINDOW_FUNCTIONS else ("group_by", "agg")
        raise ExpressionError(
            f"{name} takes the values of many rows, and this reads one row at a time",
            f"In a pipeline, write it as a call of its own in the `{arg}` of a `{step}` step, and "
            "calculate with what it gives in a step after that one.",
        )
    if name not in FUNCTIONS:
        close = close_names(name, FUNCTIONS)
        hint = f"Did you mean {', '.join(close)}? " if close else ""
        raise ExpressionError(
            f"{name!r} is not allowed in the expression",
            f"{hint}The functions are {', '.join(FUNCTIONS)}.",
        )
    return name


# -- writing ----------------------------------------------------------------------------------


def _kinds(variables: Mapping[str, VariableKind]) -> dict[str, VariableKind]:
    kinds: dict[str, VariableKind] = {}
    for name, kind in variables.items():
        try:
            kinds[name] = VariableKind(kind)
        except (ValueError, TypeError):
            raise ExpressionError(
                f"the variable {name!r} is neither a scalar nor a list",
                "Give each variable the kind scalar (one value) or list (a Parquet file).",
            ) from None
    seen: dict[str, str] = {}
    for name in kinds:
        other = seen.setdefault(name.lower(), name)
        if other != name:
            raise ExpressionError(
                f"the variables {other!r} and {name!r} differ only in case",
                "Rename one: DuckDB reads $a and $A as one parameter.",
            )
    return kinds


_DIVIDE_SAFELY = (
    "Write safe_divide(a, b), which is null where b is 0, or say what it is there: "
    "case(b != 0, a / b, 0)."
)
_WIDER = (
    "Cast a side to a wider type first, such as cast(a, 'bigint') * b, 'decimal(38,2)' or 'double'."
)


class _Compiler:
    """Writes one accepted expression as SQL, noting each variable it uses and each error it may
    raise."""

    def __init__(
        self,
        expression: Expression,
        columns: frozenset[str],
        kinds: Mapping[str, VariableKind],
        place: str,
        types: Mapping[str, str],
        type_of: TypeOf | None,
        rows: str,
    ) -> None:
        self.expression, self.columns, self.kinds = expression, columns, kinds
        self.type_of, self.rows = type_of, rows
        self.types = {ident(name): type_ for name, type_ in types.items()}  # by a part's SQL
        self.used: dict[str, None] = {}  # in the order first used: dicts keep it
        self.lookups: dict[str, None] = {}
        self.raises: dict[RaisedError, None] = {}
        self.at = at = f"{place}: " if place else ""
        self.by_zero = RaisedError("DIVISION_BY_ZERO", f"{at}a division by zero", _DIVIDE_SAFELY)
        self.overflow = RaisedError(
            NUMBER_OVERFLOW, f"{at}a result is too large for its type", _WIDER
        )
        self.of_lists = RaisedError(
            EXPRESSION_INVALID,
            f"{at}a calculation adds lists",
            "Write concat(a, b) to join two lists.",
        )
        # what a calculation holds is under a name no column has: DuckDB would read the column's
        self.held = "_held"
        lower = {column.lower() for column in columns}
        while any(name.startswith(self.held) for name in lower):
            self.held += "_"

    def error(self, raised: RaisedError) -> str:
        self.raises.setdefault(raised)
        return raised.sql

    def compiled(self) -> Compiled:
        text = self.sql(self.expression.tree)
        scalars = tuple(n for n in self.used if self.kinds[n] is VariableKind.SCALAR)
        lists = tuple(n for n in self.used if self.kinds[n] is VariableKind.LIST)
        return Compiled(text, scalars, lists, tuple(self.lookups), tuple(self.raises))

    def sql(self, node: ast.expr) -> str:
        if isinstance(node, ast.Constant):
            if node.value is None:
                return "NULL"
            # a number as Python writes it: DuckDB takes 0.1 as a DECIMAL and 1e-05 as a DOUBLE
            text = literal(node.value) if isinstance(node.value, str) else repr(node.value)
            return f"CAST({text} AS {WIDE_WHOLE})" if is_wide(node.value) else text
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return f"(NOT {self.sql(node.operand)})"
        if _is_number(node):
            return "-" + self.sql(node.operand)
        if isinstance(node, ast.BinOp | ast.UnaryOp):
            return _Calculation(self).sql(node)
        if isinstance(node, ast.BoolOp):
            glue = " AND " if isinstance(node.op, ast.And) else " OR "
            return "(" + glue.join(self.sql(v) for v in node.values) + ")"
        if isinstance(node, ast.Compare):
            return self.compare(node)
        if isinstance(node, ast.Name):
            return self.name(node)
        if isinstance(node, ast.Call):
            return self.call(node)
        raise ExpressionError(
            f"{type(node).__name__} is not allowed in the expression", _SHAPE_HINT
        )

    def name(self, node: ast.Name) -> str:
        variable = self.expression.variable(node)
        if variable is None:
            if node.id not in self.columns:
                raise _unknown_column(node.id, self.columns)
            return ident(node.id)
        if self.kind(variable) is VariableKind.LIST:
            raise ExpressionError(
                f"':{variable}' is a list of values, not one value",
                f"Match against it with in: x in :{variable}.",
            )
        self.used.setdefault(variable)
        return variable_sql(variable, VariableKind.SCALAR)

    def kind(self, variable: str) -> VariableKind:
        if variable not in self.kinds:
            raise _unknown_variable(variable, self.kinds)
        return self.kinds[variable]

    def compare(self, node: ast.Compare) -> str:
        op, other = node.ops[0], node.comparators[0]
        if isinstance(op, ast.In | ast.NotIn):
            return self.within(node.left, other, "IN" if isinstance(op, ast.In) else "NOT IN")
        if isinstance(op, ast.Eq | ast.NotEq) and (_is_none(node.left) or _is_none(other)):
            # `= NULL` is never true in SQL: `x != None` would flag every row
            value = node.left if _is_none(other) else other
            test = "IS NULL" if isinstance(op, ast.Eq) else "IS NOT NULL"
            return f"({self.sql(value)} {test})"
        sign, texts = _OPS[type(op)], [self.sql(node.left), self.sql(other)]
        exact = self.exactly(
            [node.left, other], texts, lambda one, two: f"({self.compared(one, sign, two)})"
        )
        return exact or f"({texts[0]} {sign} {texts[1]})"

    def within(self, left: ast.expr, right: ast.expr, word: str) -> str:
        """`left in right`, or `not in`: a tuple's or a list's values, or a list variable's."""
        one = self.sql(left)
        if not isinstance(right, ast.Tuple | ast.List):
            return f"({one} {word} {self.members(left, right)})"
        values = [self.sql(value) for value in right.elts]
        no = "" if word == "IN" else "NOT "
        exact = self.exactly(
            [left, *right.elts],
            [one, *values],
            lambda one, *values: f"({no}({among(one, values, self.not_told)}))",
        )
        return exact or f"({one} {word} ({', '.join(values)}))"

    def members(self, left: ast.expr, right: ast.expr) -> str:
        """The Parquet file of a list variable, whose values `in` matches against."""
        variable = self.expression.variable(right)
        if variable is None:
            raise _in_takes()
        if self.kind(variable) is VariableKind.SCALAR:
            # the column by its name, anything else as x: a literal in it may be a secret
            shown = (
                left.id
                if isinstance(left, ast.Name) and self.expression.variable(left) is None
                else "x"
            )
            raise ExpressionError(
                f"':{variable}' is one value, not a list",
                f"Compare with it instead: {shown} == :{variable}.",
            )
        self.used.setdefault(variable)
        return variable_sql(variable, VariableKind.LIST)

    def call(self, node: ast.Call) -> str:
        if _is_lookup(node):
            looked_up = _lookup_name(node)
            self.lookups.setdefault(looked_up)
            return f"${lookup_parameter(looked_up)}"
        name = _called(node)
        function = FUNCTIONS[name]
        args = [self.sql(a) for a in node.args]
        if self.type_of is not None:
            of_json = name in ("json_get", "json_valid", "parse_json", "to_json")
            exact = self.of_json(node, args) if of_json else self.exact_call(name, node.args, args)
            if exact is not None:
                return exact
        word = ""
        if function.literal is not None and function.literal[0] < len(node.args):
            index, kind = function.literal
            word = kind.word(name, node.args[index])
            args[index] = kind.sql(word)  # from its canonical word, never as written
        if callable(function.sql):
            return function.sql(args, word)
        return f"{function.sql or name}({', '.join(args)})"

    # -- values of which DuckDB would make one type, and round one

    def exact_call(self, name: str, nodes: Sequence[ast.expr], args: Sequence[str]) -> str | None:
        """The call of `name` with each argument as it is, when DuckDB makes one type of several of
        them and may round one; else None."""
        if name in ("coalesce", "case", "concat"):
            return self.one_of(name, nodes, args)
        if name == "between":
            return self.exactly(
                nodes,
                args,
                lambda x, low, high: (
                    f"({self.compared(x, '>=', low)} AND {self.compared(x, '<=', high)})"
                ),
            )
        if name == "nullif":
            return self.exactly(
                nodes,
                args,
                lambda x, y: f"(CASE WHEN {self.compared(x, '=', y)} THEN NULL ELSE {x.sql} END)",
            )
        if name in ("list_contains", "contains"):
            of, one = item_of(self.value(nodes[0], args[0]).type), self.value(nodes[1], args[1])
            if of is None or of in TEXTS or (one.type in TEXTS and not one.given):
                return None  # no list, or a text and a number, which DuckDB refuses
            if loses_digits([Value("", of), one]):
                return self.of_held(nodes, args, lambda held, one: list_has(name, held, of, one))
        return None

    def exactly(
        self, nodes: Sequence[ast.expr], texts: Sequence[str], write: Callable[..., str]
    ) -> str | None:
        """What `write` makes of `nodes`, whose own SQL is `texts`, to compare each as it is; None
        when DuckDB's own comparison can round none of them."""
        if self.type_of is None or not loses_digits(map(self.value, nodes, texts)):
            return None
        return self.of_held(nodes, texts, write)

    def of_held(
        self, nodes: Sequence[ast.expr], texts: Sequence[str], write: Callable[..., str]
    ) -> str:
        """What `write` makes of `nodes`, each of which it may name again and again."""
        held: list[str] = []
        named = [
            self.once(node, self.value(node, text), held)
            for node, text in zip(nodes, texts, strict=True)
        ]
        return self.holding(held, write(*named))

    def once(self, node: ast.expr, value: Value, held: list[str]) -> Value:
        """`value`, under a name of its own when it is more than one: `held` has what that is."""
        return value if _is_plain(node) else replace(value, sql=self.hold(value.sql, held))

    def hold(self, sql: str, held: list[str]) -> str:
        """The name of `sql` in what `holding` writes."""
        held.append(sql)
        return f"{self.held}.a{len(held) - 1}"

    def holding(self, held: Sequence[str], sql: str) -> str:
        """`sql`, which names each of `held` by its place, `a0`: they are worked out once, in a list
        of one that a lambda takes. SQL that repeated them would double with each one inside
        another."""
        if not held:
            return sql
        fields = ", ".join(f"'a{n}': {text}" for n, text in enumerate(held))
        return f"list_transform([{{{fields}}}], lambda {self.held}: {sql})[1]"

    def one_of(self, name: str, nodes: Sequence[ast.expr], args: Sequence[str]) -> str | None:
        """The call of `name`, which gives one of its values, or a list of all theirs: each value as
        their one type, or VALUE_NOT_TAKEN when that would round it. It is worked out only when it
        is taken, as DuckDB does."""
        last = len(nodes) - 1
        places = [n for n in range(len(nodes)) if name != "case" or n % 2 or n == last]
        values = {n: self.value(nodes[n], args[n]) for n in places}
        kinds = {value.type for value in values.values()} - {NO_TYPE}
        if len(kinds) < 2 or (name == "concat" and not all(map(item_of, kinds))):
            return None  # of one type, or texts to join
        held: dict[int, list[str]] = {n: [] for n in places}
        named = [self.once(nodes[n], values[n], held[n]) for n in places]
        fits = in_one_type(named, functools.partial(self.not_taken, name))
        texts = [*args]
        for n, value, fit in zip(places, named, fits, strict=True):
            once = fit.count(value.sql) == 1  # as in a cast that always fits
            texts[n] = fit.replace(value.sql, args[n]) if once else self.holding(held[n], fit)
        if texts == [*args]:
            return None
        return _case(texts, "") if name == "case" else f"{name}({', '.join(texts)})"

    # -- JSON in a text

    def of_json(self, call: ast.Call, args: Sequence[str]) -> str | None:
        """`call`, a `json_get`, a `json_valid`, a `parse_json` or a `to_json`, with what DuckDB
        takes for JSON without a word looked for; None when there is nothing to look for."""
        node, name = call.args[0], _called(call)
        valid = name == "json_valid"
        given = self.value(node, args[0])
        ours = given.type not in TEXTS  # of a struct or a number DuckDB writes the JSON itself
        as_it_is = not may_be_not_finite(given.type)  # what it writes is JSON, with each digit
        if given.type == NO_TYPE or (as_it_is and (name == "to_json" or (ours and valid))):
            return None
        held: list[str] = []
        item = f"{self.held}_one"
        if name == "to_json":
            return self.strict_json(node, given, item, "to_json({})")
        if ours:
            shown = "parse_json({})" if name == "parse_json" else "json_get({}, '$.a')"
            made = (
                self.as_json(node, given, item)
                if valid
                else self.strict_json(node, given, item, shown)
            )
            text = self.hold(f"CAST({made} AS VARCHAR)", held)
        else:
            text = self.once(node, given, held).sql
        if valid:
            return self.holding(held, json_is_valid(text))
        if name == "parse_json":
            broken = "" if ours else self.error(self.no_json(given, "parse_json({})"))
            return self.holding(held, json_whole(text, item, broken=broken))
        path, written = args[1], _text(call.args[1])
        keys = None if written is None else keys_of_path(written)
        many = keys is None and self.gives_many(call, args)
        if not many and not _is_plain(call.args[1]):  # one that gives many is the same in each row
            path = self.hold(path, held)
        if ours:
            value = json_value_of_ours(text, path, item, many=many)
        else:
            broken = self.error(self.no_json(given, "json_get({}, '$.a')"))
            twice = self.error(self.key_twice(given, keys))
            value = json_value(text, path, keys, item, many=many, broken=broken, twice=twice)
        return self.holding(held, value)

    def as_json(self, node: ast.expr, given: Value, item: str) -> str:
        """The value `given` of `node` as `to_json` writes it, with every digit of JSON in it."""
        if not holds_json(given.type):
            return f"to_json({given.sql})"
        held: list[str] = []
        value = self.once(node, given, held)
        return self.holding(held, json_written(value.sql, value.type, item))

    def strict_json(self, node: ast.expr, given: Value, item: str, call: str) -> str:
        """`as_json`, for the function that `call` shows a call of, but JSON_INVALID for a value
        with a NaN or an infinite number, which DuckDB writes as `NaN` and `Infinity`."""
        written = self.as_json(node, given, item)
        if not may_be_not_finite(given.type):
            return written
        held: list[str] = []
        one = self.hold(written, held)
        error = self.error(self.not_finite(given, call))
        found = json_not_finite(f"CAST({one} AS VARCHAR)")
        return self.holding(held, f"CASE WHEN {found} THEN {error} ELSE {one} END")

    def gives_many(self, call: ast.Call, args: Sequence[str]) -> bool:
        """Whether a `json_get` gives a list of values, as DuckDB does for a path with a `*`."""
        return self.type_said(call, f"json_extract_string({', '.join(args)})").endswith("[]")

    def no_json(self, given: Value, call: str) -> RaisedError:
        """The error of a text that is no JSON, for the function that `call` shows a call of."""
        of, function = given.name or "x", call.partition("(")[0]
        return RaisedError(
            "JSON_INVALID",
            f"{self.at}{function} takes JSON, and a text {_where(given)} is none",
            f"For a null there, write case(json_valid({of}), {call.format(of)}). The "
            f"condition `not json_valid({of})` finds these rows. NaN, Infinity and a comma "
            "after the last value are no JSON either.",
            self.count(f"NOT {json_is_valid(given.sql)}"),
        )

    def not_finite(self, given: Value, call: str) -> RaisedError:
        """The error of a value whose JSON would be none, for the function that `call` shows a call
        of."""
        of, function = given.name or "x", call.partition("(")[0]
        return RaisedError(
            "JSON_INVALID",
            f"{self.at}{function} makes JSON, which has no NaN and no infinite number, and a value "
            f"{_where(given)} is one or has one",
            f"For a null there, write case(json_valid({of}), {call.format(of)}). The "
            f"condition `not json_valid({of})` finds these rows.",
            self.count(json_not_finite(f"CAST(to_json({given.sql}) AS VARCHAR)")),
        )

    def key_twice(self, given: Value, keys: Sequence[tuple[str, str]] | None) -> RaisedError:
        """The error of `json_get` for a text with one of `keys` twice."""
        text = given.sql
        twice = f"CASE WHEN {json_is_valid(text)} THEN {json_key_twice(text, keys)} END"
        return RaisedError(
            "JSON_KEY_TWICE",
            f"{self.at}json_get takes one value, and an object {_where(given)} has a key twice",
            "Mend it where the JSON is made: one reader takes the first of the two, another "
            f"the last. In SQL, json_extract_string({given.name or 'x'}, '$.a') takes the first.",
            self.count(twice),
        )

    def count(self, test: str) -> str:
        """The SELECT of how many rows `test` is true for. Where `test` takes a variable, or fails
        itself, it can't run, and the error says no number."""
        return f"SELECT count(*) FILTER ({test}), count(*) FROM {self.rows}" if self.rows else ""

    def value(self, node: ast.expr, text: str) -> Value:
        """The part `node`, whose SQL is `text`, with its type."""
        if _is_number(node):
            number = ast.literal_eval(node)
            made = number_value(text, number)
            return replace(made, type=WIDE_WHOLE) if is_wide(abs(number)) else made
        if isinstance(node, ast.Constant):
            return Value(text, NO_TYPE if node.value is None else "VARCHAR", given=True)
        column = isinstance(node, ast.Name) and self.expression.variable(node) is None
        name = node.id if isinstance(node, ast.Name) and column else None
        given = _is_plain(node) and not column
        return Value(text, self.type_said(node, text), given=given, name=name)

    def type_said(self, node: ast.expr, text: str) -> str:
        """The type DuckDB says the part `node` has, whose SQL is `text`."""
        if isinstance(node, ast.Compare | ast.BoolOp):
            return "BOOLEAN"
        if text not in self.types:
            assert self.type_of is not None
            parts = list(ast.walk(node))
            named = {self.expression.variable(part) for part in parts}
            read = {_lookup_name(part) for part in parts if _is_lookup(part)}
            used = [name for name in self.used if name in named]
            self.types[text] = self.type_of(
                Compiled(
                    text,
                    tuple(name for name in used if self.kinds[name] is VariableKind.SCALAR),
                    tuple(name for name in used if self.kinds[name] is VariableKind.LIST),
                    tuple(name for name in self.lookups if name in read),
                    tuple(self.raises),
                )
            )
        return self.types[text]

    def compared(self, one: Value, op: str, other: Value) -> str:
        return compared(one, op, other, self.not_told)

    def not_told(self, one: Value, other: Value) -> str:
        """The error for two values of which none can be said to come first."""
        return self.error(
            RaisedError(
                VALUE_NOT_TAKEN,
                f"{self.at}{_said(one)} and {_said(other)} differ only in digits that one of the "
                "two types has not, so none comes first",
                "Make them one type, and say how they are rounded: cast(x, 'decimal(38,6)').",
            )
        )

    def not_taken(self, function: str, value: Value, made: str) -> str:
        """The error for a value that is none of `made`, the one type of all `function` gives."""
        return self.error(
            RaisedError(
                VALUE_NOT_TAKEN,
                f"{self.at}{function} makes one type of its values, and {_said(value)} has a "
                f"number with more digits than {made if _has_no_names(made) else 'their one type'} "
                "keeps",
                _way_out(value, made),
            )
        )


class _Calculation:
    """A calculation of `+ - * /` and `-x`, from its outermost operator in to the columns, the
    numbers, the variables and the calls it is made of (its operands).

    DuckDB's own rules make each step's type and value, but for two: a division by zero gives an
    infinite number or NaN there, and so does a DOUBLE that overflows, while a whole number, a
    decimal or a date that does fails with the values in DuckDB's words. Here each is an error
    of toft's (`Compiled.raises`), and a null operand gives null whatever the others are. What
    was infinite or NaN before stays so: a DOUBLE that is one has overflowed only when all
    operands are none. `+` joins two lists there, and is refused.

    The tests stand round the whole calculation, not round each operator, as an overflow inside
    shows in the result: all but in a divisor, since a number divided by infinity is 0. So a
    calculation that is a divisor is an operand, tested by itself. Operands that are more than a
    name are worked out first, in a list of one that a lambda takes: the tests name each of them
    again, and SQL that repeated their text would double with each call round another."""

    def __init__(self, compiler: _Compiler) -> None:
        self.compiler = compiler
        self.operands: dict[str, None] = {}  # but the numbers, in the order written
        self.divisors: dict[str, None] = {}
        self.held: list[str] = []
        self.adds = False

    def sql(self, node: ast.BinOp | ast.UnaryOp) -> str:
        made = f"TRY({self.write(node)})"  # null, where DuckDB would fail
        whens = []
        if self.adds:
            joined = self.compiler.error(self.compiler.of_lists)
            whens.append(f"WHEN typeof({made}) LIKE '%]' THEN {joined}")
        if self.operands:
            empty = " OR ".join(f"{operand} IS NULL" for operand in self.operands)
            whens.append(f"WHEN {made} IS NULL AND ({empty}) THEN NULL")
        if self.divisors:
            zero = " OR ".join(f"{divisor} = 0" for divisor in self.divisors)
            whens.append(f"WHEN {zero} THEN {self.compiler.error(self.compiler.by_zero)}")
        finite = "".join(f" AND {_finite_sql(operand)}" for operand in self.operands)
        overflow = self.compiler.error(self.compiler.overflow)
        whens.append(f"WHEN {made} IS NULL OR (NOT {_finite_sql(made)}{finite}) THEN {overflow}")
        case = f"(CASE {' '.join(whens)} ELSE {made} END)"
        return self.compiler.holding(self.held, case)

    def write(self, node: ast.expr) -> str:
        if _is_number(node):
            return self.compiler.sql(node)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return f"(- {self.write(node.operand)})"  # the space: `--` begins a comment
        if isinstance(node, ast.BinOp):
            self.adds |= isinstance(node.op, ast.Add)
            left = self.write(node.left)
            over = isinstance(node.op, ast.Div)
            right = self.divisor(node.right) if over else self.write(node.right)
            return f"({left} {_ARITHMETIC[type(node.op)]} {right})"
        return self.operand(node)

    def divisor(self, node: ast.expr) -> str:
        if _is_number(node):  # and not 0, which the reader refuses
            return self.compiler.sql(node)
        text = self.operand(node)
        self.divisors.setdefault(text)
        return text

    def operand(self, node: ast.expr) -> str:
        text = self.compiler.sql(node)
        if not isinstance(node, ast.Name | ast.Constant):
            self.held.append(text)
            text = f"{self.compiler.held}.a{len(self.held) - 1}"
        self.operands.setdefault(text)
        return text


def _finite_sql(value: str) -> str:
    """Whether `value` is no infinity and no NaN: true for a type that has none, such as a date."""
    return f"coalesce(isfinite(TRY_CAST({value} AS DOUBLE)), true)"


_A_TEXT = "a text"


def _is_plain(node: ast.AST) -> bool:
    """Whether the SQL of `node` is a name or a literal, which may stand in it more than once."""
    return isinstance(node, ast.Name | ast.Constant) or _is_number(node) or _is_lookup(node)


def _where(text: Value) -> str:
    """Where a text is that an error speaks of: in its column, when it is one."""
    return f"in `{text.name}`" if text.name else "it was given"


def _said(value: Value) -> str:
    """A value as an error names it: by its column and its type, and never by what it is."""
    if value.type in TEXTS:
        return _A_TEXT
    return f"{f'`{value.name}`' if value.name else 'a value'} ({_type_words(value.type)})"


def _type_words(type_: str) -> str:
    """A type as an error names it: without the names inside a struct, which a person wrote."""
    return type_ if _has_no_names(type_) else type_.partition("(")[0]


def _has_no_names(type_: str) -> bool:
    return re.fullmatch(r"\w+(\(\d+,\d+\))?(\[\d*\])*", type_) is not None


def _way_out(value: Value, made: str) -> str:
    """The cast to write when `value` has more digits than `made` keeps."""
    if not is_number(made):
        return (
            "Make their numbers one type in SQL first, such as CAST(a AS DECIMAL(38,6)[]) for a "
            "list: each `cast` of an expression is of one number, cast(x, 'decimal(38,6)')."
        )
    if made in FLOATS or value.type in TEXTS:
        # a type that `cast` knows, and that DuckDB makes `made` or a wider one of
        known = {"FLOAT": "double", "UBIGINT": "decimal(38,0)", "HUGEINT": "decimal(38,0)"}
        to = known.get(made) or ("bigint" if made in WHOLE else made.lower())
        return (
            f"Write cast({value.name or 'x'}, '{to}') to have it rounded, or cast the others to a "
            "decimal, which keeps every digit: cast(y, 'decimal(38,6)')."
        )
    places = digits_of(value.digits)[1]
    return (
        f"A decimal has {DECIMAL_DIGITS} digits, and another value has more of them after the "
        f"point. Cast that one, which rounds it: cast(y, 'decimal({DECIMAL_DIGITS},{places})')."
    )


def _is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _unknown_column(name: str, columns: Collection[str]) -> ExpressionError:
    close = close_names(name, columns)
    if close:
        hint = f"Did you mean {', '.join(close)}?"
    elif columns:
        hint = f"The columns are {', '.join(sorted(columns))}."
    else:
        hint = "There are no columns to name here."
    return ExpressionError(f"{name!r} is not a column here", hint)


def _unknown_variable(name: str, kinds: Mapping[str, VariableKind]) -> ExpressionError:
    close = close_names(name, kinds)
    if close:
        hint = f"Did you mean {', '.join(':' + c for c in close)}?"
    elif kinds:
        hint = f"The variables are {', '.join(':' + k for k in sorted(kinds))}."
    else:
        hint = "There are no variables here: write the value itself."
    return ExpressionError(f"':{name}' is not a variable here", hint)
