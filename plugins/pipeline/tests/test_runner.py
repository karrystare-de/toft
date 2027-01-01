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

from toft.core.classification import Classification
from toft.core.scoped_paths import ScopedPath
from toft.session import Session
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.document import PipelineDocument
from toft_pipeline.ops import OPS, Call, Op, OpKind, StepFile, child_call

from .conftest import ok, real_session, refused
from .running import (
    Look,
    NoArgs,
    Numbers,
    chain,
    ids,
    lake_files,
    orders,
    run,
    temp_scopes,
    version_id,
)

LAKE = ("lake", {"table": "sales.orders"})
BIG = ("filter", {"expr": "amount >= 3"})
UNIQUE = [{"type": "unique", "columns": ["id"]}]
MARKER = "MARKER-VALUE-9d20"


def write(table: str = "sales.big", mode: str = "append") -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table, "mode": mode})


def merge(*keys: str, table: str = "sales.big") -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table, "mode": "merge", "keys": list(keys)})


def timeless(report: dict[str, Any]) -> dict[str, Any]:
    """The report without its steps' seconds, each of which is a number, and the pipeline's id."""
    assert all(step.pop("seconds") >= 0 for step in report["steps"])
    assert (report.pop("id") is None) == (report["rev"] is None)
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
    none = {"first_rows": None, "query_read": None, "error": None}
    line = {"columns": columns, "findings": [], **none}
    document = PipelineDocument.from_dict(chain(LAKE, BIG, write()))
    read = {"table": "sales.orders", "version": 0, "version_id": version_id(lakes, "sales.orders")}
    assert timeless(ok(res)) == {
        "name": "p",
        "rev": 1,
        "sha256": document.sha256(),
        "dry_run": False,
        "steps": [
            {"id": "s1", "op": "lake", "rows": 6, **line, "read": read},
            {"id": "s2", "op": "filter", "rows": 3, **line, "read": None},
            {"id": "s3", "op": "write", "rows": 3, **line, "read": None},
        ],
        "failed": None,
        "variables": [],
        "writes": [{"step": "s3", "table": "sales.big", "version": 0, "rows": 3}],
        "samples": {},
        "variable_values": [],
        "verdicts": [],
    }
    assert ids(lakes, "sales.big") == [3, 4, 5]
    assert res.classification == "internal" and res.metrics == {"steps": 3, "rows": 3}
    again = ok(run(lakes, LAKE, BIG, write()))
    assert again["writes"][0]["version"] == 1 and ids(lakes, "sales.big") == [3, 4, 5] * 2
    over = ok(run(lakes, LAKE, BIG, write(mode="overwrite")))
    assert over["writes"][0]["version"] == 2 and ids(lakes, "sales.big") == [3, 4, 5]


def test_a_merge_updates_the_rows_its_keys_match_and_adds_the_rest(lakes):
    """And the report names the version it made; in a dry run, the one it would make."""
    ok(run(lakes, LAKE, BIG, write()))  # ids 3, 4 and 5
    fresh = ("raw", {"sql": "SELECT * REPLACE ('new' AS note) FROM {0} WHERE id IN (0, 4)"})
    for dry_run in (True, False):
        report = ok(run(lakes, LAKE, fresh, merge("id"), dry_run=dry_run))
        assert report["writes"] == [{"step": "s3", "table": "sales.big", "version": 1, "rows": 2}]
        assert len(ids(lakes, "sales.big")) == (3 if dry_run else 4)
    rows = lakes.dispatch("dataset.fetch_all", table="sales.big").value.to_pylist()
    assert {r["id"]: r["note"] for r in rows} == {0: "new", 3: "x", 4: "new", 5: "x"}
    again = ok(run(lakes, LAKE, fresh, merge("id")))  # the same rows change nothing
    assert again["writes"][0]["version"] == 2 and sorted(ids(lakes, "sales.big")) == [0, 3, 4, 5]


def test_a_merge_s_contract_and_keys_are_the_step_s_errors(lakes):
    ok(run(lakes, LAKE, BIG, write()))
    lakes.dispatch(
        "dataset.contract", table="sales.big", rules=[{"type": "row_count", "max": 3}]
    ).raise_for_error()
    res = run(lakes, LAKE, merge("id"))
    error = refused(res, "CONTRACT_FAILED")
    assert error.message.startswith("step `s2` (write): ") and res.report["writes"] == []
    ok(run(lakes, LAKE, BIG, merge("id")))
    error = refused(run(lakes, LAKE, merge("day", "nope")), "INVALID_PARAMS")
    assert error.message.startswith("step `s2` (write): ") and "`keys`" in error.hint
    twice = ("raw", {"sql": "SELECT * REPLACE ('" + MARKER + "' AS note) FROM {0}"})
    res = run(lakes, LAKE, twice, merge("note"))
    error = refused(res, "MERGE_DUPLICATE_KEYS")
    assert "note" in error.message and MARKER not in json.dumps(res.to_dict(), default=str)


@pytest.mark.parametrize("target", [write(), write(mode="overwrite"), merge("id")])
def test_a_day_after_the_last_is_refused_and_the_hint_s_sql_keeps_it(lakes, target):
    """One day more than an open end, and the table could not be read again."""
    ok(run(lakes, LAKE, BIG, write()))
    later = ("sql", {"query": "SELECT * REPLACE (DATE '9999-12-31' + 1 AS day) FROM input"})
    for dry_run in (True, False):
        e = refused(run(lakes, LAKE, BIG, later, target, dry_run=dry_run), "VALUE_DOES_NOT_FIT")
        assert e.message.startswith("step `s4` (write): day (")
    assert ids(lakes, "sales.big") == [3, 4, 5]
    query = e.hint.partition("a `sql` step before the write: `")[2].partition("`")[0]
    ok(run(lakes, LAKE, BIG, later, ("sql", {"query": query}), target))
    days = lakes.dispatch("dataset.fetch_all", table="sales.big").value["day"].to_pylist()
    assert dt.date(9999, 12, 31) in days


def test_the_readme_s_document_runs_as_it_is_written(lakes):
    """And gives the report the README says it does, its seconds and the version's id aside."""
    text = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    section = text.split("**Running a pipeline.**")[1]
    document, report = (json.loads(b.split("```")[0]) for b in section.split("```json")[1:3])
    kept = orders(6).drop_columns(["note"])
    lakes.dispatch("dataset.write", kept, table="sales.orders", mode="overwrite").raise_for_error()
    assert PipelineDocument.from_json(json.dumps(document)).to_dict()["name"] == "big_orders"
    ok(lakes.dispatch("pipeline.save", document=document))
    res = lakes.dispatch("pipeline.run", name="big_orders")
    report["steps"][0]["read"]["version_id"] = version_id(lakes, "sales.orders")
    assert timeless(ok(res)) == timeless(report)
    assert ids(lakes, "sales.big") == [3, 4, 5]


def test_a_write_s_rows_are_those_it_wrote(lakes):
    """Not those it was given, which the steps after it take."""
    report = ok(run(lakes, LAKE, ("half", {}), ("filter", {"expr": "id >= 0"})))
    assert [step["rows"] for step in report["steps"]] == [6, 3, 6]
    assert report["writes"] == [{"step": "s2", "table": "sales.half", "version": 4, "rows": 3}]


def test_what_its_writes_touched_is_the_run_s_too(lakes):
    """What `@last` finds, and what the plan links to the run."""
    res = run(lakes, LAKE, write("sales.a"), write("sales.b"), write("sales.a"))
    pipeline = ok(res)["id"]
    tables = [lakes.dispatch("dataset.show", table=t).report for t in ("sales.a", "sales.b")]
    assert list(res.artifacts) == [pipeline, *(table["artifact_id"] for table in tables)]


def test_a_step_s_warnings_are_the_run_s_and_name_the_step(lakes):
    fine = pa.table({"id": [1], "at": pa.array([1_001], pa.timestamp("ns"))})
    nanos = ("raw", {"sql": "SELECT 1 AS id, make_timestamp_ns(1001) AS at"})
    res = run(lakes, nanos, write("sales.times"))
    assert res.status == "success", res.errors
    (warning,) = res.warnings
    direct = lakes.dispatch("dataset.write", fine, table="sales.direct").warnings[0]
    assert warning.code == direct.code == "TIMESTAMP_TRUNCATED" and warning.hint == direct.hint
    assert warning.message.startswith("step `s2` (write): sales.times keeps timestamps")


def test_a_temp_scope_that_stays_is_said(lakes, monkeypatch):
    """As when another program holds one of its files on Windows."""

    def busy(self: Any, *args: Any, **kwargs: Any) -> None:
        exc = PermissionError(13, "the OS's own words")
        exc.winerror = 32
        raise exc

    with monkeypatch.context() as patched:
        patched.setattr(ScopedPath, "rmdir", busy)
        res = run(lakes, LAKE, BIG)
    assert res.status == "success" and [w.code for w in res.warnings] == ["TEMP_NOT_REMOVED"]
    assert res.warnings[0].hint and len(temp_scopes(lakes)) == 1  # the session's sweep takes it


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
    ok(run(lakes, LAKE, BIG, write()))
    before = {r["run_id"] for r in top_runs(lakes)}
    res = lakes.dispatch("pipeline.run", name="p")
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
    """Through every step to the write, which a lake below that level refuses before the run
    reads a row."""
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
    assert res.report == {}
    tried = run(lakes, *steps, write("sales.mixed"), dry_run=True)
    assert refused(tried, "CLASSIFICATION_BLOCKED").message == error.message
    assert tried.classification == "confidential" and tried.report["failed"] == "s5"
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
    samples = report["samples"]
    assert samples["s2"][0] == {"id": 3, "amount": 3.0, "day": "2026-03-04", "note": "x"}
    assert [row["id"] for row in samples["s2"]] == [3, 4, 5] and samples["s3"] == samples["s2"]
    assert len(samples["s1"]) == 5  # of its 6 rows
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
    res = run(lakes, ("numbers", {"n": 30}), dry_run=True, rows=rows)
    assert res.status == "success" and res.report["steps"][0]["rows"] == read
    assert sum(Numbers.given) == (10 if rows < 10 else 30) and Numbers.closed == [True]


def test_a_dry_run_reads_1000_rows_of_each_source_unless_told(lakes):
    lakes.dispatch("dataset.write", orders(1500), table="sales.many").raise_for_error()
    many = ("lake", {"table": "sales.many"})
    assert run(lakes, many, dry_run=True).report["steps"][0]["rows"] == 1000
    assert ok(run(lakes, many))["steps"][0]["rows"] == 1500  # a real run reads all of it


def test_a_dry_run_says_of_which_sources_it_read_the_first_rows_only(lakes):
    """And in each step whose rows come from one: a total of them is no total."""
    steps = (
        {"id": "few", "op": "lake", "args": {"table": "sales.orders"}},
        {"id": "many", "op": "numbers", "args": {"n": 30}},
        {"id": "both", "op": "stack", "inputs": ["few", "many"], "args": {}},
        {"id": "some", "op": "filter", "inputs": ["few"], "args": {"expr": "id > 1"}},
        {"id": "more", "op": "numbers", "args": {"n": 90}},
    )
    res = run(lakes, *steps, dry_run=True, rows=10)
    first = {step["id"]: step["first_rows"] for step in res.report["steps"]}
    assert first == {"few": None, "many": 10, "both": 10, "some": None, "more": 10}
    (warning,) = res.warnings
    assert warning.code == "FIRST_ROWS_ONLY" and "`rows`" in warning.hint
    assert warning.message == (
        "this dry run read only the first 10 rows of step `many` (numbers), step `more` (numbers)"
    )
    assert ok(run(lakes, *steps))["steps"][2]["first_rows"] is None  # a real run reads it all


def test_a_verdict_on_a_source_s_first_rows_says_that_it_is_one(lakes):
    """A contract the whole source keeps can fail on its first rows, and the other way round."""
    lakes.dispatch("dataset.write", orders(3000), table="sales.many").raise_for_error()
    ok(run(lakes, LAKE, write("sales.full", "overwrite")))
    rules = [{"type": "row_count", "min": 2000}]
    lakes.dispatch("dataset.contract", table="sales.full", rules=rules).raise_for_error()
    steps = (("lake", {"table": "sales.many"}), write("sales.full", "overwrite"))
    res = run(lakes, *steps, dry_run=True)
    error = refused(res, "CONTRACT_FAILED")
    assert error.message.endswith(
        "rule 1 (row_count): 1000 rows (seen with only the first 1,000 rows of a source: a real "
        "run may differ)"
    )
    (verdict,) = res.report["verdicts"]
    assert (verdict["step"], verdict["first_rows"], verdict["passed"]) == ("s2", 1000, False)
    whole = run(lakes, *steps, dry_run=True, rows=5000)
    (verdict,) = ok(whole)["verdicts"]
    assert (verdict["first_rows"], verdict["passed"]) == (None, True)
    ok(run(lakes, *steps))
    # a warn-level rule's warning says so too
    mild = [{**rules[0], "level": "warn"}]
    lakes.dispatch("dataset.contract", table="sales.full", rules=mild).raise_for_error()
    res = run(lakes, *steps, dry_run=True)
    assert res.status == "success" and res.report["verdicts"][0]["first_rows"] == 1000
    said = {warning.code: warning.message for warning in res.warnings}
    assert said["CONTRACT_WARNING"].endswith("of a source: a real run may differ)")


def test_only_a_rule_that_failed_is_a_finding(lakes):
    """`verdicts` hold the others too. A finding holds no row and none of the rule's own text,
    which may hold a value: run history can keep it."""
    ok(run(lakes, LAKE, write()))
    rules = [
        {"type": "not_null", "column": "id"},
        {"type": "unique", "columns": ["id"], "name": "MARKER-VALUE"},
        {"type": "row_count", "max": 7, "level": "warn"},
    ]
    lakes.dispatch("dataset.contract", table="sales.big", rules=rules).raise_for_error()
    res = run(lakes, LAKE, write())
    refused(res, "CONTRACT_FAILED")
    report = json.loads(json.dumps(res.to_dict()["report"]))
    assert report["steps"][1]["findings"] == [
        {"rule": 2, "type": "unique", "level": "error", "violations": 6},
        {"rule": 3, "type": "row_count", "level": "warn", "violations": 1},
    ]
    assert [(v["step"], v["type"], v["passed"]) for v in report["verdicts"]] == [
        ("s2", "not_null", True),
        ("s2", "unique", False),
        ("s2", "row_count", False),
    ]
    assert report["verdicts"][1]["rule"] == "MARKER-VALUE" and report["verdicts"][1]["sample"]
    (warning,) = res.warnings
    assert warning.message.startswith("step `s2` (write): a warn-level rule")


def test_steps_and_writes_hold_no_row_for_run_history_to_keep_them(lakes):
    """What a report shows of rows is under `samples`, `verdicts` and `variable_values` alone."""
    lakes.dispatch("dataset.write", orders(9, note=MARKER), table="sales.notes").raise_for_error()
    source = ("lake", {"table": "sales.notes"})
    ok(run(lakes, source, write()))
    rules = [{"type": "unique", "columns": ["note"]}]
    lakes.dispatch("dataset.contract", table="sales.big", rules=rules).raise_for_error()
    cut = {"name": "notes", "columns": ["note"]}
    steps = (
        source,
        ("slice", cut),
        {"op": "write", "args": {"table": "sales.big"}, "inputs": ["s1"]},
    )
    res = run(lakes, *steps, write("sales.other"), dry_run=True)
    refused(res, "CONTRACT_FAILED")
    report = json.loads(json.dumps(res.to_dict()["report"]))
    assert MARKER in json.dumps(report.pop("samples"))
    assert MARKER in json.dumps(report.pop("verdicts"))
    assert MARKER in json.dumps(report.pop("variable_values"))
    revision = {"id", "name", "rev", "sha256"}
    assert set(report) == revision | {"dry_run", "steps", "failed", "variables", "writes"}
    assert MARKER not in json.dumps(report) and len(report["steps"]) == 4


def test_a_dry_run_goes_on_after_a_write_that_is_refused(lakes):
    """It is for finding all that is wrong, and a refused write changed neither a table nor
    its rows, whatever refused it."""
    ok(run(lakes, LAKE, write("sales.kept")))
    lakes.dispatch("dataset.contract", table="sales.kept", rules=UNIQUE).raise_for_error()
    lakes.dispatch("dataset.write", orders(2), table="hr.staff").raise_for_error()
    steps = (
        LAKE,
        write("sales.kept"),
        ("raw", {"sql": "SELECT id FROM {0}"}),
        write("sales.orders"),
        write("nolake.t"),
        {"id": "staff", "op": "lake", "args": {"table": "hr.staff"}},
        write("sales.staff"),
        ("filter", {"expr": "id > 0"}),
        write("hr.last"),
    )
    res = run(lakes, *steps, dry_run=True)
    codes = ["CONTRACT_FAILED", "SCHEMA_MISMATCH", "LAKE_NOT_FOUND", "CLASSIFICATION_BLOCKED"]
    assert [error.code for error in res.errors] == codes
    assert res.report["failed"] == "s2"
    lines = res.report["steps"]
    assert [line["rows"] for line in lines] == [6, None, 6, None, None, 2, None, 1, 1]
    assert [w["table"] for w in res.report["writes"]] == ["hr.last"]
    # a real run is refused by the first that its plan can know of, and one that no plan can
    # stops it there
    before = lake_files(lakes)
    error = refused(run(lakes, *steps), "LAKE_NOT_FOUND")
    assert error.message.startswith("step `s5` (write): ") and lake_files(lakes) == before
    real = run(lakes, *steps[:4])
    refused(real, "CONTRACT_FAILED")
    assert len(real.report["steps"]) == 2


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
    assert (finding["type"], finding["violations"]) == ("unique", 6)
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
    (row,) = ok(res)["samples"]["s1"]
    assert row["b"] == "01ff" and row["n"] == "NaN" and row["id"] == 1
    assert row["t"].startswith("ééé") and len(row["t"]) <= 201 and len(row["l"]) <= 201


def test_a_real_run_shows_no_sample(lakes):
    assert ok(run(lakes, LAKE, BIG, write()))["samples"] == {}


# -- what a step's operation is given -----------------------------------------------------------


@pytest.mark.parametrize(
    ("own", "cap", "read", "first_rows"),
    [(7, None, 7, None), (7, 20, 7, None), (20, 20, 20, None), (25, 20, 20, 20)],
)
def test_a_source_s_own_cap_and_a_dry_run_s(lakes, own, cap, read, first_rows):
    """The lower one holds. What the source's own cap leaves out, a real run leaves out too."""
    more = {} if cap is None else {"dry_run": True, "rows": cap}
    res = run(lakes, ("numbers", {"n": 30, "max_rows": own}), **more)
    (line,) = res.report["steps"]
    assert (line["rows"], line["first_rows"]) == (read, first_rows), res.errors


def test_the_whole_call_of_a_step_is_made_in_one_place():
    """A plan names each child with every param the run gives it, or it is NOT_GRANTED."""
    lake, store = (OPS[name] for name in ("lake", "write"))
    read = child_call("a", lake, lake.args(table="sales.orders"), cap=10)
    assert read == Call(
        "dataset.fetch_all", {"table": "sales.orders", "to_parquet": "a.parquet", "max_rows": 10}
    )
    rows = StepFile("a.parquet", Classification.CONFIDENTIAL, "step `a` (lake)")
    kept = child_call("b", store, store.args(table="hr.a"), rows=rows)
    assert kept == Call(
        "dataset.write",
        {
            "table": "hr.a",
            "mode": "append",
            "keys": (),
            "parquet": "a.parquet",
            "classification": "confidential",
            "level_from": "step `a` (lake)",
            "dry_run": False,
        },
    )
    assert child_call("b", store, store.args(table="hr.a"), rows=rows, cap=5).params["dry_run"]


# -- refused before anything runs ----------------------------------------------------------------


def test_what_cannot_run_is_refused_before_a_row_is_read(lakes):
    before = lake_files(lakes)
    numbers = ("numbers", {"n": 5})
    for steps, code in (
        ((numbers, ("filter", {"expr": "id >"})), "INVALID_PIPELINE"),
        ((numbers, ("later", {})), "STEP_NOT_RUNNABLE"),
    ):
        error = refused(run(lakes, *steps), code)
        assert error.hint
    assert Numbers.given == [] and lake_files(lakes) == before and temp_scopes(lakes) == []


def test_a_step_of_a_kind_with_no_runner_is_refused_by_its_kind(lakes):
    """Never taken for a write, though its op says how it runs. `register` refuses the op, as
    this toft does; a kind that gets a way to run needs a runner as well."""
    OPS["tests"] = Op("tests", OpKind.CHECK, NoArgs, call=lambda args: Call("probe.look", {}))
    for op, kind in (("tests", "check"), ("later", "python")):
        error = refused(run(lakes, ("numbers", {"n": 5}), (op, {})), "STEP_NOT_RUNNABLE")
        assert error.message.startswith(f"step `s2` ({op}): this toft can save a pipeline with")
        assert f"a `{kind}` step" in error.message and error.hint
    assert Numbers.given == [] and Look.seen == []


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
