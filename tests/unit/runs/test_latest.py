"""`runs.latest`: for each value that some operations' runs kept under a key, the newest run. The
console's Queries screen asks it when each saved query last ran."""

from __future__ import annotations

import json
import time

import pytest

from toft.core.ids import new_id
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
    [{"operations": [], "key": "text"}, {"operations": ["probe.ok"], "key": "a') OR 1=1 --"}],
)
def test_params_that_can_find_nothing_are_refused(s, params):
    assert err(s.dispatch("runs.latest", **params)).code == "INVALID_PARAMS"


def test_a_long_history_is_read_quickly(s, home):
    """100,000 fetches of 500 queries among as many other runs: a list waits for this."""
    s.dispatch("probe.ok", text="a")
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        (one,) = cat.query("SELECT * FROM runs WHERE operation = 'probe.ok'")
        columns = ", ".join(one)
        marks = ", ".join("?" * len(one))
        for i in range(100_000):
            body = json.loads(one["result_json"])
            body["report"]["text"] = f"q{i % 500}"
            row = {**one, "id": new_id(), "result_json": json.dumps(body)}
            row["operation"] = "probe.ok" if i % 2 else "probe.other"
            cat.execute(f"INSERT INTO runs ({columns}) VALUES ({marks})", tuple(row.values()))
    began = time.perf_counter()
    found = latest(s)
    took = time.perf_counter() - began
    assert len(found) == 250 and took < 2, took
