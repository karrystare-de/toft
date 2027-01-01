"""What a saved query's list and page say of the pipelines: a run of its text in one is a run of
it, and a pipeline that runs it uses it. The query plugin says it (`toft_query.usage`), and asks
`pipeline.ran_queries` for it."""

from __future__ import annotations

from typing import Any

from toft_pipeline.catalog import PipelineCatalog

from .conftest import ok
from .test_run_as_a_job import write
from .test_saved_queries import OF_EU, OF_US, into_a, keep, run, step
from .test_steps_sources import EU, save


def line(s: Any, name: str = "some") -> dict[str, Any]:
    (one,) = (q for q in ok(s.read("query.list"))["queries"] if q["name"] == name)
    return dict(one)


def shown(s: Any, name: str = "some") -> dict[str, Any]:
    return dict(ok(s.read("query.show", name=name)))


def test_a_run_in_a_pipeline_is_a_run_of_the_query_beside_its_own(jobs, local):
    keep(jobs, OF_EU)
    ok(jobs.dispatch("query.fetch_all", name="some", profile="local"))
    made = ok(into_a(jobs))
    last = run(jobs)
    one = line(jobs)
    assert (one["runs_30d"], one["last_run"], one["last_from"]) == (2, last.run_id, "p")
    assert (one["last_status"], one["last_rows"]) == ("success", len(EU))
    assert one["profile"] == "local"  # a pipeline's run says none: it is the one of the run before
    told = shown(jobs)
    assert [(r["opened_by"], r["opener"]) for r in told["runs"]] == [
        ("pipeline", "p"), ("script", None),
    ]  # fmt: skip
    steps = [told["used_by"][0]["steps"][0]]
    assert told["used_by"] == [
        {"kind": "pipeline", "name": "p", "how": f"its step {steps[0]}", "steps": steps,
         "id": made["id"]},
    ]  # fmt: skip


def test_a_renamed_query_keeps_the_runs_of_its_text_and_the_new_one_of_the_name_has_none(
    jobs, local
):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ok(run(jobs))
    ok(jobs.dispatch("query.rename", name="some", to="was"))
    keep(jobs, OF_US)
    assert (line(jobs, "was")["runs_30d"], line(jobs)["runs_30d"]) == (1, 0)
    # the pipeline asks for the name, so it is the new one that it uses from its next save on
    assert [one["name"] for one in shown(jobs)["used_by"]] == ["p"]
    assert shown(jobs, "was")["used_by"] == []


def test_of_two_that_hold_the_text_the_one_that_was_asked_for_ran(jobs, local):
    keep(jobs, OF_EU), keep(jobs, OF_EU, "twin")
    ok(into_a(jobs))
    ok(run(jobs))
    assert (line(jobs)["runs_30d"], line(jobs, "twin")["runs_30d"]) == (1, 0)
    ok(jobs.dispatch("query.rename", name="some", to="was"))  # and now nobody can tell
    assert (line(jobs, "was")["runs_30d"], line(jobs, "twin")["runs_30d"]) == (0, 0)


def test_a_pipeline_that_can_t_be_read_is_said_beside_who_uses_it(jobs, local):
    keep(jobs, OF_EU)
    ok(save(jobs, step(saved_query="some"), write("sales.a", mode="overwrite")))
    with PipelineCatalog.for_tenant(jobs.context) as catalog:
        catalog.execute("UPDATE revisions SET document = '{}'")
    result = jobs.read("query.show", name="some")
    assert result.ok and result.report["used_by"] == []
    (warning,) = result.warnings
    assert warning.code == "USES_UNSURE" and "`p`" in warning.message
    assert ok(jobs.read("query.list"))  # which says nothing of who uses one
