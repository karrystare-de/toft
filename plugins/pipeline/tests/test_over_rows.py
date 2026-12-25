"""The calls over many rows, `sum(price * qty)`: how one is read, and what is refused with which
hint, before any SQL."""

from __future__ import annotations

import ast
import re

import pyarrow as pa
import pytest

from toft.core.dsl import AGGREGATES, WINDOW_FUNCTIONS, ExpressionError
from toft.core.errors import HandlerError
from toft_pipeline.document import PipelineDocument
from toft_pipeline.names import expressions, variables_named
from toft_pipeline.ops import OPS
from toft_pipeline.over_rows import RowsCall, rows_call

from .conftest import ok
from .running import Look, chain, run
from .stepping import SECRET, all_refuse, refusal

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
    assert rows_call(text, AT) == call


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
        ("lag(x, 9999999999999999999)", "lag(x, 3)"),  # as many digits as a BIGINT may have
        ("summ(x)", "Did you mean sum"),
        ("SUM(x)", "Did you mean sum"),
        ("round(x)", "`add` step"),
        (7, "non-empty"),
    ],
)
def test_what_is_no_such_call_is_refused_with_what_to_write(text, hint):
    with pytest.raises(ExpressionError) as e:
        rows_call(text, AT)
    assert e.value.message.startswith(f"{AT}: ")
    assert hint in f"{e.value.message} {e.value.hint}"


def test_each_function_is_read_as_it_is_written():
    for name in (*AGGREGATES, *WINDOW_FUNCTIONS):
        with pytest.raises(ExpressionError) as e:
            rows_call(f"{name}(a, 1, 2, 3)", AT)
        written = str(e.value.hint).removeprefix("Write ").removesuffix(".").split(" or ")[0]
        assert rows_call(written.replace("n)", "2)"), AT).name == name


def test_a_window_function_is_none_of_a_group_s():
    with pytest.raises(ExpressionError) as e:
        rows_call("cumsum(x)", AT, AGGREGATES)
    assert "`window`" in str(e.value.hint)


def test_the_expression_in_a_call_is_one_of_the_step_s_with_its_place():
    op = OPS["group_by"]
    args = {"keys": ["day"], "agg": {"n": "count(*)", "paid": "sum(case(id in :ids, x, 0))"}}
    assert [*expressions(op, args)] == [("`agg`, `paid`", "case(id in :ids, x, 0)")]
    assert [*variables_named(op, args)] == [("`agg`, `paid`", "ids")]


# -- in a pipeline ----------------------------------------------------------------------------

BY_ID = {"order_by": ["id"]}
LAKE = {"id": "rows", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []}


def refused_at_save(op: str, args: dict[str, object]) -> HandlerError:
    known = {"id": "known", "op": "select", "args": {"columns": ["id", "amount"]}}
    steps = [LAKE, known | {"inputs": ["rows"]}]
    steps.append({"id": "it", "op": op, "args": args, "inputs": ["known"]})
    with pytest.raises(HandlerError) as e:
        PipelineDocument.from_dict(chain(*steps, vars={"least": 1})).validate()
    assert e.value.code == "INVALID_PIPELINE" and e.value.message.startswith(f"step `it` ({op}): ")
    return e.value


@pytest.mark.parametrize(
    ("op", "args", "place", "hint"),
    [
        (
            "window",
            {"order_by": ["id"], "outputs": {"x": "cumsun(id)"}},
            "`outputs`, `x`",
            "cumsum",
        ),
        ("window", {"order_by": ["id"], "outputs": {"x": "cumsum(ids)"}}, "`outputs`, `x`", "id"),
        ("window", {"order_by": ["id"], "outputs": {"x": "round(id)"}}, "`outputs`, `x`", "`add`"),
        ("group_by", {"keys": ["id"], "agg": {"x": "summ(id)"}}, "`agg`, `x`", "sum"),
        ("group_by", {"keys": ["id"], "agg": {"x": "sum(id"}}, "`agg`, `x`", "bracket"),
        ("group_by", {"keys": ["id"], "agg": {"x": "sum(id > :most)"}}, "`agg`, `x`", "`vars`"),
        (
            "group_by",
            {"keys": ["id"], "agg": {"x": "sum(avg(id))"}},
            "`agg`, `x`",
            "before this one",
        ),
        ("pivot", {"on": "id", "values": [1], "agg": "sum(amunt)"}, "`agg`", "amount"),
        ("filter", {"expr": "sum(amount) > 1"}, "`expr`", "`group_by`"),
        ("add", {"columns": {"n": "row_number()"}}, "`columns`, `n`", "`window`"),
    ],
)
def test_a_wrong_call_is_refused_as_the_pipeline_is_saved(op, args, place, hint):
    error = refused_at_save(op, args)
    assert f"({op}): {place}: " in error.message and hint in str(error.hint)


HEADED = pa.table(
    {"Đơn giá": [1, None, 3], "a b": [1, 1, 2], "qty": [1, 2, 3], "don_gia": [0, 0, 0]}
)
OVER = [
    ("group_by", lambda call: {"keys": [], "agg": {"x": call}}),
    ("group_by", lambda call: {"keys": ["qty"], "agg": {"x": call}, "rollup": True}),
    ("pivot", lambda call: {"on": "qty", "values": [1, 2, 3], "agg": call}),
    ("window", lambda call: {"order_by": ["qty"], "outputs": {"x": call}}),
]


@pytest.mark.parametrize(("op", "args"), OVER)
@pytest.mark.parametrize(
    ("call", "renames", "then"),
    [
        ('count("Đơn giá")', {"Đơn giá": "don_gia_2"}, "don_gia_2"),
        ("""sum('đơn giá')""", {"Đơn giá": "don_gia_2"}, "don_gia_2"),
        ("""sum(cast("Đơn giá", 'double'))""", {"Đơn giá": "don_gia_2"}, "don_gia_2"),
        ('min("a b")', {"a b": "a_b"}, "a_b"),
    ],
)
def test_a_column_in_quotes_is_a_text_and_the_hint_says_how_to_use_it(
    lakes, op, args, call, renames, then
):
    """It gave the count of the rows, and `a b` for the least of the column `a b`."""
    assert "it names no column" in all_refuse(lakes, HEADED, op, **args(call))
    hint = str(refusal(lambda: getattr(lakes.pipeline, op)(HEADED, **args(call))).hint)
    line = re.search(r"rename\(columns=(\{.*?\})\)", hint)
    assert line and ast.literal_eval(line[1]) == renames and f"write {then} without" in hint
    renamed = lakes.pipeline.rename(HEADED, columns=renames)
    assert getattr(lakes.pipeline, op)(renamed, **args(f"count({then})")).num_rows


def test_a_call_that_names_no_column_is_refused_whatever_it_takes(lakes):
    table = pa.table({"qty": [1, 2]})
    for of in ("1", "'x'", "None", "1 + 1", "coalesce(None, 1)", '"no such column"'):
        said = all_refuse(lakes, table, "group_by", keys=[], agg={"x": f"count({of})"})
        assert said.startswith("`agg`, `x`: it names no column")
    error = refusal(lambda: lakes.pipeline.group_by(table, [], {"x": "sum('qty')"}))
    assert "write qty without quotes" in str(error.hint)
    error = refusal(lambda: lakes.pipeline.group_by(table, [], {"x": f"count('{SECRET}')"}))
    assert "count(*)" in str(error.hint)
    lake = {"id": "it", "op": "group_by", "args": {"keys": [], "agg": {"x": "sum(:n)"}}}
    unknown = chain(LAKE, lake | {"inputs": ["rows"]}, vars={"n": 1})  # whose columns are not known
    error = refusal(lambda: PipelineDocument.from_dict(unknown).validate())
    assert error.code == "INVALID_PIPELINE" and "it names no column" in error.message


def test_a_call_reads_variables_lists_and_lookups_as_an_expression_does(lakes):
    ok(lakes.dispatch("lookups.set", name="rate", data=2))
    steps = (
        LAKE,
        {"id": "few", "op": "var", "args": {"name": "few", "value": [1, 4]}, "inputs": []},
        {
            "id": "sums",
            "op": "group_by",
            "inputs": ["rows"],
            "args": {
                "keys": [],
                "agg": {
                    "few": "sum(case(id in :few, id, 0))",
                    "above": "sum(case(id > :least, 1, 0))",
                    "twice": "max(id * lookup('rate'))",
                },
            },
        },
        ("look", {}),
    )
    ok(run(lakes, *steps, vars={"least": 2}))
    assert Look.seen[-1].table.to_pylist() == [{"above": 3, "few": 5, "twice": 10}]


def test_a_step_waits_for_what_its_calls_read_wherever_that_stands(lakes):
    args = {"keys": [], "agg": {"few": "count(case(id in :few, id, None))"}}
    cut = {"name": "few", "columns": ["id"], "where": "id < 3"}
    steps = (
        LAKE,
        {"id": "sums", "op": "group_by", "args": args, "inputs": ["rows"]},
        ("look", {}),
        {"id": "cut", "op": "slice", "args": cut, "inputs": ["rows"]},
    )
    ok(run(lakes, *steps))
    assert Look.seen[-1].table["few"].to_pylist() == [3]  # ids 0, 1 and 2


def test_a_dry_run_says_that_a_total_is_of_the_first_rows(lakes):
    steps = (
        {"id": "many", "op": "numbers", "args": {"n": 30}},
        ("group_by", {"keys": [], "agg": {"n": "count(*)"}}),
    )
    report = run(lakes, *steps, dry_run=True, rows=10).report
    assert [step["first_rows"] for step in report["steps"]] == [10, 10]
    assert ok(run(lakes, *steps))["steps"][1]["first_rows"] is None
