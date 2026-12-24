"""What a person sees of the variables' values: each one in a dry run, a list by its first values
and how many it has. A real run shows none, and neither leaves one anywhere: not in run history, a
log, an error, a file or what a worker prints."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from toft.core.tenant import toft_home

from .conftest import ok, refused
from .running import Look, Numbers, chain, orders, run, temp_scopes

ORDERS = ("numbers", {"n": 25})
HELD = ("numbers", {"n": 1})  # the table a test gives the source
MARKER = "MARKER-VALUE-89"


def cut(name: str = "ids", id: str = "cut", **args: Any) -> dict[str, Any]:
    return {"id": id, "op": "slice", "args": {"name": name, **args}, "inputs": ["s1"]}


def var(name: str, value: Any) -> dict[str, Any]:
    return {"id": f"v_{name}", "op": "var", "args": {"name": name, "value": value}, "inputs": []}


def after(op: str, args: dict[str, Any], *inputs: str) -> dict[str, Any]:
    return {"op": op, "args": args, "inputs": list(inputs)}


@pytest.fixture
def marked(lakes: Any) -> Any:
    """`lakes`, whose source has the marker in each row's note."""
    Numbers.held = (orders(3, note=MARKER),)
    return lakes


# -- a dry run shows them ------------------------------------------------------------------------


def test_a_dry_run_shows_each_value_and_a_list_by_its_first_twenty(lakes):
    steps = (
        ORDERS,
        cut("ids", columns=["id"], where="id >= :least"),
        cut("top", "one", columns=["day"], where="id == 3", scalar=True),
        cut("big", "all"),
        var("few", ["a", None]),
        var("least", 2),
        after("filter", {"expr": "id in :ids or note in :few or day > :top or id > :since"}, "s1"),
    )
    res = run(lakes, *steps, dry_run=True, vars={"since": Decimal("1.50")})
    assert res.ok, res.errors
    assert res.report["variable_values"] == [
        {"name": "few", "kind": "list", "value": ["a", None], "count": 2},
        {"name": "ids", "kind": "list", "value": list(range(2, 22)), "count": 23},
        {"name": "least", "kind": "scalar", "value": 2, "count": None},
        {"name": "since", "kind": "scalar", "value": "1.50", "count": None},
        {"name": "top", "kind": "scalar", "value": "2026-03-04", "count": None},
    ]
    assert set(res.report["samples"]) == {"s1", "all", "s7"}
    assert res.report["variables"] == [
        {"name": name, "kind": kind}
        for name, kind in [
            ("few", "list"),
            ("ids", "list"),
            ("least", "scalar"),
            ("since", "scalar"),
            ("top", "scalar"),
        ]
    ]


def test_a_long_value_is_cut_as_a_row_s_is(lakes):
    Numbers.held = (pa.table({"a": ["x" * 500]}),)
    res = run(lakes, HELD, cut("ids", columns=["a"]), var("t", "y" * 500), dry_run=True)
    ids, t = res.report["variable_values"]
    assert ids["value"] == ["x" * 200 + "…"] and t["value"] == "y" * 200 + "…"


def test_a_dry_run_that_ends_early_shows_the_values_it_has(lakes):
    steps = (
        ORDERS,
        cut("ids", columns=["id"], length=1),
        after("sql", {"query": "select error('no') as n from s1"}, "s1"),
        {**cut("late", "after", columns=["n"]), "inputs": ["s3"]},
    )
    res = run(lakes, *steps, dry_run=True)
    assert not res.ok
    assert res.report["variable_values"] == [
        {"name": "ids", "kind": "list", "value": [0], "count": 1}
    ]


def test_a_real_run_shows_none(lakes):
    steps = (ORDERS, cut("ids", columns=["id"]), var("least", 2), after("limit", {"n": 1}, "s1"))
    assert ok(run(lakes, *steps))["variable_values"] == []


# -- and nothing keeps them ------------------------------------------------------------------------

CUTS = (
    cut("ids", columns=["note"]),
    cut("one", "one", columns=["note"], scalar=True),
    cut("big", "all"),
)
READ = "note in :ids and note == :one"
FAILING = {
    None: after("filter", {"expr": READ}, "s1"),
    "a value DuckDB can't convert": after("sql", {"query": "select cast(:one as int) as n"}, "s1"),
    "one value too many": {**cut("n", "n", columns=["id"], scalar=True)},
    "a column that is not there": after(
        "sql", {"query": "select no_such from big where note in :ids"}, "s1"
    ),
    "a rule": after(
        "check", {"rules": [{"type": "accepted_values", "column": "note", "values": ["a"]}]}, "s1"
    ),
}


def everywhere(s: Any, res: Any, capfd: Any) -> str:
    """All that is left of a run, but the answer to whoever ran it."""
    history = [
        s.dispatch("runs.show", run_id=res.run_id),
        s.dispatch("runs.list", limit=50),
        s.dispatch("pipeline.runs", name="p") if "p" in _names(s) else None,
    ]
    out, err = capfd.readouterr()
    found = (p for p in toft_home().rglob("*") if p.is_file() and p.suffix != ".lock")
    held = [str(p) for p in found if MARKER.encode() in p.read_bytes()]
    told = [json.dumps(one.to_dict(), default=str) for one in history if one is not None]
    return "".join([*told, out, err, *held])


def _names(s: Any) -> list[str]:
    return [line["name"] for line in ok(s.dispatch("pipeline.list"))["pipelines"]]


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("what", FAILING)
def test_no_value_of_a_slice_is_left_anywhere(marked, what, dry_run, capfd):
    res = run(marked, HELD, *CUTS, FAILING[what], dry_run=dry_run)
    assert res.ok == (what is None), res.errors
    assert MARKER not in everywhere(marked, res, capfd)
    said = json.dumps(
        [issue.message + (issue.hint or "") for issue in (*res.errors, *res.warnings)]
    )
    assert MARKER not in said
    assert MARKER not in json.dumps(
        {**res.report, "variable_values": 0, "samples": 0, "verdicts": 0}
    )
    if dry_run:
        assert MARKER in json.dumps(res.report["variable_values"])
    else:
        assert MARKER not in json.dumps([res.report["variable_values"], res.report["samples"]])
    assert temp_scopes(marked) == []


@pytest.mark.parametrize("dry_run", [False, True])
def test_no_value_is_left_anywhere_by_a_job(jobs, dry_run, capfd):
    Numbers.held = (orders(3, note=MARKER),)
    far = {"id": "s1", "op": "far", "args": {"n": 1}, "inputs": []}
    steps = (
        far,
        *CUTS,
        var("given", None),
        after("filter", {"expr": f"{READ} or note == :given"}, "s1"),
    )
    if dry_run:
        given = {"document": chain(*steps), "dry_run": True}
    else:
        ok(jobs.dispatch("pipeline.save", document=chain(*steps)))
        given = {"name": "p"}
    res = jobs.dispatch("pipeline.run", vars={"given": f"{MARKER}-2"}, **given)
    assert res.ok, res.errors
    assert MARKER not in everywhere(jobs, res, capfd)
    if dry_run:
        shown = {line["name"]: line["value"] for line in res.report["variable_values"]}
        assert shown["ids"] == [MARKER] and shown["one"] == MARKER
        assert shown["given"] == "<redacted>"  # as in all that a job answers with


def test_a_refused_value_is_not_in_the_refusal(lakes, capfd):
    steps = (ORDERS, cut("ids", columns=["id"]), after("filter", {"expr": "id in :ids"}, "s1"))
    ok(lakes.dispatch("pipeline.save", document=chain(*steps)))
    for vars, code in (
        ({"ids": MARKER}, "INVALID_VARIABLE"),
        ({"ids": [MARKER, 1]}, "INVALID_VARIABLE"),
        ({MARKER: 1}, "UNKNOWN_VARIABLE"),
    ):
        res = lakes.dispatch("pipeline.run", name="p", vars=vars)
        refused(res, code)
        assert MARKER not in json.dumps(res.to_dict(), default=str)
        assert MARKER not in everywhere(lakes, res, capfd)


def test_a_step_s_file_is_all_that_holds_a_value_while_the_run_goes(marked):
    """The files are in the run's temp scope, which goes with the run."""
    ok(run(marked, HELD, *CUTS, after("filter", {"expr": READ}, "s1"), ("look", {})))
    assert set(Look.seen[-1].files) == {f"{id}.parquet" for id in ("s1", "cut", "one", "all", "s5")}
    assert Look.seen[-1].table.num_rows == 3


def test_a_moment_is_shown_in_utc_and_read_as_it_is(lakes):
    moment = dt.datetime(2026, 3, 1, 8, 30, tzinfo=dt.timezone(dt.timedelta(hours=2)))
    Numbers.held = (pa.table({"at": pa.array([moment])}),)
    res = run(lakes, HELD, cut("at", columns=["at"], scalar=True), dry_run=True)
    assert res.report["variable_values"][0]["value"] == res.report["samples"]["s1"][0]["at"]
