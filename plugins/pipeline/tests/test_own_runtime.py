"""Which runtime a pipeline's run goes to, as its plan says it, and what `prepare` and `save` do
ahead of a run. No runtime is made here (`jobs` runs a job's calls in this process): the runtimes
module's tests have the runtime itself."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from toft.core import checkout
from toft.core.names import is_segment
from toft.testing import plan_of
from toft_pipeline.own_runtime import runtime_name

from .conftest import ok, refused
from .running import chain
from .test_saved import edit

FAR = ("far", {"n": 25})
LAKE = ("lake", {"table": "sales.orders"})
NUMBERS = ("numbers", {"n": 25})
WRITE = ("write", {"table": "sales.a"})


def save(s: Any, *steps: Any, name: str = "p", **more: Any) -> dict[str, Any]:
    return ok(s.dispatch("pipeline.save", document={**chain(*steps, name=name), **more}))


def runtime(s: Any, *, dry_run: bool = False, **params: Any) -> tuple[str | None, str | None, bool]:
    plan = plan_of(s, "pipeline.run", {"dry_run": dry_run}, dry_run=dry_run, **params)
    return plan.runtime, plan.made_for, plan.exact


def takes_over(s: Any, **params: Any) -> str | None:
    return plan_of(s, "pipeline.run", {"dry_run": True}, dry_run=True, **params).takes_over


# -- which runtime ------------------------------------------------------------------------------


def test_a_job_runs_in_its_pipeline_s_own_runtime(jobs):
    kept = save(jobs, FAR, WRITE)
    own = ("pipeline-p", f"pipeline:{kept['id']}")
    assert runtime(jobs, name="p") == (*own, True)
    assert runtime(jobs, name="p", rev=1) == (*own, True)  # it is the latest


def test_a_dry_run_uses_the_same_one_and_takes_nothing_from_it(jobs):
    kept = save(jobs, FAR, WRITE)
    own = ("pipeline-p", f"pipeline:{kept['id']}", False)
    dry = {"dry_run": True}
    assert runtime(jobs, name="p", **dry) == own
    # and so does the pipeline with changes that were not saved
    assert runtime(jobs, document=chain(FAR, NUMBERS), **dry) == own


def test_an_earlier_revision_uses_it_too_and_takes_nothing_from_it(jobs):
    own = ("pipeline-p", f"pipeline:{save(jobs, FAR, WRITE)['id']}")
    save(jobs, FAR, LAKE, WRITE)
    assert runtime(jobs, name="p", rev=1) == (*own, False)
    assert runtime(jobs, name="p", rev=2) == (*own, True)
    save(jobs, FAR, WRITE)  # what revision 1 has is the latest again
    assert runtime(jobs, name="p", rev=1) == (*own, True)
    assert runtime(jobs, name="p", rev=2) == (*own, False)


def test_a_renamed_pipeline_has_the_runtime_of_its_id(jobs):
    kept = save(jobs, FAR, WRITE)
    ok(jobs.dispatch("pipeline.rename", name="p", to="q"))
    assert runtime(jobs, name="q")[1] == f"pipeline:{kept['id']}"
    # and one that gets its old name another
    assert runtime(jobs, name=save(jobs, FAR, WRITE)["name"])[1] != f"pipeline:{kept['id']}"


def test_one_that_was_never_saved_has_one_of_its_name(jobs):
    draft = chain(FAR, WRITE, name="sales.daily")
    own = ("pipeline-sales.daily", "draft:sales.daily", False)
    assert runtime(jobs, document=draft, dry_run=True) == own
    assert takes_over(jobs, document=draft) is None
    # and the pipeline takes that over once it is saved, by the name it was tried under
    kept = save(jobs, FAR, WRITE, name="sales.daily")
    assert takes_over(jobs, name="sales.daily") == "draft:sales.daily"
    assert takes_over(jobs, document=draft) == "draft:sales.daily"
    # an archived pipeline of that name is another
    ok(jobs.dispatch("artifacts.set_status", id=kept["id"], status="archived"))
    assert runtime(jobs, document=draft, dry_run=True) == own


def test_a_draft_is_no_other_pipeline_s_whose_name_it_begins(jobs):
    """artifacts finds a name by its start as well."""
    save(jobs, FAR, WRITE, name="sales.daily")
    draft = chain(FAR, WRITE, name="sales")
    assert runtime(jobs, document=draft, dry_run=True)[1] == "draft:sales"


@pytest.mark.parametrize(
    ("pipeline", "name"),
    [
        ("orders", "pipeline-orders"),
        ("a" * 91, "pipeline-" + "a" * 91),
        ("a" * 92, "pipeline-" + "a" * 91),
        ("a" * 90 + ".b", "pipeline-" + "a" * 90),
        ("orders.", "pipeline-orders"),
        ("a..", "pipeline-a"),
        ("con", "pipeline-con"),
    ],
)
def test_a_long_name_and_one_that_ends_in_a_dot_are_cut(pipeline, name):
    assert runtime_name(pipeline) == name and is_segment(name)


def test_every_name_a_pipeline_may_have_names_a_runtime(jobs):
    for n, name in enumerate(("x" * 100, "x" * 99 + ".", "dotted.")):
        save(jobs, FAR, name=name, vars={"n": n})
        assert is_segment(runtime(jobs, name=name)[0])


# -- a runtime the document names ---------------------------------------------------------------


def test_a_runtime_the_document_names_is_the_one_and_makes_the_run_a_job(jobs, tickets):
    """Also when every step could run in main: who names one wants it used."""
    save(jobs, LAKE, WRITE, runtime="erp-legacy")
    assert runtime(jobs, name="p") == ("erp-legacy", None, False)
    assert ok(jobs.dispatch("pipeline.show", name="p"))["runs_in"] == "runtime"
    done = jobs.dispatch("pipeline.run", name="p")
    assert ok(done)["writes"] and len(tickets) == 1
    # and it is told of as one: its steps, and the link of its table
    (kept,) = ok(jobs.dispatch("pipeline.runs", name="p"))["runs"]
    assert [step["id"] for step in kept["steps"]] == ["s1", "s2"]
    links = ok(jobs.dispatch("artifacts.related", id="sales.a"))["links"]
    assert [k["id"] for k in links if k["type"] == "produced_by"] == [f"run:{done.run_id}"]


def test_prepare_makes_no_runtime_a_document_names(lakes):
    """It was made by hand, for what its owner put in it."""
    save(lakes, LAKE, WRITE, runtime="gpu")
    for dry_run in (True, False):
        gone = lakes.dispatch("pipeline.prepare", name="p", dry_run=dry_run)
        assert "toft runtimes create gpu" in refused(gone, "RUNTIME_NOT_FOUND").hint
    assert ok(lakes.dispatch("runtimes.list"))["runtimes"] == []


# -- where it runs, told before the run ---------------------------------------------------------


@pytest.mark.parametrize(("steps", "where"), [((LAKE, WRITE), "main"), ((FAR, WRITE), "runtime")])
def test_show_says_where_a_run_of_it_runs(steps, where, jobs):
    save(jobs, *steps)
    assert ok(jobs.dispatch("pipeline.show", name="p"))["runs_in"] == where
    params = {"operation": "pipeline.run", "params": {"name": "p"}}
    assert ok(jobs.dispatch("runtimes.explain", **params))["runs_in"] == where


def test_a_revision_that_can_t_be_read_runs_nowhere(jobs):
    save(jobs, FAR, WRITE)
    edit("UPDATE revisions SET document = 'x'")
    assert ok(jobs.dispatch("pipeline.show", name="p"))["runs_in"] is None


# -- prepare ------------------------------------------------------------------------------------


def test_a_pipeline_that_runs_in_main_has_nothing_to_prepare(jobs):
    kept = save(jobs, LAKE, WRITE)
    for dry_run in (True, False):
        got = ok(jobs.dispatch("pipeline.prepare", name="p", dry_run=dry_run))
        assert (got["runs_in"], got["runtime"], got["features"]) == ("main", None, [])
        assert "nothing to build" in got["note"]
        assert (got["id"], got["rev"], got["dry_run"]) == (kept["id"], 1, dry_run)


def test_prepare_names_what_the_run_needs_and_runs_nothing(jobs, tickets):
    save(jobs, FAR, WRITE)
    before = ok(jobs.dispatch("pipeline.runs", name="p"))["runs"]
    got = ok(jobs.dispatch("pipeline.prepare", name="p"))
    assert got["runs_in"] == "runtime" and "note" not in got
    assert {f.partition("[")[0] for f in got["features"]} >= {"pipeline", "distant", "dataset"}
    assert tickets == [] and before == ok(jobs.dispatch("pipeline.runs", name="p"))["runs"]
    save(jobs, LAKE, WRITE)
    assert ok(jobs.dispatch("pipeline.prepare", name="p"))["runs_in"] == "main"
    assert ok(jobs.dispatch("pipeline.prepare", name="p", rev=1))["runs_in"] == "runtime"
    refused(jobs.dispatch("pipeline.prepare", name="p", rev=9), "PIPELINE_NOT_FOUND")


def test_prepare_asks_for_no_value_of_a_variable(jobs, api):
    """It has none to give: the run does."""
    asks = {"profile": "crm", "path": "{{branch}}/orders", "binds": {"branch": None}}
    step = {"id": "asked", "op": "api", "args": asks, "inputs": []}
    save(jobs, step, ("filter", {"expr": "id > :least"}), vars={"least": None})
    refused(jobs.dispatch("pipeline.run", name="p"), "VARIABLE_NOT_GIVEN")
    done = jobs.dispatch("pipeline.prepare", name="p")
    assert "httpapi" in {f.partition("[")[0] for f in ok(done)["features"]}
    assert done.warnings == ()


def test_prepare_warns_of_what_would_refuse_the_run(jobs):
    save(jobs, FAR, WRITE, ("lake", {"table": "sales.gone"}), ("lake", {"table": "sales.lost"}))
    error = refused(jobs.dispatch("pipeline.run", name="p"), "TABLE_NOT_FOUND")
    done = jobs.dispatch("pipeline.prepare", name="p")
    assert [w.code for w in done.warnings] == ["TABLE_NOT_FOUND"] * 2
    first, second = done.warnings  # each in the words of the run, which name the step
    assert (first.message, first.hint) == (error.message, error.hint) and "s3" in first.message
    assert "s4" in second.message
    assert "distant" in {f.partition("[")[0] for f in done.report["features"]}


# -- features that can't be installed together, at save -----------------------------------------


@pytest.fixture
def at_odds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The checkout declares that `distant` and `dataset` can't be installed together."""
    parts = '{ package = "toft-distant" }, { package = "toft-dataset" }'
    (tmp_path / "pyproject.toml").write_text(
        f"[tool.uv]\nconflicts = [[{parts}]]\n", encoding="utf-8"
    )
    monkeypatch.setattr(checkout, "checkout", lambda: tmp_path)


def test_features_that_can_t_be_installed_together_are_refused_at_save(jobs, at_odds):
    document = chain(FAR, WRITE)
    for given in ({}, {"dry_run": True}):
        error = refused(jobs.dispatch("pipeline.save", document=document, **given), "ENV_CONFLICT")
        assert "distant and dataset" in error.message and "two pipelines" in error.hint
    assert ok(jobs.dispatch("pipeline.list"))["pipelines"] == []
    save(jobs, NUMBERS, WRITE)  # it runs in main, which has every plugin
    save(jobs, FAR)


def test_a_save_is_refused_for_nothing_else_its_run_would_be(jobs, at_odds):
    asks = {"profile": "nobody", "path": "orders"}
    save(jobs, {"id": "asked", "op": "api", "args": asks, "inputs": []})
    save(jobs, FAR, ("filter", {"expr": "id > :least"}), vars={"least": None})
    # and one refused for its features is, whatever else it is refused for
    document = chain(FAR, ("filter", {"expr": "id > :least"}), WRITE, vars={"least": None})
    refused(jobs.dispatch("pipeline.save", document=document), "ENV_CONFLICT")
