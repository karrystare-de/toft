"""What `+ - * /` of the expression language give in DuckDB, type by type: the value, its type, or
toft's own error. The core README's "Arithmetic" says the same in a table."""

from __future__ import annotations

import time
from datetime import UTC, date, datetime
from decimal import Decimal
from math import inf, isnan, nan
from typing import Any

import pytest

from toft.core.dsl import to_sql
from toft.core.errors import HandlerError
from toft.core.rules import evaluate, load_rules
from toft.core.sql import sql_error

ROW = """
CREATE VIEW t AS SELECT
    100::TINYINT AS i8, 2147483647::INTEGER AS i32, 9223372036854775807::BIGINT AS i64,
    7::BIGINT AS seven, 2::BIGINT AS two, 0::BIGINT AS zero, -7::BIGINT AS neg,
    5::UINTEGER AS u32, 5::UBIGINT AS u64, 200::UTINYINT AS u8,
    1.5::DOUBLE AS d, 1e308::DOUBLE AS big, 0.0::DOUBLE AS dzero, -0.0::DOUBLE AS minus0,
    'nan'::DOUBLE AS nan, 'inf'::DOUBLE AS inf, 1.5::FLOAT AS f, 3e38::FLOAT AS bigf,
    10.00::DECIMAL(12,2) AS price, 3.25::DECIMAL(12,2) AS qty, 0.00::DECIMAL(12,2) AS free,
    9999999999.99::DECIMAL(12,2) AS dear, 1.5::DECIMAL(30,20) AS fine,
    99999999999999999999999999999999999999::DECIMAL(38,0) AS widest,
    DATE '2026-01-31' AS day, DATE '2026-01-01' AS since, 3::INTEGER AS n,
    TIMESTAMP '2026-01-31 10:00:00' AS at, TIMESTAMP '2026-01-31 08:30:00' AS begun,
    'x'::VARCHAR AS word, '5'::VARCHAR AS digits, TRUE AS yes, [1]::INTEGER[] AS listed,
    NULL::BIGINT AS nothing
"""


def _columns(con: Any) -> list[str]:
    return [name for name, *_ in con.execute("DESCRIBE t").fetchall()]


@pytest.fixture
def con(sandboxed):
    sandboxed.execute(ROW)
    return sandboxed


def worked(con: Any, expr: str, variables: dict[str, Any] | None = None) -> tuple[Any, str]:
    """The expression's value on the row, with its DuckDB type; its failure as a step gives it."""
    import duckdb

    kinds = dict.fromkeys(variables or {}, "scalar")
    made = to_sql(expr, _columns(con), variables=kinds, place="`columns`, `x`")
    sql = f"SELECT {made.sql} AS x FROM t"
    bound = {name: (variables or {})[name] for name in made.scalars}
    try:
        (value,) = con.execute(sql, bound).fetchall()[0]
        (_, kind, *_), *_ = con.execute(f"DESCRIBE {sql}", bound).fetchall()
    except duckdb.Error as exc:
        raise sql_error(exc, sql, bound.values(), made.raises) from None
    return value, kind


@pytest.mark.parametrize(
    ("expr", "value", "kind"),
    [
        # whole numbers: exact, in the columns' own type
        ("seven + 1", 8, "BIGINT"),
        ("seven * two - neg", 21, "BIGINT"),
        ("i32 - 1", 2147483646, "INTEGER"),
        ("i32 + seven", 2147483654, "BIGINT"),
        ("cast(i32, 'bigint') + 1", 2147483648, "BIGINT"),
        ("-neg", 7, "BIGINT"),
        # a division is a DOUBLE whatever it divides, and never cut to a whole number
        ("seven / two", 3.5, "DOUBLE"),
        ("neg / two", -3.5, "DOUBLE"),
        ("floor(neg / two)", -4.0, "DOUBLE"),
        ("price / 3", 3.3333333333333335, "DOUBLE"),
        ("i64 / 1", 9223372036854775808.0, "DOUBLE"),  # which keeps some 15 digits
        # decimals: exact, with the digits after the point of both
        ("price * qty", Decimal("32.5000"), "DECIMAL(18,4)"),
        ("price + 0.1", Decimal("10.10"), "DECIMAL(13,2)"),
        ("price * 0.1", Decimal("1.000"), "DECIMAL(14,3)"),
        ("price - qty", Decimal("6.75"), "DECIMAL(13,2)"),
        ("0.1 + 0.2", Decimal("0.3"), "DECIMAL(3,1)"),
        # a DOUBLE beside anything
        ("d * 2", 3.0, "DOUBLE"),
        ("d + 0.1", 1.6, "DOUBLE"),
        ("price * 0.00001", 0.0001, "DOUBLE"),  # which Python writes with an e
        ("d * price", 15.0, "DOUBLE"),
        ("f * 2", 3.0, "FLOAT"),
        ("f / 2", 0.75, "FLOAT"),
        ("f * price", 15.0, "FLOAT"),
        ("f * d", 2.25, "DOUBLE"),
        # signed and unsigned: a type that holds both
        ("u32 - n", 2, "BIGINT"),
        ("u32 - 5", 0, "UINTEGER"),
        # dates
        ("day + 1", date(2026, 2, 1), "DATE"),
        ("1 + day", date(2026, 2, 1), "DATE"),
        ("day - n", date(2026, 1, 28), "DATE"),
        ("day - since", 30, "BIGINT"),
        ("(day - since) / 7", 30 / 7, "DOUBLE"),
        ("extract('epoch', at - begun) / 60", 90.0, "DOUBLE"),
        # a null on either side
        ("nothing + 1", None, "BIGINT"),
        ("seven - nothing", None, "BIGINT"),
        ("nothing / zero", None, "DOUBLE"),
        ("seven / nothing", None, "DOUBLE"),
        ("-nothing", None, "BIGINT"),
        ("big * 10 + nothing", None, "DOUBLE"),
        # brackets, order and signs
        ("seven - (two - neg)", -2, "BIGINT"),
        ("seven - two - neg", 12, "BIGINT"),
        ("seven + two * neg", -7, "BIGINT"),
        ("(seven + two) * neg", -63, "BIGINT"),
        ("seven / two / two", 1.75, "DOUBLE"),
        ("seven / (two / two)", 7.0, "DOUBLE"),
        ("--seven - -two", 9, "BIGINT"),
        # calls in a calculation, and one in a call
        ("round(price / 3, 2) * 3", 9.99, "DOUBLE"),
        ("round(round(d * 3) * 3) * 3", 45.0, "DOUBLE"),
        ("abs(neg) + length(word)", 8, "BIGINT"),
        ("price * qty > 32 and seven + 1 == 8", True, "BOOLEAN"),
        ("seven + 1 in (7, two * 4)", True, "BOOLEAN"),
        ("case(zero != 0, seven / zero, 0)", 0.0, "DOUBLE"),
        ("seven / nullif(zero, 0)", None, "DOUBLE"),
    ],
)
def test_the_value_and_the_type(con, expr, value, kind):
    assert worked(con, expr) == (value, kind)


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("nan + 1", nan), ("inf + 1", inf), ("inf - inf", nan), ("-inf", -inf), ("inf / 2", inf),
        ("seven / inf", 0.0), ("inf * 10 + big", inf), ("big * 10 + nan", nan),
    ],
)  # fmt: skip
def test_what_was_infinite_or_nan_before_stays_so(con, expr, want):
    value, _ = worked(con, expr)
    assert value == want or (isnan(value) and isnan(want))


@pytest.mark.parametrize(
    "expr",
    [
        "seven / zero",
        "seven / dzero",
        "seven / minus0",
        "price / free",
        "zero / zero",  # NaN to DuckDB, not infinite
        "d / (seven - 7)",
        "1 / round(dzero)",
        "seven + two / zero * 0",
        "seven / (two / zero)",
        "inf / zero",
        "upper(word) == 'X' and seven / zero > 1",
    ],
)
def test_a_division_by_zero_is_an_error_that_names_its_place(con, expr):
    with pytest.raises(HandlerError) as e:
        worked(con, expr)
    assert (e.value.code, e.value.message) == (
        "DIVISION_BY_ZERO",
        "`columns`, `x`: a division by zero",
    )
    assert "safe_divide(a, b)" in e.value.hint


@pytest.mark.parametrize(
    ("expr", "held"),
    [
        ("i8 + 100", "100"),
        ("i8 * i8", "100"),
        ("i32 + 1", "2147483647"),
        ("i32 * i32", "2147483647"),
        ("i64 + 1", "9223372036854775807"),
        ("60 * 60 * 24 * 1000 * 1000", "86400000"),  # INTEGERs, as DuckDB takes them
        ("u32 - 6", "5"),
        ("u8 - 201", "200"),
        ("-u64", "5"),
        ("dear * dear", "999999999999"),
        ("widest + 1", "9999999999"),
        ("big * 10", "1e"),
        ("big + big", "1e"),
        ("-big - big", "1e"),
        ("big * 10 - big * 10", "1e"),  # NaN to DuckDB
        ("d / (big * 10)", "1e"),  # 0 to DuckDB
        ("big / 0.001", "1e"),
        ("bigf * 10", "3e"),
        ("day + 2147483647", "2026"),
        ("round(big) * 10", "1e"),
        # beside NaN and infinity too: a whole number or a decimal has no such value to be
        ("i64 + 1 + nan", "9223372036854775807"),
        ("i64 + 1 + inf", "9223372036854775807"),
        ("dear * dear * dear - inf", "999999999999"),
    ],
)
def test_an_overflow_is_an_error_with_no_value_in_it(con, expr, held):
    with pytest.raises(HandlerError) as e:
        worked(con, expr)
    assert (e.value.code, e.value.message) == (
        "NUMBER_OVERFLOW",
        "`columns`, `x`: a result is too large for its type",
    )
    assert "cast(a, 'bigint')" in e.value.hint and held not in e.value.message + e.value.hint


def test_a_product_with_more_places_than_a_decimal_has_is_an_error_that_says_so(con):
    with pytest.raises(HandlerError) as e:
        worked(con, "fine * fine")
    assert e.value.code == "NUMBER_OVERFLOW" and "after the point" in e.value.message
    assert "fewer" in e.value.hint and "1.5" not in e.value.message


def test_a_rule_whose_calculation_has_the_wrong_types_says_the_way_out_too(con):
    rule = load_rules([{"type": "expect", "expr": "word + digits == 'x5'"}])
    with pytest.raises(HandlerError) as e:
        evaluate(con, "t", rule, datetime.now(UTC), sample=0)
    assert e.value.code == "INVALID_RULES" and "+(VARCHAR, VARCHAR)" in e.value.message
    assert "concat" in e.value.hint


@pytest.mark.parametrize(
    ("expr", "types"),
    [
        ("word + digits", "+(VARCHAR, VARCHAR)"),
        ("digits * 2", "*(VARCHAR"),
        ("yes + 1", "+(BOOLEAN"),
        ("-yes", "-(BOOLEAN)"),
        ("day + since", "+(DATE, DATE)"),
        ("day + seven", "+(DATE, BIGINT)"),
        ("day * 2", "*(DATE"),
        ("day / 2", "/(DATE"),
        ("at + 1", "+(TIMESTAMP"),
        ("listed + 1", "+(INTEGER[]"),
    ],
)
def test_other_types_are_refused_by_their_names_with_the_way_out(con, expr, types):
    with pytest.raises(HandlerError) as e:
        worked(con, expr)
    assert e.value.code == "SQL_ERROR" and types in e.value.message
    assert len(e.value.message) < 300  # and not every type each operator takes
    for way in ("concat", "date_add", "a case", "INTEGER"):
        assert way in e.value.hint


@pytest.mark.parametrize("expr", ["listed + listed", "listed + None", "1 + len(listed + listed)"])
def test_lists_are_not_added(con, expr):
    """DuckDB's `+` joins them."""
    with pytest.raises(HandlerError) as e:
        worked(con, expr)
    assert e.value.code == "EXPRESSION_INVALID" and "`columns`, `x`: " in e.value.message
    assert "concat(a, b)" in e.value.hint
    assert worked(con, "len(concat(listed, listed))") == (2, "BIGINT")


@pytest.mark.parametrize(("value", "want"), [(2, 14), (0.5, 3.5), (None, None)])
def test_a_variable_is_a_number_of_its_value_s_kind(con, value, want):
    assert worked(con, "seven * :rate", {"rate": value})[0] == want


def test_a_variable_that_is_zero_is_a_division_by_zero_too(con):
    with pytest.raises(HandlerError) as e:
        worked(con, "seven / :by", {"by": 0})
    assert e.value.code == "DIVISION_BY_ZERO"


def test_one_row_that_fails_fails_the_rest_and_no_row_does_not(con):
    con.execute("CREATE VIEW many AS SELECT range AS i, range % 1000 AS z FROM range(10000)")
    made = to_sql("i / z", ["i", "z"])
    ok = f"SELECT count(*), sum({made.sql}) FROM many WHERE z != 0"
    assert con.execute(ok).fetchall()[0][0] == 9990
    assert con.execute(f"SELECT {made.sql} FROM many WHERE i < 0").fetchall() == []
    import duckdb

    with pytest.raises(duckdb.InvalidInputException):
        con.execute(f"SELECT {made.sql} FROM many").fetchall()


@pytest.mark.parametrize("terms", [330, 480, 900, 5000])
def test_a_sum_of_any_length_is_worked_out_or_refused(con, terms):
    try:
        assert worked(con, " + ".join(["seven"] * terms)) == (7 * terms, "BIGINT")
    except HandlerError as e:
        assert terms > 330 and e.code in ("EXPRESSION_INVALID", "SQL_ERROR") and "deep" in e.message


@pytest.mark.parametrize("deep", [60, 100, 150, 400])
def test_nested_divisions_are_worked_out_or_refused(con, deep):
    try:
        assert worked(con, "seven / (" * deep + "seven" + ")" * deep)[0] in (1.0, 7.0)
    except HandlerError as e:
        assert deep > 60 and "nested" in e.message and e.hint


def test_long_and_nested_calculations_run_in_time(con):
    start = time.perf_counter()
    assert worked(con, " + ".join(["seven"] * 300)) == (2100, "BIGINT")
    nested = "round(" * 40 + "d" + " * 1)" * 40
    assert worked(con, nested) == (2.0, "DOUBLE")
    divided = "seven / (" * 40 + "seven" + ")" * 40
    assert worked(con, divided)[0] in (1.0, 7.0)
    assert time.perf_counter() - start < 20


def test_an_expect_rule_has_arithmetic_and_names_its_place_by_the_rule(con):
    rules = load_rules([{"type": "expect", "expr": "price * qty == 32.5 and day + 1 > since"}])
    now = datetime.now(UTC)
    (verdict,) = evaluate(con, "t", rules, now, sample=0)
    assert verdict.passed
    for expr, code, said in (
        ("seven / zero > 1", "DIVISION_BY_ZERO", "rule 1 (expect): a division by zero"),
        ("i64 + 1 > 1", "NUMBER_OVERFLOW", "rule 1 (expect): a result is too large for its type"),
    ):
        with pytest.raises(HandlerError) as e:
            evaluate(con, "t", load_rules([{"type": "expect", "expr": expr}]), now, sample=0)
        assert (e.value.code, e.value.message) == (code, said) and e.value.hint


def test_text_that_sql_of_a_person_raises_is_never_kept(con):
    """`error('...')` in a query may hold a row's value: only what toft's own SQL raises is
    known, and by its whole text."""
    import duckdb

    made = to_sql("seven / two", _columns(con))
    for text in ("a division by zero: ' || word || '", "SENTINEL"):
        with pytest.raises(duckdb.InvalidInputException) as e:
            con.execute(f"SELECT error('{text}') FROM t").fetchall()
        kept = sql_error(e.value, "", raises=made.raises)
        assert kept.code == "SQL_ERROR" and "SENTINEL" not in kept.message
        assert "zero" not in kept.message
