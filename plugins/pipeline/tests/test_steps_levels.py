"""How strict a step's rows are: as the strictest of the inputs it declares, whatever the step makes
of them. Rows too strict for a lake are refused before anything is written there."""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import ok, refused
from .running import Look, lake_files, orders, run

HR = {"id": "hr", "op": "lake", "args": {"table": "hr.orders"}, "inputs": []}
SALES = {"id": "sales", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []}
BOTH = ("sales", "hr")
OF_TWO = [
    ("join", {"on": ["id"]}),
    ("join", {"on": ["id"], "how": "semi"}),
    ("join", {"on": ["id"], "how": "anti"}),
    ("union", {}),
    ("lookup", {"column": "id", "value": "note", "on_missing": "null", "to": "said"}),
    ("sql", {"query": "select id from sales"}),
]
OF_ONE = [
    ("select", {"columns": ["id"]}),
    ("drop", {"columns": ["note"]}),
    ("rename", {"columns": {"id": "n"}}),
    ("reorder", {"columns": ["note"]}),
    ("map", {"columns": {"one": "1"}}),
    ("add", {"columns": {"one": "1"}}),
    ("cast", {"columns": {"id": "varchar"}}),
    ("trim", {}),
    ("blank_to_null", {}),
    ("fill_null", {"columns": {"note": "x"}}),
    ("standardize_case", {"columns": ["note"], "case": "upper"}),
    ("dedupe", {"keys": ["note"]}),
    ("drop_empty_rows", {}),
    ("filter", {"expr": "id > 100"}),
    ("sort", {"by": ["id"]}),
    ("limit", {"n": 0}),
    ("top_n", {"n": 1, "by": ["id"]}),
    ("sample", {"n": 1}),
    ("lookup", {"column": "note", "mapping": {"a": "b"}, "on_missing": "null"}),
    ("group_by", {"keys": [], "agg": {"n": "count(*)"}}),
    ("pivot", {"on": "note", "values": {"none": None}, "agg": "count(*)"}),
    ("unpivot", {"columns": ["id"]}),
    ("explode", {"column": "notes"}),
    ("window", {"order_by": ["id"], "outputs": {"n": "row_number()"}}),
    ("ratio_to_total", {"column": "id", "out": "part"}),
    ("pct_change", {"column": "id", "order_by": ["id"], "out": "change"}),
    ("cagr", {"start": "id", "end": "id", "periods": 1, "out": "rate"}),
    ("sql", {"query": "select 1 as one"}),
]


@pytest.fixture
def strict(lakes: Any) -> Any:
    """`lakes` with a table in each of its two, `hr`'s confidential."""
    ok(lakes.dispatch("dataset.write", orders(4), table="hr.orders"))
    return lakes


def step(op: str, args: dict[str, Any], *inputs: str) -> dict[str, Any]:
    return {"id": "made", "op": op, "args": args, "inputs": list(inputs)}


@pytest.mark.parametrize(("op", "args"), OF_TWO)
def test_two_inputs_make_rows_as_strict_as_the_stricter(strict, op, args):
    """Whichever comes first, and though a semi join or a query shows nothing of it."""
    for inputs in (BOTH, BOTH[::-1]):
        before = lake_files(strict)
        res = run(strict, HR, SALES, step(op, args, *inputs), ("write", {"table": "sales.made"}))
        error = refused(res, "CLASSIFICATION_BLOCKED")
        assert "confidential" in error.message and lake_files(strict) == before
        ok(run(strict, HR, SALES, step(op, args, *inputs), ("write", {"table": "hr.made"})))


@pytest.mark.parametrize(("op", "args"), OF_ONE)
def test_a_step_makes_no_rows_less_strict(strict, op, args):
    """Not with no row left, and not with none of its columns."""
    before = lake_files(strict)
    res = run(strict, HR, step(op, args, "hr"), ("write", {"table": "sales.made"}))
    refused(res, "CLASSIFICATION_BLOCKED")
    assert lake_files(strict) == before


def test_a_step_that_is_beside_a_strict_one_is_no_stricter(strict):
    ok(
        run(
            strict, HR, SALES, step("sql", {"query": "select id from input"}, "sales"), ("look", {})
        )
    )
    assert Look.seen[-1].params.classification == "internal"
