"""What the steps of a document keep under a name, `slice` and `var`: whether each name is one of
its own, the order the steps then run in, and what no source may read."""

from __future__ import annotations

import time
from typing import Any

import pytest

from toft_pipeline.document import PipelineDocument

from .running import chain
from .stepping import refusal

ORDERS = {"id": "orders", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []}
IDS = {"id": "cut", "op": "slice", "args": {"name": "ids", "columns": ["id"]}}
BIG = {"id": "cut", "op": "slice", "args": {"name": "big", "columns": ["id", "note"]}}


def step(id: str, op: str, args: dict[str, Any], *inputs: str) -> dict[str, Any]:
    return {"id": id, "op": op, "args": args, "inputs": list(inputs)}


def document(*steps: Any, **vars: Any) -> PipelineDocument:
    return PipelineDocument.from_dict(chain(*steps, vars=vars))


def order(*steps: Any, **vars: Any) -> list[str]:
    made = document(*steps, **vars)
    made.validate()
    return [str(one.id) for one in made.order()]


def said(*steps: Any, **vars: Any) -> str:
    """What is wrong with the pipeline: the message, once it has a hint and no more is said."""
    error = refusal(document(*steps, **vars).validate)
    assert error.code == "INVALID_PIPELINE" and error.hint
    return error.message


# -- the order -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reader",
    [
        step("few", "filter", {"expr": "id in :ids"}, "orders"),
        step("few", "filter", {"expr": "id not in :ids and amount > 1"}, "orders"),
        step("few", "add", {"columns": {"is": "id in :ids"}}, "orders"),
        step("few", "sql", {"query": "select * from input where id in :ids"}, "orders"),
        step("few", "slice", {"name": "x", "where": "id in :ids", "columns": ["id"]}, "orders"),
    ],
)
def test_a_step_runs_after_the_one_that_makes_what_it_names(reader):
    assert order(reader, {**IDS, "inputs": ["orders"]}, ORDERS) == ["orders", "cut", "few"]
    late = {"id": "since", "op": "var", "args": {"name": "ids", "value": [1]}, "inputs": []}
    assert order(ORDERS, reader, late) == ["orders", "since", "few"]


@pytest.mark.parametrize(
    "reader",
    [
        step("few", "sql", {"query": "select * from input join BIG using (id)"}, "orders"),
        step("few", "sql", {"query": 'select * from input, "big"'}, "orders"),
        step("few", "join", {"on": ["id"]}, "orders", "big"),
        step("few", "lookup", {"column": "id", "value": "note", "to": "n"}, "orders", "big"),
        step("few", "sort", {"by": ["id"]}, "big"),
    ],
)
def test_a_step_runs_after_the_slice_whose_table_it_reads(reader):
    assert order(reader, {**BIG, "inputs": ["orders"]}, ORDERS) == ["orders", "cut", "few"]


def test_steps_in_a_working_order_stay_in_it():
    few = step("few", "filter", {"expr": "id in :ids and id > :least"}, "orders")
    least = {"id": "least", "op": "var", "args": {"name": "least", "value": 1}, "inputs": []}
    steps = (least, ORDERS, {**IDS, "inputs": ["orders"]}, few)
    assert order(*steps) == ["least", "orders", "cut", "few"]


def test_a_name_in_a_text_or_a_comment_or_after_a_dot_is_no_table():
    query = "select 'big' as a, i.big as b from input as i -- big"
    names = step("names", "sql", {"query": query}, "orders")
    assert order(ORDERS, names, {**BIG, "inputs": ["names"]}) == ["orders", "names", "cut"]


def test_a_cycle_through_a_name_says_the_name():
    few = step("few", "filter", {"expr": "id in :ids"}, "orders")
    assert said(ORDERS, few, {**IDS, "inputs": ["few"]}) == (
        "2 steps wait for each other: `few` -> `cut` -> `few` (`few` reads `:ids`, which `cut` "
        "makes)"
    )
    query = step("few", "sql", {"query": "select id, note from input join big using (id)"})
    assert "(`few` reads `big`, which `cut` makes)" in said(
        ORDERS, {**query, "inputs": ["orders"]}, {**BIG, "inputs": ["few"]}
    )


def test_a_slice_that_reads_its_own_name_is_refused():
    own = {**IDS, "args": {**IDS["args"], "where": "id in :ids"}, "inputs": ["orders"]}
    assert said(ORDERS, own) == "step `cut` waits for itself: it reads `:ids`, which it makes"


def test_an_input_in_a_cycle_through_a_name_is_named_too():
    first = {"id": "a", "op": "slice", "args": {"name": "x", "columns": ["id"], "where": "id > :y"}}
    second = {"id": "b", "op": "slice", "args": {"name": "y", "columns": ["id"], "scalar": True}}
    second["args"] = {**second["args"], "where": "id in :x"}
    message = said(ORDERS, {**first, "inputs": ["orders"]}, {**second, "inputs": ["orders"]})
    assert "`a` -> `b` -> `a`" in message
    assert "`b` reads `:x`, which `a` makes" in message
    assert "`a` reads `:y`, which `b` makes" in message


# -- the names -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["ids", "IDS", "Ids"])
def test_a_name_is_kept_once_in_whatever_case(name):
    var = {"id": "v", "op": "var", "args": {"name": name, "value": [1]}, "inputs": []}
    cut = {**IDS, "inputs": ["orders"]}
    assert said(ORDERS, cut, var) == (
        f"step `v` (var): it makes `{name}`, and step `cut` makes `ids`"
        if name != "ids"
        else "step `v` (var): it makes `ids`, and so does step `cut`"
    )
    assert "`vars`" in said(ORDERS, cut, **{name: [1]})


@pytest.mark.parametrize("name", ["", "1a", "a b", "a-b", "é", "a" * 65, "$x", ":x"])
def test_a_name_that_no_expression_could_write_is_refused_without_it(name):
    for made in ({**IDS["args"], "name": name}, {**BIG["args"], "name": name}):
        message = said(ORDERS, {**IDS, "args": made, "inputs": ["orders"]})
        assert message == "step `cut` (slice): `name` breaks the rule for the name of a variable"
    var = {"id": "v", "op": "var", "args": {"name": name, "value": 1}, "inputs": []}
    assert "(var): `name` breaks the rule" in said(ORDERS, var)


@pytest.mark.parametrize("name", ["orders", "ORDERS", "cut"])
def test_a_table_is_not_called_as_a_step_is(name):
    cut = {**BIG, "args": {**BIG["args"], "name": name}, "inputs": ["orders"]}
    message = said(ORDERS, cut)
    assert message.startswith(f"step `cut` (slice): its table `{name}` is called as step ")
    # a variable may be: `:orders` is no table
    ids = {**IDS, "args": {**IDS["args"], "name": name}, "inputs": ["orders"]}
    few = step("few", "filter", {"expr": f"id in :{name}"}, "orders")
    assert order(ORDERS, ids, few) == ["orders", "cut", "few"]


@pytest.mark.parametrize("name", ["input", "Input", "input_1", "INPUT_12"])
def test_a_table_is_not_called_as_an_input_is_by_its_place(name):
    cut = {**BIG, "args": {**BIG["args"], "name": name}, "inputs": ["orders"]}
    assert "`name` is what a `sql` step calls its inputs" in said(ORDERS, cut)


def test_a_slice_s_id_is_no_input_and_the_refusal_says_what_is():
    few = step("few", "limit", {"n": 1}, "cut")
    message = said(ORDERS, {**IDS, "inputs": ["orders"]}, few)
    assert message == "step `few`: its input `cut` keeps its rows as `:ids`, beside the chain"
    message = said(ORDERS, {**BIG, "inputs": ["orders"]}, few)
    assert message == "step `few`: its input `cut` keeps its rows as `big`, beside the chain"
    error = refusal(document(ORDERS, {**BIG, "inputs": ["orders"]}, few).validate)
    assert "`big`" in error.hint
    var = {"id": "v", "op": "var", "args": {"name": "x", "value": 1}, "inputs": []}
    assert "`v` keeps its value as `:x`" in said(ORDERS, var, step("few", "limit", {"n": 1}, "v"))


@pytest.mark.parametrize("name", ["bigg", "Big"])
def test_an_unknown_input_is_told_of_a_table_close_to_it(name):
    few = step("few", "join", {"on": ["id"]}, "orders", name)
    error = refusal(document(ORDERS, {**BIG, "inputs": ["orders"]}, few).validate)
    assert "Did you mean `big`?" in error.hint


def test_a_table_is_read_by_its_name_and_no_colon():
    few = step("few", "filter", {"expr": "id in :big"}, "orders")
    error = refusal(document(ORDERS, {**BIG, "inputs": ["orders"]}, few).validate)
    assert "`big` is a temporary table, and no variable" in error.message
    few = step("few", "sql", {"query": "select * from :big"}, "orders")
    error = refusal(document(ORDERS, {**BIG, "inputs": ["orders"]}, few).validate)
    assert "`big` is a temporary table, and no variable" in error.message


@pytest.mark.parametrize("op", [{**IDS, "inputs": ["orders"]}, {**BIG, "inputs": ["orders"]}])
def test_a_bind_of_a_source_is_not_called_as_a_step_s_name(op):
    name = op["args"]["name"]
    args = {"profile": "erp", "query": f"select * from t where a = :{name}", "binds": {name: 1}}
    source = {"id": "s", "op": "source", "args": args, "inputs": []}
    assert f"bind `{name}` has the name of" in said(source, ORDERS, op)


# -- a constant ----------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [{"a": 1}, [[1]], [1, "a"]])
def test_a_constant_is_one_value_or_a_list_of_one_type(value):
    var = {"id": "v", "op": "var", "args": {"name": "x", "value": value}, "inputs": []}
    assert said(ORDERS, var).startswith("step `v` (var): ")


def test_a_constant_named_after_a_secret_holds_no_text():
    var = {"id": "v", "op": "var", "args": {"name": "api_token", "value": "abc"}, "inputs": []}
    message = said(ORDERS, var)
    assert "is named after a credential and holds a text" in message and "abc" not in message
    var["args"]["value"] = None
    assert order(ORDERS, var) == ["orders", "v"]


# -- no source reads one -------------------------------------------------------------------------


def sources() -> list[tuple[str, dict[str, Any]]]:
    query = "select * from t where a = :a"
    return [
        ("source", {"profile": "erp", "query": query, "binds": {"a": ":x"}}),
        ("source", {"profile": "erp", "query": query, "binds": {"a": "{{X}}"}}),
        ("source", {"profile": "erp", "query": "select ':y' from t where a > :x -- it's"}),
        ("source", {"profile": "erp", "query": "select a::text from t where a>:X and b = 1"}),
        ("source", {"profile": "erp", "saved_query": "late", "binds": {"a": ":x"}}),
        ("api", {"profile": "crm", "path": "/orders/:x"}),
        ("api", {"profile": "crm", "path": "/orders", "params": {"since": ":x"}}),
        ("api", {"profile": "crm", "path": "/orders", "params": {":x": "a"}}),
        ("api", {"profile": "crm", "path": "/orders/{{ x }}"}),
        ("api", {"profile": "crm", "path": "/orders", "params": {"since": "from {{x}} on"}}),
        ("file", {"scope": "inputs", "path": "day/:x.csv"}),
        ("file", {"scope": "inputs", "path": "day_{{x}}.csv"}),
        ("lake", {"table": "sales.orders@:x"}),
        ("slice", {"name": "cut", "from_": "sales.:x", "columns": ["id"]}),
    ]


@pytest.mark.parametrize(("op", "args"), sources())
@pytest.mark.parametrize("made", ["vars", "var", "slice"])
def test_a_source_that_names_a_variable_is_refused(op, args, made):
    source = {"id": "far", "op": op, "args": args, "inputs": []}
    steps: list[Any] = [ORDERS, source]
    vars = {}
    if made == "vars":
        vars = {"x": 1}
    elif made == "var":
        steps.append({"id": "v", "op": "var", "args": {"name": "x", "value": 1}, "inputs": []})
    else:
        steps.append({**IDS, "args": {**IDS["args"], "name": "x"}, "inputs": ["orders"]})
    error = refusal(document(*steps, **vars).validate)
    assert error.message.startswith(f"step `far` ({op}): ")
    assert "the variable `x`, and no variable reaches a source" in error.message
    assert ("binds=" in error.hint) == (op in ("source", "api"))  # no other op has them


@pytest.mark.parametrize(
    "args",
    [
        {"query": "select ':x' as a, \":x\" as b from t -- not :x\n /* nor :x */"},
        {"query": "select a::x, b[1:x], [:x] as c, 'b' :x from t"},
        {"query": "select $$ :x $$, E'it\\' :x' from t"},  # PostgreSQL's texts
        {"query": "select q'[it's :x]' from t"},  # Oracle's
        {"query": "select 'never ended :x"},  # what it is, the source says
        {"query": "select a from t where a = :a", "binds": {"a": "from :x on"}},
        {"path": "/orders", "params": {"at": "10:30", "to": ":late", "f": "{x}", "g": "a:x"}},
        {"path": "/orders", "params": {"h": "::x", "i": ":xy", "j": "at 10 :x"}},
    ],
)
def test_text_that_names_no_variable_is_sent_as_it_is(args):
    """Of a query, what is a bind on no platform, or not on each: the run knows which it is."""
    op = "source" if "query" in args else "api"
    given = {"profile": "erp", **args}
    made = document({"id": "far", "op": op, "args": given, "inputs": []}, x=1)
    made.validate()
    assert made.steps[0].to_dict()["args"] == given


# -- a slice that is wrong itself ------------------------------------------------------------------


@pytest.mark.parametrize(
    "reader",
    [
        step("last", "union", {}, "orders", "big"),
        step("last", "filter", {"expr": "id in :big"}, "orders"),
        step("last", "sql", {"query": "select * from big"}, "orders"),
    ],
)
def test_a_slice_with_a_wrong_arg_is_told_of_before_what_reads_it(reader):
    """What it makes is not known then, so the step after it would seem to name nothing."""
    wrong = {**BIG, "args": {"name": "big", "colums": ["id"]}, "inputs": ["orders"]}
    message = said(ORDERS, reader, wrong)
    assert message.startswith("step `cut` (slice): unknown parameter `colums`"), message


def test_a_document_with_many_names_is_read_in_good_time():
    """2,000 tables, and as many queries that each name one."""
    tables = [step(f"c{n}", "slice", {"name": f"t{n}"}, "orders") for n in range(2_000)]
    queries = [
        step(f"q{n}", "sql", {"query": f"select * from orders, t{n}"}, "orders")
        for n in range(2_000)
    ]
    made = document(ORDERS, *queries, *tables)
    started = time.perf_counter()
    made.validate()
    assert time.perf_counter() - started < 20  # some two seconds alone
    assert str(made.order()[1].id) == "c0"
