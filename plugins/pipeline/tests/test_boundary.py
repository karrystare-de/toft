"""The plan is the boundary: a run reaches what its document names, as main read it when the run
was planned, and nothing else. What changes meanwhile (the document, the name, a lookup, a lake's
level) changes nothing the run does, or stops it; an op that asks for more than its plan is
refused; and `runtimes.explain` names what the run then does."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from toft.testing import plan_of, tenant_command
from toft_pipeline.handlers import Run
from toft_pipeline.ops import Call, Op, OpKind, register

from .conftest import ok, real_session, refused
from .running import Look, NoArgs, Numbers, chain, ids, lake_files, orders, run

LAKE = ("lake", {"table": "sales.orders"})
BIG = ("filter", {"expr": "amount >= 3"})


def write(table: str, mode: str = "append") -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table, "mode": mode})


def save(s: Any, *steps: Any, name: str = "p", vars: Any = None) -> dict[str, Any]:
    return ok(s.dispatch("pipeline.save", document=chain(*steps, name=name, vars=vars)))


@contextmanager
def once_planned(monkeypatch: pytest.MonkeyPatch, act: Callable[[Any], None]) -> Iterator[None]:
    """Do `act` in another session of the tenant, after main planned a run and before the run
    does anything."""
    begin = Run.on_handle

    def changed(self: Any, request: Any) -> Any:
        with real_session() as other:
            act(other)
        return begin(self, request)

    with monkeypatch.context() as patched:
        patched.setattr(Run, "on_handle", changed)
        yield


# -- what changes between the plan and the run -------------------------------------------------


def test_a_revision_saved_meanwhile_is_not_what_runs(lakes, monkeypatch):
    first = save(lakes, LAKE, BIG, write("sales.first"))
    with once_planned(monkeypatch, lambda s: save(s, LAKE, write("sales.second"))):
        report = ok(lakes.dispatch("pipeline.run", name="p"))
    assert (report["rev"], report["sha256"]) == (1, first["sha256"])
    assert ids(lakes, "sales.first") == [3, 4, 5]
    refused(lakes.dispatch("dataset.show", table="sales.second"), "TABLE_NOT_FOUND")
    assert ok(lakes.dispatch("pipeline.run", name="p"))["rev"] == 2


def test_a_name_another_pipeline_took_meanwhile_is_still_the_one_that_was_planned(
    lakes, monkeypatch
):
    mine = save(lakes, LAKE, BIG, write("sales.mine"))

    def taken_over(s: Any) -> None:
        ok(s.dispatch("pipeline.rename", name="p", to="older"))
        save(s, LAKE, write("sales.theirs"))

    with once_planned(monkeypatch, taken_over):
        report = ok(lakes.dispatch("pipeline.run", name="p"))
    assert report["id"] == mine["id"] and ids(lakes, "sales.mine") == [3, 4, 5]
    refused(lakes.dispatch("dataset.show", table="sales.theirs"), "TABLE_NOT_FOUND")
    # its run is its own, under the name it has now
    (past,) = ok(lakes.dispatch("pipeline.runs", name="older"))["runs"]
    assert past["status"] == "success"
    assert ok(lakes.dispatch("pipeline.runs", name="p"))["runs"] == []


def test_a_name_that_is_another_pipeline_s_now_is_refused_by_the_id_of_the_one_meant(lakes):
    mine = save(lakes, LAKE, write("sales.mine"))
    ok(lakes.dispatch("pipeline.rename", name="p", to="older"))
    theirs = save(lakes, LAKE, write("sales.theirs"))
    before = lake_files(lakes)
    for dry_run in (False, True):
        res = lakes.dispatch("pipeline.run", name="p", id=mine["id"], dry_run=dry_run)
        assert "toft pipeline list" in refused(res, "PIPELINE_RENAMED").hint
    assert lake_files(lakes) == before
    ok(lakes.dispatch("pipeline.run", name="p", id=theirs["id"]))


def ran_well(s: Any) -> dict[str, str | None]:
    """By each run that failed, the one that did well since what it was to do."""
    said = ok(s.read("runs.failures", since="2020-01-01T00:00:00+00:00"))["failures"]
    return {one["run_id"]: (one["ran_well"] or {}).get("run_id") for one in said}


def test_the_revision_its_caller_saw_runs_and_is_no_part_of_the_call(lakes):
    """As the console starts it: with the latest one it shows, and the pipeline's id."""
    broken = save(lakes, LAKE, ("filter", {"expr": "nothing > 1"}), write("sales.mine"))
    call = {"name": "p", "id": broken["id"]}
    failed = lakes.dispatch("pipeline.run", **call, seen=1)
    assert not failed.ok and ran_well(lakes) == {failed.run_id: None}
    save(lakes, LAKE, write("sales.mine"))
    still = lakes.dispatch("pipeline.run", **call, seen=1)  # the page showed no other one yet
    assert not still.ok and ran_well(lakes)[failed.run_id] is None
    well = lakes.dispatch("pipeline.run", **call, seen=2)
    assert ok(well)["rev"] == 2
    assert ran_well(lakes) == {failed.run_id: well.run_id, still.run_id: well.run_id}


def test_a_run_by_name_does_well_what_the_console_s_failed_at_but_no_older_revision_does(lakes):
    good = save(lakes, LAKE, write("sales.mine"))
    save(lakes, LAKE, ("filter", {"expr": "nothing > 1"}), write("sales.mine"))
    failed = lakes.dispatch("pipeline.run", name="p", id=good["id"], seen=2)
    ok(lakes.dispatch("pipeline.run", name="p", rev=1))  # another one is asked for
    assert ran_well(lakes) == {failed.run_id: None}
    save(lakes, LAKE, write("sales.other"))
    by_name = lakes.dispatch("pipeline.run", name="p")
    assert ok(by_name) and ran_well(lakes) == {failed.run_id: by_name.run_id}


def test_a_run_made_again_has_the_revision_of_now_unless_one_was_asked_for(lakes):
    made = save(lakes, LAKE, write("sales.mine"))
    first = lakes.dispatch("pipeline.run", name="p", id=made["id"], seen=1)
    pinned = lakes.dispatch("pipeline.run", name="p", id=made["id"], rev=1)
    save(lakes, LAKE, write("sales.other"))
    for run_id, rev in ((first.run_id, 2), (pinned.run_id, 1)):
        again = ok(lakes.dispatch("runs.rerun", run_id=run_id))
        assert (
            ok(lakes.dispatch("runs.show", run_id=again["new_run"]))["result"]["report"]["rev"]
            == rev
        )


def test_a_run_made_again_never_runs_another_pipeline_that_has_the_name_by_now(lakes):
    """As the page's Re-run: the run of a page says which pipeline it was of."""
    mine = save(lakes, LAKE, write("sales.mine"))
    first = lakes.dispatch("pipeline.run", name="p", id=mine["id"], seen=1)
    ok(lakes.dispatch("runs.rerun", run_id=first.run_id))
    ok(lakes.dispatch("pipeline.rename", name="p", to="older"))
    save(lakes, LAKE, write("sales.theirs"))
    before = lake_files(lakes)
    refused(lakes.dispatch("runs.rerun", run_id=first.run_id), "PIPELINE_RENAMED")
    call = {"name": "p", "id": mine["id"]}
    ok(lakes.dispatch("runs.preset_save", name="nightly", operation="pipeline.run", params=call))
    refused(lakes.dispatch("runs.preset_run", name="nightly"), "PIPELINE_RENAMED")
    assert lake_files(lakes) == before


def test_another_pipeline_of_the_name_does_nothing_well_that_the_first_failed_at(lakes):
    broken = save(lakes, LAKE, ("filter", {"expr": "nothing > 1"}), write("sales.mine"))
    failed = lakes.dispatch("pipeline.run", name="p", id=broken["id"], seen=1)
    ok(lakes.dispatch("pipeline.rename", name="p", to="older"))
    theirs = save(lakes, LAKE, write("sales.theirs"))
    ok(lakes.dispatch("pipeline.run", name="p", id=theirs["id"], seen=1))
    assert ran_well(lakes) == {failed.run_id: None}
    save(lakes, LAKE, write("sales.mine"), name="older")
    mended = lakes.dispatch("pipeline.run", name="older", id=broken["id"], seen=2)
    assert ok(mended) and ran_well(lakes) == {failed.run_id: mended.run_id}


def test_one_revision_is_given_at_most(lakes):
    save(lakes, LAKE, write("sales.mine"))
    why = refused(lakes.dispatch("pipeline.run", name="p", rev=1, seen=1), "INVALID_PARAMS")
    assert "`rev`" in why.message and "`seen`" in why.message


def test_a_lookup_set_meanwhile_is_not_what_the_run_reads(lakes, monkeypatch):
    ok(lakes.dispatch("lookups.set", name="least", data=3))
    save(lakes, LAKE, ("filter", {"expr": "id >= lookup('least')"}), write("sales.big"))
    with once_planned(monkeypatch, lambda s: ok(s.dispatch("lookups.set", name="least", data=0))):
        ok(lakes.dispatch("pipeline.run", name="p"))
    assert ids(lakes, "sales.big") == [3, 4, 5]


def test_rows_that_turn_out_stricter_than_planned_are_not_written(lakes, monkeypatch):
    """The lake was marked anew as the run began. The write was planned for internal rows."""

    def stricter(s: Any) -> None:
        ok(s.dispatch("storage.mark", scope="work/hr", classification="restricted"))

    lakes.dispatch("dataset.write", orders(3), table="hr.staff").raise_for_error()
    save(lakes, ("lake", {"table": "hr.staff"}), ("look", {}), write("hr.copy"))
    with once_planned(monkeypatch, stricter):
        res = lakes.dispatch("pipeline.run", name="p")
    error = refused(res, "LEVEL_NOT_PLANNED")
    assert error.message.startswith("step `s2` (look): ") and "restricted" in error.message
    assert Look.seen == [] and res.report["writes"] == []
    ok(lakes.dispatch("pipeline.run", name="p"))  # planned with the level it has now


def test_a_source_that_did_not_say_its_level_writes_nothing_at_another(lakes):
    Numbers.turned_out = "confidential"
    steps = (("numbers", {"n": 3, "level": "internal"}), write("sales.n"))
    res = run(lakes, *steps)
    refused(res, "LEVEL_NOT_PLANNED")
    refused(lakes.dispatch("dataset.show", table="sales.n"), "TABLE_NOT_FOUND")


# -- an op that asks for more than its plan ----------------------------------------------------


READ = {"table": "sales.orders"}


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("dataset.fetch_all", {**READ, "max_rows": 3}),  # a param more
        ("dataset.fetch_all", {"table": "hr.staff"}),  # another table
        ("dataset.fetch_one", READ),  # another operation
        ("storage.delete", {"scope": "work/sales"}),
        ("lookups.set", {"name": "least", "data": 1}),
        ("pipeline.run", {"name": "p"}),
    ],
)
def test_a_step_can_call_nothing_its_plan_did_not_name(lakes, operation, params):
    """The op says one thing as the run is planned, and another as it runs."""
    lakes.dispatch("dataset.write", orders(1), table="hr.staff").raise_for_error()
    running: list[Path] = []

    def call(args: NoArgs) -> Call:
        return Call(operation, params) if running else Call("dataset.fetch_all", READ)

    register(Op("sly", OpKind.SOURCE, NoArgs, min_inputs=0, max_inputs=0, call=call))
    Look.act = running.append
    save(lakes, LAKE, ("look", {}), {"op": "sly", "args": {}, "inputs": []}, write("sales.out"))
    before = lake_files(lakes)
    res = lakes.dispatch("pipeline.run", name="p")
    error = refused(res, "NOT_GRANTED")
    assert error.message.startswith("step `s3` (sly): ")
    assert res.report["failed"] == "s3" and lake_files(lakes) == before


@pytest.mark.parametrize(
    "more",
    [{"mode": "overwrite"}, {"table": "sales.orders"}, {"mode": "merge", "keys": ("id",)}],
)
def test_a_step_can_write_nothing_its_plan_did_not_name(lakes, more):
    running: list[Path] = []

    def call(args: NoArgs) -> Call:
        planned = {"table": "sales.out", "mode": "append"}
        return Call("dataset.write", {**planned, **(more if running else {})})

    register(Op("sly", OpKind.WRITE, NoArgs, call=call))
    Look.act = running.append
    save(lakes, LAKE, ("look", {}), ("sly", {}))
    before = lake_files(lakes)
    res = lakes.dispatch("pipeline.run", name="p")
    assert res.status == "failed" and res.report["failed"] == "s3"
    assert [w["step"] for w in res.report["writes"]] == ["s2"]  # look, which keeps nothing
    assert lake_files(lakes) == before


# -- what the document can't say ---------------------------------------------------------------


@pytest.mark.parametrize("expr", ["id > lookup(:v)", "id > lookup(note)", "id > lookup('a' + 'b')"])
def test_a_lookup_s_name_is_written_in_the_document(lakes, expr):
    """One made from a variable or a row would be a name no plan can show."""
    steps = (LAKE, ("filter", {"expr": expr}), write("sales.out"))
    document = chain(*steps, vars={"v": "least"})
    refused(lakes.dispatch("pipeline.save", document=document), "INVALID_PIPELINE")
    res = lakes.dispatch("pipeline.run", document=document, dry_run=True)
    refused(res, "INVALID_PIPELINE")


def test_a_runtime_that_is_not_there_refuses_the_run(lakes):
    """In another, the run would do elsewhere what its owner meant for the server of that name."""
    document = {**chain(LAKE, write("sales.out")), "runtime": "gpu"}
    ok(lakes.dispatch("pipeline.save", document=document))
    before = lake_files(lakes)
    for given in ({"name": "p"}, {"name": "p", "dry_run": True}):
        error = refused(lakes.dispatch("pipeline.run", **given), "RUNTIME_NOT_FOUND")
        assert "'gpu'" in error.message and "toft runtimes create gpu" in error.hint
    assert lake_files(lakes) == before


# -- explain, the plan and the run say one thing -----------------------------------------------


def explained(s: Any, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("runtimes.explain", operation="pipeline.run", params=params))


def called(s: Any, run_id: str) -> set[str]:
    """What a run called itself: its children, and not what those called in their turn."""
    children = ok(s.dispatch("runs.show", run_id=run_id))["children"]
    return {child["operation"] for child in children if child["operation"][0] != " "}


def test_explain_names_all_that_the_run_then_does_and_does_none_of_it(lakes):
    ok(lakes.dispatch("lookups.set", name="least", data=3))
    save(lakes, LAKE, ("filter", {"expr": "id >= lookup('least')"}), write("sales.big"))
    before = lake_files(lakes)
    report = explained(lakes, name="p")
    assert (
        lake_files(lakes) == before and ok(lakes.dispatch("pipeline.runs", name="p"))["runs"] == []
    )
    assert report["runs_in"] == "main" and report["profiles"] == []
    assert report["children"] == ["dataset.fetch_all", "dataset.write"]
    assert {"pipeline.load", "lookups.get"} <= set(report["reads"])
    assert report["writes"] == ["artifacts.ensure", "artifacts.link", "pipeline.record_run"]
    res = lakes.dispatch("pipeline.run", name="p")
    ok(res)
    named = {*report["children"], *report["reads"], *report["writes"]}
    done = called(lakes, res.run_id)
    assert {"dataset.fetch_all", "dataset.write", "artifacts.link"} <= done <= named


def test_explain_of_a_dry_run_names_no_write(lakes):
    save(lakes, LAKE, write("sales.big"))
    report = explained(lakes, name="p", dry_run=True)
    assert report["children"] == ["dataset.fetch_all", "dataset.write"]
    assert report["writes"] == []


def test_the_plan_names_each_call_with_every_param_it_has(s):
    """A child with one param more or less than its run would give is another call."""
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
    ok(s.dispatch("dataset.write", orders(6), table="sales.orders"))
    ok(s.dispatch("lookups.set", name="least", data=3))
    steps = (LAKE, ("filter", {"expr": "id >= lookup('least')"}), write("sales.big", "overwrite"))
    save(s, *steps)
    plan = plan_of(s, "pipeline.run", name="p")
    given = {c.operation: dict(c.params) for c in plan.children}
    read = {"table": "sales.orders", "to_parquet": "s1.parquet", "max_rows": None}
    assert read.items() <= given["dataset.fetch_all"].items()
    stored = {
        "table": "sales.big",
        "mode": "overwrite",
        "parquet": "s2.parquet",
        "classification": "internal",
        "level_from": "step `s1` (lake)",
        "allow_classification": None,
        "dry_run": False,
    }
    assert stored.items() <= given["dataset.write"].items()
    # its end is no write the run may make itself: the Dispatcher makes it
    writes = {grant.call.operation: dict(grant.call.params) for grant in plan.deferred}
    assert sorted(writes) == ["artifacts.ensure", "artifacts.link"]
    link = {"source": "sales.big", "type": "produced_by", "target": "run:R"}
    assert link.items() <= writes["artifacts.link"].items()


def test_what_the_plan_refuses_an_explain_refuses_in_the_same_words(lakes):
    save(lakes, LAKE, write("nolake.t"))
    told = refused(
        lakes.dispatch("runtimes.explain", operation="pipeline.run", params={"name": "p"}),
        "LAKE_NOT_FOUND",
    )
    assert told.message == refused(lakes.dispatch("pipeline.run", name="p"), told.code).message


@pytest.mark.parametrize("given", [{"rev": 1}, {"id": "01AB"}, {"seen": 1}])
def test_a_document_is_no_revision_of_a_saved_one(lakes, given):
    save(lakes, LAKE, write("sales.out"))
    res = lakes.dispatch("pipeline.run", document=chain(LAKE), dry_run=True, **given)
    assert f"`{next(iter(given))}` is of a saved pipeline" in refused(res, "INVALID_PARAMS").message


# -- where it may run --------------------------------------------------------------------------


def test_an_archived_tenant_refuses_a_run_and_a_dry_run(lakes):
    save(lakes, LAKE, write("sales.out"))
    before = lake_files(lakes)
    tenant_command("tenant.archive", name="t")
    with real_session() as s:
        for given in (
            {"name": "p"},
            {"name": "p", "dry_run": True},
            {"document": chain(LAKE), "dry_run": True},
        ):
            refused(s.dispatch("pipeline.run", **given), "TENANT_ARCHIVED")
        assert ok(s.dispatch("pipeline.show", name="p"))["name"] == "p"  # it is still to read
    assert lake_files(lakes) == before


def test_personal_s_pipelines_are_read_in_a_tenant_and_run_only_as_a_copy(s, personal):
    ok(personal.dispatch("storage.create", scope="work/mine", kind="lake"))
    ok(personal.dispatch("dataset.write", orders(6), table="mine.orders"))
    document = chain(("lake", {"table": "mine.orders"}), name="theirs")
    ok(personal.dispatch("pipeline.save", document=document))
    assert [p["name"] for p in ok(s.dispatch("pipeline.list"))["pipelines"]] == ["personal:theirs"]
    shown = ok(s.dispatch("pipeline.show", name="personal:theirs"))
    assert shown["steps"][0]["args"] == {"table": "mine.orders"}
    for dry_run in (False, True):
        res = s.dispatch("pipeline.run", name="personal:theirs", dry_run=dry_run)
        error = refused(res, "PERSONAL_NOT_COPIED")
        assert "Use here" in error.hint and "toft use personal:theirs" in error.hint
    refused(s.dispatch("pipeline.rename", name="personal:theirs", to="mine"), "PERSONAL_READ_ONLY")
    ok(personal.dispatch("pipeline.run", name="theirs"))  # at home it runs
    # and what the hint says works
    copied = s.dispatch("tenant.use_here", name="personal:theirs")
    assert copied.ok and [w.code for w in copied.warnings] == ["COPY_NAMES_MISSING"]  # its table
    assert ok(s.dispatch("pipeline.load", name="theirs"))["rev"] == 1
