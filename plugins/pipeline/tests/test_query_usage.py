"""What a saved query's list and page say of the pipelines: a run of its text in one is a run of
it, and a pipeline that runs it uses it. The query plugin says it (`toft_query.usage`), and asks
`pipeline.ran_queries` for it."""

from __future__ import annotations

from typing import Any

from toft.testing import add_profile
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


def everywhere(s: Any, name: str = "some") -> dict[str, Any]:
    """What is said of the query, which is the same wherever it is asked: in the list, on its page,
    and on the page Queries, of all and of this one alone."""
    told = shown(s, name)
    (one,) = ok(s.read("query.overview", names=[name]))["queries"]
    every = {q["name"]: q for q in ok(s.read("query.overview"))["queries"]}[name]
    of = ("profile", "environment", "pinned", "runs_30d", "runs", "used_by")
    assert one == every and {key: told[key] for key in of} == {key: one[key] for key in of}
    its, last = line(s, name), (told["runs"] or [{"run_id": None, "started_at": None}])[0]
    assert {key: its[key] for key in of[1:4]} == {key: told[key] for key in of[1:4]}
    assert its["runs_on"] == told["profile"]  # a list has "the lakes" there too
    assert (its["last_run"], its["last_run_at"]) == (last["run_id"], last["started_at"])
    return told


def test_a_run_in_a_pipeline_is_a_run_of_the_query_beside_its_own(jobs, local):
    keep(jobs, OF_EU)
    ok(jobs.dispatch("query.fetch_all", name="some", profile="local"))
    made = ok(into_a(jobs))
    last = run(jobs)
    one = line(jobs)
    assert (one["runs_30d"], one["last_run"], one["last_from"]) == (2, last.run_id, "p")
    assert (one["last_status"], one["last_rows"]) == ("success", len(EU))
    assert one["profile"] == "local"
    told = everywhere(jobs)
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


def test_a_renamed_query_keeps_its_runs_wherever_it_is_asked_about(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ran = [run(jobs).run_id for _ in range(2)]
    keep(jobs, OF_US)  # it holds the text of before still
    ok(jobs.dispatch("query.rename", name="some", to="late"))
    told = everywhere(jobs, "late")
    assert told["runs_30d"] == 2 and [one["run_id"] for one in told["runs"]] == ran[::-1]
    keep(jobs, OF_US)
    assert into_a(jobs).ok  # it says that it runs the new one from now on
    ok(run(jobs))  # the text that both hold
    assert (everywhere(jobs, "late")["runs_30d"], everywhere(jobs)["runs_30d"]) == (2, 1)


def test_it_runs_on_what_its_last_run_had_a_pipeline_s_too(jobs, local, app_db):
    """Nobody is to take a query for one of the test database whose last run was in production."""
    add_profile(jobs, "live", "sqlite", settings={"path": str(app_db)})
    keep(jobs, OF_EU)
    ok(into_a(jobs)), ok(run(jobs))
    assert everywhere(jobs)["profile"] == "local"  # which no run of its own ever had
    ok(into_a(jobs, profile="live")), ok(run(jobs))
    assert everywhere(jobs)["profile"] == "live"
    ok(jobs.dispatch("query.fetch_all", name="some", profile="local"))
    assert everywhere(jobs)["profile"] == "local"
    ok(run(jobs))
    assert everywhere(jobs)["profile"] == "live"
    ok(jobs.dispatch("query.remember", of=shown(jobs)["id"], profile="local"))
    assert everywhere(jobs)["profile"] == "local"  # what its page is set to, and runs it on


def test_of_two_that_hold_the_text_the_one_that_was_asked_for_ran(jobs, local):
    keep(jobs, OF_EU), keep(jobs, OF_EU, "twin")
    ok(into_a(jobs))
    ok(run(jobs))
    assert (everywhere(jobs)["runs_30d"], everywhere(jobs, "twin")["runs_30d"]) == (1, 0)
    ok(jobs.dispatch("query.rename", name="some", to="was"))  # and now nobody can tell
    assert (everywhere(jobs, "was")["runs_30d"], everywhere(jobs, "twin")["runs_30d"]) == (0, 0)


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
