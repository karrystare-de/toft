"""`runs.latest`: for each value that some operations' runs kept under a key, the newest run. The
console's Queries screen asks it when each saved query last ran."""

from __future__ import annotations

import json
import os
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


def test_a_history_that_is_not_there_has_none(home, specs):
    from toft.session import Session

    with Session("personal", opened_by="script", specs=specs) as s:
        assert latest(s) == {}


@pytest.mark.parametrize(
    "params",
    [
        {"operations": [], "key": "text"},
        {"operations": ["probe.ok"], "key": "a') OR 1=1 --"},
        {"operations": ["probe.ok"], "key": "text", "param": "a') OR 1=1 --"},
        {"operations": ["probe.ok"], "key": "text", "tell": ["a') OR 1=1 --"]},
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
    whole = ok(s.read("runs.latest", operations=["probe.ok"], key="text", whole=True))
    assert {row["value"] for row in whole["latest"]} >= {"long ago", "now"}  # who must miss none
    assert whole["since"] is None


def test_a_long_history_is_read_quickly(s, home):
    """The console's thread for a level waits for this, and so does each other page of the level."""
    s.dispatch("probe.ok", text="a")
    filled(home, 60_000, 500)
    latest(s)  # its session's first call opens the catalog
    took = []
    for _ in range(3):  # the best says how long it takes, whatever else the computer does
        began = time.perf_counter()
        assert len(latest(s)) == 500
        took.append(time.perf_counter() - began)
    assert min(took) < 0.5, took  # a tenth of it on a computer that does nothing else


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


def put(home, began: str, ended: str | None, *, status: str = "success", pid: int = 0) -> str:
    """Another run of `probe.ok` of text "a", with these times: its id. A `pid` of 0 is no
    process: such a run that says it is running was interrupted."""
    day = "2026-12-24T{}.000+00:00"
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        (one, *_) = cat.query("SELECT * FROM runs WHERE operation = 'probe.ok'")
        row = {
            **one,
            "id": new_id(),
            "status": status,
            "started_at": day.format(began),
            "finished_at": ended and day.format(ended),
            "pid": pid,
            "process_started": None,
        }
        marks = ", ".join("?" * len(row))
        cat.execute(f"INSERT INTO runs ({', '.join(row)}) VALUES ({marks})", tuple(row.values()))
    return str(row["id"])


@pytest.mark.parametrize(
    ("runs", "newest"),
    [
        ([("10:00:00", "10:00:09"), ("10:00:01", "10:00:02")], 0),
        ([("10:00:00", "10:00:02"), ("10:00:01", "10:00:09")], 1),
        ([("10:00:00", "10:00:02"), ("10:00:01", "10:00:02")], 1),  # the one that began later
        ([("10:00:00", None, "alive"), ("10:00:01", "10:00:09")], 0),
        ([("10:00:00", None, "dead"), ("10:00:01", "10:00:09")], 1),
        ([("10:00:00", "10:00:03"), ("10:00:04", None, "dead")], 1),
        ([("10:00:00", "10:00:09"), ("10:00:04", None, "dead")], 0),
        ([("10:00:00", None, "alive"), ("10:00:01", None, "dead")], 0),
    ],
)
def test_the_newest_run_is_the_one_that_runs_or_the_one_that_ended_last(s, home, runs, newest):
    """Two writes of a table wait for each other: the one that began first may be refused last.
    One whose process is gone never ended: it counts from when it began."""
    s.dispatch("probe.ok", text="a")
    ids = []
    for began, ended, *how in runs:
        pid = os.getpid() if how == ["alive"] else 0
        ids.append(put(home, began, ended, status="running" if how else "success", pid=pid))
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        cat.execute("DELETE FROM runs WHERE id NOT IN (?, ?)", ids)
    assert latest(s)["a"]["run_id"] == ids[newest]


def test_it_tells_when_a_run_ended_and_why_it_failed_and_the_keys_that_are_asked_for(s):
    """The page of a table asks how a check's rules went, which run history keeps."""
    s.dispatch("probe.ok", text="a")
    s.dispatch("probe.fail", text="b", token="x")
    params = {"operations": ["probe.ok", "probe.fail"], "key": "text", "param": "text"}
    report = ok(s.read("runs.latest", **params, tell=["text", "nothing"]))
    (row,), (failed,) = report["latest"], report["by_param"]
    assert row["report"] == {"text": "a", "nothing": None} and row["codes"] == []
    assert failed["report"] == {"text": None, "nothing": None}
    run = ok(s.read("runs.show", run_id=failed["run_id"]))
    assert failed["codes"] == [run["result"]["errors"][0]["code"]]
    assert failed["finished_at"] == run["finished_at"] >= failed["started_at"]
