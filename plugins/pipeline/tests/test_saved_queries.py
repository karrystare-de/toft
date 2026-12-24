"""A pipeline's saved queries: a save keeps the revision each is at, and a run reads that one,
whatever is saved, renamed or archived later. A document that was never saved reads them as they
are."""

from __future__ import annotations

from typing import Any

import pytest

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


def test_a_dry_run_of_a_save_says_of_a_pin_what_the_save_would(jobs, local):
    looked = chain(step(), write("sales.a", mode="overwrite"), name="p")

    def dry() -> Any:
        return jobs.dispatch("pipeline.save", document=looked, dry_run=True)

    refused(dry(), "QUERY_NOT_FOUND")
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    again = dry()
    assert not ok(again)["new"] and again.warnings == ()
    keep(jobs, OF_US)
    said = dry()
    assert said.report["new"] and pins(jobs)["rev"] == 1  # nothing kept
    assert said.warnings == into_a(jobs).warnings != ()


SAVED_AGAIN = "p = toft.pipeline.load('p'); p.save()"


def gone(s: Any, rev: int = 1) -> Any:
    error = refused(run(s), "QUERY_NOT_FOUND")
    assert error.message.startswith("step `s1` (source): ")
    for said in ("`p`", "`s1`", f"revision {rev}", "`some`"):
        assert said in error.hint, said
    assert past(s)[0]["steps"] == []
    return error


def test_a_query_that_is_gone_fails_the_plan_and_names_its_place(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ok(jobs.dispatch("query.rename", name="some", to="other"))
    # no query has the name: saving the pipeline again would be refused, so no word of it
    hint = gone(jobs).hint
    assert SAVED_AGAIN not in hint and "toft query list" in hint
    assert "or name another one in the step" in hint
    refused(into_a(jobs), "QUERY_NOT_FOUND")
    # another query has the name now, and a revision of the same number
    assert keep(jobs, OF_US) == 1
    error = gone(jobs)
    assert "not the one" in error.message
    assert SAVED_AGAIN in error.hint
    # what saving would change is said before how to
    assert error.hint.index("toft query show some") < error.hint.index(SAVED_AGAIN)
    other_query(into_a(jobs))
    ok(run(jobs))
    assert ids(jobs) == US


def test_an_archived_query_is_brought_back_first(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    (query,) = ok(jobs.dispatch("artifacts.find", type="query"))["artifacts"]
    ok(jobs.dispatch("artifacts.set_status", id=query["id"], status="archived"))
    hint = gone(jobs).hint
    assert f"Make it active again: toft artifacts set_status {query['id']} active" in hint
    assert SAVED_AGAIN not in hint  # it would be refused
    refused(into_a(jobs), "QUERY_NOT_FOUND")
    ok(jobs.dispatch("artifacts.set_status", id=query["id"], status="active"))
    ok(run(jobs))
    assert ids(jobs) == EU


def test_another_query_with_fewer_revisions_is_not_run_for_the_one_before(jobs, local):
    keep(jobs, OF_EU)
    keep(jobs, OF_US)
    ok(into_a(jobs))
    ok(jobs.dispatch("query.rename", name="some", to="other"))
    keep(jobs, OF_EU)
    hint = gone(jobs, rev=2).hint
    assert "toft query show some" in hint and SAVED_AGAIN in hint


def other_query(res: Any) -> Any:
    """The warning of a save whose step runs another query than before, under the same name."""
    assert res.ok, res.errors
    (warning,) = res.warnings
    assert warning.code == "QUERY_PIN_MOVED"
    assert "another query" in warning.message and "`some`" in warning.message
    assert "toft query show some" in warning.hint and "query diff" not in warning.hint
    return warning


def test_a_save_says_that_another_query_has_the_name_whatever_its_revision(jobs, local):
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ok(jobs.dispatch("query.rename", name="some", to="other"))
    keep(jobs, OF_US)  # its revision 1, as the one before was at
    other_query(into_a(jobs))
    old = ok(jobs.dispatch("pipeline.load", name="p", rev=1))["document"]
    other_query(jobs.dispatch("pipeline.save", document=old))  # what the document says decides
    keep(jobs, OF_US + " LIMIT 1")
    keep(jobs, OF_US + " LIMIT 2")
    other_query(jobs.dispatch("pipeline.save", document=old))  # its revision 1 is another too


def test_another_query_with_the_same_sql_moves_nothing(jobs, local):
    keep(jobs, OF_US)
    keep(jobs, OF_EU)
    ok(into_a(jobs))
    ok(jobs.dispatch("query.rename", name="some", to="other"))
    keep(jobs, OF_EU)  # its revision 1, where the one before was at 2
    res = into_a(jobs)
    assert ok(res) and res.warnings == () and pins(jobs)["rev"] == 1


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
