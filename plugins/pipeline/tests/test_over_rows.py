"""The calls over many rows, `sum(price * qty)`: how one is read, and what is refused with which
hint, before any SQL."""

from __future__ import annotations

import pytest

from toft.core.dsl import AGGREGATES, WINDOW_FUNCTIONS, ExpressionError
from toft_pipeline.names import expressions, variables_named
from toft_pipeline.ops import OPS
from toft_pipeline.over_rows import RowsCall, read_call

AT = "`agg`, `total`"


@pytest.mark.parametrize(
    ("text", "call"),
    [
        ("sum(price * qty)", RowsCall("sum", "price * qty")),
        ("count(*)", RowsCall("count")),
        ("count(x)", RowsCall("count", "x")),
        ("count_distinct(x)", RowsCall("count_distinct", "x")),
        ("row_number()", RowsCall("row_number")),
        ("lag(x)", RowsCall("lag", "x", 1)),
        ("lead(x, 12)", RowsCall("lead", "x", 12)),
        ("moving_avg(coalesce(x, 0), 7)", RowsCall("moving_avg", "coalesce(x, 0)", 7)),
    ],
)
def test_a_call_is_its_function_the_expression_it_takes_and_its_count(text, call):
    assert read_call(text, AT) == call


@pytest.mark.parametrize(
    ("text", "hint"),
    [
        ("sum(a) / count(a)", "one call"),
        ("sum", "one call"),
        ("sum()", "Write sum(x)."),
        ("sum(a, b)", "Write sum(x)."),
        ("sum(a,)", "Write sum(x)."),
        ("sum(*)", "Write sum(x)"),
        ("count()", "Write count(x) or count(*)."),
        ("rank(x)", "Write rank()."),
        ("moving_avg(x)", "Write moving_avg(x, n)."),
        ("moving_avg(x, 0)", "moving_avg(x, 3)"),
        ("lag(x, -1)", "lag(x, 3)"),
        ("lag(x, n)", "lag(x, 3)"),
        ("lag(x, 1.5)", "lag(x, 3)"),
        ("lag(x, 99999999999999999999)", "lag(x, 3)"),
        ("summ(x)", "Did you mean sum"),
        ("SUM(x)", "Did you mean sum"),
        ("round(x)", "`add` step"),
        (7, "non-empty"),
    ],
)
def test_what_is_no_such_call_is_refused_with_what_to_write(text, hint):
    with pytest.raises(ExpressionError) as e:
        read_call(text, AT)
    assert e.value.message.startswith(f"{AT}: ")
    assert hint in f"{e.value.message} {e.value.hint}"


def test_each_function_is_read_as_it_is_written():
    for name in (*AGGREGATES, *WINDOW_FUNCTIONS):
        with pytest.raises(ExpressionError) as e:
            read_call(f"{name}(a, 1, 2, 3)", AT)
        written = str(e.value.hint).removeprefix("Write ").removesuffix(".").split(" or ")[0]
        assert read_call(written.replace("n)", "2)"), AT).name == name


def test_a_window_function_is_none_of_a_group_s():
    with pytest.raises(ExpressionError) as e:
        read_call("cumsum(x)", AT, AGGREGATES)
    assert "`window`" in str(e.value.hint)


def test_the_expression_in_a_call_is_one_of_the_step_s_with_its_place():
    op = OPS["group_by"]
    args = {"keys": ["day"], "agg": {"n": "count(*)", "paid": "sum(case(id in :ids, x, 0))"}}
    assert [*expressions(op, args)] == [("`agg`, `paid`", "case(id in :ids, x, 0)")]
    assert [*variables_named(op, args)] == [("`agg`, `paid`", "ids")]
