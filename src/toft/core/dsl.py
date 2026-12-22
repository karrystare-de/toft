"""The expression language: conditions and calls over named columns and variables.

An expression is parsed with ``ast`` (``mode="eval"``), once each variable (``:name``) is
marked, and only these nodes are accepted: a literal (text, a number, ``None``, or a negative
number), a name (a column), a variable, a call to one of ``FUNCTIONS`` (positional arguments
only), a comparison (``== != < <= > >=``, one per pair of operands, and ``in`` / ``not in`` a
tuple or a list variable), and ``and``, ``or`` and ``not``. Nothing is evaluated: there is no
``eval``, no attribute access, no subscripts and no arithmetic. A valid expression compiles to
DuckDB SQL (``to_sql``); every call in it is written from ``FUNCTIONS``, never from the text a
person wrote. A variable's value is never in the SQL: a scalar is the DuckDB parameter
``$name``, and a list is a subquery over its Parquet file, whose path is ``$name``. ``parse``
reads the syntax only; column and variable names are matched to the caller's when the
expression compiles.
"""

from __future__ import annotations

import ast
import difflib
import io
import math
import re
import tokenize
import unicodedata
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql import ident, literal

# name -> (min args, max args); None means any number (at least min). By group, as the core
# README's "Expressions" lists them.
FUNCTIONS: dict[str, tuple[int, int | None]] = {
    # strings
    "trim": (1, 1),
    "upper": (1, 1),
    "lower": (1, 1),
    "lpad": (3, 3),
    "rpad": (3, 3),
    "replace": (3, 3),
    "regexp_extract": (2, 3),
    "regexp_replace": (3, 4),
    "split": (2, 2),
    "concat": (1, None),
    "length": (1, 1),
    "substr": (2, 3),
    "starts_with": (2, 2),
    "ends_with": (2, 2),
    "contains": (2, 2),
    "slice": (3, 3),
    # numbers
    "round": (1, 2),
    "floor": (1, 1),
    "ceil": (1, 1),
    "abs": (1, 1),
    "safe_divide": (2, 2),
    "power": (2, 2),
    "sqrt": (1, 1),
    "ln": (1, 1),
    "log10": (1, 1),
    "exp": (1, 1),
    # types and dates
    "cast": (2, 2),
    "parse_date": (2, 2),
    "parse_timestamp": (2, 2),
    "strftime": (2, 2),
    "date_trunc": (2, 2),
    "date_add": (3, 3),
    "date_diff": (3, 3),
    "extract": (2, 2),
    # conditions (with `in` and `not in`)
    "case": (2, None),
    "coalesce": (1, None),
    "nullif": (2, 2),
    "between": (3, 3),
    "is_null": (1, 1),
    # hashing
    "md5": (1, 1),
    "sha256": (1, 1),
    # JSON
    "json_get": (2, 2),
    "to_json": (1, 1),
    "parse_json": (1, 1),
    # lists (and `slice`)
    "list_contains": (2, 2),
    "list_distinct": (1, 1),
    "len": (1, 1),
}
CAST_TYPE = re.compile(
    r"^(varchar|integer|bigint|double|boolean|date|timestamp|decimal\((\d{1,2}),\s*(\d{1,2})\))$"
)
# the units date_trunc, date_diff and date_add take, and the parts extract takes too
UNITS = ("year", "quarter", "month", "week", "day", "hour", "minute", "second")
PARTS = (*UNITS, "dayofweek", "dayofyear", "epoch")
LIST_COLUMN = "v"  # the one column of a list variable's Parquet file
VARIABLE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
EXPRESSION_INVALID = "EXPRESSION_INVALID"
_OPS = {
    ast.Eq: "=", ast.NotEq: "<>", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
}  # fmt: skip
_SHAPE_HINT = (
    "An expression is a column name, a literal, a :variable, a call such as trim(name), or "
    "a comparison joined by and, or, not; the calls are " + ", ".join(FUNCTIONS) + "."
)
_VARIABLE_HINT = "A variable is : and a name of a-z, 0-9 and _ that starts with a letter: :since."
# what `:name` reads as once marked: a dunder, which a name a person writes is refused as
_MARK = re.compile(r"__var_([A-Za-z][A-Za-z0-9_]*)__")
# where an operand starts, so that a `:` there is a variable's, not Python's own
_OPERAND_AFTER = frozenset(
    {"(", "[", ",", "==", "!=", "<", "<=", ">", ">=", "in", "not", "and", "or"}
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
    variables) to its Parquet file's path as `$name`, whose one column is `v`."""

    sql: str
    scalars: tuple[str, ...] = ()
    lists: tuple[str, ...] = ()


class ExpressionError(HandlerError):
    """The expression is not in the language. The message is safe to show."""

    def __init__(self, message: str, hint: str) -> None:
        super().__init__(ErrorCategory.INVALID_INPUT, EXPRESSION_INVALID, message, hint)

    def __reduce__(self) -> tuple[type[ExpressionError], tuple[str, str | None]]:
        return (type(self), (self.message, self.hint))


def parse(expr: str) -> ast.expr:
    """The tree of `expr`, refused unless its syntax is the language's. Column and variable
    names are matched later (`to_sql`)."""
    node = _tree(expr)
    try:
        _accept(node)
    except RecursionError:
        raise _too_deep() from None
    return node


def to_sql(
    expr: str,
    columns: Collection[str],
    *,
    variables: Mapping[str, VariableKind | str] = {},
) -> Compiled:
    """`expr` as DuckDB SQL over `columns`, with `variables` (name -> kind, `scalar` or
    `list`) as parameters. Its values are never given here: they are bound when the SQL
    runs (`Compiled`)."""
    compiler = _Compiler(frozenset(columns), _kinds(variables))
    node = parse(expr)
    try:
        return compiler.compiled(node)
    except RecursionError:
        raise _too_deep() from None


# -- reading ----------------------------------------------------------------------------------


def _tree(expr: object) -> ast.expr:
    if not isinstance(expr, str) or not expr.strip():
        raise ExpressionError("the expression must be non-empty text", _SHAPE_HINT)
    # Python reads \r\n and \r as \n in source; so do the variables' marks, line by line
    text = expr.strip().replace("\r\n", "\n").replace("\r", "\n")
    try:
        return ast.parse(_marked(text), mode="eval").body
    except SyntaxError as exc:
        raise _not_valid(exc.msg) from None
    except RecursionError:
        raise _too_deep() from None


def _too_deep() -> ExpressionError:
    return ExpressionError(
        "the expression is nested too deeply to read",
        "Write it with fewer nested calls, brackets and nots.",
    )


def _not_valid(why: str) -> ExpressionError:
    return ExpressionError(
        f"the expression is not valid: {_shown(why)}",
        "Close every bracket and quote. " + _SHAPE_HINT,
    )


def _shown(text: str) -> str:
    """`text` with each marked variable written as the person wrote it (`:name`)."""
    return _MARK.sub(lambda m: ":" + m.group(1), text)


def _marked(expr: str) -> str:
    """`expr` with each variable (`:name` where an operand starts) as the name `__var_name__`,
    after refusing every name that is a dunder or that Unicode normalization would change:
    Python reads `ｔｒｉｍ` as `trim`, so a look-alike could name another column or call."""
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(expr).readline))
    except tokenize.TokenError as exc:
        raise _not_valid(str(exc.args[0])) from None
    except SyntaxError as exc:
        raise _not_valid(exc.msg) from None
    marks: list[tuple[tokenize.TokenInfo, tokenize.TokenInfo]] = []
    before: tokenize.TokenInfo | None = None
    for i, tok in enumerate(tokens):
        after = tokens[i + 1] if i + 1 < len(tokens) else None
        if _starts_variable(tok, before, after):
            assert after is not None  # _starts_variable saw it
            if not VARIABLE_NAME.fullmatch(after.string):
                raise ExpressionError(f"':{after.string}' is not a variable name", _VARIABLE_HINT)
            marks.append((tok, after))
        elif tok.type == tokenize.NAME and not (marks and marks[-1][1] is tok):
            _plain_name(tok.string)
        if tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT):
            before = tok
    lines = io.StringIO(expr).readlines()  # the lines tokenize read: split at \n only
    for colon, name in reversed(marks):  # from the end, so earlier columns stay put
        row, line = colon.start[0] - 1, lines[colon.start[0] - 1]
        lines[row] = line[: colon.start[1]] + f"__var_{name.string}__" + line[name.end[1] :]
    return "".join(lines)


def _starts_variable(
    tok: tokenize.TokenInfo, before: tokenize.TokenInfo | None, after: tokenize.TokenInfo | None
) -> bool:
    return (
        tok.type == tokenize.OP
        and tok.string == ":"
        and after is not None
        and after.type == tokenize.NAME
        and after.start == tok.end  # `:name`, nothing between
        and (before is None or before.string in _OPERAND_AFTER)
    )


def _plain_name(name: str) -> None:
    if unicodedata.normalize("NFKC", name) != name:
        raise ExpressionError(
            f"the name {name!r} is not allowed",
            "Write names in plain letters: Python reads a look-alike letter as another one "
            "(a fullwidth ｔｒｉｍ is trim), so it could name another column or call.",
        )
    if name.startswith("__") and name.endswith("__"):
        raise ExpressionError(
            f"the name {name!r} is not allowed", "Use a column name: " + _SHAPE_HINT
        )


# -- accepting --------------------------------------------------------------------------------


def _accept(node: ast.AST) -> None:
    if isinstance(node, ast.Constant):
        _accept_constant(node)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        if not (
            isinstance(node.operand, ast.Constant) and type(node.operand.value) in (int, float)
        ):
            raise ExpressionError("'-' is only allowed before a number", _SHAPE_HINT)
        _finite(node.operand.value)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        _accept(node.operand)
    elif isinstance(node, ast.BoolOp):
        for value in node.values:
            _accept(value)
    elif isinstance(node, ast.Compare):
        _accept_compare(node)
    elif isinstance(node, ast.Name):
        pass  # a column or a marked variable: `_marked` refused every other dunder
    elif isinstance(node, ast.Call):
        _accept_call(node)
    elif isinstance(node, ast.Tuple | ast.List):
        raise ExpressionError(
            f"a {type(node).__name__.lower()} is only allowed after in",
            "Write x in (1, 2) or x in :ids. " + _SHAPE_HINT,
        )
    else:
        raise ExpressionError(
            f"{type(node).__name__} is not allowed in the expression", _SHAPE_HINT
        )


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


def _accept_compare(node: ast.Compare) -> None:
    if len(node.ops) != 1 or type(node.ops[0]) not in (*_OPS, ast.In, ast.NotIn):
        raise ExpressionError(
            "only one comparison at a time is allowed in the expression",
            "Compare with == != < <= > >= or in, and join comparisons with and, or, not.",
        )
    _accept(node.left)
    right = node.comparators[0]
    if not isinstance(node.ops[0], ast.In | ast.NotIn):
        _accept(right)
    elif isinstance(right, ast.Tuple | ast.List):
        if not right.elts:
            raise ExpressionError("in () has nothing to match", "Write x in (1, 2).")
        for value in right.elts:
            _accept(value)
    elif not _variable(right):
        raise ExpressionError(
            "in takes a tuple or a list variable", "Write x in (1, 2) or x in :ids."
        )


def _variable(node: ast.AST) -> str | None:
    """The variable a marked name is, else None."""
    found = isinstance(node, ast.Name) and _MARK.fullmatch(node.id)
    return found.group(1) if found else None


def _accept_call(node: ast.Call) -> None:
    if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
        raise _unknown_function(node.func.id if isinstance(node.func, ast.Name) else None)
    name = node.func.id
    if node.keywords or any(isinstance(a, ast.Starred) for a in node.args):
        raise ExpressionError(
            f"{name}: positional arguments only", f"Write {name}(a, b), not {name}(x=a)."
        )
    low, high = FUNCTIONS[name]
    if len(node.args) < low or (high is not None and len(node.args) > high):
        count = f"{low}" if low == high else f"{low} to {high}" if high else f"at least {low}"
        raise ExpressionError(f"{name}: wrong number of arguments", f"{name} takes {count}.")
    refuse_other = _LITERAL_ARGS.get(name)
    if refuse_other is not None:
        refuse_other(node.args)
    for arg in node.args:
        _accept(arg)


def _unknown_function(name: str | None) -> ExpressionError:
    if name is None:
        return ExpressionError(
            "this call is not allowed in the expression",
            f"Call a function by its name. The functions are {', '.join(FUNCTIONS)}.",
        )
    close = difflib.get_close_matches(name.lower(), FUNCTIONS, n=3)
    hint = f"Did you mean {', '.join(close)}? " if close else ""
    return ExpressionError(
        f"{name!r} is not allowed in the expression",
        f"{hint}The functions are {', '.join(FUNCTIONS)}.",
    )


def _text_literal(node: ast.AST, choices: Sequence[str] = ()) -> str | None:
    """The text of a string literal (lower case when it must be one of `choices`), else
    None."""
    if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
        return None
    if not choices:
        return node.value
    return node.value.lower() if node.value.lower() in choices else None


def _need_text(name: str, index: int, what: str, example: str) -> Callable[[list[ast.expr]], None]:
    """What refuses argument `index` of `name`, when given, unless it is a text literal."""

    def refuse_other(args: list[ast.expr]) -> None:
        if len(args) > index and _text_literal(args[index]) is None:
            raise ExpressionError(f"{name}: the {what} must be a text literal", f"Write {example}.")

    return refuse_other


def _need_unit(name: str, index: int, choices: Sequence[str]) -> Callable[[list[ast.expr]], None]:
    """What refuses argument `index` of `name` unless it is one of `choices`, as text."""

    def refuse_other(args: list[ast.expr]) -> None:
        if _text_literal(args[index], choices) is None:
            raise ExpressionError(
                f"{name}: the unit must be a text literal it knows",
                f"Units: {', '.join(choices)}.",
            )

    return refuse_other


def _need_cast_type(args: list[ast.expr]) -> None:
    text = _text_literal(args[1])
    if text is None or not CAST_TYPE.match(text.lower()):
        raise ExpressionError(
            "cast: the type must be a literal such as 'decimal(12,2)'",
            "Types: varchar, integer, bigint, double, boolean, date, timestamp, decimal(p,s).",
        )


def _need_group(args: list[ast.expr]) -> None:
    if len(args) == 3:
        group = args[2]
        if not (isinstance(group, ast.Constant) and type(group.value) is int):
            raise ExpressionError(
                "regexp_extract: the group must be a whole number literal, 0 or more",
                "Write regexp_extract(code, '([A-Z]+)-', 1).",
            )


# the arguments that must be literals (a type, a format, a unit), each refused otherwise
_LITERAL_ARGS: dict[str, Callable[[list[ast.expr]], None]] = {
    "cast": _need_cast_type,
    "parse_date": _need_text("parse_date", 1, "format", "parse_date(col, '%Y%m%d')"),
    "parse_timestamp": _need_text("parse_timestamp", 1, "format", "parse_timestamp(col, '%Y%m%d')"),
    "strftime": _need_text("strftime", 1, "format", "strftime(col, '%Y-%m')"),
    "regexp_extract": _need_group,
    "regexp_replace": _need_text(
        "regexp_replace", 3, "options", "regexp_replace(col, 'a', 'b', 'g')"
    ),
    "date_trunc": _need_unit("date_trunc", 0, UNITS),
    "date_diff": _need_unit("date_diff", 0, UNITS),
    "date_add": _need_unit("date_add", 2, UNITS),
    "extract": _need_unit("extract", 0, PARTS),
}


# -- writing ----------------------------------------------------------------------------------


def _kinds(variables: Mapping[str, VariableKind | str]) -> dict[str, VariableKind]:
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


class _Compiler:
    """Writes one accepted tree as SQL, noting each variable it uses."""

    def __init__(self, columns: frozenset[str], kinds: Mapping[str, VariableKind]) -> None:
        self.columns, self.kinds = columns, kinds
        self.used: dict[str, None] = {}  # in the order first used: dicts keep it

    def compiled(self, node: ast.expr) -> Compiled:
        text = self.sql(node)
        scalars = tuple(n for n in self.used if self.kinds[n] is VariableKind.SCALAR)
        lists = tuple(n for n in self.used if self.kinds[n] is VariableKind.LIST)
        return Compiled(text, scalars, lists)

    def sql(self, node: ast.AST) -> str:
        if isinstance(node, ast.Constant):
            if node.value is None:
                return "NULL"
            if isinstance(node.value, str):
                return literal(node.value)
            return repr(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return "-" + repr(node.operand.value)
        if isinstance(node, ast.UnaryOp):  # not
            return f"(NOT {self.sql(node.operand)})"
        if isinstance(node, ast.BoolOp):
            glue = " AND " if isinstance(node.op, ast.And) else " OR "
            return "(" + glue.join(self.sql(v) for v in node.values) + ")"
        if isinstance(node, ast.Compare):
            return self.compare(node)
        if isinstance(node, ast.Name):
            return self.name(node)
        return self.call(node)

    def name(self, node: ast.Name) -> str:
        variable = _variable(node)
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
        return f"${variable}"

    def kind(self, variable: str) -> VariableKind:
        if variable not in self.kinds:
            raise _unknown_variable(variable, self.kinds)
        return self.kinds[variable]

    def compare(self, node: ast.Compare) -> str:
        op, other = node.ops[0], node.comparators[0]
        if isinstance(op, ast.In | ast.NotIn):
            word = "IN" if isinstance(op, ast.In) else "NOT IN"
            return f"({self.sql(node.left)} {word} {self.members(node.left, other)})"
        if isinstance(op, ast.Eq | ast.NotEq) and (_is_none(node.left) or _is_none(other)):
            # `= NULL` is never true in SQL: `x != None` would flag every row
            value = node.left if _is_none(other) else other
            test = "IS NULL" if isinstance(op, ast.Eq) else "IS NOT NULL"
            return f"({self.sql(value)} {test})"
        return f"({self.sql(node.left)} {_OPS[type(op)]} {self.sql(other)})"

    def members(self, left: ast.AST, right: ast.AST) -> str:
        """What `in` matches against: a tuple's values, or a list variable's Parquet file."""
        variable = _variable(right)
        if variable is None:
            return "(" + ", ".join(self.sql(v) for v in right.elts) + ")"
        if self.kind(variable) is VariableKind.SCALAR:
            raise ExpressionError(
                f"':{variable}' is one value, not a list",
                f"Compare with it instead: {_shown(ast.unparse(left))} == :{variable}.",
            )
        self.used.setdefault(variable)
        return f"(SELECT {ident(LIST_COLUMN)} FROM read_parquet(${variable}))"

    def call(self, node: ast.Call) -> str:
        name = node.func.id
        args = [self.sql(a) for a in node.args]
        write = _WRITTEN.get(name)
        return write(args, node.args) if write is not None else f"{name}({', '.join(args)})"


def _is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _case(args: list[str], _: list[ast.expr]) -> str:
    whens = " ".join(f"WHEN {c} THEN {v}" for c, v in zip(args[::2], args[1::2], strict=False))
    otherwise = f" ELSE {args[-1]}" if len(args) % 2 else ""
    return f"(CASE {whens}{otherwise} END)"


def _unit(name: str, index: int) -> Callable[[list[str], list[ast.expr]], str]:
    """`name` with its unit argument at `index` written from the list of units, never as
    the person wrote it."""

    def write(args: list[str], nodes: list[ast.expr]) -> str:
        unit = _text_literal(nodes[index], PARTS)
        assert unit is not None  # _LITERAL_ARGS refused any other
        out = [literal(unit) if i == index else a for i, a in enumerate(args)]
        sql_name = "date_part" if name == "extract" else name
        return f"{sql_name}({', '.join(out)})"

    return write


def _date_add(args: list[str], nodes: list[ast.expr]) -> str:
    unit = _text_literal(nodes[2], UNITS)
    assert unit is not None  # _LITERAL_ARGS refused any other
    return f"date_add({args[0]}, INTERVAL ({args[1]}) {unit.upper()})"


def _renamed(sql_name: str) -> Callable[[list[str], list[ast.expr]], str]:
    return lambda args, _: f"{sql_name}({', '.join(args)})"


# the calls whose SQL is not `name(args)`
_WRITTEN: dict[str, Callable[[list[str], list[ast.expr]], str]] = {
    "cast": lambda a, n: f"CAST({a[0]} AS {_text_literal(n[1]).upper()})",
    "parse_date": lambda a, _: f"CAST(strptime({a[0]}, {a[1]}) AS DATE)",
    "parse_timestamp": _renamed("strptime"),
    "split": _renamed("string_split"),
    "slice": _renamed("array_slice"),
    "json_get": _renamed("json_extract_string"),
    "parse_json": _renamed("json"),
    "safe_divide": lambda a, _: f"(CASE WHEN {a[1]} = 0 THEN NULL ELSE {a[0]} / {a[1]} END)",
    "case": _case,
    "between": lambda a, _: f"({a[0]} BETWEEN {a[1]} AND {a[2]})",
    "is_null": lambda a, _: f"({a[0]} IS NULL)",
    "date_trunc": _unit("date_trunc", 0),
    "date_diff": _unit("date_diff", 0),
    "extract": _unit("extract", 0),
    "date_add": _date_add,
}


def _unknown_column(name: str, columns: Collection[str]) -> ExpressionError:
    close = difflib.get_close_matches(name, columns, n=3)
    if close:
        hint = f"Did you mean {', '.join(close)}?"
    elif columns:
        hint = f"The columns are {', '.join(sorted(columns))}."
    else:
        hint = "There are no columns to name here."
    return ExpressionError(f"{name!r} is not a column here", hint)


def _unknown_variable(name: str, kinds: Mapping[str, VariableKind]) -> ExpressionError:
    close = difflib.get_close_matches(name, kinds, n=3)
    if close:
        hint = f"Did you mean {', '.join(':' + c for c in close)}?"
    elif kinds:
        hint = f"The variables are {', '.join(':' + k for k in sorted(kinds))}."
    else:
        hint = "There are no variables here: write the value itself."
    return ExpressionError(f"':{name}' is not a variable here", hint)
