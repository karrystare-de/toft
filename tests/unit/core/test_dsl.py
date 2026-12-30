"""The expression language in core: what it refuses, the SQL it writes, and its variables.
No driver: plugins/pipeline/tests/test_expressions.py runs every function in DuckDB."""

from __future__ import annotations

import pickle
import re
import time
import unicodedata
from pathlib import Path

import pytest

from toft.core.dsl import (
    AGGREGATES,
    FUNCTIONS,
    LOOKUP,
    WINDOW_FUNCTIONS,
    Compiled,
    ExpressionError,
    OuterCall,
    VariableKind,
    can_name,
    lookup_parameter,
    meant_columns,
    outer_call,
    parse,
    rename_lookups,
    to_sql,
    variable_sql,
)
from toft.core.errors import ErrorCategory, HandlerError

COLUMNS = ("CLIENT_NM", "DOB", "AMT", "CODE")
README = Path(__file__).parents[3] / "src" / "toft" / "core" / "README.md"


def sql(expr: str, **variables: str) -> str:
    return to_sql(expr, COLUMNS, variables=variables).sql


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os')",
        "__class__",
        "CLIENT_NM.__class__",
        "CLIENT_NM.upper()",
        "CLIENT_NM[0]",
        "eval('1')",
        "trim(CLIENT_NM, chars=' ')",
        "trim(*CLIENT_NM)",
        "CLIENT_NM + 'x'",
        "(lambda: 1)()",
        "lambda: AMT",
        "[c for c in CLIENT_NM]",
        "cast(AMT, 'text; DROP TABLE t')",
        "cast(AMT, CODE)",
        "parse_date(DOB, CODE)",
        "substr(CLIENT_NM)",
        "True",
        "[CLIENT_NM]",
        "(CLIENT_NM, AMT)",
        "AMT in ()",
        "AMT in CODE",
        "AMT in (1, (2, 3))",
        "",
        "   ",
        "trim(",
        "'unclosed",
    ],
)
def test_rejected_with_hint(expr):
    with pytest.raises(ExpressionError) as exc:
        parse(expr)
    assert exc.value.code == "EXPRESSION_INVALID"
    assert exc.value.category is ErrorCategory.INVALID_INPUT
    assert exc.value.hint


@pytest.mark.parametrize(
    "expr",
    [
        "read_csv('x')",
        "read_parquet('x')",
        "getvariable('a')",
        "CODE.upper",
        "lambda x: x",
        "(select 1)",
        "(SELECT * FROM t)",
        "__import__('os')",
        "query('SELECT 1')",
        "list_transform(CODE, x -> x)",
        # look-alikes of a function outside the list, and of one inside it
        "READ_CSV('x')",
        "Read_Csv('x')",
        "'read_csv'('x')",
        "\"read_csv\"('x')",
        "ｒｅａｄ_csv('x')",  # fullwidth letters: Python reads them as read_csv
        "TRIM(CODE)",
        "ｔｒｉｍ(CODE)",  # fullwidth: Python would read it as trim
        "trіm(CODE)",  # a Cyrillic i
        "ＣＯＤＥ == 'x'",  # a fullwidth column name: Python would read it as CODE
    ],
)
def test_anything_outside_the_allow_list_is_refused_before_any_sql(expr):
    """The allow-list is a security boundary: these never reach DuckDB."""
    with pytest.raises(ExpressionError) as exc:
        to_sql(expr, COLUMNS)
    assert exc.value.code == "EXPRESSION_INVALID" and exc.value.hint


def test_a_function_in_another_case_is_named_in_its_own():
    with pytest.raises(ExpressionError) as exc:
        to_sql("TRIM(CODE)", COLUMNS)
    assert "Did you mean trim" in exc.value.hint


def test_unknown_column_is_refused_when_it_compiles():
    parse("OTHER")  # syntax only
    with pytest.raises(ExpressionError) as exc:
        to_sql("OTHER", COLUMNS)
    assert exc.value.code == "EXPRESSION_INVALID"


def test_expression_error_has_hint_with_close_names():
    with pytest.raises(ExpressionError) as exc:
        to_sql("trim(CLIENT_NN)", COLUMNS)
    assert "CLIENT_NM" in exc.value.hint
    with pytest.raises(ExpressionError) as exc:
        to_sql("trimm(CODE)", COLUMNS)
    assert "trim" in exc.value.hint
    with pytest.raises(ExpressionError) as exc:
        to_sql("zzz", COLUMNS)
    assert "AMT" in exc.value.hint  # nothing is close: the available columns
    with pytest.raises(ExpressionError) as exc:
        to_sql("eval('1')", COLUMNS)
    assert "coalesce" in exc.value.hint  # the allowed functions


def test_messages_do_not_speak_of_mapping():
    with pytest.raises(ExpressionError) as exc:
        to_sql("OTHER", COLUMNS)
    assert "mapping" not in exc.value.message + exc.value.hint
    assert "source" not in exc.value.message + exc.value.hint


def test_expression_error_is_a_handler_error_and_pickles():
    err = pickle.loads(pickle.dumps(ExpressionError("m", "h")))
    assert isinstance(err, HandlerError) and (err.message, err.hint) == ("m", "h")


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("trim(CLIENT_NM)", 'trim("CLIENT_NM")'),
        ("upper(trim(CLIENT_NM))", 'upper(trim("CLIENT_NM"))'),
        ("lower(CODE)", 'lower("CODE")'),
        ("substr(trim(CLIENT_NM), 1, 3)", 'substr(trim("CLIENT_NM"), 1, 3)'),
        ("substr(DOB, 5)", 'substr("DOB", 5)'),
        ("concat(CODE, '-', trim(CLIENT_NM))", 'concat("CODE", \'-\', trim("CLIENT_NM"))'),
        ("coalesce(CODE, CLIENT_NM, 'none')", 'coalesce("CODE", "CLIENT_NM", \'none\')'),
        ("cast(AMT, 'decimal(12,2)')", 'CAST("AMT" AS DECIMAL(12,2))'),
        ("cast(AMT, 'varchar')", 'CAST("AMT" AS VARCHAR)'),
        ("cast(substr(DOB, 1, 4), 'integer')", 'CAST(substr("DOB", 1, 4) AS INTEGER)'),
        ("parse_date(DOB, '%Y%m%d')", "CAST(strptime(\"DOB\", '%Y%m%d') AS DATE)"),
        ("nullif(CODE, 'X')", "nullif(\"CODE\", 'X')"),
        ("round(AMT, 1)", 'round("AMT", 1)'),
        ("round(-2.5)", "round(-2.5)"),
        ("coalesce(CODE, None)", 'coalesce("CODE", NULL)'),
        ('upper("it\'s")', "upper('it''s')"),
    ],
)
def test_to_sql(expr, want):
    assert sql(expr) == want


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("split(CODE, '-')", "string_split(\"CODE\", '-')"),
        ("slice(CODE, 1, 3)", 'array_slice("CODE", 1, 3)'),
        ("safe_divide(AMT, 4)", '(CASE WHEN 4 = 0 THEN NULL ELSE "AMT" / 4 END)'),
        ("parse_timestamp(DOB, '%Y%m%d')", "strptime(\"DOB\", '%Y%m%d')"),
        ("strftime(DOB, '%Y')", "strftime(\"DOB\", '%Y')"),
        ("date_trunc('Month', DOB)", "date_trunc('month', \"DOB\")"),
        ("date_add(DOB, AMT, 'day')", 'date_add("DOB", INTERVAL ("AMT") DAY)'),
        ("date_diff('day', DOB, DOB)", 'date_diff(\'day\', "DOB", "DOB")'),
        ("extract('year', DOB)", "date_part('year', \"DOB\")"),
        ("case(AMT > 0, 'up', 'down')", "(CASE WHEN (\"AMT\" > 0) THEN 'up' ELSE 'down' END)"),
        ("case(AMT > 0, 'up')", "(CASE WHEN (\"AMT\" > 0) THEN 'up' END)"),
        (
            "case(AMT > 9, 'big', AMT > 0, 'small', 'none')",
            "(CASE WHEN (\"AMT\" > 9) THEN 'big' WHEN (\"AMT\" > 0) THEN 'small' ELSE 'none' END)",
        ),
        ("between(AMT, 1, 9)", '("AMT" BETWEEN 1 AND 9)'),
        ("is_null(CODE)", '("CODE" IS NULL)'),
        ("json_get(CODE, '$.a')", "json_extract_string(\"CODE\", '$.a')"),
        ("parse_json(CODE)", 'json("CODE")'),
        ("to_json(CODE)", 'to_json("CODE")'),
        ("list_contains(split(CODE, '-'), 'a')", "list_contains(string_split(\"CODE\", '-'), 'a')"),
    ],
)
def test_functions_that_are_written_otherwise_in_sql(expr, want):
    assert sql(expr) == want


def test_every_other_function_keeps_its_name_in_sql():
    """No call's SQL is the text a person wrote: each is written from the list."""
    assert sql("contains(CODE, 'x')") == "contains(\"CODE\", 'x')"
    for name in ("len", "md5", "sha256", "list_distinct", "length", "abs", "ln", "exp"):
        assert sql(f"{name}(CODE)") == f'{name}("CODE")'


@pytest.mark.parametrize(
    "expr",
    [
        "date_trunc(CODE, DOB)",
        "date_trunc('fortnight', DOB)",
        "date_add(DOB, 1, 'fortnight')",
        "date_add(DOB, 1, CODE)",
        "date_diff('eon', DOB, DOB)",
        "extract('dow; DROP TABLE t', DOB)",
        "strftime(DOB, CODE)",
        "parse_timestamp(DOB, CODE)",
        "regexp_extract(CODE, 'a(b)', AMT)",
        "regexp_extract(CODE, 'a(b)', -1)",
        "regexp_replace(CODE, 'a', 'b', CODE)",
        "case(AMT > 0)",
        "between(AMT, 1)",
    ],
)
def test_arguments_that_must_be_literals_or_counted_are_refused_otherwise(expr):
    with pytest.raises(ExpressionError) as exc:
        to_sql(expr, COLUMNS)
    assert exc.value.hint


@pytest.mark.parametrize(
    ("op", "want"),
    [("==", "="), ("!=", "<>"), ("<", "<"), ("<=", "<="), (">", ">"), (">=", ">=")],
)
def test_comparison_operators(op, want):
    assert sql(f"AMT {op} 0") == f'("AMT" {want} 0)'


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("CODE == None", '("CODE" IS NULL)'),
        ("CODE != None", '("CODE" IS NOT NULL)'),
        ("None == CODE", '("CODE" IS NULL)'),
        ("upper(CODE) != None", '(upper("CODE") IS NOT NULL)'),
        ("not CODE == None", '(NOT ("CODE" IS NULL))'),
    ],
)
def test_comparing_with_none_is_is_null(expr, want):
    # `= NULL` is never true, so `!= None` would otherwise flag every row
    assert sql(expr) == want


def test_conditions_nest():
    got = sql("AMT > 0 and (CODE == 'X' or not CODE == 'Y')")
    assert got == '(("AMT" > 0) AND (("CODE" = \'X\') OR (NOT ("CODE" = \'Y\'))))'


def test_a_bare_column_or_call_is_an_expression_too():
    assert sql("upper(CODE) == 'X'") == "(upper(\"CODE\") = 'X')"
    assert sql("CODE") == '"CODE"'


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("AMT in (1, 2)", '("AMT" IN (1, 2))'),
        ("AMT in [1, 2]", '("AMT" IN (1, 2))'),
        ("AMT in (1,)", '("AMT" IN (1))'),
        ("CODE not in ('a', upper(CLIENT_NM))", '("CODE" NOT IN (\'a\', upper("CLIENT_NM")))'),
    ],
)
def test_in_a_tuple(expr, want):
    assert sql(expr) == want


@pytest.mark.parametrize("expr", ["AMT < 1 < 2", "AMT is None", "AMT +", "NOPE > 1"])
def test_refusals_of_conditions_have_hints(expr):
    with pytest.raises(ExpressionError) as exc:
        to_sql(expr, COLUMNS)
    assert exc.value.hint


def test_parse_reads_the_syntax_only():
    parse("NOPE > 1 and not upper(CODE) == 'X' and AMT > :since")  # names: when compiled
    for bad in ("AMT < 1 < 2", "evil(AMT) > 1", "AMT >"):
        with pytest.raises(ExpressionError):
            parse(bad)


@pytest.mark.parametrize("expr", ["round(1e999)", "round(-1e999)", "coalesce(CODE, 1e999)"])
def test_non_finite_literals_are_refused(expr):
    with pytest.raises(ExpressionError) as exc:
        parse(expr)
    assert exc.value.code == "EXPRESSION_INVALID" and exc.value.hint


@pytest.mark.parametrize(
    ("expr", "kind"),
    [
        ("note == b'hunter2'", "bytes"),
        ("note == True", "bool"),
        ("note == 2j", "complex"),
        ("note == ...", "ellipsis"),
    ],
)
def test_a_literal_the_language_has_not_is_named_by_its_kind_never_quoted(expr, kind):
    """The message reaches run history and results: it names the literal's kind, not its
    value (`b'hunter2'` would be quoted back)."""
    with pytest.raises(ExpressionError) as e:
        to_sql(expr, ["note"])
    assert e.value.message == f"a {kind} literal is not allowed in the expression"
    assert "hunter2" not in e.value.message + (e.value.hint or "")


# -- arithmetic -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("AMT + 1", '("AMT" + 1)'),
        ("AMT - (DOB - CODE)", '("AMT" - ("DOB" - "CODE"))'),
        ("AMT - DOB - CODE", '(("AMT" - "DOB") - "CODE")'),
        ("AMT / (DOB * CODE)", '("AMT" / _held.a0)'),
        ("AMT + DOB * CODE", '("AMT" + ("DOB" * "CODE"))'),
        ("(AMT + DOB) * CODE", '(("AMT" + "DOB") * "CODE")'),
        ("-AMT", '(- "AMT")'),
        ("--AMT", '(- (- "AMT"))'),  # `--` begins a comment in SQL
        ("- -2", "(- -2)"),
        ("AMT - -2", '("AMT" - -2)'),
        ("-AMT * 2", '((- "AMT") * 2)'),
        ("-(AMT * 2)", '(- ("AMT" * 2))'),
        ("round(AMT) * 2", "(_held.a0 * 2)"),
    ],
)
def test_arithmetic_keeps_the_order_and_the_brackets_it_is_written_with(expr, want):
    assert f"TRY({want})" in sql(expr)


def test_a_calculation_grows_with_its_length_and_not_with_its_nesting():
    """Each part is written a fixed number of times: DuckDB would read twice as much for each
    call round another otherwise."""
    long = sql(" + ".join(["AMT"] * 200))
    assert len(long) < 400 * len(sql("AMT + 1"))
    nested, twice = ("round(" * n + "AMT" + " * 2)" * n for n in (10, 20))
    assert len(sql(twice)) < 3 * len(sql(nested))
    divided, twice = ("AMT / (" * n + "AMT" + ")" * n for n in (10, 20))
    assert len(sql(twice)) < 3 * len(sql(divided))


def test_a_column_may_be_called_as_the_name_a_calculation_keeps_its_calls_under():
    got = to_sql("round(_held) + _HELD_", ["_held", "_HELD_"]).sql
    assert "lambda _held__:" in got


@pytest.mark.parametrize("expr", ["AMT % 2", "AMT // 2", "AMT ** 2", "AMT | 1", "~AMT", "+AMT"])
def test_an_operator_the_language_has_not_is_refused_naming_those_it_has(expr):
    with pytest.raises(ExpressionError) as exc:
        parse(expr)
    assert "operator" in exc.value.message and "+ - * /" in exc.value.hint


@pytest.mark.parametrize(
    "expr", ["CODE + 'x'", "'hunter2' + CODE", "AMT * 'hunter2'", "-'hunter2'"]
)
def test_text_in_a_calculation_is_refused_with_the_call_to_write(expr):
    with pytest.raises(ExpressionError) as exc:
        parse(expr)
    assert "concat(a, b)" in exc.value.hint and "cast(" in exc.value.hint
    assert "hunter2" not in exc.value.message + exc.value.hint


@pytest.mark.parametrize("expr", ["(AMT > 1) + 1", "2 * (AMT > 1 or DOB > 1)", "1 - (not AMT)"])
def test_a_condition_in_a_calculation_is_refused_with_the_call_to_write(expr):
    with pytest.raises(ExpressionError) as exc:
        parse(expr)
    assert "case(" in exc.value.hint


@pytest.mark.parametrize("expr", ["AMT / 0", "AMT / 0.0", "AMT / -0", "1 / 0", "AMT * (1 / 0)"])
def test_a_division_by_a_written_zero_is_refused_as_it_is_written(expr):
    with pytest.raises(ExpressionError) as exc:
        parse(expr)
    assert "divides by 0" in exc.value.message and "safe_divide" in exc.value.hint


def test_a_variable_may_be_in_a_calculation():
    got = to_sql("AMT * :rate -:less+ -:more", COLUMNS, variables=dict.fromkeys(NAMES, "scalar"))
    assert got.scalars == NAMES
    assert 'TRY(((("AMT" * $rate) - $less) + (- $more)))' in got.sql
    with pytest.raises(ExpressionError) as exc:
        to_sql("AMT * :ids", COLUMNS, variables={"ids": "list"})
    assert "is a list of values" in exc.value.message


def test_what_a_calculation_may_raise_comes_with_it_naming_its_place():
    made = to_sql("AMT / DOB", COLUMNS, place="`columns`, `rate`")
    assert [(r.code, r.message) for r in made.raises] == [
        ("DIVISION_BY_ZERO", "`columns`, `rate`: a division by zero"),
        ("NUMBER_OVERFLOW", "`columns`, `rate`: a result is too large for its type"),
    ]
    assert all(f"error('{r.message}')" in made.sql and r.hint for r in made.raises)
    assert "safe_divide(a, b)" in made.raises[0].hint
    assert [r.message for r in to_sql("AMT + 1", COLUMNS).raises] == [
        "a calculation adds lists",
        "a result is too large for its type",
    ]
    assert to_sql("round(AMT) > 1", COLUMNS).raises == ()


@pytest.mark.parametrize(
    ("written", "want"),
    [
        ("0.1", "0.1"),
        ("2.50", "2.5"),
        ("1e6", "1000000.0"),
        ("1e16", "1e+16"),  # a DOUBLE to DuckDB, as is any number with an e
        ("0.0001", "0.0001"),
        ("0.00001", "1e-05"),
        ("-1e-20", "-1e-20"),
        ("7", "7"),
        ("1_000", "1000"),
        ("9223372036854775807", "9223372036854775807"),
        # no file has a whole number of more bits, and DuckDB writes it as a DOUBLE
        ("9223372036854775808", "CAST(9223372036854775808 AS DECIMAL(19,0))"),
        ("-9223372036854775807", "-9223372036854775807"),
        ("-9223372036854775808", "-9223372036854775808"),  # 64 bits have one more below 0
        ("-9223372036854775809", "CAST(-9223372036854775809 AS DECIMAL(19,0))"),
        ("99999999999999999999", "CAST(99999999999999999999 AS DECIMAL(20,0))"),
        ("-" + "9" * 38, "CAST(-" + "9" * 38 + " AS DECIMAL(38,0))"),
    ],
)
def test_a_number_is_written_as_python_writes_it(written, want):
    assert sql(written) == want


@pytest.mark.parametrize(
    "expr",
    [
        "AMT * 0.12345678901234567890",
        "AMT == 123456789012345678.12",
        "AMT + " + "9" * 39,
        "AMT + 0x" + "f" * 5000,
    ],
)
def test_a_number_that_would_not_stay_as_it_is_written_is_refused(expr):
    """Python reads the first two as other numbers; the others are in no type of DuckDB's that a
    step keeps."""
    with pytest.raises(ExpressionError) as exc:
        parse(expr)
    assert "digits" in exc.value.message and "cast('" in exc.value.hint
    assert "123456" not in exc.value.message + exc.value.hint


# -- variables ------------------------------------------------------------------------------

NAMES = ("rate", "less", "more")


def test_to_sql_gives_the_sql_and_the_scalar_parameters_in_the_order_it_uses_them():
    got = to_sql(
        "AMT > :since and CODE == :code and AMT < :since",
        COLUMNS,
        variables={"code": "scalar", "since": VariableKind.SCALAR, "unused": "scalar"},
    )
    assert got == Compiled(
        sql='(("AMT" > $since) AND ("CODE" = $code) AND ("AMT" < $since))',
        scalars=("since", "code"),  # each once, in the order the expression first uses it
        lists=(),
    )


def test_a_scalar_variable_is_a_duckdb_parameter_and_the_sql_holds_no_value():
    got = to_sql("DOB >= :since", COLUMNS, variables={"since": "scalar"})
    assert got.sql == '("DOB" >= $since)'  # to_sql is given kinds, never values
    assert (got.scalars, got.lists) == (("since",), ())


def test_a_list_variable_is_a_subquery_over_its_parquet_file_whose_path_is_a_parameter():
    got = to_sql("CODE in :ids", COLUMNS, variables={"ids": "list"})
    assert got.sql == '("CODE" IN (SELECT "_list"."v" FROM read_parquet($ids) AS "_list"))'
    assert (got.scalars, got.lists) == ((), ("ids",))
    got = to_sql("CODE not in :ids or AMT in :ids", COLUMNS, variables={"ids": "list"})
    assert got.sql == (
        '(("CODE" NOT IN (SELECT "_list"."v" FROM read_parquet($ids) AS "_list")) OR '
        '("AMT" IN (SELECT "_list"."v" FROM read_parquet($ids) AS "_list")))'
    )
    assert got.lists == ("ids",)  # named once


def test_variables_mix_with_literals_and_calls():
    got = to_sql(
        "coalesce(CODE, :fallback) in (:a, 'x') and upper(CODE) in :ids",
        COLUMNS,
        variables={"fallback": "scalar", "a": "scalar", "ids": "list"},
    )
    assert got.sql == (
        "((coalesce(\"CODE\", $fallback) IN ($a, 'x')) AND "
        '(upper("CODE") IN (SELECT "_list"."v" FROM read_parquet($ids) AS "_list")))'
    )
    assert (got.scalars, got.lists) == (("fallback", "a"), ("ids",))


def test_a_variable_in_sql_of_somebody_s_own_is_read_as_one_in_an_expression():
    assert variable_sql("since", VariableKind.SCALAR) == "$since"
    listed = to_sql("CODE in :ids", COLUMNS, variables={"ids": "list"})
    assert listed.sql == f'("CODE" IN {variable_sql("ids", VariableKind.LIST)})'


def test_an_expression_without_variables_binds_nothing():
    assert to_sql("AMT > 1", COLUMNS) == Compiled('("AMT" > 1)', (), ())


@pytest.mark.parametrize(
    "expr", ["concat(CODE, ':x')", "strftime(DOB, '%H:%M')", "CODE == ' :since'"]
)
def test_a_colon_inside_text_is_text(expr):
    got = to_sql(expr, COLUMNS, variables={"x": "scalar", "since": "scalar", "M": "scalar"})
    assert (got.scalars, got.lists) == ((), ())
    assert "$" not in got.sql


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("concat(CODE, '\u2028', :x)", "concat(\"CODE\", '\u2028', $x)"),  # a line separator
        ("concat(CODE, '\x0c'\n, :x)", "concat(\"CODE\", '\x0c', $x)"),  # a form feed
        ("concat(CODE,\r :x,\r\n :x)", 'concat("CODE", $x, $x)'),  # old Mac and Windows lines
    ],
)
def test_a_variable_is_found_whatever_breaks_the_lines(expr, want):
    """Python breaks lines at \\n and \\r only: a variable after other breaks stays one."""
    assert sql(expr, x="scalar") == want


@pytest.mark.parametrize("expr", ["not " * 3000 + "AMT", "(" * 300 + "AMT" + ")" * 300])
def test_an_expression_nested_too_deeply_is_refused(expr):
    with pytest.raises(ExpressionError) as exc:
        to_sql(expr, COLUMNS)
    assert exc.value.hint


def test_an_unknown_variable_is_refused_with_the_close_names():
    with pytest.raises(ExpressionError) as exc:
        to_sql("AMT > :sinse", COLUMNS, variables={"since": "scalar", "ids": "list"})
    assert exc.value.message == "':sinse' is not a variable here"
    assert ":since" in exc.value.hint
    with pytest.raises(ExpressionError) as exc:
        to_sql("AMT > :zzz", COLUMNS, variables={"since": "scalar"})
    assert ":since" in exc.value.hint  # nothing is close: every variable there is
    with pytest.raises(ExpressionError) as exc:
        to_sql("AMT > :since", COLUMNS)
    assert "no variables" in exc.value.hint


@pytest.mark.parametrize("expr", ["CODE == :ids", "upper(:ids)", ":ids in (1, 2)", ":ids"])
def test_a_list_variable_is_used_only_after_in(expr):
    with pytest.raises(ExpressionError) as exc:
        to_sql(expr, COLUMNS, variables={"ids": "list"})
    assert "in :ids" in exc.value.hint


def test_a_scalar_variable_after_in_is_refused_with_the_comparison_to_write():
    with pytest.raises(ExpressionError) as exc:
        to_sql("CODE in :code", COLUMNS, variables={"code": "scalar"})
    assert "== :code" in exc.value.hint


def test_a_variable_must_be_scalar_or_list():
    with pytest.raises(ExpressionError) as exc:
        to_sql("AMT > :since", COLUMNS, variables={"since": "table"})
    assert "since" in exc.value.message and "scalar" in exc.value.hint


def test_variables_that_differ_only_in_case_are_refused():
    """DuckDB reads $a and $A as one parameter: one would take the other's value."""
    with pytest.raises(ExpressionError) as exc:
        to_sql("AMT > :a", COLUMNS, variables={"a": "scalar", "A": "scalar"})
    assert "differ only in case" in exc.value.message


@pytest.mark.parametrize("expr", ["AMT > :_x", "AMT > :ｘ", "AMT > :é"])
def test_a_variable_name_starts_with_a_letter_from_a_to_z(expr):
    with pytest.raises(ExpressionError) as exc:
        parse(expr)
    assert ":since" in exc.value.hint


def test_a_variable_cannot_be_written_as_the_name_it_is_read_as():
    """`:ids` is read as a name no column can have; writing that name is refused."""
    with pytest.raises(ExpressionError):
        to_sql("CODE in __var_ids__", COLUMNS, variables={"ids": "list"})


@pytest.mark.parametrize(
    "expr", ["{CODE: 1}", "CODE[1:AMT]", "lambda x: x", "CODE : AMT", "AMT > : since"]
)
def test_a_colon_anywhere_else_is_python_s_own_and_refused(expr):
    with pytest.raises(ExpressionError) as exc:
        to_sql(expr, COLUMNS, variables={"AMT": "scalar", "x": "scalar", "since": "scalar"})
    assert exc.value.hint


# -- the docs -------------------------------------------------------------------------------


def test_the_core_readme_documents_every_function():
    """The person writing expressions reads them in the core README, "Expressions"."""
    text = README.read_text(encoding="utf-8")
    section = text.split("\n## Expressions\n", 1)[1].split("\n## ", 1)[0]
    documented = set(re.findall(r"`([a-z_0-9]+)\(", section)) - {lookup_parameter.__name__}
    assert sorted(set(FUNCTIONS) - documented) == []
    assert sorted(documented - set(FUNCTIONS)) == [LOOKUP]  # which only a pipeline has


@pytest.mark.parametrize(
    ("expr", "word"),
    [
        ("CODE IN :ids", "in"),
        ("CODE NOT IN (1, 2)", "not"),
        ("AMT > 1 AND AMT < 9", "and"),
        ("AMT > 1 Or AMT < 9", "or"),
        ("NOT AMT > 1", "not"),
    ],
)
def test_an_upper_case_sql_word_is_named_in_lower_case(expr, word):
    """The design's own examples wrote `id IN :ids`: Python's words are lower case."""
    with pytest.raises(ExpressionError) as exc:
        to_sql(expr, COLUMNS, variables={"ids": "list"})
    assert exc.value.message == "the expression is not valid: invalid syntax"
    assert exc.value.hint.startswith(f"Write {word}, not ")


def test_is_null_is_named_as_none():
    with pytest.raises(ExpressionError) as exc:
        to_sql("AMT IS NULL", COLUMNS)
    assert exc.value.hint.startswith("Write x == None, not x IS NULL")


def test_a_column_called_like_an_sql_word_is_still_a_column():
    assert to_sql("OR == 'x' and IN != 'y'", ["OR", "IN"]).sql == (
        "((\"OR\" = 'x') AND (\"IN\" <> 'y'))"
    )


@pytest.mark.parametrize(
    "kind",
    [
        "varchar\n",  # a newline after the type
        "decimal(\uff11\uff12,\uff12)",  # fullwidth digits
        "decimal(\u0661\u0662,2)",  # Arabic-Indic digits
        "decimal(12,\u20032)",  # an em space
        "decimal(12,\t2)",
        "decimal(39,2)",  # DuckDB's widest is 38
        "decimal(0,0)",
        "decimal(5,9)",  # more decimals than digits
    ],
)
def test_a_cast_type_is_one_of_the_list_exactly(kind):
    with pytest.raises(ExpressionError) as exc:
        to_sql(f"cast(AMT, {kind!r})", COLUMNS)
    assert exc.value.message.startswith("cast: the type must be")


@pytest.mark.parametrize(
    ("kind", "want"),
    [("decimal(38,0)", "DECIMAL(38,0)"), ("Decimal(5, 5)", "DECIMAL(5, 5)"), ("DATE", "DATE")],
)
def test_a_cast_type_in_any_case_with_one_space_is_written_upper_case(kind, want):
    assert sql(f"cast(AMT, {kind!r})") == f'CAST("AMT" AS {want})'


def test_a_hint_never_repeats_a_literal():
    """A literal may be what a person keeps secret: the hint names the column, never it."""
    with pytest.raises(ExpressionError) as exc:
        to_sql("concat(CODE, 'hunter2') in :code", COLUMNS, variables={"code": "scalar"})
    assert "hunter2" not in exc.value.message and "hunter2" not in exc.value.hint
    assert exc.value.hint == "Compare with it instead: x == :code."
    with pytest.raises(ExpressionError) as exc:
        to_sql("CODE in :code", COLUMNS, variables={"code": "scalar"})
    assert exc.value.hint == "Compare with it instead: CODE == :code."


@pytest.mark.parametrize("piece", ["not ", "-"])
def test_an_expression_python_s_parser_runs_out_of_stack_on_is_refused(piece):
    """Its parser says so with a MemoryError, not a RecursionError."""
    with pytest.raises(ExpressionError) as e:
        parse(piece * 100_000 + "1")
    assert "too deeply" in e.value.message


def test_many_variables_on_one_line_are_read_in_time_that_grows_with_its_length():
    """Each used to write the whole line again: 50,000 took 26 seconds. The bound is far above
    what a slow machine needs for what is left."""
    names = tuple(f"{'v' * 90}{n}" for n in range(20_000))
    text = "a in (" + ", ".join(f":{name}" for name in names) + ")"
    started = time.perf_counter()
    expression = parse(text)
    assert time.perf_counter() - started < 6
    assert expression.variables == names


def test_each_variable_is_found_after_text_of_more_than_one_byte_a_letter():
    expression = parse("(é == 'đơn' and x == :a and ú in:b\n or :c == 'ñ' and y == :d)")
    assert expression.variables == ("a", "b", "c", "d")
    kinds = {"a": "scalar", "b": "list", "c": "scalar", "d": "scalar"}
    compiled = to_sql("é == :a and ú in:b", ["é", "ú"], variables=kinds)
    assert compiled.sql.startswith('(("é" = $a) AND ("ú" IN (SELECT')


def test_an_expression_parse_gave_is_written_as_its_text_is():
    """So what reads one to see its variables need not have it read twice."""
    text = "upper(CODE) in :codes and AMT >= :least"
    kinds = {"codes": "list", "least": "scalar"}
    assert to_sql(parse(text), COLUMNS, variables=kinds) == to_sql(text, COLUMNS, variables=kinds)
    with pytest.raises(ExpressionError, match="'AMTT' is not a column here"):
        to_sql(parse("AMTT > 1"), COLUMNS)


# -- lookups ----------------------------------------------------------------------------------


def test_a_lookup_is_a_parameter_and_its_name_is_told():
    """Its value is never in the SQL, and who runs it knows which lookups to read first."""
    made = to_sql(
        "AMT > lookup('vat_rate') and CODE == :code",
        COLUMNS,
        variables={"code": "scalar"},
        lookups=True,
    )
    rate = lookup_parameter("vat_rate")
    assert made.sql == f'(("AMT" > ${rate}) AND ("CODE" = $code))'
    assert (made.scalars, made.lookups) == (("code",), ("vat_rate",))
    assert "vat_rate" not in made.sql


def test_an_expression_names_each_lookup_once_in_order():
    read = parse("case(AMT > lookup('b'), lookup('a'), lookup('b'))", lookups=True)
    assert read.lookups == ("b", "a")
    assert to_sql(read, COLUMNS).lookups == ("b", "a")
    assert parse("AMT > 1", lookups=True).lookups == ()


def test_lookups_whose_names_differ_have_parameters_that_do():
    """DuckDB reads `$a` and `$A` as one, and a lookup's name may be in any script."""
    names = ["vat", "VAT", "vat-rate", "vat rate", "taux d'été", "x" * 300]
    parameters = {lookup_parameter(name).lower() for name in names}
    assert len(parameters) == len(names)
    assert all(re.fullmatch(r"_[a-z0-9_]{1,60}", p) for p in parameters)  # and no variable's


@pytest.mark.parametrize(
    "expr",
    [
        "AMT > lookup(:name)",  # a run could then read what the text does not name
        "AMT > lookup(CODE)",
        "AMT > lookup(concat('vat', 'rate'))",
        "AMT > lookup('')",
        "AMT > lookup(' ')",
        "AMT > lookup(7)",
        "AMT > lookup()",
        "AMT > lookup('a', 'b')",
        "AMT > lookup(name='a')",
    ],
)
def test_a_lookup_is_named_by_a_text_literal(expr):
    with pytest.raises(ExpressionError) as exc:
        parse(expr, lookups=True)
    assert "lookup('vat_rate')" in (exc.value.hint or "")


def shorter(name: str) -> str:
    return name.removeprefix("personal:")


@pytest.mark.parametrize(
    ("expr", "made"),
    [
        ("AMT > lookup('personal:rate')", "AMT > lookup('rate')"),
        ('lookup( "personal:it\'s" )  *  AMT', 'lookup( "it\'s" )  *  AMT'),
        ("AMT > (lookup(('personal:' 'rate'))) and :since < DAY", None),
        ("trim('é') == lookup('personal:été') or :a == lookup('personal:b')", None),
        ("AMT > lookup('\\x70ersonal:rate')", "AMT > lookup('rate')"),
        ("case(AMT > 1,\r\n  lookup('personal:a'),\n  lookup('personal:b'))", None),
        ("  AMT > lookup('rate')  ", "  AMT > lookup('rate')  "),
        ("trim('lookup(personal:rate)')", "trim('lookup(personal:rate)')"),
    ],
)
def test_a_lookup_is_called_something_else_where_an_expression_names_it(expr, made):
    """The rest of the text stays as it was written, a text that only looks like one too."""
    given = rename_lookups(expr, shorter)
    if made is None:
        made = expr.replace("\r\n", "\n").replace("('personal:' 'rate')", "('rate')")
        made = made.replace("personal:", "")
    assert given == made
    before, after = (parse(text, lookups=True) for text in (expr, given))
    assert after.lookups == tuple(map(shorter, before.lookups))
    assert after.variables == before.variables


def test_an_expression_that_can_not_be_read_keeps_its_lookups_names():
    with pytest.raises(ExpressionError):
        rename_lookups("AMT > lookup('personal:rate'", shorter)


def test_a_lookup_is_refused_where_none_can_be_read():
    """A quality rule and a direct function ask nobody for a value."""
    for read in (lambda e: parse(e), lambda e: to_sql(e, COLUMNS)):
        with pytest.raises(ExpressionError) as exc:
            read("AMT > lookup('MARKER')")
        assert "lookup" in exc.value.message and "Write the value" in (exc.value.hint or "")
        assert "MARKER" not in f"{exc.value.message}{exc.value.hint}"


# -- calls of rows ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", [*AGGREGATES, *WINDOW_FUNCTIONS])
def test_a_call_that_takes_many_rows_is_refused_in_an_expression_that_reads_one(name):
    """`filter("sum(x) > 1")` and a rule's `expect`: the hint says which step has the call."""
    for expr in (f"{name}(x)", f"1 + {name}(x)", f"trim({name}(x)) == 'a'"):
        with pytest.raises(ExpressionError) as e:
            to_sql(expr, {"x"})
        assert e.value.code == "EXPRESSION_INVALID" and f"{name} takes" in e.value.message
        step = "`window`" if name in WINDOW_FUNCTIONS else "`group_by`"
        assert step in e.value.hint


def test_a_call_of_rows_is_no_function_of_the_language():
    assert not {*AGGREGATES, *WINDOW_FUNCTIONS} & {*FUNCTIONS}
    assert not {*AGGREGATES} & {*WINDOW_FUNCTIONS}


@pytest.mark.parametrize(
    ("text", "name", "args"),
    [
        ("sum(amount)", "sum", ("amount",)),
        (" sum ( price * qty ) ", "sum", ("price * qty",)),
        ("count(*)", "count", ("*",)),
        ("rank()", "rank", ()),
        ("lag(x, 1)", "lag", ("x", "1")),
        ("sum(case(a in (1, 2), b, 0))", "sum", ("case(a in (1, 2), b, 0)",)),
        ("max(concat(a, '),('))", "max", ("concat(a, '),(')",)),
        ("sum(a) # ),", "sum", ("a",)),
        ("sum(:rate * a)", "sum", (":rate * a",)),
        ("max(concat('Đơn giá', b), 2)", "max", ("concat('Đơn giá', b)", "2")),
        ("sum(a,)", "sum", ("a", "")),
        ("max(concat(a, '\u2028'),\nb)", "max", ("concat(a, '\u2028')", "b")),
    ],
)
def test_an_outer_call_is_a_name_and_its_arguments_as_they_are_written(text, name, args):
    assert outer_call(text) == OuterCall(name, args)


def test_an_argument_on_several_lines_is_one_expression_still():
    call = outer_call("sum(price\n  * qty  # Đơn giá, và\n)")
    assert call.name == "sum" and len(call.args) == 1
    assert to_sql(call.args[0], {"price", "qty"}).sql == to_sql("price * qty", {"price", "qty"}).sql


@pytest.mark.parametrize(
    "text",
    ["", "amount", "1", "sum(a) + 1", "-sum(a)", "sum(a)(b)", "(sum(a))", "a.sum(b)", "sum(a) b"]
    + ["sum", "sum()()", "sum[a]", "'sum(a)'", "sum(a", "sum a)", "sum(a))", "sum('a)", "sum((a)"],
)
def test_what_is_no_one_call_is_refused_as_such(text):
    with pytest.raises(ExpressionError) as e:
        outer_call(text)
    assert e.value.hint


@pytest.mark.parametrize(
    "text", ["sum(a]", "sum(a}", "sum(f(a], 1)", "sum([a), b)", "sum(a in (1, 2])", "sum({a]})"]
)
def test_a_bracket_is_closed_by_one_of_its_kind(text):
    """`sum(paid]` was taken for `sum(paid)`."""
    with pytest.raises(ExpressionError) as e:
        outer_call(text)
    assert "another kind" in e.value.message and "(" in str(e.value.hint)


@pytest.mark.parametrize("text", ["sum(sum(a))", "lag(1 + sum (a), 2)", "sum(f(rank()))"])
def test_a_call_over_many_rows_takes_no_other_one(text):
    """To write the inner one in the `agg` of a `group_by` is no help to who does just that."""
    with pytest.raises(ExpressionError) as e:
        outer_call(text)
    assert "inside another" in e.value.message
    assert "step before this one" in str(e.value.hint) and "`agg`" not in str(e.value.hint)
    assert outer_call("sum(sum + rank)").args == ("sum + rank",)  # columns may be called so


@pytest.mark.parametrize("text", ["Đơn giá", "Đơn giá * 2", "case(a b, 1)", "unit price > 1"])
def test_two_words_are_told_to_be_a_name_with_a_blank(text):
    """Every bracket is closed there: a column may be called so, and no expression can say it."""
    with pytest.raises(ExpressionError) as e:
        parse(text)
    hint = str(e.value.hint)
    assert "bracket" not in hint and 'rename(columns={"Unit price": "unit_price"})' in hint


def test_a_text_that_is_calculated_with_may_be_a_column_in_quotes():
    with pytest.raises(ExpressionError) as e:
        parse('"Đơn giá" * qty')
    assert 'rename(columns={"Unit price": "unit_price"})' in str(e.value.hint)


@pytest.mark.parametrize(
    ("name", "can"),
    [("qty", True), ("Đơn", True), ("sum", True), ("a b", False), (" a", False), ("in", False)]
    + [
        ("None", False),
        ("2026", False),
        ("ｔ", False),
        ("__x__", False),
        ("", False),
        ("a#", False),
    ],
)
def test_which_names_an_expression_can_write(name, can):
    assert can_name(name) is can


def test_an_expression_names_its_columns_and_no_call_and_no_variable():
    got = parse("trim(a) == 'c' and b in :ids and coalesce(a, :d, lookup('e')) > 1", lookups=True)
    assert got.columns == ("a", "b") and got.variables == ("ids", "d")
    assert parse("1 + 2").columns == ()


def test_the_texts_in_an_expression_are_those_a_column_may_be_meant_by():
    """In the order they are written. A unit, a type, a format and a lookup's name are no values:
    `day` in quotes is a unit there, though a column may be called so."""
    got = parse(
        "date_diff('day', \"Ngày bán\", '2026-01-01') > cast('1', 'integer') "
        "and lookup('vat') == strftime(\"Ngày\", '%Y')",
        lookups=True,
    )
    assert got.texts == ("Ngày bán", "2026-01-01", "1", "Ngày")
    assert parse("contains('b', 'a') or 'b' == ''").texts == ("b", "a")


# -- a condition that is the same for each row -----------------------------------------------------


@pytest.mark.parametrize(
    ("expr", "texts"),
    [
        ("\"Trạng thái\" == 'open'", [("Trạng thái", "open")]),
        ("'a' != 'b'", [("a", "b")]),
        ("'a' < 1", [("a",)]),
        ("\"a b\" in ('x', 'y')", [("a b", "x", "y")]),
        ("'a' not in ('x',)", [("a", "x")]),
        ('"a b" == None', [("a b",)]),
        ("lower(trim(\"a b\")) == 'x'", [("a b", "x")]),
        ("1 == 1", [()]),
        # a call that gives true or false
        ('is_null("a b")', [("a b",)]),
        ('between("a b", 1, 2)', [("a b",)]),
        ("starts_with('a', 'b')", [("a", "b")]),
        ("ends_with('a', 'b')", [("a", "b")]),
        ("contains('a', 'b')", [("a", "b")]),
        ("list_contains(split('a', ','), 'b')", [("a", ",", "b")]),
        # one beside others, or inside one: each is told by itself, and only the outermost
        ("AMT > 0 and \"a b\" == 'x'", [("a b", "x")]),
        ("\"a\" == 'x' or AMT > 0 or not is_null('b')", [("a", "x"), ("b",)]),
        ("not ('a' == 'x' or 'b' == 'y')", [("a", "x", "b", "y")]),
        ("case(\"a b\" == 'x', AMT, 0)", [("a b", "x")]),
        ("case(AMT > 0, 1, 'a' == 'x', 2, 3)", [("a", "x")]),
        ("(case('a' == 'x', 1, 0) == 1) == (AMT > 0)", [("a", "x")]),
        ("round(case('a' == 'x', AMT, 0) * 2, 1)", [("a", "x")]),
        # what `and`, `or`, `not` and `case` take is a condition, whatever it is
        ("AMT > 0 or 1", [()]),
        ("AMT > 0 and 'a'", [("a",)]),
        ("not length('a')", [("a",)]),
        ("case('a', AMT, 0)", [("a",)]),
        ("case(AMT > 0, 1, None, 2)", [()]),
    ],
)
def test_a_condition_that_names_nothing_is_told(expr, texts):
    assert [found.texts for found in parse(expr).constant_conditions()] == texts


@pytest.mark.parametrize(
    "expr",
    [
        "AMT > 1",
        "'x' == CODE",
        "'x' in (CODE, 'y')",
        "is_null(CODE)",
        "'x' in :ids",
        ":mode == 'full'",
        "lookup('mode') == 'full'",
        "case(:mode == 'full', 'AMT', 'CODE')",
        "case(AMT > 0, 'a', 'b') == 'a'",
        "true",  # a name, as the language has no such literal
        # a constant is a value wherever one goes
        "'VND'",
        "1",
        "None",
        "coalesce('a', 'b')",
        "case(AMT > 0, 'yes', 'no')",
        "case(AMT > 0, 1, AMT < 0, 2, 3)",
        "nullif('a', 'b')",
        "length('a') * 2",
    ],
)
def test_what_names_something_or_is_a_value_is_no_such_condition(expr):
    assert parse(expr, lookups=True).constant_conditions() == ()


@pytest.mark.parametrize(
    ("expr", "is_one"),
    [("'x'", True), ("1", True), ("None", True), ("length('a')", True)]
    + [("CODE", False), (":mode", False), ("lookup('mode')", False), ("length(CODE)", False)]
    + [("case(AMT > 0, 1, 0)", False), ("AMT > 0", False)],
)
def test_an_expression_that_is_a_condition_itself_is_told_too(expr, is_one):
    read = parse(expr, lookups=True)
    assert read.constant_conditions() == ()
    assert bool(read.constant_conditions(whole=True)) is is_one


def test_conditions_are_told_in_time_that_grows_with_the_expression():
    """Nested as deep as the reader takes, or many side by side: neither is looked at again for each
    condition it is in."""
    deep = "('a' == " * 150 + "'b'" + ")" * 150
    wide = " or ".join(["CODE == 'x'", "'a' == 'x'"] * 5_000)
    started = time.perf_counter()
    assert [found.texts for found in parse(deep).constant_conditions()] == [("a", "b")]
    assert len(parse(wide).constant_conditions()) == 5_000
    assert time.perf_counter() - started < 5


# -- a column's name in quotes ---------------------------------------------------------------------


def test_the_columns_that_texts_are_the_names_of_are_found_in_whatever_case():
    columns = ["Trạng thái", "status", "AMT"]
    assert meant_columns(["open", "STATUS", "Trạng thái", "status"], columns) == (
        "status",
        "Trạng thái",
    )
    assert meant_columns(["open", "Trang thai"], columns) == ()  # an accent makes another name
    assert meant_columns([], columns) == () == meant_columns(["status"], [])


def test_a_heading_is_found_however_its_letters_are_put_together():
    """`ạ` is one character or two, as the keyboard or the program that wrote the file has it."""
    apart, whole = (unicodedata.normalize(form, "Trạng thái") for form in ("NFD", "NFC"))
    assert apart != whole
    assert meant_columns([whole], [apart]) == (apart,) and meant_columns([apart], [whole]) == (
        whole,
    )
