"""Which runtime a pipeline's run goes to, as its plan says it, and what `prepare` and `save` do
ahead of a run. No runtime is made here (`jobs` runs a job's calls in this process): the runtimes
module's tests have the runtime itself."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from toft.contracts import Issue
from toft.core import checkout
from toft.core.names import is_segment
from toft.testing import plan_of
from toft_pipeline.document import PipelineDocument, digest
from toft_pipeline.own_runtime import runtime_name

from .conftest import ok, refused
from .running import chain
from .test_saved import edit

FAR = ("far", {"n": 25})
LAKE = ("lake", {"table": "sales.orders"})
NUMBERS = ("numbers", {"n": 25})
WRITE = ("write", {"table": "sales.a"})
WRITE_STEP = {"op": "write", "args": {"table": "sales.a"}}


def asks(id: str, path: str = "orders", **args: Any) -> dict[str, Any]:
    """A step that asks the API of `crm`."""
    return {"id": id, "op": "api", "args": {"profile": "crm", "path": path, **args}, "inputs": []}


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


def test_a_list_and_a_slice_are_read_in_the_runtime_a_document_names(jobs, tickets):
    """Neither the runtime nor the list is refused any more, as each was before."""
    ids = {"id": "cut", "op": "slice", "args": {"name": "ids", "columns": ["id"]}, "inputs": ["s1"]}
    read = {"op": "filter", "args": {"expr": "id in :ids and id in :few"}, "inputs": ["s1"]}
    save(jobs, LAKE, ids, read, WRITE, runtime="erp-legacy", vars={"few": [2, 4, 9]})
    assert ok(jobs.dispatch("pipeline.run", name="p"))["writes"][0]["rows"] == 2
    assert len(tickets) == 1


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


def test_nor_for_a_constant_s_a_slice_s_or_a_bind_s_that_another_step_has(jobs, api):
    """A `var` may be null too, and what stands in for a bind is of the kind its other step has."""
    params = {"open": "{{open}}", "size": "{{size}}"}
    steps = (
        {"op": "var", "args": {"name": "least", "value": None}, "inputs": []},
        asks("one", binds={"open": None, "size": None}, params=params),
        asks("two", binds={"open": True, "size": 50}, params=params),
        {"op": "slice", "args": {"name": "ids", "columns": ["id"]}, "inputs": ["one"]},
        {"op": "filter", "args": {"expr": "id in :ids and id > :least"}, "inputs": ["two"]},
    )
    save(jobs, *steps, WRITE)
    refused(jobs.dispatch("pipeline.run", name="p"), "VARIABLE_NOT_GIVEN")
    for dry_run in (True, False):
        done = jobs.dispatch("pipeline.prepare", name="p", dry_run=dry_run)
        features = {f.partition("[")[0] for f in ok(done)["features"]}  # with no warning
        assert features == {"pipeline", "httpapi", "dataset"}


def test_prepare_warns_of_what_would_refuse_the_run(jobs):
    save(jobs, FAR, WRITE, ("lake", {"table": "sales.gone"}), ("lake", {"table": "sales.lost"}))
    error = refused(jobs.dispatch("pipeline.run", name="p"), "TABLE_NOT_FOUND")
    done = jobs.dispatch("pipeline.prepare", name="p")
    assert [w.code for w in done.warnings] == ["TABLE_NOT_FOUND"] * 2
    first, second = done.warnings  # each in the words of the run, which name the step
    assert (first.message, first.hint) == (error.message, error.hint) and "s3" in first.message
    assert "s4" in second.message
    assert "distant" in {f.partition("[")[0] for f in done.report["features"]}


# -- a document that does not validate any more --------------------------------------------------


def saved_before(s: Any, *steps: Any, **more: Any) -> Issue:
    """The pipeline `p` with these steps, as a toft saved it that had not every rule of this one:
    why it does not run now, with the hint."""
    save(s, FAR, WRITE)
    text = PipelineDocument.from_dict({**chain(*steps), **more}).to_json()
    edit("UPDATE revisions SET document = ?, sha256 = ?", text, digest(text.encode()))
    (why,) = s.dispatch("pipeline.load", name="p").warnings
    error = refused(s.dispatch("pipeline.run", name="p"), "INVALID_PIPELINE")
    assert (error.message, error.hint) == (why.message, why.hint)
    return error


def test_one_is_told_where_it_runs_and_prepare_warns_of_it(jobs, api, tickets):
    """What its steps call can be planned, whatever else is wrong with it."""
    why = saved_before(jobs, asks("asked", path="{{since}}/orders"), WRITE, vars={"since": None})
    assert "`path` names the variable `since`" in why.message
    assert ok(jobs.dispatch("pipeline.show", name="p"))["runs_in"] == "runtime"
    done = jobs.dispatch("pipeline.prepare", name="p")
    assert done.status == "success"
    first, *_ = done.warnings
    assert (first.code, first.message, first.hint) == (why.code, why.message, why.hint)
    assert "httpapi" in {f.partition("[")[0] for f in done.report["features"]}
    assert tickets == []


@pytest.mark.parametrize(
    "steps",
    [
        (FAR, {"op": "gone_op", "args": {}, "inputs": ["s1"]}),
        (FAR, {**WRITE_STEP, "inputs": []}),
        (FAR, {**WRITE_STEP, "inputs": ["s2"]}),
        (FAR, {"op": "filter", "args": {"expr": 5}, "inputs": ["s1"]}),
        (FAR, *({"op": "var", "args": {"name": n, "value": 1}, "inputs": []} for n in "aA")),
    ],
    ids=["no op", "no input", "a cycle", "no args", "two of one name"],
)
def test_prepare_refuses_one_it_can_t_plan_in_the_words_of_its_run(jobs, steps):
    why = saved_before(jobs, *steps)
    error = refused(jobs.dispatch("pipeline.prepare", name="p"), "INVALID_PIPELINE")
    assert error.message == why.message and error.hint.startswith(why.hint)  # and its child run
    assert ok(jobs.dispatch("pipeline.show", name="p"))["runs_in"] == "runtime"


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


def test_what_is_wrong_with_its_steps_is_told_before_what_they_need(jobs, at_odds):
    """No variable reaches a source: the save says so, and not first that its features clash."""
    document = chain(FAR, asks("asked", path="{{since}}"), WRITE, vars={"since": None})
    error = refused(jobs.dispatch("pipeline.save", document=document), "INVALID_PIPELINE")
    assert "names the variable `since`" in error.message


def test_a_save_is_refused_for_nothing_else_its_run_would_be(jobs, at_odds):
    asks = {"profile": "nobody", "path": "orders"}
    save(jobs, {"id": "asked", "op": "api", "args": asks, "inputs": []})
    save(jobs, FAR, ("filter", {"expr": "id > :least"}), vars={"least": None})
    # and one refused for its features is, whatever else it is refused for
    document = chain(FAR, ("filter", {"expr": "id > :least"}), WRITE, vars={"least": None})
    refused(jobs.dispatch("pipeline.save", document=document), "ENV_CONFLICT")
    constant = {"op": "var", "args": {"name": "least", "value": None}, "inputs": []}
    document = chain(FAR, constant, {**WRITE_STEP, "inputs": ["s1"]})
    refused(jobs.dispatch("pipeline.save", document=document), "ENV_CONFLICT")
