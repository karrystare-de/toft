"""`pipeline.named`: what a pipeline's document names outside itself, wherever it stands, and the
document as a level calls its own things. A copy of a pipeline in another level goes by it."""

from __future__ import annotations

import json
from typing import Any

import pytest

from toft.core.params import FieldInfo, describe
from toft_pipeline.ops import OPS, Op

from .conftest import ok, refused

MARKER = "MARKER-VALUE-5b2e"

# the args of each op that name nothing outside the pipeline. An arg that is new goes here, or its
# field says what it names: `complete`, `revision_of` or `lookups` (`toft.dispatch.given_names`)
READS = ("format", "columns", "csv", "excel", "json", "xml", "max_rows")
NAMES_NOTHING = {
    "add": (),
    "api": ("method", "binds", "repeat_post", "paginate", *READS),
    "blank_to_null": ("columns",),
    "cagr": ("start", "end", "periods", "out"),
    "cast": ("columns", "on_error"),
    "check": ("rules",),  # a rule of another table is refused, and an `expect` reads no lookup
    "dedupe": ("keys", "keep", "order_by"),
    "drop": ("columns",),
    "drop_empty_rows": (),
    "explode": ("column",),
    "file": ("path", "add_file_column", *READS),  # the path is in the scope
    "fill_null": ("columns",),
    "filter": (),
    "group_by": ("keys", "rollup", "cube", "grouping_sets"),
    "join": ("on", "how", "suffix"),
    "json_explode": ("column", "path"),  # a path in a text, no file's
    "json_flatten": ("column", "prefix", "depth", "keys"),
    "lake": (),
    "limit": ("n",),
    "lookup": ("column", "mapping", "key", "value", "to", "on_missing"),
    "map": ("keep",),
    "pct_change": ("column", "order_by", "out", "per"),
    "pivot": ("on", "values"),
    "ratio_to_total": ("column", "out", "per"),
    "rename": ("columns",),
    "reorder": ("columns",),
    "sample": ("n", "fraction", "seed"),
    "select": ("columns",),
    "slice": ("name", "columns", "offset", "length", "distinct", "scalar"),
    "sort": ("by", "descending"),
    "source": ("query", "binds", "max_rows", "oracle", "postgres"),  # the SQL is a database's
    "sql": ("query",),  # it reads its inputs and the pipeline's own tables alone
    "standardize_case": ("columns", "case"),
    "top_n": ("n", "by", "per"),
    "trim": ("columns",),
    "union": ("by_name",),
    "unpivot": ("columns", "name", "value"),
    "var": ("name", "value"),
    "window": ("order_by", "per", "descending"),
    "write": ("mode", "keys"),
    "xml_explode": ("column", "path", "fields"),
    "xml_get": ("column", "path", "out"),
}
REAL = dict(OPS)
ARGS = [(op, one) for op in REAL.values() for one in describe(op.args)]
NAMES_ONE = [(op, one) for op, one in ARGS if one.name not in NAMES_NOTHING.get(op.name, ())]


def said(s: Any, document: dict[str, Any]) -> dict[str, Any]:
    return ok(s.read("pipeline.named", document=document))


def of(*steps: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"schema_version": 1, "name": "daily", "steps": list(steps), **more}


def test_every_arg_of_every_op_is_said_to_name_something_or_nothing():
    """One that is new is in neither list, so whoever adds it says which it is."""
    assert sorted(NAMES_NOTHING) == sorted(REAL)
    assert {op.name: () for op in REAL.values()} == {
        name: tuple(set(args) - {one.name for one in describe(REAL[name].args)})
        for name, args in NAMES_NOTHING.items()
    }
    unsaid = [
        f"{op.name}.{one.name}"
        for op, one in NAMES_ONE
        if not (one.complete or one.revision_of or one.lookups)
        if one.name not in (*op.expressions, *op.calls)
    ]
    assert unsaid == []


@pytest.mark.parametrize(
    ("op", "arg"), NAMES_ONE, ids=[f"{op.name}.{one.name}" for op, one in NAMES_ONE]
)
def test_what_an_arg_names_is_found_and_is_the_level_s_own(s, op: Op, arg: FieldInfo):
    """Of every op and each of its args that names something."""
    value, found = _named(op, arg)
    document = of({"id": "s1", "op": op.name, "inputs": [], "args": {"other": 1, **value}})
    told = said(s, document)
    (one,) = told["names"]
    assert (one["type"], one["name"]) == (found, "personal:rate")
    (step,) = told["document"]["steps"]
    if arg.revision_of is None:
        assert "personal:" not in json.dumps(step) and "rate" in json.dumps(step["args"])
    else:
        assert arg.name not in step["args"]
    assert step["args"]["other"] == 1 and (step["id"], step["op"]) == ("s1", op.name)
    assert [n["name"] for n in said(s, told["document"])["names"]] == ["rate"]


def _named(op: Op, arg: FieldInfo) -> tuple[dict[str, Any], str]:
    """Args of `op` in which `arg` names something of personal's, and the type of that."""
    if arg.name in op.expressions:
        text = "a > lookup('personal:rate')"
        return {arg.name: {"b": text} if arg.name == "columns" else text}, "lookup"
    if arg.name in op.calls:
        return {arg.name: {"b": "sum(case(a > lookup('personal:rate'), qty, 0))"}}, "lookup"
    if arg.lookups:
        hole = "{{lookup:personal:rate}}"
        return {arg.name: f"v1/{hole}" if arg.name == "path" else {"a": [hole]}}, "lookup"
    if arg.revision_of is not None:
        named = next(one for one in describe(op.args) if one.name == arg.revision_of)
        assert named.complete is not None
        return {named.name: "personal:rate", arg.name: 2}, named.complete
    assert arg.complete is not None
    return {arg.name: "personal:rate"}, arg.complete


def test_the_whole_document_names_these(s):
    document = of(
        {"op": "source", "args": {"profile": "shop", "saved_query": "rates", "rev": 2,
                                  "sha256": "ab"}},
        {"op": "lake", "args": {"table": "personal:raw.orders@3"}},
        {"op": "slice", "inputs": [], "args": {"name": "ids", "from_": "raw.customers@1",
                                               "where": "qty > lookup('least')"}},
        {"op": "add", "args": {"columns": {"vat": "qty * lookup('personal:vat')",
                                           "all": "lookup('least') + lookup('vat')"}}},
        {"op": "write", "args": {"table": "out.sales"}},
        {"op": "lake", "args": {"table": "personal:raw.orders@3"}},
        runtime="personal:etl", vars={"day": "lookup('no')"}, description="{{lookup:no}}",
    )  # fmt: skip
    told = said(s, document)
    assert [(n["type"], n["name"], n["revision"]) for n in told["names"]] == [
        ("runtime", "personal:etl", None),
        ("profile", "shop", None),
        ("query", "rates", "2"),
        ("lake_table", "personal:raw.orders", "3"),
        ("lake_table", "raw.customers", "1"),
        ("lookup", "least", None),
        ("lookup", "personal:vat", None),
        ("lookup", "vat", None),
        ("lake_table", "out.sales", None),
    ]
    own = told["document"]
    assert own.keys() == document.keys() and own["vars"] == document["vars"]
    assert own["runtime"] == "etl"
    assert [step["args"] for step in own["steps"]] == [
        {"profile": "shop", "saved_query": "rates"},
        {"table": "raw.orders"},
        {"name": "ids", "from_": "raw.customers", "where": "qty > lookup('least')"},
        {"columns": {"vat": "qty * lookup('vat')", "all": "lookup('least') + lookup('vat')"}},
        {"table": "out.sales"},
        {"table": "raw.orders"},
    ]


@pytest.mark.parametrize(
    ("reads", "made"),
    [
        ((), True),
        (({"op": "lake", "args": {"table": "raw.orders"}},), True),
        (({"op": "lake", "args": {"table": "Out.Sales@2"}},), False),
        (({"op": "slice", "args": {"name": "ids", "from_": "out.sales"}},), False),
    ],
)
@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("mode", ["append", "overwrite", "merge"])
def test_a_table_that_a_pipeline_only_writes_is_made_by_its_run(s, reads, made, first, mode):
    """A run is planned before any step writes, so one that is read must be there."""
    write = {"op": "write", "args": {"table": "out.sales", "mode": mode}}
    told = said(s, of(*(write, *reads) if first else (*reads, write)))
    names = {n["name"]: n["made"] for n in told["names"]}
    assert names.pop("out.sales") is made
    assert not any(names.values())


@pytest.mark.parametrize(
    ("written", "own"),
    [
        ("sum(lookup('personal:a') * qty)", "sum(lookup('a') * qty)"),
        ("lag(case(x == ') , (', lookup('personal:a'), 1), 2)",
         "lag(case(x == ') , (', lookup('a'), 1), 2)"),
        ("max(\n  qty  # (all\n  - lookup('personal:a')\n)",
         "max((qty  # (all\n  - lookup('a')\n))"),
        ("sum( lookup('a')*x )", "sum( lookup('a')*x )"),  # nothing of personal's: as written
        ("count( * )", "count( * )"),
        ("sum(x) + lookup('personal:a')", "sum(x) + lookup('personal:a')"),  # no one call
        ("median(lookup('personal:a'))", "median(lookup('a'))"),  # one that this toft has not
    ],
)  # fmt: skip
@pytest.mark.parametrize("shape", [lambda one: one, lambda one: [one], lambda one: {"n": one}])
def test_a_lookup_in_a_call_over_many_rows(s, written, own, shape):
    """`agg` and `outputs` hold such calls: one, a list of them, or a mapping of a name to each."""
    told = said(s, of({"op": "group_by", "args": {"keys": ["k"], "agg": shape(written)}}))
    (step,) = told["document"]["steps"]
    assert step["args"] == {"keys": ["k"], "agg": shape(own)}
    one_call = "lookup(" in own and not written.startswith("sum(x)")
    names = [one["name"].removeprefix("personal:") for one in told["names"]]
    assert names == (["a"] if one_call else [])


@pytest.mark.parametrize(
    "steps",
    [
        None,
        7,
        [None, 3, "personal:x"],
        [{"op": 7, "args": {"table": "a.b"}}, {"args": {"table": "a.b"}}],
        [{"op": "lake", "args": ["personal:a.b"]}, {"op": "lake"}],
        [{"op": "gone", "args": {"table": "personal:a.b"}}],
        [{"op": "filter", "args": {"expr": 7}}, {"op": "filter", "args": {"expr": "a > lookup("}}],
        [{"op": "add", "args": {"columns": 7}}, {"op": "add", "args": {"columns": {"a": None}}}],
        [{"op": "group_by", "args": {"agg": {"a": "sum(\ud800, lookup('personal:c'))", "b": 7}}}],
        [{"op": "pivot", "args": {"agg": "sum(lookup('personal:c')"}}],
        [{"op": "filter", "args": {"expr": "a == '\ud800' and b > lookup('personal:c')"}}],
    ],
)
def test_a_document_that_can_not_be_read_names_nothing_there(s, steps):
    """Its save says what is wrong with it: here it is as it was."""
    document = of() | {"steps": steps, "runtime": 7}
    assert said(s, document) == {"names": [], "document": document}


def test_it_leaves_no_run_and_no_value_of_the_document_s(s):
    document = of({"op": "filter", "args": {"expr": f"a == '{MARKER}'"}}, vars={"x": MARKER})
    ok(s.dispatch("pipeline.named", document=document))
    (run,) = ok(s.dispatch("runs.list", operation="pipeline.named"))["runs"]
    assert MARKER not in json.dumps(ok(s.dispatch("runs.show", run_id=run["run_id"])))
    refused(s.dispatch("pipeline.named", document=[1]), "INVALID_PARAMS")
