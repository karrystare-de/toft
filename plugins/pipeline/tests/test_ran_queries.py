"""`pipeline.ran_queries`: how often the pipelines ran each saved query lately, and how it went in
its last runs. Run history has no run of the query's for it: a pipeline takes its SQL and runs it
as a step, so the run index alone knows."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from toft.core import ages
from toft_pipeline.catalog import PipelineCatalog

from .conftest import ok, refused
from .running import chain
from .test_run_as_a_job import write
from .test_saved_queries import OF_EU, OF_US, into_a, keep, run, step
from .test_steps_sources import EU, save


def ran(s: Any, **params: Any) -> dict[str, dict[str, Any]]:
    told = ok(s.read("pipeline.ran_queries", **params))["queries"]
    return {one.pop("name"): one for one in told}


def test_a_saved_query_that_a_pipeline_ran_has_its_rows_and_its_seconds(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    assert ran(jobs) == {}
    res = run(jobs)
    ok(res)
    sha = ok(jobs.dispatch("query.show", name="some"))["sha256"]
    (told,) = ran(jobs).items()
    assert told[0] == "some" and (told[1]["sha256"], told[1]["times"]) == (sha, 1)
    (one,) = told[1]["runs"]
    step_, seconds = one.pop("step"), one.pop("seconds")
    kept = ok(jobs.dispatch("pipeline.runs", name="p"))["runs"][0]
    assert one == {
        "run_id": res.run_id, "pipeline": "p", "status": "success", "rows": len(EU),
        "started_at": kept["started_at"], "code": None, "profile": "local",
    }  # fmt: skip
    assert (step_, seconds) == (kept["steps"][0]["id"], kept["steps"][0]["seconds"])


def test_the_runs_of_a_query_are_told_apart_by_the_text_that_ran(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ok(run(jobs)), ok(run(jobs))
    keep(jobs, OF_US)
    assert into_a(jobs).ok  # with the warning that it runs another revision from now on
    last = run(jobs)
    told = ok(jobs.read("pipeline.ran_queries", last=5))["queries"]
    assert [(one["name"], one["times"], len(one["runs"])) for one in told] == [
        ("some", 1, 1), ("some", 2, 2),
    ]  # fmt: skip
    assert told[0]["runs"][0]["run_id"] == last.run_id and told[0]["sha256"] != told[1]["sha256"]


def test_a_query_that_failed_says_its_code_and_one_that_was_not_reached_did_not_run(jobs, local):
    keep(jobs, OF_EU), keep(jobs, "SELECT nope FROM nothing", "broken")
    ok(save(jobs, step(saved_query="broken"), write("sales.a", mode="overwrite")))
    res = run(jobs)
    assert not res.ok
    (one,) = ran(jobs)["broken"]["runs"]
    assert (one["status"], one["code"]) == ("failed", res.errors[0].code)
    assert "some" not in ran(jobs)


def test_the_last_run_that_came_to_the_query_is_told_when_later_ones_did_not(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    reached = [run(jobs).run_id for _ in range(3)]
    with PipelineCatalog.for_tenant(jobs.context) as catalog:
        catalog.execute("UPDATE runs SET steps = '[]' WHERE run_id = ?", (reached[2],))
    told = ran(jobs, last=2)["some"]
    assert told["times"] == 2
    assert [one["run_id"] for one in told["runs"]] == [reached[1], reached[0]]


def test_runs_of_long_ago_are_told_and_not_counted(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ok(run(jobs))
    with PipelineCatalog.for_tenant(jobs.context) as catalog:
        at = ages.stamp(ages.now() - timedelta(days=31))
        catalog.execute("UPDATE runs SET started_at = ?, finished_at = ?", (at, at))
    assert ran(jobs)["some"]["times"] == 0 and len(ran(jobs)["some"]["runs"]) == 1
    assert ran(jobs, days=32)["some"]["times"] == 1


def test_only_the_names_that_are_asked_for(jobs, local):
    keep(jobs, OF_EU), keep(jobs, OF_US, "other")
    ok(save(jobs, step(saved_query="other"), write("sales.a", mode="overwrite")))
    ok(run(jobs))
    assert ran(jobs, names=["some"]) == {} and list(ran(jobs, names=["other"])) == ["other"]


def test_a_trial_run_and_a_pipeline_that_was_never_saved_are_not_told(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ok(run(jobs, dry_run=True))
    ok(jobs.dispatch("pipeline.run", document=chain(step()), dry_run=True))
    assert ran(jobs) == {}


def test_a_step_s_name_in_a_text_of_another_step_is_no_run_of_it(jobs, local):
    """A run that ended before the query's step has a record of the steps before it alone."""
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ok(run(jobs))
    (name,) = {one["step"] for one in ran(jobs)["some"]["runs"]}
    with PipelineCatalog.for_tenant(jobs.context) as catalog:
        other = [{"id": "x", "op": "filter", "rows": 1, "findings": [{"id": name}]}]
        catalog.execute("UPDATE runs SET steps = ?", (json.dumps(other, separators=(",", ":")),))
    assert ran(jobs) == {}


@pytest.mark.parametrize("params", [{"last": 0}, {"days": 0}, {"days": 10**7}])
def test_what_can_find_nothing_is_refused(s, params):
    refused(s.dispatch("pipeline.ran_queries", **params), "INVALID_PARAMS")


def test_a_level_with_no_pipeline_has_none(s):
    assert ran(s) == {}


# -- which pipelines run one today -------------------------------------------------------------


def test_each_pipeline_that_runs_a_query_is_told_with_its_steps_before_it_ever_ran(jobs, local):
    keep(jobs, OF_EU), keep(jobs, OF_US, "other")
    made = ok(into_a(jobs))
    told = ok(jobs.read("pipeline.ran_queries"))
    steps = [ok(jobs.dispatch("pipeline.show", name="p"))["steps"][0]["id"]]
    assert told["queries"] == [] and told["may_run"] == []
    assert told["run_by"] == [{"query": "some", "id": made["id"], "name": "p", "steps": steps}]
    assert ok(jobs.read("pipeline.ran_queries", names=["other"]))["run_by"] == []
    # its latest revision is the one that runs, and one in the trash runs no more
    ok(save(jobs, step(saved_query="other"), write("sales.a", mode="overwrite")))
    assert [one["query"] for one in ok(jobs.read("pipeline.ran_queries"))["run_by"]] == ["other"]
    ok(jobs.dispatch("artifacts.set_status", id=made["id"], status="archived"))
    assert ok(jobs.read("pipeline.ran_queries"))["run_by"] == []


def test_a_pipeline_that_can_t_be_read_may_run_any_of_them(jobs, local):
    keep(jobs, OF_EU)
    made = ok(into_a(jobs))
    with PipelineCatalog.for_tenant(jobs.context) as catalog:
        catalog.execute("UPDATE revisions SET document = '{}'")
    told = ok(jobs.read("pipeline.ran_queries"))
    assert (told["run_by"], told["may_run"]) == ([], [{"id": made["id"], "name": "p"}])
