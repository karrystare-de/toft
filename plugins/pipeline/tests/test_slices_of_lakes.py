"""Slices of lake tables, and how strict what a slice makes is: a list, a value and a table cut from
confidential rows are confidential, and so are the rows of each step that reads one."""

from __future__ import annotations

from typing import Any

import pyarrow.parquet as pq
import pytest

from toft.testing import plan_of

from .conftest import ok, refused
from .running import Look, chain, lake_files, orders, run
from .test_personal_names import personal  # noqa: F401

SALES = {"id": "sales", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []}
HR = {"id": "hr", "op": "lake", "args": {"table": "hr.orders"}, "inputs": []}


@pytest.fixture
def strict(lakes: Any) -> Any:
    """`lakes` with a table in each of its two, `hr`'s confidential."""
    ok(lakes.dispatch("dataset.write", orders(4), table="hr.orders"))
    return lakes


def cut(name: str = "ids", *inputs: str, **args: Any) -> dict[str, Any]:
    return {"id": "cut", "op": "slice", "args": {"name": name, **args}, "inputs": list(inputs)}


def step(op: str, args: dict[str, Any], *inputs: str) -> dict[str, Any]:
    return {"id": "made", "op": op, "args": args, "inputs": list(inputs)}


# -- a lake table -------------------------------------------------------------------------------


def test_a_slice_of_a_lake_table_is_planned_as_a_lake_read(lakes):
    seen: list[Any] = []
    Look.act = lambda folder: seen.extend(
        (f.name, pq.read_schema(f).names) for f in sorted(folder.glob("*cut*"))
    )
    steps = (
        cut(from_="sales.orders", columns=["id"], where="amount > 3"),
        SALES,
        step("filter", {"expr": "id in :ids"}, "sales"),
        ("look", {}),
    )
    planned = lakes.dispatch("pipeline.run", document=chain(*steps), dry_run=True)
    ok(planned)
    seen.clear()
    res = run(lakes, *steps)
    report = ok(res)
    assert Look.seen[-1].table.column("id").to_pylist() == [4, 5]
    assert [line["rows"] for line in report["steps"]] == [2, 6, 2, 2]
    children = lakes.dispatch("runs.show", run_id=res.run_id).report["children"]
    reads = [child for child in children if child["operation"] == "dataset.fetch_all"]
    assert len(reads) == 2
    assert seen == [
        ("_cut.lake.parquet", ["id", "amount", "day", "note"]),
        ("cut.parquet", ["v"]),
    ]


def test_the_plan_names_the_lake_read_of_a_slice_with_all_its_params(s):
    """And the level of what reads it, so that the write it feeds is the one that is planned."""
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake", classification="internal"))
    ok(s.dispatch("dataset.write", orders(6), table="sales.orders"))
    steps = (
        cut(from_="sales.orders@0", columns=["id"]),
        step("sql", {"query": "select id from input where id in :ids"}, "far"),
        {"id": "far", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []},
        {"id": "w", "op": "write", "args": {"table": "sales.x"}, "inputs": ["made"]},
    )
    ok(s.dispatch("pipeline.save", document=chain(*steps)))
    reads, writes = (
        [dict(c.params) for c in plan_of(s, "pipeline.run", name="p").children if c.operation == op]
        for op in ("dataset.fetch_all", "dataset.write")
    )
    slices = {"table": "sales.orders@0", "to_parquet": "_cut.lake.parquet", "max_rows": None}
    assert [read["to_parquet"] for read in reads] == ["_cut.lake.parquet", "far.parquet"]
    assert slices.items() <= reads[0].items()
    assert [(write["parquet"], write["classification"]) for write in writes] == [
        ("made.parquet", "internal")
    ]
    explained = s.dispatch("runtimes.explain", operation="pipeline.run", params={"name": "p"})
    assert ok(explained)["children"] == ["dataset.fetch_all", "dataset.write"]
    ok(s.dispatch("pipeline.run", name="p"))


def test_a_table_and_one_value_are_cut_from_a_lake_too(lakes):
    steps = (
        cut("big", from_="sales.orders@0", columns=["id", "note"], length=2, offset=1),
        {
            **cut("top", from_="sales.orders", columns=["id"], where="id == 2", scalar=True),
            "id": "x",
        },
        SALES,
        step(
            "sql",
            {"query": "select b.id from big b, sales s where s.id = b.id and b.id < :top"},
            "sales",
        ),
        ("look", {}),
    )
    ok(run(lakes, *steps))
    assert Look.seen[-1].table.column("id").to_pylist() == [1]


def test_a_dry_run_reads_the_first_rows_of_the_table(lakes):
    steps = (
        cut(from_="sales.orders", columns=["id"]),
        SALES,
        step("filter", {"expr": "id in :ids"}, "sales"),
    )
    res = run(lakes, *steps, dry_run=True, rows=3)
    assert res.ok, res.errors
    (warning,) = res.warnings
    assert (
        warning.code == "FIRST_ROWS_ONLY" and "step `cut` (slice), step `sales`" in warning.message
    )
    assert [(line["rows"], line["first_rows"]) for line in res.report["steps"]] == [(3, 3)] * 3


def test_a_table_that_is_not_there_is_refused_before_a_row_is_read(lakes):
    steps = (SALES, ("write", {"table": "sales.out"}), cut(from_="sales.orderz", columns=["id"]))
    error = refused(run(lakes, *steps), "TABLE_NOT_FOUND")
    assert error.message.startswith("step `cut` (slice): ")
    refused(lakes.dispatch("dataset.fetch_all", table="sales.out"), "TABLE_NOT_FOUND")


def test_a_table_an_earlier_step_writes_is_cut_from_that_step(lakes):
    steps = (
        SALES,
        {"id": "out", "op": "write", "args": {"table": "sales.out"}, "inputs": ["sales"]},
        cut(from_="sales.out", columns=["id"]),
    )
    error = refused(run(lakes, *steps), "TABLE_NOT_FOUND")
    assert "step `out` (write) writes that table" in error.hint and "['out']" in error.hint


def test_a_column_the_table_has_not_is_refused_by_name(lakes):
    error = refused(run(lakes, cut(from_="sales.orders", columns=["idd"])), "INVALID_PARAMS")
    assert "`idd`" not in error.message and "`id`" in error.hint


def test_a_value_given_to_the_run_reads_no_table(lakes):
    steps = (
        cut(from_="sales.orders", columns=["id"]),
        ("numbers", {"n": 9}),
        ("filter", {"expr": "id in :ids"}),
        ("look", {}),
    )
    ok(lakes.dispatch("pipeline.save", document=chain(*steps)))
    res = lakes.dispatch("pipeline.run", name="p", vars={"ids": [8, 1]})
    assert ok(res)["steps"][0]["rows"] is None
    assert Look.seen[-1].table.column("id").to_pylist() == [1, 8]
    children = lakes.dispatch("runs.show", run_id=res.run_id).report["children"]
    assert "dataset.fetch_all" not in [child["operation"] for child in children]


def test_a_personal_table_is_refused_in_a_tenant(jobs, local, api, personal):  # noqa: F811
    document = chain(cut(from_="personal:sales.orders", columns=["id"]), SALES)
    ok(jobs.dispatch("pipeline.save", document=document))
    for dry_run in (False, True):
        res = jobs.dispatch("pipeline.run", name="p", dry_run=dry_run)
        error = refused(res, "PERSONAL_NOT_COPIED")
        assert error.message.startswith("step `cut` (slice)")


# -- how strict -------------------------------------------------------------------------------

READERS = [
    (cut("ids", "hr", columns=["id"]), "filter", {"expr": "id not in :ids"}),
    (cut("ids", "hr", columns=["id"]), "sql", {"query": "select id from sales where id in :ids"}),
    (cut("ids", "hr", columns=["id"]), "add", {"columns": {"in_hr": "id in :ids"}}),
    (cut("ids", from_="hr.orders", columns=["id"]), "filter", {"expr": "id in :ids"}),
    (cut("top", "hr", columns=["id"], where="id == 2", scalar=True), "filter", {"expr": "id>:top"}),
    (cut("top", "hr", columns=["id"], length=1, scalar=True), "map", {"columns": {"t": ":top"}}),
    (cut("big", "hr"), "sql", {"query": "select id from sales where exists (from BIG)"}),
    (cut("big", from_="hr.orders"), "sql", {"query": 'select 1 as one from "big"'}),
]


@pytest.mark.parametrize(("sliced", "op", "args"), READERS)
def test_what_reads_a_slice_is_as_strict_as_the_rows_it_was_cut_from(strict, sliced, op, args):
    steps = (HR, SALES, sliced, step(op, args, "sales"))
    before = lake_files(strict)
    error = refused(
        run(strict, *steps, ("write", {"table": "sales.made"})), "CLASSIFICATION_BLOCKED"
    )
    assert "confidential" in error.message and lake_files(strict) == before
    if "hr" in sliced["inputs"]:
        assert "step `hr` (lake)" in error.hint
    else:
        assert "step `cut` (slice)" in error.hint
    ok(run(strict, *steps, ("write", {"table": "hr.made"})))


@pytest.mark.parametrize("op", ["join", "union", "lookup"])
def test_a_table_taken_as_an_input_is_as_strict_as_its_rows(strict, op):
    args = {
        "join": {"on": ["id"], "how": "semi"},
        "union": {},
        "lookup": {"column": "id", "value": "note", "on_missing": "null", "to": "said"},
    }
    steps = (HR, SALES, cut("big", "hr"), step(op, args[op], "sales", "big"))
    refused(run(strict, *steps, ("write", {"table": "sales.made"})), "CLASSIFICATION_BLOCKED")
    ok(run(strict, *steps, ("write", {"table": "hr.made"})))


def test_a_slice_cut_with_a_strict_list_is_strict_itself(strict):
    steps = (
        HR,
        cut("ids", "hr", columns=["id"]),
        SALES,
        {**cut("few", "sales", columns=["id"], where="id in :ids"), "id": "again"},
        step("filter", {"expr": "id in :few"}, "sales"),
    )
    refused(run(strict, *steps, ("write", {"table": "sales.made"})), "CLASSIFICATION_BLOCKED")


def test_the_step_after_a_slice_is_no_stricter_for_it(strict):
    """Its own rows are the ones the slice was given."""
    steps = (HR, cut("ids", "hr", columns=["id"]), SALES, step("limit", {"n": 1}, "sales"))
    ok(run(strict, *steps, ("write", {"table": "sales.made"})))


def test_a_value_the_run_was_given_is_not_as_strict_as_the_rows_left_out(strict):
    """The rows are not read, and whoever runs it holds the value already."""
    steps = (
        cut("ids", from_="hr.orders", columns=["id"]),
        SALES,
        step("filter", {"expr": "id in :ids"}, "sales"),
        ("write", {"table": "sales.made"}),
    )
    ok(strict.dispatch("pipeline.save", document=chain(*steps)))
    ok(strict.dispatch("pipeline.run", name="p", vars={"ids": [1]}))


def test_the_result_is_as_strict_as_the_values_a_dry_run_shows(strict):
    steps = (HR, cut("ids", "hr", columns=["id"]))
    assert str(run(strict, *steps, dry_run=True).classification) == "confidential"
