"""`pipeline.overview`: each pipeline as a list for people shows it: how its last run went, how the
runs before it did, and which tables and queries it reads and writes."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from toft.contracts import Issue
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session
from toft.testing import inline_session
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.document import digest
from toft_pipeline.saved import SavedPipelines

from .conftest import ok, refused
from .running import NoArgs, chain, orders, run
from .test_run_index import MARKER, past, write
from .test_saved import edit

LAKE = ("lake", {"table": "sales.orders"})


def overview(s: Any, **params: Any) -> dict[str, dict[str, Any]]:
    """What is said of each pipeline, by its name; no value of a run's or a step's is in it."""
    report = ok(s.read("pipeline.overview", **params))
    assert MARKER not in json.dumps(report)
    return {line["name"]: line for line in report["pipelines"]}


def test_a_pipeline_that_ran_says_how_and_what_it_reads_and_writes(lakes):
    first = run(lakes, LAKE, write("sales.a"), write("sales.b"))
    second = run(lakes, LAKE, write("sales.a"), write("sales.b"), write("sales.a"))
    ok(first), ok(second)
    line = overview(lakes)["p"]
    (kept, before) = past(lakes)
    assert (line["rev"], line["problem"], line["steps"]) == (2, None, 4)
    assert (line["reads"], line["writes"]) == (["sales.orders"], ["sales.a", "sales.b"])
    last = line["last"]
    told = ("run_id", "rev", "status", "started_at", "finished_at", "writes")
    assert {name: last[name] for name in told} == {name: kept[name] for name in told}
    assert (last["error"], last["failed"], last["done"]) == (None, None, 4)
    assert line["before"] == [
        {"run_id": first.run_id, "status": "success", "started_at": before["started_at"]}
    ]
    # what the list says, it says in the same words
    (listed,) = ok(lakes.dispatch("pipeline.list"))["pipelines"]
    same = ("id", "name", "rev", "description", "saved_at", "problem")
    assert {name: line[name] for name in same} == {name: listed[name] for name in same}


def test_a_run_that_failed_says_in_which_step_and_how_many_rules_it_broke(lakes):
    lakes.dispatch(
        "dataset.write", orders(3, note=MARKER), table="sales.orders", mode="overwrite"
    ).raise_for_error()
    broken = {"type": "accepted_values", "column": "note", "values": [f"{MARKER}-b"]}
    rules = [{**broken, "level": "warn"}, broken, {**broken, "name": MARKER}]
    res = run(lakes, LAKE, write("sales.a"), ("check", {"rules": rules}), write("sales.b"))
    refused(res, "CHECK_FAILED")
    last = overview(lakes)["p"]["last"]
    assert (last["status"], last["failed"], last["broken"], last["done"]) == ("failed", "s3", 2, 3)
    assert last["warned"] == [{"step": "s3", "rules": 1}]
    assert last["error"]["code"] == "CHECK_FAILED" and last["error"]["hint"]
    assert [w["table"] for w in last["writes"]] == ["sales.a"]


def test_a_run_that_its_plan_refused_failed_in_no_step(lakes):
    refused(run(lakes, LAKE, write("nolake.t")), "LAKE_NOT_FOUND")
    last = overview(lakes)["p"]["last"]
    assert (last["failed"], last["broken"], last["done"]) == (None, 0, 0)
    assert last["error"]["code"] == "LAKE_NOT_FOUND"


def test_one_that_never_ran_has_no_run_and_a_dry_run_is_none(lakes):
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"))))
    ok(lakes.dispatch("pipeline.run", name="p", dry_run=True))
    line = overview(lakes)["p"]
    assert (line["last"], line["before"]) == (None, [])


def test_only_so_many_runs_before_the_last_are_told_the_newest_first(lakes):
    runs = [run(lakes, LAKE, write("sales.a")).run_id for _ in range(4)]
    line = overview(lakes, before=2)["p"]
    assert line["last"]["run_id"] == runs[3]
    assert [one["run_id"] for one in line["before"]] == [runs[2], runs[1]]
    assert overview(lakes, before=0)["p"]["before"] == []
    refused(lakes.read("pipeline.overview", before=-1), "INVALID_PARAMS")


def test_a_run_whose_process_was_killed_does_not_run_any_more(lakes):
    ok(run(lakes, LAKE, write("sales.a")))
    (kept,) = past(lakes)
    with PipelineCatalog.for_tenant(TenantContext.at(toft_home(), "t")) as catalog:
        catalog.start_run("0" * 25 + "1", overview(lakes)["p"]["id"], 1)
        catalog.start_run("0" * 25 + "2", overview(lakes)["p"]["id"], 1)
    line = overview(lakes)["p"]
    states = [line["last"]["status"], *(one["status"] for one in line["before"])]
    assert states == ["interrupted", "interrupted", "success"]
    assert line["before"][-1]["run_id"] == kept["run_id"]


def test_what_a_source_asks_a_database_is_told_by_the_saved_query_s_name(jobs, local):
    sql = "select id, amount from orders where region = :region"
    ok(jobs.dispatch("query.save", name="orders_of", sql=sql, engine="sqlite"))
    asked = {"profile": "local", "saved_query": "orders_of", "binds": {"region": MARKER}}
    source = {"op": "source", "args": asked, "inputs": []}
    ok(jobs.dispatch("pipeline.save", document=chain(source, write("sales.a"))))
    line = overview(jobs)["p"]
    assert (line["reads"], line["writes"]) == (["orders_of"], ["sales.a"])


def test_one_that_cant_be_read_shows_with_why_and_hides_no_other(lakes):
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"), name="good")))
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"), name="changed")))
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"), name="newer")))
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"), name="other")))
    of = {name: line["id"] for name, line in overview(lakes).items()}
    another = "UPDATE revisions SET document = replace(document, 'sales.a', 'sales.z')"
    edit(f"{another} WHERE pipeline_id = ?", of["other"])  # a document, but not the one saved
    edit("UPDATE revisions SET document = 'x' WHERE pipeline_id = ?", of["changed"])
    edit("UPDATE revisions SET ops = 'lake teleport' WHERE pipeline_id = ?", of["newer"])
    found = overview(lakes)
    assert found["good"]["writes"] == ["sales.a"] and found["good"]["problem"] is None
    for name in ("changed", "other"):
        assert (found[name]["steps"], found[name]["writes"]) == (None, [])
    assert found["newer"]["problem"]["code"] == "INVALID_PIPELINE"


def test_a_document_of_a_newer_kind_hides_no_other(lakes):
    """As it was saved, by a toft whose documents this one can't read."""
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"), name="good")))
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"), name="next")))
    text = json.dumps({**chain(LAKE, write("sales.a"), name="next"), "schema_version": 99})
    edit(
        "UPDATE revisions SET document = ?, sha256 = ? WHERE pipeline_id = ?",
        text, digest(text.encode()), overview(lakes)["next"]["id"],
    )  # fmt: skip
    found = overview(lakes)
    assert found["good"]["writes"] == ["sales.a"]
    assert (found["next"]["steps"], found["next"]["writes"]) == (None, [])


def test_a_run_that_is_taken_away_as_it_is_read_hides_no_pipeline(lakes, monkeypatch):
    ok(run(lakes, LAKE, write("sales.a")))
    with monkeypatch.context() as patched:
        patched.setattr(PipelineCatalog, "run", lambda self, run_id: None)
        line = overview(lakes)["p"]
    assert (line["last"], line["writes"]) == (None, ["sales.a"])


def test_args_that_this_toft_cant_read_name_nothing(lakes):
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"))))
    newer = chain(("lake", {"table": "sales.orders", "how": "newer"}), write("sales.a"))
    text = json.dumps(newer)
    edit("UPDATE revisions SET document = ?, sha256 = ?", text, digest(text.encode()))
    line = overview(lakes)["p"]
    assert (line["steps"], line["reads"], line["writes"]) == (2, [], ["sales.a"])


def test_what_the_list_warns_of_is_said_here_too(lakes, monkeypatch):
    """Such as personal's artifacts catalog, which an older toft made."""
    warning = Issue("CATALOG_OUTDATED", "personal's is older", "Open it.")

    class Warned(SavedPipelines):
        def listing(self) -> Any:
            return dataclasses.replace(super().listing(), warnings=(warning,))

    with monkeypatch.context() as patched:
        patched.setattr("toft_pipeline.overview.SavedPipelines", Warned)
        assert lakes.read("pipeline.overview").warnings == (warning,)


def test_a_step_whose_op_this_toft_lacks_is_passed_over(lakes):
    """A newer toft saved it: what the other steps read and write is told."""
    from toft_pipeline.ops import OPS, Op, OpKind, register

    register(Op("teleport", OpKind.SQL, NoArgs, select=lambda *_: None))
    steps = (LAKE, ("teleport", {}), write("sales.a"))
    ok(lakes.dispatch("pipeline.save", document=chain(*steps)))
    del OPS["teleport"]
    line = overview(lakes)["p"]
    assert line["problem"]["code"] == "INVALID_PIPELINE"
    assert (line["steps"], line["reads"], line["writes"]) == (3, ["sales.orders"], ["sales.a"])


def test_a_shown_step_names_the_table_and_the_query_it_reads_or_writes(jobs, local):
    ok(jobs.dispatch("query.save", name="orders_of", sql="select 1 as id", engine="sqlite"))
    source = {"op": "source", "args": {"profile": "local", "saved_query": "orders_of"}}
    steps = ({**source, "inputs": []}, ("lake", {"table": "sales.orders@0"}), write("sales.a"))
    ok(jobs.dispatch("pipeline.save", document=chain(*steps)))
    shown = ok(jobs.dispatch("pipeline.show", name="p"))["steps"]
    told = [(step["query"], step["reads"], step["writes"]) for step in shown]
    assert told == [
        ("orders_of", None, None),
        (None, "sales.orders", None),
        (None, None, "sales.a"),
    ]


def test_a_slice_reads_the_lake_table_it_cuts_and_no_step_the_table_a_slice_makes(lakes):
    """A temporary table is the pipeline's own: it is in no lake, so no page links it as one."""
    cut = {"op": "slice", "inputs": []}
    steps = (
        LAKE,
        {**cut, "args": {"name": "days", "from_": "ref.days@3", "columns": ["id", "day"]}},
        {**cut, "args": {"name": "ids", "columns": ["id"]}, "inputs": ["s1"]},
        {"op": "var", "args": {"name": "few", "value": ["ref.none"]}, "inputs": []},
        {"op": "join", "args": {"on": ["id"]}, "inputs": ["s1", "days"]},
        ("sql", {"query": "select id from days where id in :ids"}),
        write("sales.a"),
    )
    ok(lakes.dispatch("pipeline.save", document=chain(*steps)))
    line = overview(lakes)["p"]
    assert (line["reads"], line["writes"]) == (["sales.orders", "ref.days"], ["sales.a"])
    shown = ok(lakes.dispatch("pipeline.show", name="p"))["steps"]
    assert [(step["reads"], step["writes"], step["makes"]) for step in shown] == [
        ("sales.orders", None, None),
        ("ref.days", None, "days"),  # `days` in a query and among `inputs`
        (None, None, ":ids"),
        (None, None, ":few"),
        (None, None, None),
        (None, None, None),
        (None, "sales.a", None),
    ]


@pytest.fixture
def personals(lakes) -> Any:
    with inline_session("personal") as mine:
        ok(mine.dispatch("storage.create", scope="mine", kind="lake"))
        ok(mine.dispatch("dataset.write", orders(2), table="mine.days"))
        ok(run(mine, ("lake", {"table": "mine.days"}), write("mine.year"), dry_run=False))
        yield mine


def test_personal_s_come_after_the_tenant_s_own_with_the_prefix(lakes, personals):
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"), name="z")))
    found = overview(lakes)
    assert [*found] == ["z", "personal:p"]
    theirs = found["personal:p"]
    assert theirs["id"].startswith("personal:") and theirs["last"]["status"] == "success"
    # as the tenant names them: its own lakes have other tables
    assert theirs["reads"] == ["personal:mine.days"]
    assert theirs["writes"] == ["personal:mine.year"]
    assert [w["table"] for w in theirs["last"]["writes"]] == ["personal:mine.year"]


# -- what names a profile --------------------------------------------------------------------------


def reads_with(profile: str, name: str) -> dict[str, Any]:
    source = {"op": "source", "args": {"profile": profile, "query": "select 1"}}
    return {"schema_version": 1, "name": name, "steps": [source]}


def test_a_pipeline_names_the_profile_its_latest_revision_connects_with(lakes):
    for given in (
        reads_with("Erp", "daily"),
        reads_with("other", "else"),
        chain(LAKE, name="lake"),
    ):
        ok(lakes.dispatch("pipeline.save", document=given))
    named = ok(lakes.read("pipeline.names_profile", profile="ERP"))
    assert named == {"named": [{"type": "pipeline", "name": "daily"}], "total": 1}
    ok(lakes.dispatch("pipeline.save", document=reads_with("other", "daily")))
    assert ok(lakes.read("pipeline.names_profile", profile="erp"))["total"] == 0


def changed(s: Session, name: str, document: dict[str, Any]) -> None:
    """The pipeline's document, as a toft that is not this one saved it."""
    text = json.dumps(document)
    edit(
        "UPDATE revisions SET document = ?, sha256 = ? WHERE pipeline_id = ?",
        text, digest(text.encode()), overview(s)[name]["id"],
    )  # fmt: skip


def not_read(s: Session, profile: str = "erp") -> list[str]:
    """The pipelines that are told as those that may name the profile."""
    result = s.read("pipeline.names_profile", profile=profile)
    assert result.ok and {w.code for w in result.warnings} <= {"NAMES_NOT_TOLD"}
    return [w.message.rpartition(": ")[2] for w in result.warnings]


def test_a_pipeline_that_can_t_be_read_may_name_the_profile_and_is_told(lakes):
    for name in ("args", "damaged", "gone", "good", "newer", "op"):
        ok(lakes.dispatch("pipeline.save", document=reads_with("erp", name)))
    assert not_read(lakes) == []
    changed(lakes, "newer", {**reads_with("erp", "newer"), "schema_version": 99})
    step = reads_with("ERP", "args")["steps"][0]
    changed(
        lakes,
        "args",
        {**reads_with("ERP", "args"), "steps": [{**step, "args": {**step["args"], "how": 1}}]},
    )
    changed(lakes, "op", {**reads_with("erp", "op"), "steps": [{**step, "op": "teleport"}]})
    of = {name: line["id"] for name, line in overview(lakes).items()}
    edit("UPDATE revisions SET document = 'x' WHERE pipeline_id = ?", of["damaged"])
    edit("DELETE FROM revisions WHERE pipeline_id = ?", of["gone"])
    result = lakes.read("pipeline.names_profile", profile="erp")
    assert result.report == {"named": [{"type": "pipeline", "name": "good"}], "total": 1}
    (told,) = result.warnings
    assert told.message == (
        "pipeline has 5 that can't be read, and that may name the profile: "
        "pipeline args, pipeline damaged, pipeline gone and 2 more"
    )
    assert "toft pipeline show NAME" in (told.hint or "")
    # one that has an op or an arg this toft lacks still says its args, and `other` is in none
    assert not_read(lakes, "other") == ["pipeline damaged, pipeline gone, pipeline newer"]


def test_a_step_that_connects_with_nothing_is_no_reason_to_warn(lakes):
    """This toft knows that a filter reads through no profile, whatever its args say."""
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, name="p")))
    odd = {"op": "filter", "args": {"expr": "a > 1", "erp": "erp"}}
    changed(lakes, "p", {**chain(LAKE, name="p"), "steps": [*chain(LAKE)["steps"], odd]})
    assert ok(lakes.read("pipeline.names_profile", profile="erp"))["total"] == 0
    assert not_read(lakes) == []


def test_a_level_whose_pipelines_have_lost_their_catalog_may_name_any(lakes, monkeypatch):
    ok(lakes.dispatch("pipeline.save", document=reads_with("erp", "daily")))
    monkeypatch.setattr(PipelineCatalog, "existing", classmethod(lambda cls, tenant: None))
    assert not_read(lakes) == ["pipeline daily"]


def test_a_level_without_a_pipeline_names_no_profile():
    with inline_session("empty") as s:
        assert ok(s.read("pipeline.names_profile", profile="erp"))["total"] == 0
