"""What runs again and again: how what a due task is about ran last, and which pipelines read a
table that is newer than their last good run."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from toft.contracts import Status

from .conftest import new, ok, show

DOCUMENT = {
    "schema_version": 1,
    "name": "load",
    "vars": {},
    "steps": [
        {"id": "s1", "op": "lake", "inputs": [], "args": {"table": "sales.orders"}},
        {"id": "s2", "op": "write", "inputs": ["s1"], "args": {"table": "sales.a"}},
    ],
}


def put(s: Any, n: int) -> None:
    ok(s.dispatch("dataset.write", pa.table({"id": list(range(n))}), table="sales.orders"))


@pytest.fixture
def saved(s) -> str:
    """A pipeline `load` that never ran."""
    lake = {"scope": "work/sales", "kind": "lake", "classification": "internal"}
    ok(s.dispatch("storage.create", **lake))
    put(s, 2)
    return ok(s.dispatch("pipeline.save", document=DOCUMENT))["id"]


@pytest.fixture
def pipeline(s, saved) -> str:
    """`load`, which ran and read all there is."""
    done = s.dispatch("pipeline.run", name="load")
    assert done.status is Status.SUCCESS, done.errors
    return saved


def test_a_task_about_a_pipeline_says_how_that_ran_last(s, pipeline):
    task = new(s, "Load the orders", due="today")
    other = new(s, "Call Anna", due="today")
    ok(s.dispatch("artifacts.link", source=task, type="references", target=pipeline))
    told = {one["id"]: one for one in show(s, "tasks", wide=True)["tasks"]["due"]}
    (run,) = told[task]["runs"]
    assert (run["type"], run["name"], run["known"]) == ("pipeline", "load", True)
    assert run["last_status"] == "success" and run["last_run"] and run["last_at"]
    assert told[other]["runs"] == []
    lines = {one["title"]: one["last_run"] for one in show(s, "tasks")["tasks"]["due"]}
    assert lines == {"Load the orders": "load: success", "Call Anna": None}


def test_one_that_never_ran_says_so(s, saved):
    task = new(s, "Load", due="today")
    ok(s.dispatch("artifacts.link", source=saved, type="references", target=task))
    assert show(s, "tasks")["tasks"]["due"][0]["last_run"] == "load: never ran"


def test_a_task_about_a_preset_says_how_that_ran_last(s):
    preset = ok(s.dispatch("runs.preset_save", name="days", operation="docs.daily", params={}))
    task = new(s, "Start the day", due="today")
    ok(s.dispatch("artifacts.link", source=task, type="references", target=preset["id"]))
    s.dispatch("runs.preset_run", name="days")
    (run,) = show(s, "tasks", wide=True)["tasks"]["due"][0]["runs"]
    assert (run["type"], run["name"], run["last_status"]) == ("preset", "days", "success")


def test_when_that_can_t_be_read_the_tasks_stand_and_it_is_said(s, pipeline, breaks):
    task = new(s, "Load the orders", due="today")
    ok(s.dispatch("artifacts.link", source=task, type="references", target=pipeline))
    breaks("toft_pipeline.handlers.List")
    result = s.dispatch("day.show", parts=["tasks"], wide=True)
    assert result.status is Status.SUCCESS and [w.code for w in result.warnings] == ["BROKEN"]
    (run,) = result.report["tasks"]["due"][0]["runs"]
    assert run["known"] is False and run["last_status"] is None
    assert "ran last" in result.warnings[0].message
    in_words = s.dispatch("day.show", parts=["tasks"]).report["tasks"]["due"][0]["last_run"]
    assert in_words == "load: not known"


def test_a_pipeline_whose_input_is_newer_is_named(s, pipeline):
    said = show(s, "pipelines")["pipelines"]
    assert (said["behind"], said["total"]) == ([], 1)
    put(s, 3)
    said = show(s, "pipelines")["pipelines"]
    assert [(one["name"], one["newer"]) for one in said["behind"]] == [("load", "sales.orders")]
    (wide,) = show(s, "pipelines", wide=True)["pipelines"]["behind"]
    assert wide["id"] == pipeline and wide["newer"][0]["table"] == "sales.orders"


def test_no_pipeline_is_said_apart_from_none_that_is_behind(s, saved):
    """One that never ran is no reason to run it."""
    said = show(s, "pipelines")["pipelines"]
    assert (said["behind"], said["total"], said["not_known"]) == ([], 1, 0)
    assert "newer" in said["hint"]
    ok(s.dispatch("artifacts.set_status", id=saved, status="archived"))
    said = show(s, "pipelines")["pipelines"]
    assert said["total"] == 0 and "no pipelines" in said["hint"]


def test_one_that_nobody_can_tell_of_is_counted(s, pipeline, monkeypatch):
    """toft knows no version of a database, an address or a file."""
    from toft_pipeline.inputs import Inputs, InputState

    monkeypatch.setattr(
        "toft_pipeline.saved.inputs_of",
        lambda context, catalog, pipelines: {pipeline: Inputs(state=InputState.NOT_KNOWN)},
    )
    said = show(s, "pipelines")["pipelines"]
    assert (said["behind"], said["not_known"]) == ([], 1) and "1 " in said["hint"]
