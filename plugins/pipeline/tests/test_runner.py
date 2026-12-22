"""A pipeline run in main, through the Dispatcher, on a real session that can start no runtime:
its rows, its step files, its report, its levels, its dry run and its one recorded run. What
goes wrong is in test_runner_failures.py, and what SQL can't reach in test_runner_sandbox.py."""

from __future__ import annotations

import datetime as dt
import decimal
import json
import os
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.session import Session
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.ops import OPS, OpKind

from .conftest import ok, real_session, refused
from .running import Look, Numbers, chain, ids, lake_files, orders, run, temp_scopes

LAKE = ("lake", {"table": "sales.orders"})
BIG = ("filter", {"expr": "amount >= 3"})
UNIQUE = [{"type": "unique", "columns": ["id"]}]


def write(table: str = "sales.big", mode: str = "append") -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table, "mode": mode})


def timeless(report: dict[str, Any]) -> dict[str, Any]:
    """The report without its steps' seconds, each of which is a number."""
    assert all(step.pop("seconds") >= 0 for step in report["steps"])
    return report


def top_runs(s: Session, **where: Any) -> list[dict[str, Any]]:
    return ok(s.dispatch("runs.list", limit=1000, **where))["runs"]


# -- what a run does ---------------------------------------------------------------------------


def test_the_real_ops_are_registered():
    kinds = {name: OPS[name].kind for name in ("lake", "filter", "write")}
    assert kinds == {"lake": OpKind.SOURCE, "filter": OpKind.SQL, "write": OpKind.WRITE}


def test_a_lake_s_rows_are_filtered_and_written(lakes):
    res = run(lakes, LAKE, BIG, write())
    columns = {"id": "BIGINT", "amount": "DOUBLE", "day": "DATE", "note": "VARCHAR"}
    line = {"columns": columns, "findings": [], "error": None}
    assert timeless(ok(res)) == {
        "name": "p",
        "dry_run": False,
        "steps": [
            {"id": "s1", "op": "lake", "rows": 6, **line},
            {"id": "s2", "op": "filter", "rows": 3, **line},
            {"id": "s3", "op": "write", "rows": 3, **line},
        ],
        "failed": None,
        "variables": [],
        "writes": [{"step": "s3", "table": "sales.big", "version": 0, "rows": 3}],
    }
    assert ids(lakes, "sales.big") == [3, 4, 5]
    assert res.classification == "internal" and res.metrics == {"steps": 3, "rows": 3}
    again = ok(run(lakes, LAKE, BIG, write()))
    assert again["writes"][0]["version"] == 1 and ids(lakes, "sales.big") == [3, 4, 5] * 2
    over = ok(run(lakes, LAKE, BIG, write(mode="overwrite")))
    assert over["writes"][0]["version"] == 2 and ids(lakes, "sales.big") == [3, 4, 5]


def test_a_version_of_a_lake_table_can_be_read(lakes):
    lakes.dispatch("dataset.write", orders(2, start=6), table="sales.orders").raise_for_error()
    old = ok(run(lakes, ("lake", {"table": "sales.orders@0"}), write("sales.old")))
    new = ok(run(lakes, LAKE, write("sales.new")))
    assert (old["steps"][0]["rows"], new["steps"][0]["rows"]) == (6, 8)


def test_a_variable_is_bound(lakes):
    keep = ("filter", {"expr": "day >= :since and amount != :skip and note == :note"})
    values = {"since": "2026-03-03", "skip": 4, "note": "x", "unused": True}
    report = ok(run(lakes, LAKE, keep, write(), vars=values))
    assert ids(lakes, "sales.big") == [2, 3, 5]
    # which there are, never a value: a run's report goes where the document may not
    assert report["variables"] == [{"name": n, "kind": "scalar"} for n in sorted(values)]


def test_every_type_a_lake_holds_comes_through_as_it_was(lakes):
    """From Delta to a Parquet file, through DuckDB to another, and into Delta again."""
    when = dt.datetime(2026, 3, 1, 10, 30, 0, 123456)
    held = pa.table(
        {
            "i8": pa.array([1, None], pa.int8()),
            "i16": pa.array([-2, None], pa.int16()),
            "i32": pa.array([3, None], pa.int32()),
            "i64": pa.array([2**62, None], pa.int64()),
            "f32": pa.array([0.5, None], pa.float32()),
            "f64": pa.array([0.1, None], pa.float64()),
            "money": pa.array([decimal.Decimal("12.34"), None], pa.decimal128(38, 2)),
            "yes": pa.array([True, None], pa.bool_()),
            "text": pa.array(["é ' \" \n", None], pa.string()),
            "bytes": pa.array([b"\x00\xff", None], pa.binary()),
            "day": pa.array([dt.date(1969, 12, 31), None], pa.date32()),
            "utc": pa.array([when.replace(tzinfo=dt.UTC), None], pa.timestamp("us", "UTC")),
            "local": pa.array([when, None], pa.timestamp("us")),
            "list": pa.array([[1, None], None], pa.list_(pa.int64())),
            "struct": pa.array(
                [{"a": "x", "b": 1}, None], pa.struct([("a", pa.string()), ("b", pa.int64())])
            ),
            "map": pa.array([[("k", 1)], None], pa.map_(pa.string(), pa.int64())),
        }
    )
    lakes.dispatch("dataset.write", held, table="sales.types").raise_for_error()
    source = ("lake", {"table": "sales.types"})
    ok(run(lakes, source, ("filter", {"expr": "yes or is_null(yes)"}), write("sales.copy")))
    before, after = (
        lakes.dispatch("dataset.fetch_all", table=t).raise_for_error().value
        for t in ("sales.types", "sales.copy")
    )
    assert after.schema.remove_metadata() == before.schema.remove_metadata()
    assert after.to_pylist() == before.to_pylist()
    # and into the table they came from, whose columns an append must fit
    ok(run(lakes, source, ("filter", {"expr": "not is_null(i8)"}), write("sales.types")))


def test_steps_take_any_step_before_them(lakes):
    """Two steps of one source, put together again; and a step after a write takes what was
    written."""
    report = ok(
        run(
            lakes,
            {"id": "all", "op": "lake", "args": {"table": "sales.orders"}},
            {"id": "low", "op": "filter", "inputs": ["all"], "args": {"expr": "id < 1"}},
            {"id": "high", "op": "filter", "inputs": ["all"], "args": {"expr": "id > 4"}},
            {"id": "both", "op": "stack", "inputs": ["high", "low"], "args": {}},
            {"id": "store", "op": "write", "inputs": ["both"], "args": {"table": "sales.ends"}},
            {"id": "after", "op": "filter", "inputs": ["store"], "args": {"expr": "id > 0"}},
        )
    )
    assert [step["rows"] for step in report["steps"]] == [6, 1, 1, 2, 2, 1]
    assert ids(lakes, "sales.ends") == [5, 0]


def test_a_step_with_no_rows_keeps_its_columns(lakes):
    report = ok(run(lakes, LAKE, ("filter", {"expr": "id < 0"}), ("filter", {"expr": "id == 1"})))
    assert [step["rows"] for step in report["steps"]] == [6, 0, 0]
    assert list(report["steps"][2]["columns"]) == ["id", "amount", "day", "note"]


# -- the step files ----------------------------------------------------------------------------


def test_each_step_s_rows_are_a_file_named_for_it_in_the_run_s_temp_scope(lakes):
    before = temp_scopes(lakes)
    big = {"id": "big", "op": "filter", "args": {"expr": "id > 3"}}
    res = run(lakes, LAKE, big, ("look", {}))
    assert ok(res)["writes"][0]["rows"] == 2
    (seen,) = Look.seen
    assert set(seen.files) == {"s1.parquet", "big.parquet"} and all(seen.files.values())
    assert seen.params.parquet == "big.parquet"  # a name in the scope, never a path
    assert [row["id"] for row in seen.rows] == [4, 5]
    assert seen.folder.parent.name == "scopes" and seen.folder.parent.parent.name == "temp"
    assert not seen.folder.exists() and temp_scopes(lakes) == before == []


def test_no_step_reads_a_whole_table(lakes, monkeypatch):
    def whole(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a whole table was read into memory")

    with monkeypatch.context() as patched:
        for owner in (pq.ParquetFile, pq.ParquetDataset):
            patched.setattr(owner, "read", whole)
        patched.setattr(pq, "read_table", whole)
        ok(run(lakes, LAKE, BIG, write()))
        ok(run(lakes, LAKE, BIG, write(), dry_run=True))
    assert ids(lakes, "sales.big") == [3, 4, 5]


# -- in main, as one recorded run ----------------------------------------------------------------


SETTINGS = "SELECT current_setting('memory_limit') AS memory, current_setting('threads') AS threads"


def test_its_duckdb_takes_no_more_memory_than_its_config_says(lakes):
    """DuckDB's own limit is most of the machine's memory, and it uses what it may."""
    ok(run(lakes, ("raw", {"sql": SETTINGS}), ("look", {})))
    with real_session(pipeline=PipelineConfig(memory_bytes=300 * 2**20, threads=2)) as small:
        ok(run(small, ("raw", {"sql": SETTINGS}), ("look", {})))
    default, less = (seen.rows[0] for seen in Look.seen)
    assert default == {"memory": "2.0 GiB", "threads": min(4, os.cpu_count() or 4)}
    assert less == {"memory": "300.0 MiB", "threads": 2}


def test_wide_rows_are_kept_in_small_row_groups(lakes):
    """A reader holds a row group at a time, and DuckDB's own is 122,880 rows however wide."""
    groups: list[int] = []

    def count(folder: Path) -> None:
        held = pq.read_metadata(folder / "s1.parquet")
        groups.extend(held.row_group(i).num_rows for i in range(held.num_row_groups))

    Look.act = count
    wide = "SELECT i, repeat(md5(i::VARCHAR), 250) AS note FROM range(10000) t(i)"  # 80 MB
    ok(run(lakes, ("raw", {"sql": wide}), ("look", {})))
    assert sum(groups) == 10_000 and max(groups) <= 5000


def test_it_is_one_dispatch_and_one_recorded_run_in_main(lakes, capfd):
    before = {r["run_id"] for r in top_runs(lakes)}
    res = run(lakes, LAKE, BIG, write())
    ok(res)
    (mine,) = [r for r in top_runs(lakes) if r["run_id"] not in before]
    assert (mine["run_id"], mine["operation"]) == (res.run_id, "pipeline.run")
    shown = ok(lakes.dispatch("runs.show", run_id=res.run_id))
    # what its steps ran is recorded under it, not beside it
    called = [child["operation"] for child in shown["children"]]
    assert "dataset.fetch_all" in called and "dataset.write" in called
    assert ok(lakes.dispatch("runtimes.list"))["runtimes"] == []
    assert capfd.readouterr().err == ""  # no worker started, no progress line


# -- levels ------------------------------------------------------------------------------------


def test_a_step_s_rows_are_as_strict_as_its_strictest_input(lakes):
    """Through every step to the write, which a lake below that level refuses."""
    lakes.dispatch("dataset.write", orders(2), table="hr.staff").raise_for_error()
    steps = (
        {"id": "low", "op": "lake", "args": {"table": "sales.orders"}},
        {"id": "high", "op": "lake", "args": {"table": "hr.staff"}},
        {"id": "both", "op": "stack", "inputs": ["low", "high"], "args": {}},
        {"id": "some", "op": "filter", "args": {"expr": "id > 0"}},
    )
    res = run(lakes, *steps, write("sales.mixed"))
    error = refused(res, "CLASSIFICATION_BLOCKED")
    assert "step `high` (lake)" in error.hint and "step `s5` (write)" in error.message
    assert res.classification == "confidential" and res.report["failed"] == "s5"
    assert res.report["writes"] == []
    assert lakes.dispatch("dataset.show", table="sales.mixed").errors[0].code == "TABLE_NOT_FOUND"
    ok(run(lakes, *steps, write("hr.mixed")))
    # the write of what has seen no confidential row is no stricter for the step beside it
    ok(run(lakes, *steps[:2], {**steps[3], "inputs": ["low"]}, write("sales.low")))


def test_a_source_s_own_level_is_its_rows_level(lakes):
    refused(
        run(lakes, ("numbers", {"n": 3, "level": "restricted"}), write("hr.n")),
        "CLASSIFICATION_BLOCKED",
    )
    res = run(lakes, ("numbers", {"n": 3, "level": "public"}), ("look", {}))
    assert ok(res) and res.classification == "public"
    assert Look.seen[0].params.classification == "public"


# -- a dry run ----------------------------------------------------------------------------------


def test_a_dry_run_runs_every_step_and_writes_nothing(lakes):
    before, tables = lake_files(lakes), ok(lakes.dispatch("dataset.tables"))
    artifacts = ok(lakes.dispatch("artifacts.find"))
    res = run(lakes, LAKE, BIG, write(), dry_run=True)
    report = timeless(ok(res))
    assert report["dry_run"] is True
    assert [step["rows"] for step in report["steps"]] == [6, 3, 3]
    assert report["writes"] == [{"step": "s3", "table": "sales.big", "version": 0, "rows": 3}]
    sample = report["steps"][1]["sample"]
    assert sample[0] == {"id": 3, "amount": 3.0, "day": "2026-03-04", "note": "x"}
    assert [row["id"] for row in sample] == [3, 4, 5]
    assert len(report["steps"][0]["sample"]) == 5  # of its 6 rows
    assert lake_files(lakes) == before and temp_scopes(lakes) == []
    assert ok(lakes.dispatch("dataset.tables")) == tables
    assert ok(lakes.dispatch("artifacts.find")) == artifacts


def test_run_history_labels_a_dry_run_and_no_real_one(lakes):
    dry, real = run(lakes, LAKE, BIG, dry_run=True), run(lakes, LAKE, BIG)
    assert ok(dry)["dry_run"] is True and ok(real)["dry_run"] is False
    for wanted, value in ((dry, "true"), (real, "false")):
        found = top_runs(lakes, where=f"dry_run={value}")
        assert [r["run_id"] for r in found if r["operation"] == "pipeline.run"] == [wanted.run_id]


@pytest.mark.parametrize(("rows", "read"), [(4, 4), (1, 1), (99, 30)])
def test_a_dry_run_reads_at_most_rows_of_each_source(lakes, rows, read):
    """A source that can't be told to stop gives its batch, and is asked for no other."""
    report = ok(run(lakes, ("numbers", {"n": 30}), dry_run=True, rows=rows))
    assert report["steps"][0]["rows"] == read
    assert sum(Numbers.given) == (10 if rows < 10 else 30) and Numbers.closed == [True]


def test_a_dry_run_reads_1000_rows_of_each_source_unless_told(lakes):
    lakes.dispatch("dataset.write", orders(1500), table="sales.many").raise_for_error()
    many = ("lake", {"table": "sales.many"})
    assert ok(run(lakes, many, dry_run=True))["steps"][0]["rows"] == 1000
    assert ok(run(lakes, many))["steps"][0]["rows"] == 1500  # a real run reads all of it


def test_a_dry_run_tests_the_target_s_contract(lakes):
    """A failed contract is a finding: the steps after it are tried all the same."""
    ok(run(lakes, LAKE, write()))
    lakes.dispatch("dataset.contract", table="sales.big", rules=UNIQUE).raise_for_error()
    before = lake_files(lakes)
    steps = (LAKE, write(), ("filter", {"expr": "id > 1"}), write("sales.other"))
    res = run(lakes, *steps, dry_run=True)
    error = refused(res, "CONTRACT_FAILED")
    assert "step `s2` (write)" in error.message
    report = json.loads(json.dumps(res.to_dict()["report"]))
    assert report["failed"] == "s2" and [s["rows"] for s in report["steps"]] == [6, None, 4, 4]
    (finding,) = report["steps"][1]["findings"]
    assert (finding["type"], finding["passed"], finding["violations"]) == ("unique", False, 6)
    assert report["writes"] == [{"step": "s4", "table": "sales.other", "version": 0, "rows": 4}]
    assert lake_files(lakes) == before
    lakes.dispatch("dataset.contract", table="sales.big", clear=True).raise_for_error()
    ok(run(lakes, *steps, dry_run=True))


def test_a_sample_shows_values_as_json_and_cuts_a_long_one(lakes):
    odd = pa.table(
        {"id": [1], "t": ["é" * 5000], "b": [b"\x01\xff"], "l": [["y" * 5000]], "n": [float("nan")]}
    )
    lakes.dispatch("dataset.write", odd, table="sales.odd").raise_for_error()
    res = run(lakes, ("lake", {"table": "sales.odd"}), dry_run=True)
    (row,) = ok(res)["steps"][0]["sample"]
    assert row["b"] == "01ff" and row["n"] == "NaN" and row["id"] == 1
    assert row["t"].startswith("ééé") and len(row["t"]) <= 201 and len(row["l"]) <= 201


def test_a_real_run_s_report_holds_no_row(lakes):
    res = run(lakes, LAKE, BIG, write())
    assert all("sample" not in step for step in ok(res)["steps"])


# -- refused before anything runs ----------------------------------------------------------------


def test_what_cannot_run_is_refused_before_a_row_is_read(lakes):
    before = lake_files(lakes)
    numbers = ("numbers", {"n": 5})
    for steps, more, code in (
        ((numbers, ("filter", {"expr": "id >"})), {}, "INVALID_PIPELINE"),
        ((numbers, ("later", {})), {}, "STEP_NOT_RUNNABLE"),
        (
            (numbers, ("filter", {"expr": "id in :few"})),
            {"vars": {"few": [1]}},
            "LIST_VARIABLE_NOT_RUNNABLE",
        ),
    ):
        error = refused(run(lakes, *steps, **more), code)
        assert error.hint
    assert Numbers.given == [] and lake_files(lakes) == before and temp_scopes(lakes) == []


def test_a_document_is_never_kept_in_run_history(lakes):
    res = run(lakes, LAKE, ("filter", {"expr": "note == 'MARKER-VALUE'"}))
    ok(res)
    assert "MARKER-VALUE" not in json.dumps(ok(lakes.dispatch("runs.show", run_id=res.run_id)))


def test_chain_builds_what_a_person_would():
    assert chain(LAKE, BIG)["steps"][1] == {
        "id": "s2",
        "op": "filter",
        "args": {"expr": "amount >= 3"},
        "inputs": ["s1"],
    }
