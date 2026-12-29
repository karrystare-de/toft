"""A pipeline built in Python: in a list, in a chain, or with its steps in variables. The three
make one document; saving and running go through `pipeline.save` and `pipeline.run`."""

from __future__ import annotations

import copy
import inspect
import json
import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pytest

from toft.api import Item, OperationError
from toft.core.dsl import Compiled
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.dispatch import Dispatcher
from toft_pipeline.builder import Handle, Pipeline
from toft_pipeline.document import PipelineDocument, Step
from toft_pipeline.ops import OPS, OWN_NAMES, Input, Op, OpKind, register

from .conftest import ok, refused
from .fakes import FAKES, CsvOptions, ReadArgs
from .operations import document
from .running import ids, lake_files, orders

SECRET = "SECRET-SENTINEL-84"


def refusal(call: Any, code: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        call()
    assert e.value.code == code, e.value
    assert e.value.hint and SECRET not in str(e.value) + e.value.hint
    return e.value


def small(pl: Any, name: str = "big") -> Pipeline:
    """A pipeline that keeps the orders above 2."""
    p = pl.Pipeline(name)
    p.lake("sales.orders").filter("amount > 2").write("sales.big")
    return p


@pytest.fixture
def pl(lakes: Any) -> Any:
    return lakes.pipeline


# -- three forms, one document -----------------------------------------------------------------


def test_the_three_forms_give_one_document(pl):
    listed = pl.Pipeline(
        "orders_daily",
        [pl.lake("sales.orders"), pl.filter("amount > 2"), pl.filter("id < 9"), pl.write("a.b")],
    )
    chained = (
        pl.Pipeline("orders_daily")
        .lake("sales.orders")
        .filter("amount > 2")
        .filter("id < 9")
        .write("a.b")
    ).pipeline
    held = pl.Pipeline("orders_daily")
    rows = held.lake(table="sales.orders")
    big = held.filter(rows, expr="amount > 2")
    held.write(held.filter(big, "id < 9"), "a.b")
    assert listed.document.to_json() == chained.document.to_json() == held.document.to_json()
    assert [step.to_dict() for step in listed.document.steps] == [
        {"id": "s1", "op": "lake", "inputs": [], "args": {"table": "sales.orders"}},
        {"id": "s2", "op": "filter", "inputs": ["s1"], "args": {"expr": "amount > 2"}},
        {"id": "s3", "op": "filter", "inputs": ["s2"], "args": {"expr": "id < 9"}},
        {"id": "s4", "op": "write", "inputs": ["s3"], "args": {"table": "a.b"}},
    ]
    assert listed.document.sha256() == held.document.sha256()


def test_the_document_has_what_the_pipeline_was_given(pl):
    p = pl.Pipeline("x", vars={"since": None}, description="Daily.", runtime="erp")
    p.lake("sales.orders", id="read").filter("day >= :since")
    assert p.document == PipelineDocument(
        name="x",
        vars={"since": None},
        description="Daily.",
        runtime="erp",
        steps=(
            Step(op="lake", args={"table": "sales.orders"}, id="read"),
            Step(op="filter", args={"expr": "day >= :since"}, inputs=("read",), id="s2"),
        ),
    )


def test_a_step_with_no_handle_takes_the_last_step_s_rows(pl):
    p = pl.Pipeline("x")
    p.lake("a.b")
    p.filter("id > 1")
    assert p.document.steps[1].inputs == ("s1",)
    p.lake("a.c")  # a source takes no rows, and is the last step now
    assert p.document.steps[2].inputs == ()
    p.filter("id > 2")
    assert p.document.steps[3].inputs == ("s3",)


def test_fan_in_and_fan_out(pl):
    p = pl.Pipeline("x")
    new, old = p.lake("sales.new"), p.lake("sales.old")
    both = p.stack(new, old)
    assert both.filter("id > 1").id == "s4" and both.filter("id < 1").id == "s5"
    assert new.stack(old, both).id == "s6"
    assert [step.inputs for step in p.document.steps] == [
        *((), (), ("s1", "s2"), ("s3",), ("s3",), ("s1", "s2", "s3")),
    ]
    listed = pl.Pipeline(
        "y", [pl.lake("a.b", id="b"), pl.lake("a.c"), Step(op="stack", inputs=("b", "s2"))]
    )
    assert listed.document.steps[2].inputs == ("b", "s2")


def test_a_fan_in_and_a_fan_out_run(lakes, pl):
    p = pl.Pipeline("x")
    rows = p.lake("sales.orders")
    low, high = rows.filter("id < 2"), rows.filter("id > 4")
    p.stack(high, low).write("sales.both", mode="overwrite")
    p.save()
    p.run()
    assert sorted(ids(lakes, "sales.both")) == [0, 1, 5]


# -- its methods come from OPS -----------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class FirstArgs(Params):
    """Keep the first rows."""

    column: str = "id"
    n: int


def _first(args: FirstArgs, inputs: tuple[Input, ...], kinds: Mapping[str, Any]) -> Compiled:
    return Compiled(f'SELECT * FROM {inputs[0].view} ORDER BY "{args.column}" LIMIT {args.n}')


def test_an_op_registered_later_is_a_method_of_pipelines_and_handles(lakes, pl):
    p = pl.Pipeline("x")
    rows = p.lake("sales.orders")
    assert not hasattr(p, "first") and not hasattr(rows, "first")
    register(Op("first", OpKind.SQL, FirstArgs, select=_first))
    for method in (p.first, rows.first):
        assert list(inspect.signature(method).parameters) == ["n", "column", "id"]
        assert method.__doc__.startswith("Keep the first rows.\n\nAdds a step")
    assert "first" in dir(p) and "first" in dir(rows) and "save" in dir(rows)
    rows.first(2).write("sales.first")
    p.save()
    p.run()
    assert ids(lakes, "sales.first") == [0, 1]
    assert p.document.steps[1].args == {"n": 2}


@pytest.mark.parametrize("on", ["pipeline", "handle"])
def test_a_signature_takes_what_the_readme_passes(pl, on):
    """By place: `p.filter("id > 1")`, `p.write("sales.x", "overwrite")`."""
    register(Op("pair", OpKind.SQL, PairArgs, min_inputs=2, max_inputs=2, select=_first))
    p = pl.Pipeline("x")
    h = p.lake("a.b")
    owner = p if on == "pipeline" else h
    bound = inspect.signature(owner.filter).bind("id > 1", id="big")
    assert bound.arguments == {"expr": "id > 1", "id": "big"}
    assert inspect.signature(owner.write).bind("a.b", "overwrite").arguments == {
        "table": "a.b",
        "mode": "overwrite",
    }
    assert inspect.signature(owner.lake).bind("a.b").arguments == {"table": "a.b"}
    assert inspect.signature(owner.stack).bind(h, h).arguments == {"handles": (h, h)}
    handles = [h, h] if on == "pipeline" else [h]  # a handle's own rows are the first
    assert inspect.signature(owner.pair).bind(*handles, "id").arguments["column"] == "id"
    with pytest.raises(TypeError):
        inspect.signature(owner.filter).bind()


def test_an_op_of_one_to_three_inputs(pl):
    register(Op("few", OpKind.SQL, PairArgs, max_inputs=3, select=_first))
    p = pl.Pipeline("x")
    h = p.lake("a.b")
    assert list(inspect.signature(p.few).parameters) == ["handles", "column", "id"]
    assert h.few(h, column="id").document.steps[-1].inputs == ("s1", "s1")
    error = refusal(lambda: h.few(h, h, h, column="id"), "INVALID_PARAMS")
    assert "it takes 1 to 3 inputs, and was given 4" in error.message
    assert error.hint == "Call it so: few(handle_1, handle_2, ..., column)."


def test_a_method_s_help_says_whose_rows_it_takes(pl):
    p = pl.Pipeline("x")
    h = p.lake("a.b")
    assert "the rows of the step added last, or of a handle given first: filter(handle, expr)" in (
        " ".join(p.filter.__doc__.split())
    )
    assert "It takes this step's rows." in h.filter.__doc__
    assert "of the handles given, or of the step added last" in p.stack.__doc__
    assert "this step's rows, then those of the handles given" in " ".join(h.stack.__doc__.split())
    for owner in (p, h):
        assert "It brings rows in, so it takes no handle." in owner.lake.__doc__
    assert h.lake("a.d").document.steps[-1].inputs == ()
    before, third = p.lake("a.c"), h.stack()
    assert third.document.steps[-1].inputs == ("s1",) and before.id == "s3"  # as the help says


def test_every_op_has_a_method_with_a_real_signature(pl):
    p = pl.Pipeline("x")
    handle = p.lake("a.b")
    for name in OPS:
        for owner in (p, handle):
            method = getattr(owner, name)
            assert method.__name__ == name and method.__doc__, name
            gives = Handle | Pipeline if owner is p and OPS[name].makes else Handle
            assert inspect.signature(method).return_annotation == gives, name
    for owner in (p, handle):
        assert len(dir(owner)) == len(set(dir(owner)))  # each once, for Tab


def test_no_op_can_take_a_name_a_pipeline_or_a_handle_uses():
    own = {name for kind in (Pipeline, Handle) for name in vars(kind) if not name.startswith("_")}
    assert own | {"pipeline", "id"} <= OWN_NAMES  # these two are a handle's own


def test_an_option_block_is_held_as_the_fields_that_say_something(pl):
    register(Op("fake_file", OpKind.SOURCE, ReadArgs, min_inputs=0, max_inputs=0))
    p = pl.Pipeline("x")
    p.fake_file("a", csv=CsvOptions(delimiter=";"))
    assert p.document.to_dict()["steps"][0]["args"] == {"table": "a", "csv": {"delimiter": ";"}}


# -- slices and constants, beside the chain ------------------------------------------------------


def test_a_chain_goes_on_past_a_slice_and_a_constant(lakes, pl):
    p = pl.Pipeline("x")
    end = (
        p.var("least", 1)
        .lake("sales.orders")
        .slice("ids", columns=["id"], where="id > :least", length=2)
        .var("few", [3, 9])
        .filter("id in :ids or id in :few")
        .write("sales.some")
    )
    assert isinstance(end, Handle) and end.id == "s6"
    assert p.document.graph() == [
        "s1: var least",
        "s2: lake",
        "s3: slice ids <- s2",
        "s4: var few",
        "s5: filter <- s2",
        "s6: write <- s5",
    ]
    p.save()
    p.run()
    assert ids(lakes, "sales.some") == [2, 3]
    listed = pl.Pipeline(
        "x",
        [
            pl.var("least", 1),
            pl.lake("sales.orders"),
            pl.slice("ids", columns=["id"], where="id > :least", length=2),
            pl.var("few", [3, 9]),
            pl.filter("id in :ids or id in :few"),
            pl.write("sales.some"),
        ],
    )
    assert listed.document == p.document


def test_a_slice_cuts_what_from_says(pl):
    p = pl.Pipeline("x")
    rows, other = p.lake("sales.orders"), p.lake("hr.staff")
    kept = [
        rows.slice("a", columns=["id"]),
        rows.slice("b", from_=other, columns=["id"]),
        rows.slice("c", other, columns=["id"]),
        rows.slice("d", "hr.staff", columns=["id"]),
        p.slice("e", columns=["id"]),
        p.slice(rows, "f", columns=["id"]),
        p.slice("g", from_=rows, columns=["id"]),
        p.slice("h", from_="hr.staff@2", columns=["id"]),
    ]
    assert [one.id if isinstance(one, Handle) else one for one in kept] == [
        *["s1"] * 4,
        "s2",
        "s1",
        "s1",
        p,
    ]
    steps = p.document.to_dict()["steps"][2:]
    assert [(step["inputs"], step["args"].get("from_")) for step in steps] == [
        (["s1"], None),
        (["s2"], None),
        (["s2"], None),
        ([], "hr.staff"),
        (["s2"], None),
        (["s1"], None),
        (["s1"], None),
        ([], "hr.staff@2"),
    ]


def test_a_table_is_taken_by_its_name(lakes, pl):
    p = pl.Pipeline("x")
    rows = p.lake("sales.orders").slice("big", columns=["id", "day"], where="id > 3")
    both = rows.join("big", on=["id"], how="semi").select(["id", "day"]).union("big")
    both.write("sales.x")
    p.slice("big", name="last", columns=["id"], offset=1)
    p.save()
    p.run()
    assert ids(lakes, "sales.x") == [4, 5, 4, 5]
    assert p.document.steps[-1].inputs == ("big",)


def test_a_run_gives_a_slice_and_a_constant_a_value(lakes, pl):
    p = pl.Pipeline("x")
    p.var("least", 1).lake("sales.orders").slice("ids", columns=["id"]).slice("big").filter(
        "id in :ids and id > :least"
    ).write("sales.x", mode="overwrite")
    p.save()
    p.run()
    assert ids(lakes, "sales.x") == [2, 3, 4, 5]
    p.run(ids=[0, 3, 4], least=3)
    assert ids(lakes, "sales.x") == [4]
    shown = {
        line["name"]: line["value"] for line in p.dry_run(vars={"ids": [5]})["variable_values"]
    }
    assert shown == {"ids": [5], "least": 1}
    refusal(lambda: p.run(ids=3), "INVALID_VARIABLE")
    refusal(lambda: p.run(big=[3]), "INVALID_VARIABLE")
    said = refusal(lambda: p.run(idz=[3]), "INVALID_PARAMS").hint
    assert "Did you mean `ids`?" in said and "The pipeline's variables are ids, least." in said


@pytest.mark.parametrize(
    ("build", "code", "said", "fix"),
    [
        (lambda p: p.slice("ids"), "INVALID_PIPELINE", "no step yet whose rows", "a source"),
        (
            lambda p: p.lake("a.b").filter("id in :ids"),
            "INVALID_PIPELINE",
            "`ids` is no variable here",
            "`slice` step",
        ),
        (
            lambda p: p.slice("ids", from_="orders"),
            "INVALID_PIPELINE",
            "`from_` is no lake table",
            "p.slice(rows, ...)",
        ),
        (
            lambda p: p.slice(p.lake("a.b"), "ids", from_="a.c"),
            "INVALID_PIPELINE",
            "rows to take and a lake table",
            "`from_`",
        ),
        (
            lambda p: p.lake("a.b").slice("ids").var("IDS", 1),
            "INVALID_PIPELINE",
            "it makes `IDS`, and step `s2` makes `ids`",
            "another name",
        ),
        (
            lambda p: p.lake("a.b").slice("s1"),
            "INVALID_PIPELINE",
            "its table `s1` is called as step `s1` is",
            "another name",
        ),
        (
            lambda p: p.lake("a.b").slice("big").join("bigg", on=["id"]),
            "INVALID_PARAMS",
            "input 2 is text",
            "temporary table of a slice is taken by its name",
        ),
    ],
)
def test_a_wrong_slice_is_refused_as_it_is_added(pl, build, code, said, fix):
    p = pl.Pipeline("x")
    before = len(p.document.steps)
    error = refusal(lambda: build(p), code)
    assert said in error.message and fix in error.hint
    assert before == 0


def test_a_slice_that_takes_an_older_step_s_name_is_not_added(pl):
    p = pl.Pipeline("x")
    rows = p.lake("sales.orders").sql("select * from s1 as big", id="old")
    steps = p.document.steps
    refusal(lambda: rows.slice("big", columns=None), "INVALID_PIPELINE")
    assert p.document.steps == steps


def test_the_name_a_slice_keeps_is_shown(pl):
    p = pl.Pipeline("x")
    p.lake("sales.orders").slice("ids", columns=["id"])
    assert 's2: slice(name="ids", columns=["id"]) <- s1' in repr(p)
    page = p._repr_html_()
    assert "<th>keeps</th>" in page and "<td>ids</td>" in page


# -- what is wrong shows where it was written ----------------------------------------------------


@pytest.mark.parametrize(
    ("build", "code", "said"),
    [
        (lambda p: p.filter("id > 1"), "INVALID_PIPELINE", "no step yet whose rows it takes"),
        (lambda p: p.lake("a.b").filter("id >"), "INVALID_PIPELINE", "step `s2` (filter): `expr`"),
        (lambda p: p.lake("a.b").filter("id > :n"), "INVALID_PIPELINE", "`n` is no variable here"),
        (lambda p: p.lake("a.b").filter(), "INVALID_PIPELINE", "missing required parameter `expr`"),
        (lambda p: p.lake("a.b", tabel="c"), "INVALID_PIPELINE", "unknown parameter `tabel`"),
        (lambda p: p.lake("a.b", id="A"), "INVALID_PIPELINE", "its id breaks the rule for ids"),
        (lambda p: p.lake("a", id="x").filter("b > 1", id="x"), "INVALID_PIPELINE", "both called"),
        (lambda p: p.lake("a.b").filter("id > 1", 2), "INVALID_PARAMS", "1 arg at most, and"),
        (lambda p: p.filter(orders(1), "id > 1"), "INVALID_PARAMS", "a Table, and a step takes"),
        (lambda p: p.lake(p.lake("a.b"), "a.c"), "INVALID_PARAMS", "it takes no input"),
    ],
)
def test_a_wrong_step_is_refused_as_it_is_added(pl, build, code, said):
    p = pl.Pipeline("x")
    before = p.document
    error = refusal(lambda: build(p), code)
    assert said in error.message and error.__notes__ == [f"hint: {error.hint}"]
    assert len(p.document.steps) - len(before.steps) <= 1  # what was right before it stays


@pytest.mark.parametrize(
    ("build", "said", "fix"),
    [
        # what is given as the rows is none, whatever comes with it
        (lambda p, h: p.filter("o", "id > 1"), "input 1 is text", "p['orders']"),
        (lambda p, h: p.stack("o", "s2"), "input 1 is text", "p['orders']"),
        (lambda p, h: p.stack(h, "s2"), "input 2 is text", "p['orders']"),
        (lambda p, h: p.filter(None, "id > 1"), "input 1 is None", "rows = p.lake('sales.orders')"),
        (
            lambda p, h: p.filter({"id": [1]}, "id > 1"),
            "input 1 is a dict",
            "start it with a source",
        ),
        (lambda p, h: p.filter(p, "id > 1"), "input 1 is a Pipeline", "start it with a source"),
        (
            lambda p, h: p.stack([h, h]),
            "input 1 is a list",
            "one by one: stack(handle_1, handle_2, ...).",
        ),
        (
            lambda p, h: p.write([h], "a.c"),
            "input 1 is a list",
            "one by one: write(handle, table, mode=..., keys=...).",
        ),
        (
            lambda p, h: h.raw((h,), sql="x"),
            "input 2 is a tuple",
            "one by one: raw(handle_1, handle_2, ..., sql).",
        ),
        (lambda p, h: h.filter("id > 1", 2), "1 arg at most", "Call it so: filter(expr)."),
        (lambda p, h: p.filter(h, "a", 2), "1 arg at most", "Call it so: filter(handle, expr)."),
        (lambda p, h: p.stack(h, h, "x", n=1), "input 3 is text", "p['orders']"),
        (lambda p, h: p.filter("id > 1", h), "comes after an arg", "first: filter(handle, expr)."),
        (lambda p, h: p.lake(h), "it takes no input, and was given 1", "Call it so: lake(table)."),
        (lambda p, h: p.pair(h, "id"), "2 inputs, and was given 1", "pair(handle_1, handle_2, col"),
        (
            lambda p, h: h.pair("id"),
            "2 inputs, and was given 1",
            "Call it so: pair(handle, column)",
        ),
    ],
)
def test_a_call_that_is_wrong_says_how_it_should_be(pl, build, said, fix):
    p = pl.Pipeline("x")
    rows = p.lake("a.b", id="o")
    register(Op("pair", OpKind.SQL, PairArgs, min_inputs=2, max_inputs=2, select=_first))
    error = refusal(lambda: build(p, rows), "INVALID_PARAMS")
    assert said in error.message, error.message
    assert fix in error.hint, error.hint
    assert len(p.document.steps) == 1


@dataclass(frozen=True, kw_only=True)
class PairArgs(Params):
    """Put two side by side."""

    column: str


@pytest.mark.parametrize("name", ["filter", "stack", "write"])
def test_a_pipeline_starts_with_a_source(pl, name):
    for build in (
        lambda p: getattr(p, name)(*(["x.y"] if name != "stack" else [])),
        lambda p: pl.Pipeline("y", [Step(op=name)]),
    ):
        error = refusal(lambda build=build: build(pl.Pipeline("x")), "INVALID_PIPELINE")
        assert "no step yet whose rows it takes" in error.message
        assert "lake('sales.orders')" in error.hint


def test_the_handle_of_a_step_by_its_id(pl):
    """That of a loaded pipeline's step, which no call returned."""
    p = pl.Pipeline("x")
    p.lake("sales.orders", id="orders").filter("id > 1").write("sales.big")
    p.save()
    loaded = pl.load("x")
    for owner in (loaded, loaded["s2"]):
        assert isinstance(owner["orders"], Handle) and owner["orders"].id == "orders"
    assert loaded["orders"].filter("id > 2").document.steps[-1].inputs == ("orders",)
    error = refusal(lambda: loaded["order"], "INVALID_PARAMS")
    assert "no step `order`" in error.message
    assert error.hint == "Did you mean `orders`? Its steps: orders, s2, s3, s4."
    refusal(lambda: loaded[0], "INVALID_PARAMS")
    assert "no steps yet" in refusal(lambda: pl.Pipeline("y")["a"], "INVALID_PARAMS").hint


def test_a_refused_step_is_not_in_the_pipeline(pl):
    p = pl.Pipeline("x")
    rows = p.lake("a.b")
    refusal(lambda: rows.filter("id >"), "INVALID_PIPELINE")
    assert rows.filter("id > 1").id == "s2"


def test_a_handle_of_another_pipeline_is_refused(pl):
    p, other = pl.Pipeline("x"), pl.Pipeline("y")
    rows = other.lake("a.b")
    assert (
        "of another pipeline (`y`)"
        in refusal(lambda: p.filter(rows, "a > 1"), "INVALID_PARAMS").message
    )


def test_steps_and_vars_of_another_shape_are_refused_with_a_fix(pl):
    step = pl.lake("a.b")
    for wrong, said in ((step, "a Step"), (None, "None"), (5, "an int"), (step.id, "None")):
        error = refusal(lambda wrong=wrong: pl.Pipeline("x", wrong), "INVALID_PARAMS")
        assert f"`steps` is {said}, and no list" in error.message
        assert "Pipeline(name, [step])" in error.hint
    for wrong, said in ((["since"], "a list"), ([1], "a list"), ("since", "text"), (0, "an int")):
        for change in (
            lambda wrong=wrong: pl.Pipeline("x", [step], vars=wrong),
            lambda wrong=wrong: setattr(pl.Pipeline("x"), "vars", wrong),
        ):
            error = refusal(change, "INVALID_PARAMS")
            assert f"`vars` is {said}, and no dict" in error.message
            assert "vars={'since': None}" in error.hint
    assert dict(pl.Pipeline("x", vars=None).vars) == {}


def test_a_list_holds_steps_only(pl):
    handle = pl.Pipeline("y").lake("a.b")
    given = {"a Table": orders(1), "text": "lake", "a dict": {"op": "lake"}, "a Handle": handle}
    for said, wrong in given.items():
        error = refusal(lambda wrong=wrong: pl.Pipeline("x", [wrong]), "INVALID_PARAMS")
        assert f"number 1 is {said}, and no step" in error.message
    refusal(lambda: pl.Pipeline("x", [Step(op="fliter")]), "INVALID_PIPELINE")


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("filtr", "filter"),
        ("dryrun", "dry_run"),
        ("dry_rn", "dry_run"),
        ("sav", "save"),
        ("documnt", "document"),
        ("nmae", "name"),
        ("pipline", "pipeline"),
    ],
)
def test_a_name_that_is_nothing_gets_the_closest_one(pl, typed, meant):
    p = pl.Pipeline("x")
    for owner in (p, p.lake("a.b")):
        with pytest.raises(AttributeError) as e:
            getattr(owner, typed)
        said = str(e.value)
        if hasattr(owner, meant):  # a pipeline has no `pipeline`
            assert f"Did you mean `{meant}`?" in said
        assert said.count("Did you mean") <= 1 and "document, drop, " in said


# -- saved and run -----------------------------------------------------------------------------


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """Every operation a caller dispatches, with its params."""
    made: list[tuple[str, dict[str, Any]]] = []
    dispatch = Dispatcher.dispatch

    def watched(self: Dispatcher, operation: str, *args: Any, **params: Any) -> Any:
        given = {k: v for k, v in params.items() if v is not None and not k.startswith("_")}
        made.append((operation, given))
        return dispatch(self, operation, *args, **params)

    monkeypatch.setattr(Dispatcher, "dispatch", watched)
    return made


def test_save_dispatches_the_document_and_run_the_revision(lakes, pl):
    p = small(pl)
    kept = p.save()
    assert (kept["name"], kept["rev"], kept["sha256"]) == ("big", 1, p.document.sha256())
    report = p.run()
    assert isinstance(report, Item) and report.name == "big" and not report.dry_run
    assert ids(lakes, "sales.big") == [3, 4, 5]
    last = lakes.dispatch("runs.list", limit=5).raise_for_error().report["runs"]
    assert "pipeline.run" in [r["operation"] for r in last]


def test_run_gives_the_variables(lakes, pl):
    p = pl.Pipeline("x", vars={"least": 2, "self": 1})
    p.lake("sales.orders").filter("id >= :least and id != :self").write("sales.v")
    p.save()
    p.run(least=5)
    assert ids(lakes, "sales.v") == [5]
    p.run(least=0, self=5)
    assert sorted(ids(lakes, "sales.v")) == [0, 1, 2, 3, 4, 5]


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ({"dry_run": True}, "p.dry_run(rows=...)"),
        ({"rows": 5}, "p.dry_run(rows=...)"),
        ({"leest": 5}, "Did you mean `least`? The pipeline's variables are least, since."),
        ({"zzzz": 5}, "The pipeline's variables are least, since."),
        ({"least": 1, "name": "x"}, "The pipeline's variables are least, since."),
        ({"rows": 5, "leest": 1}, "p.dry_run(rows=...)"),
        ({"vars": {"least": 1}}, "Give each variable by its name: p.run(since='2026-03-01')."),
    ],
)
def test_run_refuses_a_name_that_is_no_variable_and_runs_nothing(lakes, pl, calls, given, said):
    """`p.run(dry_run=True)` would write, and `p.run(sinse=...)` would run with the old date."""
    p = pl.Pipeline("x", vars={"least": 2, "since": None})
    p.lake("sales.orders").filter("id >= :least").write("sales.v")
    refusal(lambda: p.run(**given), "INVALID_PARAMS")  # a draft too
    p.save()
    before = lake_files(lakes)
    del calls[:]
    error = refusal(lambda: p.run(**given), "INVALID_PARAMS")
    assert said in error.hint, error.hint
    assert calls == [] and lake_files(lakes) == before


def test_run_says_so_when_the_pipeline_has_no_variables(pl):
    p = small(pl)
    p.save()
    error = refusal(lambda: p.run(since="2026-01-01"), "INVALID_PARAMS")
    assert "`since` is no variable" in error.message
    assert error.hint == "The pipeline has no variables: `vars` declares them."


def test_a_variable_may_be_called_like_a_dry_run_s_params(lakes, pl):
    p = pl.Pipeline("x", vars={"rows": 2, "dry_run": True})
    p.lake("sales.orders").filter("id >= :rows and :dry_run").write("sales.v")
    p.save()
    p.run(rows=5)
    assert ids(lakes, "sales.v") == [5]


def test_a_dry_run_takes_variables_too_and_refuses_what_is_none(lakes, pl, calls):
    p = pl.Pipeline("x", vars={"least": None})
    p.lake("sales.orders").filter("id >= :least").write("sales.v")
    assert [line["rows"] for line in p.dry_run(vars={"least": 4}).steps] == [6, 2, 2]
    p.save()
    assert [line["rows"] for line in p.dry_run(50, {"least": 1}).steps] == [6, 5, 5]
    del calls[:]
    error = refusal(lambda: p.dry_run(vars={"leest": 4}), "INVALID_PARAMS")
    assert error.hint == "Did you mean `least`? The pipeline's variables are least."
    refusal(lambda: p.dry_run(vars=[("least", 4)]), "INVALID_PARAMS")
    assert calls == []


def test_a_run_and_a_dry_run_take_the_level_they_may_write(lakes, pl):
    lakes.dispatch("dataset.write", orders(2), table="hr.staff").raise_for_error()
    p = pl.Pipeline("x", [pl.lake("hr.staff"), pl.write("sales.staff")])
    p.save()
    for runs in (p.run, p.dry_run):
        with pytest.raises(OperationError) as e:
            runs()
        assert e.value.code == "CLASSIFICATION_BLOCKED"
        assert "p.run(allow_classification='confidential')" in e.value.hint
        assert len(runs(allow_classification="confidential").writes) == 1
    assert ids(lakes, "sales.staff") == [0, 1]


def test_a_variable_called_like_the_permission_never_gives_it(lakes, pl, calls):
    p = pl.Pipeline("x", vars={"allow_classification": "a"})
    p.lake("sales.orders").filter("note != :allow_classification").write("sales.v")
    p.save()
    del calls[:]
    error = refusal(lambda: p.run(allow_classification="restricted"), "INVALID_PARAMS")
    given = "toft.pipeline.run(name='x', vars={'allow_classification': ...})"
    assert given in error.hint and calls == []
    ok(lakes.dispatch("pipeline.run", name="x", vars={"allow_classification": "x"}))
    assert ids(lakes, "sales.v") == []


def test_run_on_a_draft_is_refused_and_dispatches_nothing(lakes, pl):
    p = small(pl)
    before = lake_files(lakes)
    ran = len(lakes.dispatch("runs.list", limit=100).raise_for_error().report["runs"])
    error = refusal(p.run, "INVALID_PARAMS")
    assert "never saved" in error.message and "p.save()" in error.hint
    p.save()
    p.filter("id > 3")
    error = refusal(p.run, "INVALID_PARAMS")
    assert "unsaved changes" in error.message and "p.save()" in error.hint
    after = lakes.dispatch("runs.list", limit=100).raise_for_error().report["runs"]
    assert lake_files(lakes) == before and len(after) <= ran + 2  # the save, and the listing
    assert "pipeline.run" not in [r["operation"] for r in after]


def test_a_dry_run_of_a_draft_passes_the_document_and_writes_nothing(lakes, pl):
    p = small(pl)
    before = lake_files(lakes)
    report = p.dry_run()
    assert report.dry_run and [line["rows"] for line in report.steps] == [6, 3, 3]
    assert lake_files(lakes) == before
    refused(lakes.dispatch("pipeline.load", name="big"), "PIPELINE_NOT_FOUND")
    p.save()
    assert p.dry_run().steps.to_arrow().column("rows").to_pylist() == [6, 3, 3]
    p.filter("id > 3")  # changed since: what runs is the draft
    assert [line["rows"] for line in p.dry_run().steps] == [6, 3, 3, 2]


def test_what_a_dry_run_runs(pl):
    class Operations:
        def __init__(self) -> None:
            self.made: list[tuple[str, dict[str, Any]]] = []

        def save(self, **params: Any) -> dict[str, Any]:
            self.made.append(("save", params))
            return {"id": "01ID", "rev": 7}

        def run(self, **params: Any) -> str:
            self.made.append(("run", params))
            return "report"

    ops = Operations()
    read = Step(op="lake", args={"table": "a.b"})
    p = Pipeline("x", [read], vars={"since": None}, operations=ops)
    draft = p.document.to_dict()
    assert p.dry_run(rows=3) == "report"
    p.save()
    p.dry_run()
    p.run(since="2026-01-01")
    p.filter("id > 1")
    p.dry_run()
    revision, last = {"name": "x", "seen": 7, "id": "01ID"}, p.document.to_dict()
    allow = {"allow_classification": None}
    assert ops.made == [
        ("run", {"document": draft, "dry_run": True, "rows": 3, "vars": {}, **allow}),
        ("save", {"document": draft}),
        ("run", {**revision, "dry_run": True, "rows": None, "vars": {}, **allow}),
        ("run", {**revision, "vars": {"since": "2026-01-01"}, **allow}),
        ("run", {"document": last, "dry_run": True, "rows": None, "vars": {}, **allow}),
    ]


def test_a_run_says_the_revision_that_was_asked_for_and_the_latest_as_what_was_seen(lakes, pl):
    """So the run of one that was mended is the same call, and that of an older one is not."""
    small(pl).save()
    p = pl.load("big")
    p.filter("id > 4")
    p.save()

    def said(one: Pipeline) -> tuple[Any, Any]:
        one.run()
        (run,) = ok(lakes.read("runs.list", operation="pipeline.run", limit=1))["runs"]
        given = ok(lakes.read("runs.show", run_id=run["run_id"]))["params"]
        return given["rev"], given["seen"]

    assert said(p) == said(pl.load("big")) == (None, 2)
    assert said(pl.load("big", rev=1)) == (1, None)


def test_the_end_of_a_chain_runs_saves_and_tells_its_document(lakes, pl):
    end = pl.Pipeline("x").lake("sales.orders").filter("id > 3").write("sales.end")
    assert end.pipeline.dry_run().dry_run and end.dry_run(rows=50).steps[0]["rows"] == 6
    assert end.pipeline.save()["rev"] == 1 and end.save()["rev"] == 1
    end.run()
    assert ids(lakes, "sales.end") == [4, 5]
    assert end.document is end.pipeline.document


def test_a_dry_run_shows_a_table_of_its_steps(pl):
    report = small(pl).dry_run()
    assert isinstance(report, Item)
    kinds = report.steps.to_arrow().schema
    assert (str(kinds.field("columns").type), str(kinds.field("rows").type)) == ("string", "int64")
    page = report._repr_html_()
    assert "<p>steps</p>" in page
    for cell in ("<th>op</th>", "<td>lake</td>", "<td>filter</td>", "<td>write</td>"):
        assert cell in page
    assert "filter" in repr(report)


def test_a_notebook_shows_a_run_the_pipelines_and_their_runs_as_tables(pl):
    p = small(pl)
    kept = p.save()
    ran = p.run()
    page = ran._repr_html_()
    for table, cell in (("steps", "<td>lake</td>"), ("writes", "<td>sales.big</td>")):
        assert f"<p>{table}</p>" in page and cell in page
    listed, runs, shown = pl.list(), pl.runs(name="big"), pl.show(name="big")
    for cell in ("<th>last_status</th>", "<td>big</td>", "<td>success</td>"):
        assert cell in listed._repr_html_()
    assert f"<td>{ran.result.run_id}</td>" in runs._repr_html_()
    (kept_run,) = runs.runs.to_arrow().to_pylist()  # a run's steps are JSON text in it
    assert [step["id"] for step in json.loads(kept_run["steps"])] == ["s1", "s2", "s3"]
    assert "<p>revisions</p>" in shown._repr_html_() and kept["sha256"] in shown._repr_html_()


def test_each_dry_run_warns_at_the_line_that_ran_it(pl):
    """It is no place of toft's own, where Python would show the warning once and never again."""
    p = small(pl)
    for _ in range(2):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("default")
            p.dry_run(rows=2)
        (first_rows,) = seen
        assert "FIRST_ROWS_ONLY" in str(first_rows.message)
        assert first_rows.filename == __file__


def test_a_failed_save_or_run_is_the_operation_s_own_error(pl):
    p = pl.Pipeline("Not A Name")
    p.lake("sales.orders")
    with pytest.raises(OperationError) as e:
        p.save()
    assert e.value.result.operation == "pipeline.save"
    q = pl.Pipeline("x")
    q.lake("sales.missing")
    with pytest.raises(OperationError) as e:
        q.dry_run()
    assert e.value.result.report["failed"] == "s1"


# -- loaded -----------------------------------------------------------------------------------


def test_a_close_name_is_found_in_any_case_of_a_variable_and_a_table(lakes, pl):
    p = pl.Pipeline("near", vars={"li": 1, "n": 2})
    rows = p.lake("sales.orders")
    for name in ("tab", "Big"):
        rows.slice(name, columns=["id", "day"])
    for call, meant in (
        (lambda: rows.filter("id > :N"), "n"),
        (lambda: rows.sql("select * from input where id > :N"), "n"),
        (lambda: rows.join("tba", on=["id"]), "tab"),
        (lambda: rows.union("big"), "Big"),
        (lambda: rows.lookup("TAB", key="id", value="day"), "tab"),
        (lambda: p.run(LI=2), "li"),
        (lambda: p.dry_run(vars={"LI": 2}), "li"),
    ):
        with pytest.raises(HandlerError) as e:
            call()
        assert f"Did you mean `{meant}`?" in e.value.hint
    with pytest.raises(HandlerError) as e:
        rows.sql("select * from input where id > :Tab")
    assert "`tab` is a temporary table, and no variable" in e.value.message
    p.save()
    res = lakes.dispatch("pipeline.run", name="near", vars={"LI": 2})
    assert "Did you mean `li`?" in refused(res, "UNKNOWN_VARIABLE").hint


def test_a_step_added_looks_at_no_other_step_s_args_again(pl):
    """A pipeline with a hundred slices took a hundred looks at each of its steps, and one with a
    long list in a `var` step half a minute to build and to run."""
    from .running import NumbersArgs

    p = pl.Pipeline("many", vars={"least": 1})
    rows = p.numbers(n=7)
    NumbersArgs.read.clear()
    for n in range(5):
        rows.slice(f"ids_{n}", columns=["id"], where="id > :least").var(f"most_{n}", n)
        rows.filter(f"id in :ids_{n} and id < :most_{n}").slice(f"big_{n}")
    assert NumbersArgs.read == []
    p.document.validate()
    assert NumbersArgs.read == [] and len(p.document.steps) == 21


def test_a_name_made_after_a_step_that_says_it_is_held_against_that_step(pl):
    """A step is looked at again for the names it says, and for no other."""
    p = pl.Pipeline("late")
    rows = p.lake("sales.orders")
    asked = p.source(profile="shop", query="select 1 as id where 1 = :since", binds={"since": 1})
    with pytest.raises(HandlerError) as e:
        rows.slice("since", columns=["day"], scalar=True)
    assert "step `s2` (source)" in e.value.message and "since" not in p.document.names.kinds
    asked.slice("until", columns=["id"])
    said = rows.sql("select big.id from big")
    with pytest.raises(HandlerError) as e:
        said.slice("BIG")
    assert "wait for each other" in e.value.message
    rows.slice("big", columns=["id", "day"])
    assert [step.id for step in p.document.order()] == ["s1", "s2", "s3", "s5", "s4"]


def test_a_table_may_be_called_as_toft_calls_a_step(pl):
    p = pl.Pipeline("ids")
    rows = p.lake("sales.orders").slice("s3", columns=["id", "day"]).slice("S4")
    rows.filter("id > 1")
    assert [step.id for step in p.document.steps] == ["s1", "s2", "s5", "s6"]


def test_a_loaded_pipeline_that_no_longer_passes_is_there_to_read_and_to_mend(lakes, pl):
    """As when a later toft refuses what an older one saved. Here one of its ops is gone."""
    register(Op("fake_later", OpKind.SQL, OPS["limit"].args))
    p = pl.Pipeline("old")
    p.lake("sales.orders").limit(2)
    document = p.document.to_dict()
    document["steps"][1]["op"] = "fake_later"
    ok(lakes.dispatch("pipeline.save", document=document))
    del OPS["fake_later"]
    old = pl.load("old")
    assert old.document.to_dict() == document and "s2: fake_later(n=…) <- s1" in repr(old)
    for call in (old.run, old.dry_run, old.save):
        with pytest.raises(OperationError) as e:
            call()
        assert "`fake_later` is no op" in e.value.message
    old["s1"].limit(2)  # what is added now is looked at by itself
    fixed = {**document, "steps": [document["steps"][0], {**document["steps"][1], "op": "limit"}]}
    ok(lakes.dispatch("pipeline.save", document=fixed))
    pl.load("old").dry_run()


def test_a_loaded_pipeline_runs_and_goes_on(lakes, pl):
    small(pl).save()
    p = pl.load("big")
    assert isinstance(p, Pipeline) and p.document == small(pl).document
    p.run()
    assert ids(lakes, "sales.big") == [3, 4, 5]
    p.filter("id > 4")
    refusal(p.run, "INVALID_PARAMS")
    assert p.save()["rev"] == 2
    assert len(pl.load("big", rev=1).document.steps) == 3
    assert len(pl.load("big").document.steps) == 4
    with pytest.raises(OperationError) as e:
        pl.load("bgi")
    assert e.value.code == "PIPELINE_NOT_FOUND"


def test_a_pipeline_whose_name_is_another_s_by_now_is_not_run(lakes, pl):
    """It would run the other one's steps, and say that this one ran."""
    p = small(pl)
    p.save()
    loaded = pl.load("big")
    pl.rename(name="big", to="older")
    pl.Pipeline("big", [pl.lake("sales.orders"), pl.write("sales.other")]).save()
    before = lake_files(lakes)
    for held in (p, loaded):
        for runs in (held.run, held.dry_run):
            with pytest.raises(OperationError) as e:
                runs()
            assert e.value.code == "PIPELINE_RENAMED", e.value
            assert "toft.pipeline.load('big')" in e.value.hint
    assert lake_files(lakes) == before
    pl.load("older").run()
    assert ids(lakes, "sales.big") == [3, 4, 5]


def test_a_pipeline_of_personal_is_copied_into_a_tenant_under_a_name_of_its_own(s, personal):
    ok(personal.dispatch("pipeline.save", document=document("theirs")))
    p = s.pipeline.load("personal:theirs")
    with pytest.raises(OperationError) as e:
        p.save()
    assert e.value.code == "PERSONAL_READ_ONLY"
    p.name = "mine"
    refusal(p.run, "INVALID_PARAMS")  # what was loaded has another name
    assert p.save()["name"] == "mine" and s.pipeline.load("mine").document == p.document


def test_a_loaded_pipeline_s_steps_may_be_in_any_order(lakes, pl):
    steps = [
        {"id": "keep", "op": "filter", "args": {"expr": "id > 1"}, "inputs": ["read"]},
        {"id": "read", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []},
    ]
    given = {"schema_version": 1, "name": "x", "steps": steps}
    ok(lakes.dispatch("pipeline.save", document=given))
    p = pl.load("x")
    assert p.filter("id > 2").pipeline.document.steps[2].inputs == ("read",)


# -- changed after it was made --------------------------------------------------------------------


@pytest.mark.parametrize("on_a_chain", [False, True])
def test_a_name_a_description_a_runtime_and_vars_are_changed_by_setting_them(pl, on_a_chain):
    end = pl.Pipeline("x", vars={"least": 1}).lake("a.b").filter("id > :least").write("a.c")
    p = end if on_a_chain else end.pipeline
    steps = end.document.steps
    p.name, p.description, p.runtime = "mine", "Daily.", "erp"
    p.vars = {"least": 5, "since": None}
    assert end.pipeline.document == PipelineDocument(
        name="mine",
        description="Daily.",
        runtime="erp",
        vars={"least": 5, "since": None},
        steps=steps,
    )
    assert (p.name, p.description, p.runtime) == ("mine", "Daily.", "erp")
    assert dict(p.vars) == {"least": 5, "since": None}
    assert end.filter("day >= :since").id == "s4"
    p.description = p.runtime = None
    assert p.document.description is None and p.document.runtime is None


def test_a_name_set_on_a_chain_leaves_the_pipeline_it_was_first_saved_as(lakes, pl):
    end = pl.Pipeline("first").lake("sales.orders").filter("id > 3").write("sales.end")
    end.save()
    end.name = "second"
    assert (end.save()["name"], end.save()["rev"]) == ("second", 1)
    end.filter("id > 4")
    assert end.save()["rev"] == 2
    assert len(pl.load("first").document.steps) == 3 and pl.load("first").run()["name"] == "first"


def test_a_change_that_is_wrong_is_refused_and_changes_nothing(pl):
    p = pl.Pipeline("x", vars={"least": 1, "since": None})
    end = p.lake("a.b").filter("id > :least")
    before = p.document
    for owner in (p, end):
        for name, wrong, code in (
            ("vars", {"since": None}, "INVALID_PIPELINE"),  # a step names `least`
            ("vars", {"least": [1, 2]}, "INVALID_PIPELINE"),  # a list is compared with `in`
            ("vars", ["least"], "INVALID_PARAMS"),
            ("name", 5, "INVALID_PIPELINE"),
            ("description", b"x", "INVALID_PIPELINE"),
        ):
            error = refusal(lambda o=owner, n=name, w=wrong: setattr(o, n, w), code)
            assert error.__notes__ == [f"hint: {error.hint}"]
            assert p.document is before, (name, wrong)
    assert end.filter("id > :least").id == "s3"  # its variables are what they were


def test_nothing_else_can_be_set_and_nothing_is_ignored(pl):
    p = pl.Pipeline("x")
    end = p.lake("a.b")
    for owner in (p, end):
        for name, said in (
            ("nmae", "Did you mean `name`?"),
            ("variables", "To set: description, name, runtime, vars."),
            ("document", "To set: description, name, runtime, vars."),
            ("steps", "To set: description, name, runtime, vars."),
            ("id", "To set: description, name, runtime, vars."),
            ("filter", "To set: description, name, runtime, vars."),
        ):
            with pytest.raises(AttributeError) as e:
                setattr(owner, name, "y")
            assert said in str(e.value) and "\n" not in str(e.value), (name, str(e.value))
            assert name not in vars(owner) or name == "id"
        with pytest.raises(TypeError):
            owner.vars["since"] = None
    assert end.id == "s1" and end.pipeline is p


# -- an op and an operation of one name ----------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class RenameArgs(Params):
    """Give columns other names."""

    columns: Mapping[str, str]


def _renamed(args: RenameArgs, inputs: tuple[Input, ...], kinds: Mapping[str, Any]) -> Compiled:
    new = ", ".join(f'"{old}" AS "{to}"' for old, to in args.columns.items())
    return Compiled(f"SELECT {new} FROM {inputs[0].view}")


def test_rename_is_the_op_and_with_its_params_the_operation(lakes, pl):
    small(pl).save()
    assert pl.rename(orders(2), {"id": "n"}).column("n").to_pylist() == [0, 1]
    assert pl.rename({"id": "n"}) == Step(op="rename", args={"columns": {"id": "n"}})
    assert pl.rename(name="big", to="bigger")["id"]
    assert pl.load("bigger").name == "bigger"
    assert (
        "Give columns other names, as {old: new}." in pl.rename.__doc__
        and "to: " in pl.rename.__doc__
    )
    named = pl.rename(columns={"id": "n"})  # an arg of the op's alone, and no table
    assert named == Step(op="rename", args={"columns": {"id": "n"}})
    assert pl.rename(orders(1), columns={"id": "n"}).column_names[0] == "n"


def test_a_wrong_call_of_either_rename_leads_to_the_one_that_was_meant(pl):
    small(pl).save()
    with pytest.raises(OperationError) as e:
        pl.rename(name="big", too="bigger")
    assert "`too`" in e.value.message and "Did you mean `to`?" in e.value.hint
    for wrong in (("big", "bigger"), ("big",), ()):
        error = refusal(lambda wrong=wrong: pl.rename(*wrong), "INVALID_PARAMS")
        assert error.hint.endswith("The operation of this name is rename(name=..., to=...).")
        assert error.__notes__ == [f"hint: {error.hint}"]
    of_a_table = refusal(lambda: pl.rename(orders(1), colums={"id": "n"}), "INVALID_PARAMS")
    assert of_a_table.hint.endswith("Valid parameters: columns.")


def test_an_operation_that_needs_nothing_is_what_a_call_with_nothing_is(pl):
    small(pl).save()
    register(Op("list", OpKind.SQL, RenameArgs, select=_renamed))
    assert [line["name"] for line in pl.list()] == ["big"]
    assert pl.list(orders(1), {"id": "n"}).column_names == ["n"]
    assert pl.list({"id": "n"}) == Step(op="list", args={"columns": {"id": "n"}})


# -- in a notebook ----------------------------------------------------------------------------


def test_its_text_shows_the_steps_with_their_args_and_nothing_bound_or_secret(pl):
    p = pl.Pipeline("x")
    assert p._repr_html_() == "<p>pipeline &#x27;x&#x27; (unsaved)</p>"
    end = p.lake("sales.orders").filter("note == 'late' and amount > 5")
    page = p._repr_html_()
    args = "expr=&quot;note == &#x27;late&#x27; and amount &gt; 5&quot;"
    heads = "<th>id</th><th>op</th><th>args</th><th>takes</th>"
    for part in ("(unsaved)", heads, f"<td>filter</td><td>{args}</td><td>s1</td>"):
        assert part in page, page
    assert SECRET not in page and end._repr_html_() == page.replace(
        "<p>", "<p>step &#x27;s2&#x27; of ", 1
    )
    assert repr(p) == (
        "pipeline 'x' (unsaved)\n"
        '  s1: lake(table="sales.orders")\n'
        "  s2: filter(expr=\"note == 'late' and amount > 5\") <- s1"
    )
    assert repr(end) == f"step 's2' of {p!r}"  # a chain ends in a handle, so `print(p)` shows it
    p.save()
    assert "(revision 1)" in repr(p)
    p.write("sales.x")
    assert "(revision 1, with unsaved changes)" in repr(p)
    assert SECRET not in repr(p.document) + repr(pl.filter(f"note == '{SECRET}'"))


def test_what_a_bind_a_constant_or_a_rule_holds_is_in_no_text_of_a_pipeline(pl):
    p = pl.Pipeline("x", vars={"given": SECRET})
    query = f"select * from t where a = :a and password = '{SECRET}'"
    rows = p.source("erp", query, binds={"a": SECRET, "b": None})
    rules = [
        {"type": "accepted_values", "column": "kind", "values": [SECRET]},
        {"type": "range", "column": "qty", "min": 77_123, "name": SECRET},
    ]
    p.var("least", SECRET)
    p.var("some", [SECRET, "b"])
    end = rows.check(rules).pivot(on="kind", values=[SECRET], agg="sum(amount)")
    end = end.select([f"column_{n}" for n in range(30)]).drop_empty_rows()
    for text in (repr(p), repr(end), p._repr_html_(), end._repr_html_()):
        assert SECRET not in text and "77123" not in text and "77,123" not in text, text
    shown = repr(p)
    assert "binds=…)" in shown and 'var(name="least", value=…)' in shown
    assert '{"type": "range", "column": "qty", "min": …, "name": …}' in shown
    assert "drop_empty_rows() <- " in shown and '"column_1", ' in shown
    assert "column_29" not in shown and max(map(len, shown.splitlines())) < 400  # it is cut


def test_what_an_api_is_sent_is_in_no_text_of_a_pipeline_as_history_has_none_of_it(pl):
    p = pl.Pipeline("x")
    rows = p.api("fx", "v1/rates", method="POST", params={"q": SECRET, "n": [77_123]},
                 body={"x": SECRET, "deep": [{"y": 77_123}]})  # fmt: skip
    p.api("fx", "v1/more", method="POST", body=[SECRET])
    end = rows.fill_null({"note": "none"}).lookup("code", mapping={"HN": "Hanoi"})
    for text in (repr(p), repr(end), p._repr_html_(), end._repr_html_()):
        assert SECRET not in text and "77123" not in text and "77,123" not in text, text
    shown = repr(p)
    assert 'params=["n", "q"], body=…' in shown and shown.count("body=…") == 2, shown
    assert '{"note": "none"}' in shown and '{"HN": "Hanoi"}' in shown  # part of what a step does


def test_an_arg_is_one_line_whatever_it_holds(pl):
    p = pl.Pipeline("x")
    p.source("erp", "select 1\nfrom \u202edual\x9b2J -- ghi ch\u00fa")
    line = 's1: source(profile="erp", query="select 1\\nfrom \\u202edual\\u009b2J -- ghi ch\u00fa")'
    assert repr(p).splitlines()[1:] == [f"  {line}"]


def test_a_page_shows_no_name_as_markup(pl):
    p = pl.Pipeline("<script>")
    p.lake("a.b")
    assert "<script>" not in p._repr_html_() + p["s1"]._repr_html_()


def test_a_copy_goes_its_own_way(pl):
    p = small(pl)
    other = copy.copy(p)
    other.filter("id > 1")
    assert (len(p.document.steps), len(other.document.steps)) == (3, 4)


def test_a_copy_s_steps_have_their_own_columns(pl):
    """A step of the same id in the other pipeline has nothing to do with them."""
    register(next(op for op in FAKES if op.name == "fake_pick"))
    p = pl.Pipeline("x")
    p.lake("sales.orders")
    other = copy.copy(p)
    assert (other.fake_pick(["id"]).id, p.fake_pick(["day"]).id) == ("s2", "s2")
    assert other.filter("id > 2").id == "s3"
    error = refusal(lambda: p.filter("id > 2"), "INVALID_PIPELINE")
    assert "'id' is not a column here" in error.message
