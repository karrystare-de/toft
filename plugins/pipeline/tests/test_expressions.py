"""Every function of `toft.core.dsl` run in a sandboxed DuckDB on a one-row view, and its
variables bound as DuckDB parameters: what a pipeline step's SQL will meet."""

from __future__ import annotations

import ast
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.core.dsl import FUNCTIONS, Compiled, ExpressionError, to_sql
from toft.core.sql import sql_error

ROW = """
CREATE VIEW t AS SELECT
    ' Ab c '::VARCHAR AS s,
    'AB-12-c'::VARCHAR AS code,
    '20260315'::VARCHAR AS raw,
    7.5::DOUBLE AS n,
    -2.25::DOUBLE AS neg,
    100.0::DOUBLE AS f,
    2::INTEGER AS i,
    DATE '2026-03-15' AS d,
    TIMESTAMP '2026-03-15 10:30:00' AS ts,
    '{"a": {"b": 1}}'::VARCHAR AS j,
    [1, 2, 2, 3]::INTEGER[] AS l,
    NULL::VARCHAR AS z
"""
COLUMNS = ("s", "code", "raw", "n", "neg", "f", "i", "d", "ts", "j", "l", "z")

# (expression, its value on the row), by the groups of the design's "Expressions"
CASES: list[tuple[str, Any]] = [
    # strings
    ("trim(s)", "Ab c"),
    ("upper(s)", " AB C "),
    ("lower(s)", " ab c "),
    ("lpad(code, 9, '*')", "**AB-12-c"),
    ("rpad(code, 9, '*')", "AB-12-c**"),
    ("replace(code, '-', '/')", "AB/12/c"),
    ("regexp_extract(code, '[0-9]+')", "12"),
    ("regexp_extract(code, '([A-Z]+)-([0-9]+)', 2)", "12"),
    ("regexp_replace(code, '[0-9]', '#')", "AB-#2-c"),
    ("regexp_replace(code, '[0-9]', '#', 'g')", "AB-##-c"),
    ("split(code, '-')", ["AB", "12", "c"]),
    ("concat(code, '/', trim(s))", "AB-12-c/Ab c"),
    ("length(code)", 7),
    ("substr(code, 4, 2)", "12"),
    ("starts_with(code, 'AB')", True),
    ("ends_with(code, 'c')", True),
    ("contains(code, '12')", True),
    ("slice(code, 1, 2)", "AB"),
    ("slice(l, 2, 3)", [2, 2]),
    # numbers
    ("round(n)", 8.0),
    ("floor(n)", 7.0),
    ("ceil(n)", 8.0),
    ("abs(neg)", 2.25),
    ("safe_divide(n, i)", 3.75),
    ("safe_divide(n, 0)", None),
    ("power(i, 3)", 8.0),
    ("sqrt(f)", 10.0),
    ("ln(1)", 0.0),
    ("log10(f)", 2.0),
    ("exp(0)", 1.0),
    # types and dates
    ("cast(i, 'varchar')", "2"),
    ("cast(raw, 'integer')", 20260315),
    ("parse_date(raw, '%Y%m%d')", date(2026, 3, 15)),
    ("parse_timestamp('2026-03-15 10:30', '%Y-%m-%d %H:%M')", datetime(2026, 3, 15, 10, 30)),
    ("strftime(d, '%Y/%m')", "2026/03"),
    ("date_trunc('month', ts)", datetime(2026, 3, 1)),
    ("date_add(d, 3, 'day')", datetime(2026, 3, 18)),
    ("date_add(ts, i, 'hour')", datetime(2026, 3, 15, 12, 30)),
    ("date_diff('day', d, parse_date('20260401', '%Y%m%d'))", 17),
    ("extract('year', d)", 2026),
    ("extract('dayofweek', d)", 0),  # a Sunday
    # conditions
    ("case(i > 1, 'big', 'small')", "big"),
    ("case(i > 5, 'big', i > 1, 'mid', 'small')", "mid"),
    ("coalesce(z, 'none')", "none"),
    ("nullif(code, 'AB-12-c')", None),
    ("between(i, 1, 3)", True),
    ("is_null(z)", True),
    ("i in (1, 2) and code not in ('x', 'y')", True),
    ("z == None and not code != 'AB-12-c'", True),
    # hashing
    ("md5('abc')", "900150983cd24fb0d6963f7d28e17f72"),
    ("sha256('abc')", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
    # JSON
    ("json_get(j, '$.a.b')", "1"),
    ("json_valid(j)", True),
    ("to_json(l)", "[1,2,2,3]"),
    ("parse_json(j)", '{"a":{"b":1}}'),
    # lists
    ("list_contains(l, 3)", True),
    ("len(list_distinct(l))", 3),
    ("len(l)", 4),
]


def _value(con: Any, compiled: Compiled, params: dict[str, Any] | None = None) -> Any:
    (row,) = con.execute(f"SELECT {compiled.sql} FROM t", params or {}).fetchall()
    return row[0]


@pytest.fixture
def con(sandboxed):
    sandboxed.execute(ROW)
    return sandboxed


@pytest.mark.parametrize(("expr", "want"), CASES, ids=[c[0] for c in CASES])
def test_each_allowed_function_runs_in_duckdb(con, expr, want):
    got = _value(con, to_sql(expr, COLUMNS))
    assert got == (pytest.approx(want) if isinstance(want, float) else want)


def test_the_cases_call_every_allowed_function():
    called = {
        n.func.id
        for expr, _ in CASES
        for n in ast.walk(ast.parse(expr, mode="eval"))
        if isinstance(n, ast.Call)
    }
    assert sorted(set(FUNCTIONS) - called) == []


def test_a_function_is_a_condition_when_duckdb_says_it_gives_a_boolean(con):
    """One that is not marked so would be let through where it names no column: always false."""
    marked = {name for name, function in FUNCTIONS.items() if function.condition}
    calls = [n for expr, _ in CASES for n in ast.walk(ast.parse(expr, mode="eval"))]
    boolean = set()
    for call in (n for n in calls if isinstance(n, ast.Call)):
        made = to_sql(ast.unparse(call), COLUMNS)
        (type_,) = con.execute(f"SELECT typeof({made.sql}) FROM t").fetchall()[0]
        if type_ == "BOOLEAN":
            boolean.add(call.func.id)
    assert boolean == marked


def test_a_scalar_variable_is_bound_never_written(con):
    since = date(2026, 3, 1)
    compiled = to_sql("d >= :since and code == :code", COLUMNS, variables=_kinds("since", "code"))
    assert compiled.scalars == ("since", "code") and str(since) not in compiled.sql
    assert _value(con, compiled, {"since": since, "code": "AB-12-c"}) is True
    assert _value(con, compiled, {"since": date(2026, 4, 1), "code": "AB-12-c"}) is False


def _kinds(*scalars: str, lists: tuple[str, ...] = ()) -> dict[str, str]:
    return {**dict.fromkeys(scalars, "scalar"), **dict.fromkeys(lists, "list")}


def _parquet(folder: Path, name: str, values: list[Any], column: str = "v") -> str:
    path = folder / f"{name}.parquet"
    pq.write_table(pa.table({column: values}), path)
    return str(path)


def test_a_list_variable_reads_its_parquet_file_whose_path_is_bound(con, lists):
    ids = _parquet(lists, "ids", ["x", "AB-12-c"])
    compiled = to_sql("code in :ids", COLUMNS, variables=_kinds(lists=("ids",)))
    assert compiled.lists == ("ids",) and ids not in compiled.sql
    assert _value(con, compiled, {"ids": ids}) is True
    other = _parquet(lists, "other", ["x"])
    assert _value(con, compiled, {"ids": other}) is False
    kept_out = to_sql("code not in :ids", COLUMNS, variables=_kinds(lists=("ids",)))
    assert _value(con, kept_out, {"ids": other}) is True


@pytest.mark.parametrize("table", ["tv", "tv AS l", "tv AS ids"])
def test_a_list_file_without_its_column_is_an_error_never_the_table_s_own(con, lists, table):
    """Unqualified, `v` would name the table's own column when the file has none, and every
    row would match itself."""
    import duckdb

    con.execute("CREATE VIEW tv AS SELECT 'a' AS code, 'a' AS v")
    wrong = _parquet(lists, "wrong", ["zzz"], column="w")
    compiled = to_sql("code in :ids", ["code", "v"], variables=_kinds(lists=("ids",)))
    with pytest.raises(duckdb.BinderException):
        con.execute(f"SELECT {compiled.sql} FROM {table}", {"ids": wrong})


def test_a_list_file_outside_the_allowed_folders_is_refused_by_the_sandbox(con, tmp_path):
    """The path is a parameter, so the sandbox still judges it when the query runs."""
    import duckdb

    outside = _parquet(tmp_path, "outside", ["x"])  # beside the allowed folder, not in it
    compiled = to_sql("code in :ids", COLUMNS, variables=_kinds(lists=("ids",)))
    with pytest.raises(duckdb.PermissionException):
        _value(con, compiled, {"ids": outside})


@pytest.mark.parametrize(
    "expr",
    [
        "read_csv('x')",
        "getvariable('a')",
        "read_parquet('x')",
        "READ_CSV('x')",
        "ｒｅａｄ_csv('x')",
    ],
)
def test_what_duckdb_would_run_is_refused_before_it_sees_it(con, expr):
    """DuckDB knows each of these (getvariable reads a SET VARIABLE, even in the sandbox):
    the allow-list is what stops them."""
    assert con.execute("SELECT getvariable('a')").fetchall() == [(None,)]
    with pytest.raises(ExpressionError):
        to_sql(expr, COLUMNS)


MARKER = "MARK-77f3"  # what a step's literal must never leave in a message
NUMBER = 990077123


def with_a_marker() -> list[str]:
    """Every case's call, with each argument in turn a literal of the marker's."""
    found = []
    for expr, _ in CASES:
        tree = ast.parse(expr, mode="eval").body
        if not isinstance(tree, ast.Call):
            continue
        # as lpad's length, the number would ask for a text of a gigabyte
        numbers = () if ast.unparse(tree.func) in ("lpad", "rpad") else (NUMBER,)
        for place, own in enumerate(tree.args):
            for marker in (MARKER, f"$.[{MARKER}", f"({MARKER}", f"%{MARKER}", *numbers):
                tree.args[place] = ast.Constant(marker)
                found.append(f"{ast.unparse(tree)} == {marker!r}")
            tree.args[place] = own
    return found


def test_no_literal_is_in_a_message_that_is_kept(con):
    """Every function refuses some literal somewhere, and a failed step's message is kept in
    run history: DuckDB's words may be in it, the step's own literal never."""
    import duckdb

    kept = []
    for expr in with_a_marker():
        try:
            compiled = to_sql(expr, COLUMNS)
        except ExpressionError:
            continue
        try:
            con.execute(f"SELECT {compiled.sql} FROM t").fetchall()
        except duckdb.Error as exc:
            e = sql_error(exc, "")  # as DuckDB says it: nothing is left out by the SQL
            kept.append(f"{e.message} {e.hint}")
    assert len(kept) > 50  # it did meet refusals of many kinds
    assert [m for m in kept if MARKER in m or str(NUMBER) in m] == []
