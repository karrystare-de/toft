"""A run reads each lake table at one version, whoever writes to it meanwhile, but for what the run
itself wrote before."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import deltalake
import pytest

from toft.contracts import Status
from toft.testing import plan_of

from .conftest import ok, refused
from .running import Look, chain, lake_files, orders, run

TABLE = "sales.orders"  # six rows in `lakes`, of ids 0 to 5
LOOK = {"id": "look", "op": "look", "args": {}, "inputs": ["a"]}
STACK = {"id": "both", "op": "stack", "args": {}, "inputs": ["a", "b"]}
LAST = {"id": "last", "op": "look", "args": {}, "inputs": ["both"]}


def lake(id: str, table: str = TABLE) -> dict[str, Any]:
    return {"id": id, "op": "lake", "args": {"table": table}, "inputs": []}


def written(id: str, table: str = TABLE, mode: str = "append", *, of: str = "a") -> dict[str, Any]:
    return {"id": id, "op": "write", "args": {"table": table, "mode": mode}, "inputs": [of]}


def meanwhile(s: Any, act: Any = None) -> None:
    """The first `look` of a run does this: another session makes the table 3 rows."""

    def overwritten(folder: Path) -> None:
        Look.act = None
        ok(s.dispatch("dataset.write", orders(3, note="new"), table=TABLE, mode="overwrite"))

    Look.act = act or overwritten


def reads(report: Any) -> dict[str, int]:
    """The version that each step read, by the step's id."""
    return {line["id"]: line["read"]["version"] for line in report["steps"] if line.get("read")}


@pytest.mark.parametrize("dry_run", [False, True], ids=["run", "dry run"])
def test_two_steps_read_one_version(lakes, dry_run):
    meanwhile(lakes)
    res = run(lakes, lake("a"), LOOK, lake("b"), STACK, LAST, dry_run=dry_run)
    report = ok(res)
    assert reads(report) == {"a": 0, "b": 0} and not res.warnings
    assert [line["read"]["table"] for line in report["steps"] if line.get("read")] == [TABLE] * 2
    assert sorted(Look.seen[-1].table["id"].to_pylist()) == sorted([*range(6)] * 2)
    assert reads(ok(run(lakes, lake("a"), lake("b"), STACK, LAST))) == {"a": 1, "b": 1}


def test_a_table_that_one_step_reads_is_as_new_as_that_step(lakes):
    """No version is asked for as the run begins: a run that reads each table once has no need of
    any, and a day that comes meanwhile is in it."""
    meanwhile(lakes)
    ok(lakes.dispatch("dataset.write", orders(1), table="hr.orders"))
    first = {**LOOK, "inputs": ["other"]}
    steps = [lake("other", "hr.orders"), first, lake("b"), {**LAST, "inputs": ["b"]}]
    res = run(lakes, *steps)
    assert reads(ok(res)) == {"other": 0, "b": 1} and not res.warnings


def test_a_slice_of_a_lake_table_and_a_step_that_reads_it_have_one_version(lakes):
    cut = {
        "id": "cut",
        "op": "slice",
        "args": {"name": "newest", "from_": TABLE, "columns": ["note"], "where": "id == 0"}
        | {"scalar": True},
        "inputs": [],
    }
    kept = {"id": "kept", "op": "filter", "args": {"expr": "note == :newest"}, "inputs": ["b"]}
    meanwhile(lakes)
    first = {**LOOK, "inputs": ["other"]}
    ok(lakes.dispatch("dataset.write", orders(1), table="hr.orders"))
    report = ok(run(lakes, cut, lake("other", "hr.orders"), first, lake("b"), kept, ("look", {})))
    assert reads(report) == {"cut": 0, "other": 0, "b": 0}
    assert len(Look.seen[-1].rows) == 6


def test_a_step_reads_what_the_run_wrote_before_it(lakes):
    """And a dry run, which writes nothing, the version of the steps before it."""
    steps = [lake("a"), lake("b"), written("w"), lake("c"), lake("d")]
    assert reads(ok(run(lakes, *steps, dry_run=True))) == dict.fromkeys("abcd", 0)
    res = run(lakes, *steps)
    assert reads(ok(res)) == {"a": 0, "b": 0, "c": 1, "d": 1} and not res.warnings


def test_a_dry_run_reads_one_version_after_its_write_too(lakes):
    """That write is not made, so what comes after it reads the table as the others do."""
    meanwhile(lakes)
    res = run(lakes, lake("a"), LOOK, written("w"), lake("b"), STACK, LAST, dry_run=True)
    assert reads(ok(res)) == {"a": 0, "b": 0}


def test_two_versions_after_the_run_s_own_write_are_told(lakes):
    """Which version a write makes is known once it is made, and no plan names it."""
    after = {**LOOK, "inputs": ["b"]}
    meanwhile(lakes)
    res = run(lakes, lake("a"), written("w"), lake("b"), after, lake("c"))
    assert res.status is Status.SUCCESS and reads(res.report) == {"a": 0, "b": 1, "c": 2}
    (told,) = res.warnings
    assert told.code == "TWO_VERSIONS_READ"
    for part in ("step `c` (lake)", "sales.orders", "version 2", "step `b` (lake)", "version 1"):
        assert part in told.message
    assert "inputs" in told.hint


def test_a_write_of_somebody_else_after_the_run_s_own_is_told_to_one_step_too(lakes):
    """Its rows are not those that the run wrote, or not only those: nothing said so."""
    after = {**LOOK, "inputs": ["w"]}
    meanwhile(lakes)
    res = run(lakes, lake("a"), written("w"), after, lake("b"), lake("c"))
    assert res.status is Status.SUCCESS and reads(res.report) == {"a": 0, "b": 2, "c": 2}
    (told,) = res.warnings
    assert told.code == "TWO_VERSIONS_READ"
    for part in ("step `b` (lake)", "read version 2", "step `w` (write)", "wrote version 1"):
        assert part in told.message


@pytest.mark.parametrize("how", ["append", "overwrite", "merge", "merge of no rows"])
def test_a_table_as_the_run_wrote_it_is_read_without_a_word(lakes, how):
    """A merge of no rows makes no version: the table is as it was."""
    write = written("w", mode=how.split()[0], of="cut")
    if how.startswith("merge"):
        write["args"]["keys"] = ["id"]
    where = "id > 99" if how == "merge of no rows" else "id < 2"
    cut = {"id": "cut", "op": "filter", "args": {"expr": where}, "inputs": ["a"]}
    res = run(lakes, lake("a"), cut, write, lake("b"))
    report = ok(res)
    assert not res.warnings and reads(report)["b"] == report["writes"][0]["version"]


def test_a_table_that_is_dropped_and_made_anew_is_told(lakes):
    """It has a version of the number the run chose, with other rows."""

    def anew(folder: Path) -> None:
        Look.act = None
        ok(lakes.dispatch("dataset.drop", table=TABLE))
        ok(lakes.dispatch("dataset.write", orders(3), table=TABLE))

    meanwhile(lakes, anew)
    res = run(lakes, lake("a"), LOOK, lake("b"), STACK, LAST)
    assert res.status is Status.SUCCESS and reads(res.report) == {"a": 0, "b": 0}
    (told,) = res.warnings
    assert told.code == "TWO_VERSIONS_READ" and "made it anew" in told.message


def test_a_version_named_in_a_step_is_the_one_it_reads(lakes):
    ok(lakes.dispatch("dataset.write", orders(3), table=TABLE, mode="overwrite"))
    meanwhile(lakes)
    old = lake("old", f"{TABLE}@0")
    res = run(lakes, lake("a"), old, LOOK, lake("b"), written("w", "sales.x"))
    assert reads(ok(res)) == {"a": 1, "old": 0, "b": 1} and not res.warnings


@pytest.mark.parametrize("gone", ["files", "log"])
def test_a_version_that_is_gone_by_the_later_step_is_told(lakes, gone):
    def cleaned(folder: Path) -> None:
        Look.act = None
        for n in range(12):
            new = orders(3, note=f"new {n}")
            ok(lakes.dispatch("dataset.write", new, table=TABLE, mode="overwrite"))
        first = next(f for f in lake_files(lakes) if f.endswith("00000000000000000000.json"))
        table = deltalake.DeltaTable(Path(first).parent.parent)
        if gone == "files":
            table.vacuum(retention_hours=0, dry_run=False, enforce_retention_duration=False)
        else:
            table.create_checkpoint()
            Path(first).unlink()

    meanwhile(lakes, cleaned)
    code = {"files": "TABLE_UNREADABLE", "log": "TABLE_VERSION_NOT_FOUND"}[gone]
    error = refused(run(lakes, lake("a"), LOOK, lake("b"), written("w", "sales.x")), code)
    assert "step `b` (lake)" in error.message and "version 0" in error.message
    assert (
        "The run reads version 0 of sales.orders in each step that reads the table: the newest as "
        "it began. That one is gone since, so run the pipeline again: the new run takes the newest "
        "there is then. If that fails too: "
    ) in error.hint


def test_a_table_that_is_not_there_is_refused_as_ever(lakes):
    res = run(lakes, lake("a", "sales.nope"), lake("b", "sales.nope"), STACK, LAST)
    assert "sales.nope" in refused(res, "TABLE_NOT_FOUND").hint or res.errors
    res = run(lakes, lake("a", "none.orders"), lake("b", "none.orders"), STACK, LAST)
    refused(res, "LAKE_NOT_FOUND")


def test_a_job_reads_one_version_too(jobs):
    """Its plan is made in main, and so is the version: the job is told it."""
    meanwhile(jobs)
    far = {"id": "far", "op": "far", "args": {"n": 3}, "inputs": []}
    report = ok(run(jobs, far, lake("a"), LOOK, lake("b"), STACK, LAST))
    assert reads(report) == {"a": 0, "b": 0}


def test_the_plan_names_the_version(lakes):
    ok(lakes.dispatch("pipeline.save", document=chain(lake("a"), lake("b"), STACK, LAST)))
    children = plan_of(lakes, "pipeline.run", name="p").children
    tables = [c.params["table"] for c in children if c.operation == "dataset.fetch_all"]
    assert tables == [f"{TABLE}@0"] * 2
