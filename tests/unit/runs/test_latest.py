"""`runs.latest`: for each value that some operations' runs kept under a key, the newest run. The
console's Queries screen asks it when each saved query last ran."""

from __future__ import annotations

import json
import time

import pytest

from toft.core.ids import new_id
from toft.runs import latest as latest_module
from toft.runs.catalog import RunCatalog

from .conftest import err, ok


def latest(s, *operations: str, key: str = "text") -> dict[str, dict]:
    report = ok(s.read("runs.latest", operations=list(operations or ("probe.ok",)), key=key))
    return {row.pop("value"): row for row in report["latest"]}


def test_the_newest_run_of_each_value_is_given(s):
    for text in ("a", "b", "a"):
        newest = s.dispatch("probe.ok", text=text)
    found = latest(s)
    assert list(found) == ["a", "b"]  # the newest first
    row = found["a"]
    assert (row["run_id"], row["operation"], row["status"]) == (
        newest.run_id, "probe.ok", "success",
    )  # fmt: skip
    assert row["opened_by"] == "script" or row["opened_by"] is None
    assert row["parent_operation"] is None and row["started_at"]


def test_a_child_says_what_ran_it(s):
    s.dispatch("probe.parent")
    found = latest(s)
    assert found["child"]["parent_operation"] == "probe.parent"
    assert found["grandchild"]["parent_operation"] == "probe.nest"


def test_other_operations_and_runs_that_kept_nothing_there_are_left_out(s):
    s.dispatch("probe.ok", text="a")
    s.dispatch("probe.partial")
    s.dispatch("probe.fail", token="x")
    assert latest(s, "probe.partial", "probe.fail") == {} == latest(s, key="nothing")
    assert list(latest(s, "probe.partial", "probe.ok")) == ["a"]


def test_a_history_that_is_not_there_has_none(home):
    from toft.session import Session

    with Session("personal", opened_by="script") as s:
        assert latest(s) == {}


@pytest.mark.parametrize(
    "params",
    [
        {"operations": [], "key": "text"},
        {"operations": ["probe.ok"], "key": "a') OR 1=1 --"},
        {"operations": ["probe.ok"], "key": "text", "param": "a') OR 1=1 --"},
    ],
)
def test_params_that_can_find_nothing_are_refused(s, params):
    assert err(s.dispatch("runs.latest", **params)).code == "INVALID_PARAMS"


def filled(home, runs: int, values: int) -> None:
    """Add `runs` runs of `probe.ok` to acme's history, of `values` values, all newer than those
    there."""
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        (one, *_) = cat.query("SELECT * FROM runs WHERE operation = 'probe.ok'")
        columns = ", ".join(one)
        marks = ", ".join("?" * len(one))
        for i in range(runs):
            body = json.loads(one["result_json"])
            body["report"]["text"] = f"q{i % values}"
            row = {**one, "id": new_id(), "result_json": json.dumps(body)}
            cat.execute(f"INSERT INTO runs ({columns}) VALUES ({marks})", tuple(row.values()))


def test_a_long_history_is_read_from_its_end_and_no_further_than_it_says(s, home, monkeypatch):
    monkeypatch.setattr(latest_module, "LOOKED_AT", 100)
    s.dispatch("probe.ok", text="long ago")
    filled(home, 99, 10)
    report = ok(s.read("runs.latest", operations=["probe.ok"], key="text"))
    assert len(report["latest"]) == 11 and report["since"] is None  # that was all of it
    s.dispatch("probe.ok", text="now")
    report = ok(s.read("runs.latest", operations=["probe.ok", "probe.partial"], key="text"))
    assert {row["value"] for row in report["latest"]} == {"now", *(f"q{i}" for i in range(10))}
    assert report["since"]


def test_a_long_history_is_read_quickly(s, home):
    """The console's thread for a level waits for this, and so does each other page of the level."""
    s.dispatch("probe.ok", text="a")
    filled(home, 60_000, 500)
    latest(s)  # its session's first call opens the catalog
    began = time.perf_counter()
    assert len(latest(s)) == 500
    took = time.perf_counter() - began
    assert took < 0.5, took  # a tenth of it on a computer that does nothing else


def test_a_run_that_kept_nothing_there_is_found_by_its_param(s):
    """One that was cancelled as it began, that failed, or that an older toft made."""
    s.dispatch("probe.ok", text="a")
    failed = s.dispatch("probe.fail", text="a", token="x")
    s.dispatch("probe.ok", text="b")
    operations = ["probe.ok", "probe.fail"]
    report = ok(s.read("runs.latest", operations=operations, key="text", param="text"))
    assert sorted(row["value"] for row in report["latest"]) == ["a", "b"]
    (row,) = report["by_param"]
    assert (row["value"], row["run_id"], row["status"]) == ("a", failed.run_id, "failed")
    assert ok(s.read("runs.latest", operations=operations, key="text"))["by_param"] == []


def test_of_two_operations_runs_the_newest_is_given_whichever_is_named_first(s):
    s.dispatch("probe.fail", text="a", token="x")
    newest = s.dispatch("probe.boom", text="a", token="x")
    for operations in (["probe.fail", "probe.boom"], ["probe.boom", "probe.fail"]):
        report = ok(s.read("runs.latest", operations=operations, key="text", param="text"))
        assert [row["run_id"] for row in report["by_param"]] == [newest.run_id]


def test_dry_runs_are_left_out_when_asked(s):
    """A page that says how a table's last write went means one that was meant to write."""
    meant = s.dispatch("probe.ok", text="a")
    tried = s.dispatch("probe.ok", text="a", dry_run=True)
    s.dispatch("probe.ok", text="b", dry_run=True)
    failed = s.dispatch("probe.fail", text="a", token="x")
    s.dispatch("probe.fail", text="a", token="x", dry_run=True)
    params = {"operations": ["probe.ok", "probe.fail"], "key": "text", "param": "text"}
    every = ok(s.read("runs.latest", **params))
    assert {row["value"]: row["run_id"] for row in every["latest"]}["a"] == tried.run_id
    report = ok(s.read("runs.latest", **params, dry_runs=False))
    assert [(row["value"], row["run_id"]) for row in report["latest"]] == [("a", meant.run_id)]
    assert [row["run_id"] for row in report["by_param"]] == [failed.run_id]
