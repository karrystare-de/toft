"""A pipeline's saved queries: a save keeps the revision each is at, and a run reads that one,
whatever is saved, renamed or archived later. A document that was never saved reads them as they
are."""

from __future__ import annotations

from typing import Any

import pytest

from toft.testing import add_profile

from .conftest import ok, refused
from .running import chain
from .test_run_as_a_job import past, write
from .test_steps_sources import EU, US, ids, save, source

OF_EU = "SELECT id FROM orders WHERE region = 'EU' ORDER BY id"
OF_US = "SELECT id FROM orders WHERE region = 'US' ORDER BY id"


def keep(s: Any, sql: str, name: str = "some", engine: str = "sqlite") -> int:
    return int(ok(s.dispatch("query.save", name=name, sql=sql, engine=engine))["rev"])


def step(**args: Any) -> dict[str, Any]:
    return source("source", **{"profile": "local", "saved_query": "some", **args})


def into_a(s: Any, **args: Any) -> Any:
    return save(s, step(**args), write("sales.a", mode="overwrite"))


def run(s: Any, **params: Any) -> Any:
    return s.dispatch("pipeline.run", name="p", **params)


def pins(s: Any, **params: Any) -> dict[str, Any]:
    args = ok(s.dispatch("pipeline.show", name="p", **params))["steps"][0]["args"]
    return {name: args.get(name) for name in ("saved_query", "rev")}


def test_a_rerun_reads_the_revision_the_pipeline_was_saved_with(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    assert pins(jobs) == {"saved_query": "some", "rev": 1}
    ok(run(jobs))
    assert ids(jobs) == EU
    assert keep(jobs, OF_US) == 2
    ok(run(jobs))
    assert ids(jobs) == EU
    # but a document that was never saved has the query as it is now
    draft = chain(step())
    res = jobs.dispatch("pipeline.run", document=draft, dry_run=True)
    assert [row["id"] for row in ok(res)["samples"]["s1"]] == US
    loaded = ok(jobs.dispatch("pipeline.load", name="p"))["document"]
    res = jobs.dispatch("pipeline.run", document=loaded, dry_run=True)
    assert [row["id"] for row in ok(res)["samples"]["s1"]] == US


def test_saving_again_moves_the_pin_and_says_so(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    again = into_a(jobs)
    assert not ok(again)["new"] and again.warnings == ()
    keep(jobs, OF_US)
    moved = into_a(jobs)
    assert moved.report["rev"] == 2 and pins(jobs)["rev"] == 2
    (warning,) = moved.warnings
    assert warning.code == "QUERY_PIN_MOVED"
    assert warning.message.startswith("step `s1` (source): it runs revision 2 of the query `some`")
    assert "toft query diff some 1 2" in warning.hint
    ok(run(jobs))
    assert ids(jobs) == US
    ok(run(jobs, rev=1))  # the pipeline as it was runs the query as it was
    assert ids(jobs) == EU


def test_a_loaded_pipeline_that_is_saved_again_moves_its_pin_too(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    keep(jobs, OF_US)
    p = jobs.pipeline.load("p")
    with pytest.warns(UserWarning, match="QUERY_PIN_MOVED"):
        assert p.save()["rev"] == 2
    ok(run(jobs))
    assert ids(jobs) == US


def test_what_a_document_says_of_a_pin_gives_way_to_what_the_query_is(jobs, local):
    keep(jobs, OF_EU)
    keep(jobs, OF_US)
    said = into_a(jobs, rev=1, sha256="0" * 64)
    assert [w.code for w in said.warnings] == ["QUERY_PIN_MOVED"] and pins(jobs)["rev"] == 2
    ok(run(jobs))
    assert ids(jobs) == US


def gone(s: Any) -> Any:
    error = refused(run(s), "QUERY_NOT_FOUND")
    assert error.message.startswith("step `s1` (source): ")
    for said in ("`p`", "`s1`", "revision 1", "`some`", "Save the pipeline again"):
        assert said in error.hint, said
    assert past(s)[0]["steps"] == []
    return error


def test_a_query_that_is_gone_fails_the_plan_and_names_its_place(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ok(jobs.dispatch("query.rename", name="some", to="other"))
    gone(jobs)
    # another query has the name now, and a revision of the same number
    assert keep(jobs, OF_US) == 1
    assert "not the one" in gone(jobs).message
    ok(into_a(jobs))
    ok(run(jobs))
    assert ids(jobs) == US


def test_an_archived_query_is_gone_too(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    (query,) = ok(jobs.dispatch("artifacts.find", type="query"))["artifacts"]
    ok(jobs.dispatch("artifacts.set_status", id=query["id"], status="archived"))
    gone(jobs)
    refused(into_a(jobs), "QUERY_NOT_FOUND")


def test_a_step_that_names_no_query_is_not_saved(jobs, local):
    keep(jobs, OF_EU)
    error = refused(into_a(jobs, saved_query="som"), "QUERY_NOT_FOUND")
    assert error.message.startswith("step `s1` (source): ")
    refused(jobs.dispatch("pipeline.load", name="p"), "PIPELINE_NOT_FOUND")


def test_a_saved_query_s_binds_are_held_to_its_sql_as_the_pipeline_is_saved(jobs, local):
    keep(jobs, "SELECT id FROM orders WHERE region = :region ORDER BY id")
    refused(into_a(jobs), "BIND_MISMATCH")
    ok(into_a(jobs, binds={"region": None}))
    ok(run(jobs, vars={"region": "US"}))
    assert ids(jobs) == US
    # the pinned revision's binds count, not the latest's
    keep(jobs, OF_EU)
    ok(run(jobs, vars={"region": "US"}))
    assert ids(jobs) == US


def test_a_query_for_another_platform_than_the_profile_s_is_refused_in_the_plan(jobs, local):
    keep(jobs, "SELECT 1 AS id FROM dual", engine="oracle")
    ok(into_a(jobs))  # its profile is asked by a run alone
    error = refused(run(jobs), "ENGINE_MISMATCH")
    assert "written for oracle" in error.message and past(jobs)[0]["steps"] == []


def test_a_tenant_s_pipeline_uses_no_query_and_no_profile_of_personal_s(jobs, local, app_db):
    from toft.testing import inline_session

    with inline_session("personal") as mine:
        keep(mine, OF_EU, name="theirs")
        add_profile(mine, "home", "sqlite", settings={"path": str(app_db)})
    refused(into_a(jobs, saved_query="personal:theirs"), "PERSONAL_NOT_COPIED")
    ok(save(jobs, source("source", profile="personal:home", query=OF_EU), write("sales.a")))
    refused(run(jobs), "PROFILE_NOT_FOUND")  # as the vault says it to every caller
    assert past(jobs)[0]["steps"] == []
