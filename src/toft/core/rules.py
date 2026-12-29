"""Quality rules over any DuckDB view: read, validate, compile and evaluate.

Rule types: not_null, unique, accepted_values, range, relationship, freshness, sql and
expect (each compiles to a query returning the violating rows), plus row_count (min/max,
a count) and columns (expected names, or name -> type family; no SQL). Every rule has an
optional ``level`` of ``error`` (default) or ``warn`` and an optional ``name``.

Core imports no driver. ``compile_rule`` turns a rule into a ``Query``; ``evaluate`` runs
the queries on a connection its caller opens (DuckDB's satisfies ``Connection``) and
returns one ``Verdict`` per rule. Dataset's ``check`` and the pipeline's check step both
call it, so a rule gives the same SQL and the same verdict in both. Numbers of two types are
compared as they are, never rounded to one another's (``toft.core.sql.compared``).
"""

from __future__ import annotations

import json
import math
import re
import tomllib
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Protocol
from uuid import UUID

from toft.core import dsl
from toft.core.ages import parse_age
from toft.core.arrow import as_text
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.sql import (
    SANDBOX_ERROR,
    SQL_ERROR,
    SQL_TEXT_ERRORS,
    TEXTS,
    VALUE_NOT_TAKEN,
    Look,
    RaisedError,
    Statements,
    Value,
    among,
    calculation_hint,
    compared,
    ident,
    literal,
    loses_digits,
    number_value,
    single_select,
    sql_error,
    tables_read,
    the_same,
    without_literals,
)
from toft.core.sql_text import DUCKDB, sql_tokens, without_end

INVALID_RULES = "INVALID_RULES"
# DuckDB's errors (by class name) that a rule brings on itself: its SQL, what the sandbox
# refuses, a value its casts or bounds don't fit. Any other (an interrupt, no memory left, a
# file that can't be read) says nothing of the rule
_RULE_ERRORS = SQL_TEXT_ERRORS | {
    SANDBOX_ERROR,
    "ConversionException",
    "InvalidInputException",
    "InvalidTypeException",
    "NotImplementedException",
    "OutOfRangeException",
    "TypeMismatchException",
}
MESSAGE_CHARS = 300
DATA = "data"  # the view a `sql` rule reads
# what a rule holds of the data (values, bounds, an expression, SQL), and its name, which may:
# a params field of rules keeps how many in run history, never the values (`bound_keys`), and
# no message repeats the name (`_who`)
BOUND_KEYS = ("name", "values", "min", "max", "expr", "sql")


class RuleType(StrEnum):
    NOT_NULL = "not_null"
    UNIQUE = "unique"
    ACCEPTED_VALUES = "accepted_values"
    RANGE = "range"
    RELATIONSHIP = "relationship"
    FRESHNESS = "freshness"
    SQL = "sql"
    ROW_COUNT = "row_count"
    COLUMNS = "columns"
    EXPECT = "expect"


class RuleLevel(StrEnum):
    """What a failed rule does: `error` fails the call, `warn` only warns."""

    ERROR = "error"
    WARN = "warn"


class QueryKind(StrEnum):
    """What `evaluate` does with a rule's `Query`."""

    ROWS = "rows"  # the SQL selects the violating rows
    COUNT = "count"  # the SQL counts the rows; evaluate compares the count
    SCHEMA = "schema"  # no SQL: evaluate compares the view's columns with the rule's


# each type's (required, optional) fields, besides `type` and `COMMON_FIELDS`
RULES: dict[RuleType, tuple[set[str], set[str]]] = {
    RuleType.NOT_NULL: ({"column"}, set()),
    RuleType.UNIQUE: ({"columns"}, set()),
    RuleType.ACCEPTED_VALUES: ({"column", "values"}, set()),
    RuleType.RANGE: ({"column"}, {"min", "max"}),
    RuleType.RELATIONSHIP: ({"column", "to", "to_column"}, set()),
    RuleType.FRESHNESS: ({"column", "max_age"}, set()),
    RuleType.SQL: ({"sql"}, set()),
    RuleType.ROW_COUNT: (set(), {"min", "max"}),
    RuleType.COLUMNS: ({"expect"}, set()),
    RuleType.EXPECT: ({"expr"}, set()),
}
COMMON_FIELDS = {"name", "level"}


class Family(StrEnum):
    """A column type's family, as a `columns` rule's `expect` names it (`id = 'integer'`)."""

    BOOLEAN = "boolean"
    INTEGER = "integer"
    DECIMAL = "decimal"
    FLOAT = "float"
    STRING = "string"
    DATE = "date"
    TIMESTAMP = "timestamp"
    BINARY = "binary"


_FAMILY_PREFIXES = (
    ("bool", Family.BOOLEAN),
    ("interval", None),  # and not the integer it begins like
    ("int", Family.INTEGER),
    ("uint", Family.INTEGER),
    ("ubigint", Family.INTEGER),
    ("usmallint", Family.INTEGER),
    ("utinyint", Family.INTEGER),
    ("hugeint", Family.INTEGER),
    ("uhugeint", Family.INTEGER),
    ("bigint", Family.INTEGER),
    ("smallint", Family.INTEGER),
    ("tinyint", Family.INTEGER),
    ("decimal", Family.DECIMAL),
    ("numeric", Family.DECIMAL),
    ("number", Family.DECIMAL),
    ("float", Family.FLOAT),
    ("double", Family.FLOAT),
    ("real", Family.FLOAT),
    ("halffloat", Family.FLOAT),
    ("string", Family.STRING),
    ("large_string", Family.STRING),
    ("utf8", "string"),
    ("varchar", Family.STRING),
    ("char", Family.STRING),
    ("text", Family.STRING),
    ("date", Family.DATE),
    ("timestamp", Family.TIMESTAMP),
    ("binary", Family.BINARY),
    ("large_binary", Family.BINARY),
    ("bytea", Family.BINARY),
)
_RULE_HINTS = {
    RuleType.SQL: "A sql rule reads the table as `data` and selects the rows that break the rule.",
    RuleType.EXPECT: "An expect rule is a condition each row must meet, such as amount >= 0.",
}
_NOT_FOUND = re.compile(r'column "([^"]+)"', re.IGNORECASE)
# ends the hint of an error that keeps the database's words
SEE_MESSAGE = "The message says what the database could not read."
_UNIT_HINT = "Ages look like 7d, 12h, 30m or 90s (at most 5 digits: write 604800s as 7d)."


def family(type_name: Any) -> Family | None:
    """A column type's family (`DECIMAL(12,2)` is decimal), None when it has none, as a list
    (`BIGINT[]`) and an interval have."""
    t = str(type_name or "").lower()
    if t.endswith("]"):
        return None
    for prefix, fam in _FAMILY_PREFIXES:
        if t.startswith(prefix):
            return fam
    return None


# -- reading and validating ---------------------------------------------------------------


def parse_rules_toml(text: str, *, source: str) -> list[dict[str, Any]]:
    """The `[[rules]]` tables of a TOML text. `source` is a display name for messages (a
    file name the caller chose, never a host path). TOML dates and times become ISO text,
    so the result is JSON-safe and DuckDB casts the `?` text where it needs a date."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        where = re.search(r"\(at (line \d+(?:, column \d+)?)\)", str(exc))
        what = re.sub(r"\s*\(at line.*\)$", "", str(exc).splitlines()[0] if str(exc) else "")
        raise _invalid(
            f"{source}: not valid TOML" + (f" at {where.group(1)}" if where else "") + f": {what}",
            "Write each rule as a [[rules]] table with `key = value` lines, and quote text.",
        ) from None
    rules = data.get("rules", [])
    if not isinstance(rules, list):
        raise _invalid(
            f"{source}: `rules` must be a list of [[rules]] tables",
            "Start each rule with a [[rules]] line, not [rules].",
        )
    return json_safe(rules)


def load_rules(rules: object, *, stored: bool = False) -> list[dict[str, Any]]:
    """Validate `rules` (a non-empty list of rule tables) and return plain dicts with
    `level` filled in. No I/O. Every refusal is INVALID_RULES with a hint, naming the rule,
    but a bad `expect` expression's, which is EXPRESSION_INVALID (the allowed functions in
    its hint). `stored`: they were let through before, and mean what they meant
    (`dsl.parse`)."""
    if not isinstance(rules, list) or not rules or not all(isinstance(r, Mapping) for r in rules):
        raise _invalid(
            "rules must be a non-empty list of rule tables",
            "Give a list such as [{'type': 'not_null', 'column': 'id'}], or [[rules]] "
            "tables in a TOML file.",
        )
    valid = []
    for n, rule in enumerate(rules, 1):
        _validate_rule(n, rule, stored)
        valid.append({**rule, "level": str(RuleLevel(rule.get("level", RuleLevel.ERROR)))})
    return valid


def constant_rules(rules: Sequence[Mapping[str, Any]]) -> list[tuple[int, tuple[str, ...]]]:
    """The `expect` rules, of those `load_rules` let through, that hold a condition which names no
    column, and so is the same for each row: each one's place (from 1), and the texts in such
    conditions. Mostly one is a column's name in quotes. `load_rules` takes them: it knows no
    columns to name in a hint, and a stored contract keeps its own."""
    found = []
    for n, rule in enumerate(rules, 1):
        if rule["type"] == RuleType.EXPECT:
            expression = dsl.parse(rule["expr"], stored=True)
            constant = expression.constant_conditions(whole=True)
            if constant:
                found.append((n, tuple(dict.fromkeys(t for one in constant for t in one.texts))))
    return found


def refuse_not_finite(rules: Sequence[Mapping[str, Any]]) -> None:
    """INVALID_RULES for the first of `rules`, new ones that are to be kept, whose accepted values
    hold NaN or an infinity as a number: JSON has none, so no job could be given such a rule. Not in
    `load_rules`: one that was kept before, or that is used at once, means what it says."""
    for n, rule in enumerate(rules, 1):
        if any(isinstance(v, float) and not math.isfinite(v) for v in rule.get("values", ())):
            raise _invalid(
                f"{_who(n, rule)}: values holds one that is not a finite number",
                "Write it as a text: values = [1, 2, 'NaN', 'Infinity', '-Infinity'].",
            )


def _validate_rule(n: int, rule: Mapping[str, Any], stored: bool) -> None:
    kind = rule.get("type")
    if not isinstance(kind, str) or kind not in RULES:
        # the type given is not repeated: only the close type names are
        raise _invalid(
            f"rule {n}: its type is not a rule type",
            " ".join(
                part
                for part in (did_you_mean(str(kind), RULES), f"The types are {', '.join(RULES)}.")
                if part
            ),
        )
    kind = RuleType(kind)
    who = _who(n, rule)
    required, optional = RULES[kind]
    allowed = required | optional | COMMON_FIELDS
    unknown = sorted(set(rule) - allowed - {"type"}, key=str)
    if unknown:
        tips = [did_you_mean(str(f), allowed) for f in unknown]
        raise _invalid(
            f"{who} has no field {', '.join(repr(f) for f in unknown)}",
            " ".join(t for t in tips if t) or f"A {kind} rule takes {', '.join(sorted(allowed))}.",
        )
    missing = sorted(required - set(rule))
    if missing:
        raise _invalid(
            f"{who} needs {', '.join(missing)}",
            f"A {kind} rule takes {', '.join(sorted(required | optional))}.",
        )
    if kind in (RuleType.RANGE, RuleType.ROW_COUNT) and not ({"min", "max"} & set(rule)):
        raise _invalid(f"{who} needs min or max", "Give min, max, or both.")
    if "name" in rule and not (isinstance(rule["name"], str) and rule["name"]):
        raise _invalid(f"{who}: name must be text", "Give the rule a short name, or leave it out.")
    if rule.get("level", RuleLevel.ERROR) not in tuple(RuleLevel):
        raise _invalid(
            f"{who}: level must be error or warn",
            "Use level = 'warn' for a rule "
            "that reports without failing, or leave level out for error.",
        )
    if kind is RuleType.EXPECT:
        _validate_expect(who, rule, stored)
    else:
        _VALIDATE_FIELDS[kind](who, rule)


def _text(who: str, rule: Mapping[str, Any], *fields: str) -> None:
    for field in fields:
        if not (isinstance(rule[field], str) and rule[field]):
            raise _invalid(f"{who}: {field} must be text", f"Write {field} = 'name' in quotes.")


def _validate_column(who: str, rule: Mapping[str, Any]) -> None:
    _text(who, rule, "column")


def _validate_unique(who: str, rule: Mapping[str, Any]) -> None:
    cols = rule["columns"]
    if not (isinstance(cols, list) and cols and all(isinstance(c, str) and c for c in cols)):
        raise _invalid(
            f"{who}: columns must be a non-empty list of names", "Write columns = ['id', 'date']."
        )


def _validate_accepted(who: str, rule: Mapping[str, Any]) -> None:
    _text(who, rule, "column")
    values = rule["values"]
    ok = isinstance(values, list) and values
    if not ok or not all(isinstance(v, str | int | float) for v in values):
        raise _invalid(
            f"{who}: values must be a non-empty list of text or numbers",
            "Write values = ['open', 'paid']; null is not an accepted value.",
        )


def _validate_range(who: str, rule: Mapping[str, Any]) -> None:
    _text(who, rule, "column")
    for bound in ("min", "max"):
        if bound in rule and (
            isinstance(rule[bound], bool) or not isinstance(rule[bound], str | int | float)
        ):
            raise _invalid(
                f"{who}: {bound} must be a number or text",
                "Use a number, or an ISO date such as '2024-01-31'.",
            )
        if isinstance(rule.get(bound), float) and not math.isfinite(rule[bound]):
            raise _invalid(  # NaN compares false with every row; an infinite bound tests none
                f"{who}: {bound} is not a finite number",
                f"Give {bound} a finite number, or leave it out for no bound on that side.",
            )


def _validate_relationship(who: str, rule: Mapping[str, Any]) -> None:
    _text(who, rule, "column", "to", "to_column")
    if "@" in rule["to"]:
        raise _invalid(
            f"{who}: to {rule['to']!r} names a version",
            "A relationship checks the other table's current version: write alias.table "
            "without @N.",
        )


def _validate_freshness(who: str, rule: Mapping[str, Any]) -> None:
    _text(who, rule, "column")
    if not isinstance(rule["max_age"], str):
        raise _invalid(f"{who}: max_age must be text", _UNIT_HINT)
    try:
        parse_age(rule["max_age"], "max_age")
    except HandlerError as exc:
        raise _invalid(f"{who}: max_age is not an age", _UNIT_HINT) from exc


def _validate_sql(who: str, rule: Mapping[str, Any]) -> None:
    _text(who, rule, "sql")


def _validate_row_count(who: str, rule: Mapping[str, Any]) -> None:
    for bound in ("min", "max"):
        if bound in rule and (
            isinstance(rule[bound], bool) or not isinstance(rule[bound], int) or rule[bound] < 0
        ):
            raise _invalid(
                f"{who}: {bound} must be a whole number, 0 or more", f"Write {bound} = 1000."
            )


def _validate_columns(who: str, rule: Mapping[str, Any]) -> None:
    expect = rule["expect"]
    if isinstance(expect, list):
        ok = bool(expect) and all(isinstance(x, str) for x in expect)
    elif isinstance(expect, Mapping):
        ok = bool(expect) and all(
            isinstance(k, str) and isinstance(v, str) and v in Family for k, v in expect.items()
        )
    else:
        ok = False
    if not ok:
        raise _invalid(
            f"{who}: expect must be a non-empty list of names or a mapping of name -> type family",
            f"The families are {', '.join(sorted(Family))}. Write expect = ['id', 'name'] "
            "or expect = { id = 'integer' }.",
        )


def _validate_expect(who: str, rule: Mapping[str, Any], stored: bool) -> None:
    _text(who, rule, "expr")
    try:  # syntax only: column names are matched to the table's when the rule compiles
        variables = dsl.parse(rule["expr"], stored=stored).variables
    except dsl.ExpressionError as exc:
        raise dsl.ExpressionError(f"{who}: {exc.message}", exc.hint or "") from None
    if variables:
        raise dsl.ExpressionError(
            f"{who}: a rule has no variables ({', '.join(':' + v for v in variables)})",
            "A rule has no variables: write the value itself, such as amount > 0.",
        )


_VALIDATE_FIELDS = {
    RuleType.NOT_NULL: _validate_column,
    RuleType.UNIQUE: _validate_unique,
    RuleType.ACCEPTED_VALUES: _validate_accepted,
    RuleType.RANGE: _validate_range,
    RuleType.RELATIONSHIP: _validate_relationship,
    RuleType.FRESHNESS: _validate_freshness,
    RuleType.SQL: _validate_sql,
    RuleType.ROW_COUNT: _validate_row_count,
    RuleType.COLUMNS: _validate_columns,
}


# -- compiling ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Query:
    """What a rule needs run: SQL text, its bound values, what to do with it, and the errors the
    SQL may raise itself."""

    sql: str
    binds: tuple[Any, ...]
    kind: QueryKind
    raises: tuple[RaisedError, ...] = ()


# The DuckDB type of an SQL expression over the rows of a view, whose name is quoted
type TypeIn = Callable[[str, str], str]


def compile_rule(
    rule: Mapping[str, Any],
    now: datetime,
    *,
    view: str,
    columns: Mapping[str, str],
    views: Mapping[str, str] = {},
    type_of: TypeIn | None = None,
) -> Query:
    """The query for one validated rule over `view` (a view name, quoted here). `columns`
    is the view's name -> type, the names an `expect` rule may use; `views` maps a
    `relationship` rule's `to` to the name of the view that holds that table. DuckDB rounds one of
    two numbers to the other's type before it compares them: `type_of`, which `evaluate` gives, says
    those types, and then the numbers are compared as they are."""
    others = {to: _ident(name) for to, name in views.items()}
    return _compiled(rule, now, _ident(view), columns, others, type_of)


def _compiled(
    rule: Mapping[str, Any],
    now: datetime,
    src: str,
    columns: Mapping[str, str],
    others: Mapping[str, str],
    type_of: TypeIn | None,
    *,
    written: bool = False,
) -> Query:
    """`compile_rule`, of the rows that the SQL `src` names. `written`: the values are in the text,
    as DuckDB reads them back to what it is given in their place, and none is bound."""
    kind = RuleType(rule["type"])

    def bound(place: int, value: Any) -> Value:
        return _bound(place, value, written=written)

    def query_of(sql: str, *binds: Any) -> Query:
        return _rows(sql, *(() if written else binds))

    def column() -> Value:
        """The rule's own, with its type: "" when nothing says it."""
        name = _ident(rule["column"])
        known = columns.get(rule["column"], "")
        return Value(name, type_of(name, src) if type_of and not known else known)

    if kind is RuleType.NOT_NULL:
        return _rows(f"SELECT * FROM {src} WHERE {_ident(rule['column'])} IS NULL")
    if kind is RuleType.UNIQUE:
        keys = [_ident(c) for c in rule["columns"]]
        present = " AND ".join(f"{k} IS NOT NULL" for k in keys)
        return _rows(
            f"SELECT {', '.join(keys)}, count(*) AS duplicates FROM {src} WHERE ({present}) "
            f"GROUP BY {', '.join(keys)} HAVING count(*) > 1"
        )
    if kind is RuleType.ACCEPTED_VALUES:
        one, binds = column(), tuple(rule["values"])
        values = [bound(n, value) for n, value in enumerate(binds, 1)]
        if type_of is None or not loses_digits([one, *values]):
            test = f"{one.sql} NOT IN ({', '.join(v.sql if written else '?' for v in values)})"
        else:
            test = f"NOT ({among(one, values, _not_told)})"
        return query_of(f"SELECT * FROM {src} WHERE {test}", *binds)
    if kind is RuleType.RANGE:
        one, ops = column(), {"min": "<", "max": ">"}
        binds = tuple(rule[bound] for bound in ops if bound in rule)
        sides = zip([op for bound, op in ops.items() if bound in rule], binds, strict=True)
        values = [(op, bound(n, value)) for n, (op, value) in enumerate(sides, 1)]
        exact = type_of is not None and any(loses_digits([one, value]) for _, value in values)
        tests = [
            compared(one, op, value, _not_told)
            if exact
            else f"{one.sql} {op} {value.sql if written else '?'}"
            for op, value in values
        ]
        query = query_of(f"SELECT * FROM {src} WHERE {' OR '.join(tests)}", *binds)
        return replace(query, raises=(_BOUND_NOT_TOLD,) if exact else ())
    if kind is RuleType.RELATIONSHIP:
        return _rows(_relationship_sql(rule, src, others, column(), type_of))
    if kind is RuleType.FRESHNESS:
        cutoff = (now - parse_age(rule["max_age"], "max_age")).isoformat()
        newest = f"max({_ident(rule['column'])})"
        return query_of(
            f"SELECT {newest} AS newest FROM {src} HAVING {newest} IS NULL "
            f"OR {newest}::TIMESTAMPTZ < {_literal(cutoff) if written else '?'}::TIMESTAMPTZ",
            cutoff,
        )
    if kind is RuleType.SQL:
        return _rows(without_end(rule["sql"], DUCKDB))
    if kind is RuleType.EXPECT:
        asked = None if type_of is None else lambda part: type_of(part.sql, src)
        test = _condition(rule, columns, asked, src)
        query = _rows(f"SELECT * FROM {src} WHERE NOT COALESCE({test.sql}, false)")
        return replace(query, raises=test.raises)
    if kind is RuleType.ROW_COUNT:
        return Query(f"SELECT count(*) FROM {src}", (), QueryKind.COUNT)
    return Query("", (), QueryKind.SCHEMA)  # columns


def _condition(
    rule: Mapping[str, Any],
    columns: Collection[str],
    type_of: dsl.TypeOf | None = None,
    rows: str = "",
) -> dsl.Compiled:
    """An `expect` rule's: `load_rules` let it through, and a rule has no variables to bind."""
    return dsl.to_sql(dsl.parse(rule["expr"], stored=True), columns, type_of=type_of, rows=rows)


_BOUND_NOT_TOLD = RaisedError(
    VALUE_NOT_TAKEN,
    "a bound is a text, and differs from a number only in digits that the column's type has not",
    "Write the bound as a number: max = 1.25.",
)


def _not_told(one: Value, other: Value) -> str:
    """The error of a bound of which `compared` can't say on which side of a number it is."""
    return _BOUND_NOT_TOLD.sql


def _bound(place: int, value: Any, *, written: bool = False) -> Value:
    """The `place`th of a query's bound values, from 1; `written`: in the text, in place of it."""
    mark = _literal(value) if written else f"${place}"
    if isinstance(value, bool):
        return Value(mark, "BOOLEAN")
    if isinstance(value, int):
        return number_value(mark, value)
    return Value(mark, "DOUBLE" if isinstance(value, float) else "VARCHAR", given=True)


def _literal(value: Any) -> str:
    """A rule's value as SQL, which DuckDB reads as the very value and type that it binds."""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float) and not math.isfinite(value):
        return f"'{value}'::DOUBLE"
    if isinstance(value, float):  # without an exponent it is a DECIMAL, which compares otherwise
        text = repr(value)
        return text if "e" in text else f"{text}e0"
    if isinstance(value, int):
        return str(value)
    if "\r" in value:  # a text box makes another line end of it, and so another value
        return "E" + literal(value.replace("\\", "\\\\").replace("\r", "\\r"))
    return literal(value)


def _rows(sql: str, *binds: Any) -> Query:
    return Query(sql, binds, QueryKind.ROWS)


def _relationship_sql(
    rule: Mapping[str, Any],
    src: str,
    others: Mapping[str, str],
    one: Value,
    type_of: TypeIn | None,
) -> str:
    target = rule["to"]
    if target not in others:
        raise _invalid(
            f"relationship target {target!r} has no table to read",
            did_you_mean(target, others) or "Name a table the check can read, as alias.table.",
        )
    rows, other = others[target], _ident(rule["to_column"])
    known = f"SELECT {other} FROM {rows} WHERE {other} IS NOT NULL"
    if type_of is not None:
        there = Value(other, type_of(other, rows))
        # a text and a number DuckDB refuses to match so
        if TEXTS.isdisjoint((one.type, there.type)) and loses_digits([one, there]):
            same = the_same(other, there.type, one.type)
            known = (
                f"SELECT known FROM (SELECT {same} AS known FROM {rows}) WHERE known IS NOT NULL"
            )
    return f"SELECT * FROM {src} WHERE {one.sql} IS NOT NULL AND {one.sql} NOT IN ({known})"


# -- evaluating ---------------------------------------------------------------------------


class Connection(Statements, Protocol):
    """What `evaluate` needs of a connection (what `single_select` does): a DuckDB connection
    has it."""


@dataclass(frozen=True)
class Verdict:
    """One rule's result: its label (`rule`: its name, else `<n>:<type>`), whether it
    passed, how many rows broke it and up to `sample` of them."""

    rule: str
    type: str
    name: str | None
    level: RuleLevel
    passed: bool
    violations: int
    sample: list[dict[str, Any]]
    # for a rule a violation count cannot describe: numbers, or that it could not run
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["level"] = str(self.level)
        if data["detail"] is None:  # the shape of every other verdict stays as it was
            del data["detail"]
        return data


# `Verdict.to_dict`'s columns and their types, as a table of verdicts declares them; `sample`
# holds rows, which make no column
VERDICT_COLUMNS: Mapping[str, type] = MappingProxyType(
    {
        "rule": str, "type": str, "name": str, "level": str, "passed": bool,
        "violations": int, "detail": str,
    }
)  # fmt: skip


def label(place: int, rule: Mapping[str, Any]) -> str:
    """A verdict's `rule`: the rule's name, else its place (from 1) and type, `2:unique`."""
    return rule.get("name") or f"{place}:{rule['type']}"


# -- verdicts in words -------------------------------------------------------------------------

_SHOWN = 5  # the failed rules a message names; the report's verdicts hold them all


def failed_rules(verdicts: Sequence[Verdict]) -> list[Verdict]:
    """The error-level rules that failed: a check fails on them."""
    return [v for v in verdicts if v.level is RuleLevel.ERROR and not v.passed]


def warned_rules(verdicts: Sequence[Verdict]) -> list[Verdict]:
    """The warn-level rules that failed: a warning each."""
    return [v for v in verdicts if v.level is RuleLevel.WARN and not v.passed]


def rule_places(verdicts: Sequence[Verdict], picked: Sequence[Verdict]) -> str:
    """`picked` of a call's `verdicts` (the first few), as a message names them: by place and
    kind, with a count (`rule 2 (unique): 3 violations`). Run history keeps messages, and a
    rule's name, bound or list may hold a value, so none is repeated."""
    places = {id(v): n for n, v in enumerate(verdicts, 1)}
    shown = [f"rule {places[id(v)]} ({v.type}): {_count(v)}" for v in picked[:_SHOWN]]
    return _few(shown, len(picked))


def _count(verdict: Verdict) -> str:
    """How far off a verdict is, in counts, or that the rule cannot run: a row_count rule's
    `detail` is `<n> rows, <its bound>`, and the bound is the rule's."""
    if verdict.detail is not None:
        return verdict.detail.partition(",")[0]
    return f"{verdict.violations} violation{'s' * (verdict.violations != 1)}"


def _few(shown: Sequence[str], count: int) -> str:
    """The first of `count` things, and how many more there are."""
    more = count - len(shown)
    return "; ".join(shown) + (f"; and {more} more" if more > 0 else "")


class RuleNotRun(HandlerError):
    """A rule `evaluate` could not run. The message names it (`_who`), and may repeat its SQL
    or expression in the database's words. A caller that must keep nothing of the rule's own (a
    stored contract's: a bound or its SQL may hold a value) names it by its `place`
    (from 1) and its type, and says `safe`, "" when all there is to say repeats the rule, and
    `safe_hint`. `rule_is_wrong`: False when its query was cut short, by no fault of the rule."""

    def __init__(
        self, exc: HandlerError, place: int, rule: Mapping[str, Any], *, rule_is_wrong: bool = True
    ) -> None:
        super().__init__(exc.category, exc.code, f"{_who(place, rule)}: {exc.message}", exc.hint)
        self.place, self.rule, self.rule_is_wrong = place, rule, rule_is_wrong
        self.safe = "" if exc.code in (INVALID_RULES, dsl.EXPRESSION_INVALID) else exc.message
        self.safe_hint = (exc.hint or "").removesuffix(SEE_MESSAGE).rstrip()

    def __reduce__(self) -> tuple[type[HandlerError], tuple[ErrorCategory, str, str, str | None]]:
        return (HandlerError, (self.category, self.code, self.message, self.hint))


def evaluate(
    con: Connection,
    view: str,
    rules: Sequence[Mapping[str, Any]],
    now: datetime,
    *,
    sample: int,
    views: Mapping[str, str] = {},
    unable: Callable[[RuleNotRun], Verdict] | None = None,
) -> list[Verdict]:
    """Run `rules` over `view` on `con`; one verdict per rule. Up to `sample` violating
    rows come back per rule (0: none, but the count is still made). A rule that can't run is a
    RuleNotRun, or what `unable` makes of it. A `sql` rule leaves a temp view `data` on `con`
    (when `view` is not `data`), so give each call its own connection."""
    columns = _describe(con, view)
    type_of = _types(con)
    verdicts = []
    for n, rule in enumerate(rules, 1):
        raises: tuple[RaisedError, ...] = ()
        try:
            _ready(con, view, rule)
            query = compile_rule(
                rule, now, view=view, columns=columns, views=views, type_of=type_of
            )
            raises = query.raises
            failed, count, rows, detail = _run(con, rule, query, sample, columns)
        except (AttributeError, TypeError):  # the caller's bug, not the rule's: let it show
            raise
        except Exception as exc:  # the driver's boundary: core cannot name its classes
            not_run = _not_run(con, exc, n, rule, columns, raises)
        else:
            verdicts.append(verdict(n, rule, not failed, count, rows, detail))
            continue
        if unable is None:
            raise not_run
        verdicts.append(unable(not_run))
    return verdicts


def _types(con: Connection) -> TypeIn:
    def type_of(sql: str, rows: str) -> str:
        return str(con.execute(f"DESCRIBE SELECT {sql} AS part FROM {rows}").fetchall()[0][1])

    return type_of


def _not_run(
    con: Connection,
    exc: Exception,
    place: int,
    rule: Mapping[str, Any],
    columns: Mapping[str, str],
    raises: Iterable[RaisedError] = (),
) -> RuleNotRun:
    """Why the rule could not run: toft's refusal, or the driver's error in words safe to keep."""
    if isinstance(exc, HandlerError):
        return RuleNotRun(exc, place, rule)
    safe = _driver_error(exc, rule, columns, raises, lambda sql: con.execute(sql).fetchall())
    return RuleNotRun(safe, place, rule, rule_is_wrong=type(exc).__name__ in _RULE_ERRORS)


def statement(
    con: Connection,
    place: int,
    rule: Mapping[str, Any],
    now: datetime,
    *,
    rows: str,
    others: Mapping[str, str],
    views: Mapping[str, str],
) -> str | None:
    """The SELECT whose rows `evaluate` counts for the rule at `place`, as a person can read it and
    run it: its values are in its text, and it names the table (`rows`), and a relationship's other
    one (`others`, by the rule's `to`), as they are in SQL. A `sql` rule stands in it whole, over a
    WITH for `data` and for each of `views` (by the name a check has for it) that it reads. None
    for a rule about the table as a whole, which no row breaks. DuckDB has read it on `con`, which
    should have no view that the person's own connection has not: RuleNotRun when it can't."""
    if rule["type"] in (RuleType.ROW_COUNT, RuleType.COLUMNS):
        return None
    columns: dict[str, str] = {}
    try:
        described = con.execute(f"DESCRIBE SELECT * FROM {rows}").fetchall()
        columns |= {row[0]: row[1] for row in described}
        sql = _compiled(rule, now, rows, columns, others, _types(con), written=True).sql
        if rule["type"] == RuleType.SQL:
            sql = _over(con, sql, {DATA: f"SELECT * FROM {rows}"} | dict(views))
        sql = _as_typed(sql)
        con.execute(f"DESCRIBE {sql}")
    except (AttributeError, TypeError):  # the caller's bug, not the rule's: let it show
        raise
    except Exception as exc:  # the driver's boundary: core cannot name its classes
        raise _not_run(con, exc, place, rule, columns) from None
    return sql


def _over(con: Connection, sql: str, views: Mapping[str, str]) -> str:
    """A rule's own SELECT, in brackets as `_run` reads it, over a WITH for each of `views` that it
    names. A name of a check's own that a WITH can't have (`main.data`) DuckDB finds nowhere. A rule
    that names `data` twice has DuckDB hold it whole, also with NOT MATERIALIZED (DuckDB 2.0): it
    spills what is over its limit, and to write the table's name into the rule could change it."""
    single_select(con, sql, code=INVALID_RULES)
    read = {name.casefold() for schema, name in tables_read(con, sql) if not schema}
    named = [f"{name} AS ({of})" for name, of in views.items() if name in read]
    return (f"WITH {', '.join(named)}\n" if named else "") + f"SELECT * FROM (\n{sql}\n)"


def _as_typed(sql: str) -> str:
    """`sql` with the line ends that a text box keeps. Inside a text or a name they are a part of
    it, and it would find other rows: that one is refused."""
    if "\r" not in sql:
        return sql
    for token in sql_tokens(sql, DUCKDB):
        if token.kind in ("string", "name") and "\r" in sql[token.start : token.end]:
            raise _invalid(
                "a text in it holds a line end that no text box keeps",
                "Write that line end as chr(13), or in an E'...' text as \\r.",
            )
    return sql.replace("\r\n", "\n").replace("\r", "\n")


def verdict(
    place: int,
    rule: Mapping[str, Any],
    passed: bool,
    violations: int = 0,
    sample: Sequence[dict[str, Any]] = (),
    detail: str | None = None,
) -> Verdict:
    """The verdict of the rule at `place` (from 1), with the rule's own label and level."""
    return Verdict(
        rule=label(place, rule),
        type=str(rule["type"]),
        name=rule.get("name"),
        level=RuleLevel(rule.get("level", RuleLevel.ERROR)),
        passed=passed,
        violations=violations,
        sample=list(sample),
        detail=detail,
    )


def _describe(con: Connection, view: str) -> dict[str, str]:
    try:
        return {r[0]: r[1] for r in con.execute(f"DESCRIBE {_ident(view)}").fetchall()}
    except (AttributeError, TypeError):
        raise
    except Exception as exc:  # the driver's boundary
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "VIEW_MISSING",
            f'the view "{view}" could not be read ({type(exc).__name__})',
            f'Register the view "{view}" on the connection before checking rules: '
            "the rules are not at fault.",
        ) from None


def _ready(con: Connection, view: str, rule: Mapping[str, Any]) -> None:
    """Refuse a `sql` rule that is not one SELECT, and give it the view it reads."""
    if rule["type"] != RuleType.SQL:
        return
    try:
        single_select(con, rule["sql"], code=INVALID_RULES)
    except HandlerError as exc:
        if exc.code != SQL_ERROR:  # single_select maps a parse error to SQL_ERROR
            raise
        raise _invalid(exc.message, _RULE_HINTS[RuleType.SQL]) from None
    if view != DATA:  # the rule's SQL reads the view as `data`
        con.execute(f"CREATE OR REPLACE TEMP VIEW {DATA} AS SELECT * FROM {_ident(view)}")


def _run(
    con: Connection,
    rule: Mapping[str, Any],
    query: Query,
    sample: int,
    columns: Mapping[str, str],
) -> tuple[bool, int, list[dict[str, Any]], str | None]:
    """(failed, violation count, sample rows, detail) for one rule, whose `query` this is."""
    if query.kind is QueryKind.SCHEMA:
        problems = _column_problems(rule["expect"], columns)
        return bool(problems), len(problems), problems[:sample], None
    if query.kind is QueryKind.COUNT:
        total = con.execute(query.sql).fetchall()[0][0]
        if rule.get("min") is not None and total < rule["min"]:
            bound = f"min {rule['min']}"
        elif rule.get("max") is not None and total > rule["max"]:
            bound = f"max {rule['max']}"
        else:
            return False, 0, [], None
        # the table is one violation; the detail says how far off it is
        return True, 1, ([{"rows": total}] if sample > 0 else []), f"{total} rows, {bound}"
    # newlines around the SQL: a trailing `-- comment` must not swallow the closing bracket
    inner = f"(\n{query.sql}\n)"
    counted = con.execute(f"SELECT count(*) FROM {inner}", list(query.binds))
    count = counted.fetchall()[0][0]
    if sample <= 0 or not count:
        return bool(count), count, [], None
    cursor = con.execute(f"SELECT * FROM {inner} LIMIT {int(sample)}", list(query.binds))
    names = [d[0] for d in cursor.description]
    rows = [json_safe(dict(zip(names, r, strict=True))) for r in cursor.fetchall()]
    return True, count, rows, None


def _column_problems(expect: Any, columns: Mapping[str, str]) -> list[dict[str, Any]]:
    wanted = dict.fromkeys(expect) if isinstance(expect, list) else dict(expect)
    problems = []
    for name, fam in wanted.items():
        if name not in columns:
            problems.append({"column": name, "problem": "missing"})
        elif fam is not None and (found := family(columns[name])) != fam:
            problems.append(
                {"column": name, "problem": f"expected {fam}, found {found or 'other'}"}
            )
    return problems


def json_safe(value: Any) -> Any:
    """`value` with what JSON cannot hold made text: a Decimal with its digits, UUID and
    timedelta (an INTERVAL) as `str()` text, dates and times as ISO text, bytes as hex, a float
    that is no finite number as JSON's own words for it (`NaN`, `Infinity`, `-Infinity`), which
    strict JSON leaves out; lists and tuples become lists, and a mapping's keys become text,
    converted inside as well."""
    if isinstance(value, Decimal | UUID | timedelta):
        return as_text(value)
    if isinstance(value, float) and not math.isfinite(value):
        return json.dumps(value)  # NaN, Infinity or -Infinity
    if isinstance(value, date | time):  # datetime is a date
        return value.isoformat()
    if isinstance(value, bytes | bytearray | memoryview):
        return bytes(value).hex()
    if isinstance(value, Mapping):
        return {_key(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [json_safe(v) for v in value]
    return value


def _key(key: Any) -> str:
    return key if isinstance(key, str) else str(json_safe(key))


# -- errors -------------------------------------------------------------------------------


def _driver_error(
    exc: BaseException,
    rule: Mapping[str, Any],
    columns: Mapping[str, str],
    raises: Iterable[RaisedError],
    look: Look,
) -> HandlerError:
    """A driver error as a HandlerError safe to keep. Errors about the SQL text or the schema
    keep the driver's first line, without the rule's own texts (INVALID_RULES); the sandbox's
    refusal and any other error go through `sql_error`, which keeps no row values. `raises` are the
    errors that the rule's query raises itself, and `look` counts the rows one is raised for."""
    kind, sql = rule["type"], rule.get("sql", "")
    if kind == "expect":
        sql = _condition(rule, columns).sql
    name = type(exc).__name__
    if name in SQL_TEXT_ERRORS:
        first = (str(exc).strip().splitlines() or [name])[0]
        line = without_literals(first, sql)[:MESSAGE_CHARS]
        hint = calculation_hint(first) or _text_error_hint(line, kind, columns)
        return _invalid(line, hint)
    safe = sql_error(exc, sql, raises=raises, look=look)
    hint = safe.hint
    if name == SANDBOX_ERROR:
        hint = "A rule reads only the table it checks (as `data` in a sql rule): no files, "
        hint += "extensions or other databases."
    return HandlerError(safe.category, safe.code, safe.message, hint)


def _text_error_hint(line: str, kind: str, columns: Mapping[str, str]) -> str:
    found = _NOT_FOUND.search(line)
    if found and columns:
        return did_you_mean(found.group(1), columns) or (
            f"The table's columns are {', '.join(columns)}."
        )
    base = _RULE_HINTS.get(kind, f"Compare the {kind} rule's fields with the table's columns.")
    return f"{base} {SEE_MESSAGE}"


def _who(n: int, rule: Mapping[str, Any]) -> str:
    """A rule as a message names it: by its place (from 1) and type. Its name is what the user
    typed, and messages are kept in run history."""
    return f"rule {n} ({rule['type']})"


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, INVALID_RULES, message, hint)


def _ident(name: Any) -> str:
    if not isinstance(name, str) or not name:
        raise _invalid("a name in a rule must be text", "Write column names in quotes.")
    return ident(name)
