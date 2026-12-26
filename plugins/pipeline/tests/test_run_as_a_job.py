"""A pipeline with a step that needs a runtime: one call and one recorded run all the same. The
whole run is planned as one job and goes by its ticket, and all it leaves behind is what a run in
main leaves. The step is `far` (`running.py`); the calls a runtime runs go through the whole ticket
path in this process (`inline_session`)."""

from __future__ import annotations

import datetime as dt
import signal
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from toft.contracts import Status
from toft.dispatch.progress import write_progress
from toft.testing import act_before, ctrl_c, plan_of
from toft_dataset.handlers import RegisterTable

from .conftest import ok, refused
from .running import DAY, Look, Numbers, chain, ids, lake_files, run, temp_scopes
from .test_run_values import everywhere
from .test_saved import edit

FAR = ("far", {"n": 25})
LAKE = ("lake", {"table": "sales.orders"})
NUMBERS = ("numbers", {"n": 25})


# a value of each type a run may be given, and another of its type
GIVEN = {
    "text": ("it's $x", "b"),
    "whole": (2**62, 7),
    "large": (2**70, 7),
    "fraction": (0.1, 2.0),
    "none_finite": (float("inf"), float("nan")),
    "price": (Decimal("1.10"), Decimal("7.255")),
    "flag": (True, False),
    "day": (dt.date(2026, 3, 1), dt.date(2026, 3, 2)),
    "at": (dt.datetime(2026, 3, 1, 8, 30, 0, 1), dt.datetime(2026, 3, 1)),
    "at_z": (dt.datetime(2026, 3, 1, tzinfo=dt.UTC), dt.datetime(2026, 3, 2, tzinfo=dt.UTC)),
    "time": (dt.time(8, 30), dt.time(8, 30, 0, 1)),
}


def write(table: str, **args: Any) -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table, **args})


def ended_by_itself(res: Any) -> None:
    """Fail with how a run ended that Ctrl-C was to stop: `ctrl_c` can only say that it did not."""
    codes = [error.code for error in res.errors]
    pytest.fail(f"it ended by itself after {len(Numbers.given)} batches: {res.status} {codes}")


def past(s: Any, name: str = "p") -> list[dict[str, Any]]:
    return ok(s.dispatch("pipeline.runs", name=name))["runs"]


def linked(s: Any, table: str) -> list[str]:
    report = ok(s.dispatch("artifacts.related", id=table))
    return [link["id"] for link in report["links"] if link["type"] == "produced_by"]


def runs_of(s: Any, operation: str = "pipeline.run") -> list[dict[str, Any]]:
    listed = ok(s.dispatch("runs.list", operation=operation))["runs"]
    return [run for run in listed if run["operation"] == operation]  # and none that begins so


def said(res: Any) -> dict[str, Any]:
    """A run's report without what differs from run to run: times, and where it ran."""
    report = ok(res)
    for line in report["steps"]:
        del line["seconds"]
        line["op"] = line["op"].replace("far", "numbers")
    return {k: v for k, v in report.items() if k not in ("sha256", "rev", "runtime", "effects")}


@pytest.mark.parametrize("source", ["numbers", "far"])
def test_a_value_of_each_type_is_itself_in_a_job_as_in_main(jobs, tickets, source):
    """Alone, and in a list; a null among them too."""
    rows = pa.table({name: pa.array(pair) for name, pair in GIVEN.items() if name != "large"})
    Numbers.held = (rows.append_column("large", pa.array(GIVEN["large"], pa.decimal128(38, 0))),)
    tests = {f"one_{name}": f"{name} == :one_{name}" for name in GIVEN}
    tests |= {f"in_{name}": f"{name} in :all_{name}" for name in GIVEN}
    tests |= {f"out_{name}": f"{name} not in :few_{name}" for name in GIVEN}
    given = {f"one_{name}": first for name, (first, _) in GIVEN.items()}
    given |= {f"all_{name}": [second, None, first] for name, (first, second) in GIVEN.items()}
    given |= {f"few_{name}": [first] for name, (first, _) in GIVEN.items()}
    res = run(jobs, (source, {"n": 1}), ("map", {"columns": tests}), ("look", {}), vars=given)
    assert res.ok, res.errors
    assert len(tickets) == (source == "far")
    first, second = Look.seen[-1].rows
    assert first == {name: not name.startswith("out_") for name in tests}
    assert second == {name: not name.startswith("one_") for name in tests}


def test_it_is_one_run_that_leaves_what_a_run_in_main_leaves(jobs, tickets):
    steps = (("filter", {"expr": "id > 1"}), write("sales.a"))
    res = run(jobs, FAR, *steps)
    assert [(t.operation, t.run_id) for t in tickets] == [("pipeline.run", res.run_id)]
    (kept,) = past(jobs)
    assert (kept["run_id"], kept["rev"], kept["status"]) == (res.run_id, 1, "success")
    assert [(s["id"], s["op"], s["rows"]) for s in kept["steps"]] == [
        ("s1", "far", 25),
        ("s2", "filter", 23),
        ("s3", "write", 23),
    ]
    assert kept["writes"] == [{"step": "s3", "table": "sales.a", "version": 0, "rows": 23}]
    assert "columns" not in kept["steps"][0] and kept["finished_at"]
    assert linked(jobs, "sales.a") == [f"run:{res.run_id}"]
    (recorded,) = runs_of(jobs)
    assert (recorded["run_id"], recorded["status"]) == (res.run_id, "success")
    assert temp_scopes(jobs) == []
    # and the same report, artifacts and rows
    before = said(res)
    again = run(jobs, NUMBERS, *steps)
    assert len(tickets) == 1  # that one ran in main
    assert {**said(again), "writes": []} == {**before, "writes": []}
    assert again.artifacts == res.artifacts and again.metrics == res.metrics
    assert again.classification == res.classification
    assert ids(jobs, "sales.a") == [*range(2, 25)] * 2


def test_its_plan_is_one_ticket_that_names_all_it_does(jobs):
    ok(jobs.dispatch("pipeline.save", document=chain(FAR, FAR, LAKE, write("sales.a"))))
    plan = plan_of(jobs, "pipeline.run", name="p")
    assert [c.operation for c in plan.children] == [
        "distant.fetch_all",
        "distant.fetch_all",
        "dataset.fetch_all",
        "dataset.write",
    ]
    assert {f.partition("[")[0] for f in plan.features} >= {"pipeline", "distant", "dataset"}


def test_without_such_a_step_it_is_no_job(jobs, tickets):
    ok(run(jobs, NUMBERS, LAKE, write("sales.a")))
    assert tickets == []
    shown = ok(jobs.dispatch("runtimes.explain", operation="pipeline.run", params={"name": "p"}))
    assert shown["runs_in"] == "main"
    ok(run(jobs, FAR, write("sales.a")))
    shown = ok(jobs.dispatch("runtimes.explain", operation="pipeline.run", params={"name": "p"}))
    assert shown["runs_in"] == "runtime"


def test_what_a_step_read_is_a_name_and_no_secret_it_happens_to_hold(jobs, monkeypatch):
    """Masked, it would be the version of no table: each input would look newer for good."""
    (now,) = ok(jobs.read("dataset.newest", tables=["sales.orders"]))["tables"]
    batches = Numbers.batches

    def telling(self: Any, params: Any, context: Any) -> Any:
        for secret in ("sales.orders", now["version_id"]):
            context.mark_secret(secret)
        return batches(self, params, context)

    monkeypatch.setattr(Numbers, "batches", telling)
    report = ok(run(jobs, FAR, NUMBERS, LAKE, write("sales.a")))
    read = {"table": "sales.orders", "version": 0, "version_id": now["version_id"]}
    assert report["steps"][2]["read"] == past(jobs)[0]["steps"][2]["read"] == read


def test_a_step_that_fails_leaves_what_was_written_before_it(jobs):
    far = {"op": "far", "args": {"n": 25, "fault": "expected"}, "inputs": [], "id": "bad"}
    res = run(jobs, FAR, write("sales.a"), far, write("sales.b"))
    assert res.status is Status.FAILED and [e.code for e in res.errors] == ["SOURCE_BROKE"]
    assert "sales.a version 0" in res.errors[0].hint
    (kept,) = past(jobs)
    assert (kept["run_id"], kept["status"]) == (res.run_id, "failed")
    assert kept["error"]["code"] == "SOURCE_BROKE" and [w["table"] for w in kept["writes"]] == [
        "sales.a"
    ]
    assert kept["steps"][-1]["error"] == {"code": "SOURCE_BROKE"}
    assert linked(jobs, "sales.a") == [f"run:{res.run_id}"]
    refused(jobs.dispatch("dataset.fetch_all", table="sales.b"), "TABLE_NOT_FOUND")
    assert temp_scopes(jobs) == []


def test_ctrl_c_in_the_middle_of_a_source_ends_it_as_cancelled_with_its_steps(jobs):
    before = lake_files(jobs)
    forever = ("far", {"n": 10**9})
    ok(jobs.dispatch("pipeline.save", document=chain(LAKE, forever, write("sales.a"))))
    with ctrl_c(lambda: bool(Numbers.given)):
        ended_by_itself(jobs.dispatch("pipeline.run", name="p"))
    assert Numbers.closed == [True]
    (kept,) = past(jobs)
    assert kept["status"] == "cancelled" and kept["finished_at"]
    assert [line["id"] for line in kept["steps"]] == ["s1"]
    assert lake_files(jobs) == before and temp_scopes(jobs) == []


def test_ctrl_c_between_a_source_s_rows_and_its_end_ends_the_run_there_too(jobs, monkeypatch):
    """What the run itself does with a source's rows stops as the source does: nothing waits for the
    rest of the step, which would then be told of as done."""
    from toft_pipeline.types.duckdb import engine

    real, went_on = engine.StepFiles.show, []

    def show(self: Any, step: str, *args: Any) -> Any:
        if step == "s9":
            signal.raise_signal(signal.SIGINT)
            went_on.append(step)
        return real(self, step, *args)

    monkeypatch.setattr(engine.StepFiles, "show", show)
    late = {"op": "far", "args": {"n": 5}, "inputs": [], "id": "s9"}
    ok(jobs.dispatch("pipeline.save", document=chain(FAR, write("sales.a"), late)))
    with pytest.raises(KeyboardInterrupt):
        jobs.dispatch("pipeline.run", name="p")
    (kept,) = past(jobs)
    assert went_on == [] and kept["status"] == "cancelled"
    assert [line["id"] for line in kept["steps"]] == ["s1", "s2"]


def test_progress_that_can_t_be_written_is_a_warning_and_stops_no_step(jobs, monkeypatch):
    def full(*_: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("toft_pipeline.handlers.write_progress", full)
    res = run(jobs, FAR, write("sales.a"), ("filter", {"expr": "id < 3"}), write("sales.b"))
    assert res.status == "success"
    assert [w.code for w in res.warnings] == ["STEPS_NOT_KEPT"]  # once, not once a step
    assert "(OSError)" in res.warnings[0].message
    (kept,) = past(jobs)  # its result says it all
    assert len(kept["steps"]) == 4 and len(kept["writes"]) == 2


def test_the_links_of_a_job_are_not_in_what_it_may_ask_for(jobs, tickets):
    """Whoever is told of its end makes them: from its result, and also when it left none."""
    ok(run(jobs, FAR, write("sales.a")))
    asked = [grant.call.operation for grant in tickets[0].deferred]
    assert asked == ["artifacts.ensure"] and linked(jobs, "sales.a")


@pytest.mark.parametrize("other", [False, True], ids=["alone", "another links it meanwhile"])
def test_a_table_of_a_stopped_job_is_named_as_written_by_who_links_it(other, jobs, monkeypatch):
    """A cancel and the kernel of the job tell of its end at once: one of them makes the link, and
    names the table in run history, which no write there does."""

    def link_it() -> None:
        rows = jobs.dispatch("dataset.fetch_all", table="sales.new").value
        ok(jobs.dispatch("dataset.write", rows, table="sales.new", mode="overwrite"))
        target = f"run:{past(jobs)[0]['run_id']}"
        ok(jobs.dispatch("artifacts.link", source="sales.new", type="produced_by", target=target))

    forever = {"op": "far", "args": {"n": 10**9}, "inputs": [], "id": "s9"}
    ok(jobs.dispatch("pipeline.save", document=chain(FAR, write("sales.new"), forever)))
    if other:
        act_before(monkeypatch, RegisterTable, "on_handle", link_it)
    with ctrl_c(lambda: len(Numbers.given) > 3):
        ended_by_itself(jobs.dispatch("pipeline.run", name="p"))
    run_id = past(jobs)[0]["run_id"]
    assert linked(jobs, "sales.new") == [f"run:{run_id}"]
    named = [
        ok(jobs.dispatch("runs.show", run_id=child["run_id"]))["artifacts"]
        for child in ok(jobs.dispatch("runs.show", run_id=run_id))["children"]
        if child["operation"].strip() == "dataset.register"
    ]
    table = ok(jobs.dispatch("artifacts.get", id="sales.new"))["id"]
    assert named == ([[]] if other else [[], [table]])  # it is registered, then named


def test_a_revision_changed_meanwhile_names_no_table_to_link(jobs, monkeypatch):
    """Its sha256 is not that of the document the run had, so its tables may be any."""
    real = write_progress

    def changed(request: Any, said: Any) -> None:
        edit("UPDATE revisions SET document = replace(document, 'sales.a', 'sales.orders')")
        real(request, said)

    monkeypatch.setattr("toft_pipeline.handlers.write_progress", changed)
    res = run(jobs, FAR, write("sales.a"))
    assert res.status == "success" and ids(jobs, "sales.a")
    assert [w.code for w in res.warnings] == ["RUN_NOT_LINKED"]
    assert "sales.a" in res.warnings[0].message and "history" in res.warnings[0].hint
    assert linked(jobs, "sales.orders") == linked(jobs, "sales.a") == []
    assert past(jobs)[0]["writes"][0]["table"] == "sales.a"


@pytest.mark.parametrize(
    "said",
    [
        {"steps": 5, "writes": "sales.a"},
        {"steps": {"a": 1}, "writes": {"b": 2}},
        {"steps": [7, {"name": "s1"}], "writes": [None, {"at": 1}, {"step": ["s2"], "table": 3}]},
        [],
    ],
    ids=str,
)
def test_progress_of_another_shape_counts_as_none_and_the_end_is_told(said, jobs, monkeypatch):
    real = write_progress
    monkeypatch.setattr(
        "toft_pipeline.handlers.write_progress", lambda request, _: real(request, dict(said))
    )
    forever = {"op": "far", "args": {"n": 10**9}, "inputs": [], "id": "s9"}
    ok(jobs.dispatch("pipeline.save", document=chain(FAR, write("sales.a"), forever)))
    with ctrl_c(lambda: len(Numbers.given) > 3):
        ended_by_itself(jobs.dispatch("pipeline.run", name="p"))
    (kept,) = past(jobs)
    assert (kept["status"], kept["steps"], kept["writes"]) == ("cancelled", [], [])
    assert kept["finished_at"]


def test_a_dry_run_reads_its_source_writes_nothing_and_is_in_no_index(jobs, tickets):
    before = lake_files(jobs)
    ok(jobs.dispatch("pipeline.save", document=chain(FAR, write("sales.a"))))
    res = jobs.dispatch("pipeline.run", name="p", dry_run=True, rows=3)
    assert res.ok and [w.code for w in res.warnings] == ["FIRST_ROWS_ONLY"]
    rows = res.report["samples"]["s1"]
    assert [row["id"] for row in rows] == [0, 1, 2] and rows[0]["day"] == DAY.isoformat()
    assert len(tickets) == 1 and past(jobs) == [] and lake_files(jobs) == before


@pytest.mark.parametrize("table", ["sales.new", "sales.orders"])
def test_two_steps_may_write_one_table(table, jobs):
    overwrite = write(table, mode="overwrite")
    res = run(jobs, FAR, overwrite, ("filter", {"expr": "id < 3"}), overwrite)
    ok(res)
    assert ids(jobs, table) == [0, 1, 2]
    assert linked(jobs, table) == [f"run:{res.run_id}"]
    # a new table is made once: the second write finds the one that the job already asked for
    wrote = [
        ok(jobs.dispatch("runs.show", run_id=child["run_id"]))["result"]["report"]
        for child in ok(jobs.dispatch("runs.show", run_id=res.run_id))["children"]
        if child["operation"].strip() == "dataset.write"
    ]
    assert [(line["version"], line["created"]) for line in wrote] == (
        [(0, True), (1, False)] if table == "sales.new" else [(1, False), (2, False)]
    )


def test_rows_too_strict_for_their_lake_refuse_it_before_a_step_runs(jobs, tickets):
    res = run(jobs, ("far", {"n": 5, "level": "confidential"}), write("sales.a"))
    refused(res, "CLASSIFICATION_BLOCKED")
    assert tickets == [] and Numbers.given == []
    (kept,) = past(jobs)
    assert (kept["status"], kept["steps"]) == ("failed", [])


def test_a_level_only_the_run_knows_is_not_written(jobs):
    Numbers.turned_out = "confidential"
    before = lake_files(jobs)
    res = run(jobs, ("far", {"n": 5, "level": "internal"}), write("sales.a"))
    refused(res, "LEVEL_NOT_PLANNED")
    assert lake_files(jobs) == before


@pytest.mark.parametrize(
    ("value", "expr"),
    [
        (dt.date(2026, 3, 2), "day == :v"),
        (dt.datetime(2026, 3, 2), "day == :v"),
        (Decimal("1.0"), "amount == :v"),
        (1, "id == :v"),
        ("2026-03-02", "day == cast(:v, 'date')"),
    ],
    ids=lambda v: type(v).__name__,
)
def test_a_variable_reaches_its_expressions_as_what_it_is(value, expr, jobs):
    ok(run(jobs, FAR, ("filter", {"expr": expr}), ("look", {}), vars={"v": value}))
    assert [row["id"] for row in Look.seen[-1].rows] == [1]


def test_a_job_cuts_slices_of_its_source_and_of_a_lake_table(jobs, tickets):
    steps = (
        FAR,
        {"op": "slice", "args": {"name": "ids", "columns": ["id"], "where": "id < 9"}},
        {"op": "slice", "args": {"name": "big", "from_": "sales.orders"}, "inputs": []},
        {"op": "slice", "args": {"name": "top", "columns": ["id"], "length": 1, "offset": 3,
                                 "scalar": True}, "inputs": ["big"]},
        {"op": "var", "args": {"name": "skip", "value": [5]}, "inputs": []},
        {"op": "sql", "args": {"query": "select i.* from input i join big using (id) where id in "
                                        ":ids and id not in :skip and id >= :top"},
         "inputs": ["s1"]},
        write("sales.a"),
    )  # fmt: skip
    ok(run(jobs, *steps))
    assert sorted(ids(jobs, "sales.a")) == [3, 4] and len(tickets) == 1


@pytest.mark.parametrize("source", ["numbers", "far"])
def test_a_list_is_as_strict_as_its_rows_in_a_job_as_in_main(jobs, tickets, source):
    """Whether its level is known before the run, or only the run finds it out."""
    steps = (
        {"op": "slice", "args": {"name": "ids", "columns": ["id"]}, "inputs": ["s1"]},
        LAKE,
        ("filter", {"expr": "id in :ids"}),
    )
    before = lake_files(jobs)
    res = run(jobs, (source, {"n": 5, "level": "confidential"}), *steps, write("sales.a"))
    refused(res, "CLASSIFICATION_BLOCKED")
    assert tickets == [] and Numbers.given == []
    Numbers.turned_out = "confidential"
    res = run(jobs, (source, {"n": 5, "level": "internal"}), *steps, write("sales.a"))
    refused(res, "LEVEL_NOT_PLANNED")
    assert len(tickets) == (source == "far") and lake_files(jobs) == before


def test_no_value_of_a_variable_is_kept_anywhere(jobs):
    marker = "vk-Marker-Value-88"
    ok(run(jobs, FAR, ("filter", {"expr": "note != :v"}), write("sales.a"), vars={"v": marker}))
    assert ids(jobs, "sales.a") == [*range(25)]
    assert everywhere(marker) == []
