"""The run index: one row for each real run, written from its start and ended once, whatever
ended it; and the link of each lake table to the run that wrote it, which stands when a later
step fails."""

from __future__ import annotations

import itertools
import json
import signal
import sys
import threading
import traceback
from pathlib import Path
from typing import Any

import pytest

from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.dispatch import Handler, ModuleSpec, Outcome
from toft.testing import ctrl_c, ctrl_c_at, finish_dead_sessions, inline_session
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.saved import SavedPipelines

from .conftest import ok, real_session, refused
from .operations import document
from .running import Look, Numbers, chain, ids, lake_files, orders, run
from .test_runner_failures import MARKER, nothing_left, run_and_be_killed, s_json, scope_folders

LAKE = ("lake", {"table": "sales.orders"})
BROKEN = ("raw", {"sql": "SELECT nope FROM {0}"})


def write(table: str) -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table})


def past(s: Any, name: str = "p") -> list[dict[str, Any]]:
    return ok(s.dispatch("pipeline.runs", name=name))["runs"]


def linked(s: Any, table: str) -> list[str]:
    """The runs a lake table is linked to as the one that wrote it."""
    report = ok(s.dispatch("artifacts.related", id=table))
    return [link["id"] for link in report["links"] if link["type"] == "produced_by"]


def held_by(s: Any, kept: dict[str, Any]) -> str:
    """The token of the session a run was in."""
    return ok(s.dispatch("runs.show", run_id=kept["run_id"]))["session_id"]


def test_a_run_is_kept_with_what_its_steps_did_and_wrote(lakes):
    res = run(lakes, LAKE, ("filter", {"expr": "id > 1"}), write("sales.a"))
    report = ok(res)
    (kept,) = past(lakes)
    assert (kept["run_id"], kept["rev"], kept["status"]) == (res.run_id, 1, "success")
    assert kept["started_at"] <= kept["finished_at"] and kept["error"] is None
    assert [(s["id"], s["op"], s["rows"]) for s in kept["steps"]] == [
        ("s1", "lake", 6),
        ("s2", "filter", 4),
        ("s3", "write", 4),
    ]
    assert kept["writes"] == report["writes"]
    (line,) = ok(lakes.dispatch("pipeline.list"))["pipelines"]
    last = {"last_run": res.run_id, "last_status": "success", "last_started": kept["started_at"]}
    assert last.items() <= line.items()


def test_a_run_that_fails_at_its_first_step_is_kept(lakes):
    res = run(lakes, ("numbers", {"n": 30, "fault": "expected"}), write("sales.a"))
    refused(res, "SOURCE_BROKE")
    (kept,) = past(lakes)
    assert (kept["run_id"], kept["status"], kept["writes"]) == (res.run_id, "failed", [])
    (step,) = kept["steps"]
    assert step["id"] == "s1" and step["error"] == {"code": "SOURCE_BROKE"}
    assert kept["error"]["code"] == "SOURCE_BROKE" and kept["error"]["hint"]
    assert "it broke" in kept["error"]["message"]


def test_a_secret_that_a_step_s_error_quotes_is_kept_nowhere(lakes, monkeypatch):
    """The Dispatcher takes it out of the run's error, and knows nothing of a step's own."""

    def broken(self: Any, params: Any, context: Any) -> Any:
        context.mark_secret("hunter2-PASS")
        raise HandlerError(ErrorCategory.EXTERNAL, "SOURCE_BROKE", "no login: hunter2-PASS", "Ask.")

    monkeypatch.setattr(Numbers, "batches", broken)
    refused(run(lakes, ("numbers", {"n": 3}), write("sales.a")), "SOURCE_BROKE")
    (kept,) = past(lakes)
    assert "no login" in kept["error"]["message"] and "hunter2" not in json.dumps(kept)


def test_a_run_its_plan_refused_is_kept_too(lakes):
    """Its owner sees why nothing came last night, as for a run that began."""
    res = run(lakes, LAKE, write("nolake.t"))
    refused(res, "LAKE_NOT_FOUND")
    (kept,) = past(lakes)
    assert (kept["run_id"], kept["status"], kept["steps"]) == (res.run_id, "failed", [])
    assert kept["error"]["code"] == "LAKE_NOT_FOUND" and kept["finished_at"]


def test_a_call_that_names_no_run_of_the_pipeline_s_is_none(lakes):
    """A mistyped name, revision or variable is no run of it."""
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, vars={"v": 1})))
    for given in ({"name": "q"}, {"name": "p", "rev": 9}, {"name": "p", "vars": {"w": 1}}):
        assert lakes.dispatch("pipeline.run", **given).status == "failed"
    assert past(lakes) == []


def test_a_dry_run_is_not_kept_and_links_nothing(lakes):
    ok(run(lakes, LAKE, write("sales.a")))
    before = past(lakes), linked(lakes, "sales.a")
    ok(lakes.dispatch("pipeline.run", name="p", dry_run=True))
    ok(run(lakes, LAKE, write("sales.a"), dry_run=True))
    assert (past(lakes), linked(lakes, "sales.a")) == before


def test_a_run_that_is_stopped_is_kept_once_as_cancelled(lakes):
    forever = "SELECT i FROM range(100000000000) t(i) WHERE i % 1000003 = 7"
    steps = (LAKE, write("sales.a"), ("raw", {"sql": forever}))
    ok(lakes.dispatch("pipeline.save", document=chain(*steps)))

    def running() -> bool:
        return any("s3" in p.name for folder in scope_folders() for p in folder.iterdir())

    with ctrl_c(running):
        lakes.dispatch("pipeline.run", name="p")
    (kept,) = past(lakes)
    assert kept["status"] == "cancelled" and kept["finished_at"]
    assert [step["id"] for step in kept["steps"]] == ["s1", "s2"]
    assert linked(lakes, "sales.a") == [f"run:{kept['run_id']}"]


# a value in the rows, and in a rule's name, bound and SQL
TOLD = {"type": "accepted_values", "column": "note", "values": [f"{MARKER}-b"], "name": MARKER}
SLOW = {
    "type": "sql",
    "sql": f"SELECT i, '{MARKER}' AS m FROM range(100000000000) t(i) WHERE i % 1000003 = 7",
}


def checked_between_two_writes(s: Any, *rules: Any) -> Any:
    s.dispatch(
        "dataset.write", orders(3, note=MARKER), table="sales.orders", mode="overwrite"
    ).raise_for_error()
    return run(s, LAKE, write("sales.a"), ("check", {"rules": [*rules]}), write("sales.b"))


def the_first_write_alone(s: Any) -> dict[str, Any]:
    """The run in the index: it has the first write, and neither it nor run history has a value."""
    (kept,) = past(s)
    assert kept["writes"] == [{"step": "s2", "table": "sales.a", "version": 0, "rows": 3}]
    assert [(step["id"], step["error"]) for step in kept["steps"][:2]] == [
        ("s1", None),
        ("s2", None),
    ]
    assert ids(s, "sales.a") == [0, 1, 2] and linked(s, "sales.a") == [f"run:{kept['run_id']}"]
    refused(s.dispatch("dataset.show", table="sales.b"), "TABLE_NOT_FOUND")
    assert MARKER not in json.dumps(kept) + s_json(s, kept["run_id"]) and nothing_left(s)
    return kept


def said_of_its_writes(s: Any, run_id: str) -> list[str]:
    """What run history says that a stopped run left in lake tables."""
    kept = ok(s.dispatch("runs.show", run_id=run_id))["result"].get("warnings", ())
    assert {one["code"] for one in kept} <= {"COMMITTED_BEFORE_STOP"}
    return [one["message"].split(" was ")[0] for one in kept]


def test_a_run_stopped_as_it_checks_rows_is_kept_with_what_it_wrote(lakes, capsys):
    def testing_a_rule() -> bool:
        here = sys._current_frames()[threading.main_thread().ident or 0]
        running = {frame.f_code.co_name for frame, _ in traceback.walk_stack(here)}
        return {"_check", "evaluate", "_run"} <= running

    with ctrl_c(testing_a_rule) as stopped:
        checked_between_two_writes(lakes, SLOW, TOLD)
    assert stopped.after < 15  # seconds, on a loaded machine
    kept = the_first_write_alone(lakes)
    assert kept["status"] == "cancelled" and kept["finished_at"] and len(kept["steps"]) == 2
    shown = ok(lakes.dispatch("runs.show", run_id=kept["run_id"]))
    assert shown["status"] == "cancelled"
    assert said_of_its_writes(lakes, kept["run_id"]) == ["version 0 of sales.a"]
    assert capsys.readouterr().err.count("COMMITTED_BEFORE_STOP: version 0 of sales.a") == 1


def test_a_run_that_a_check_fails_is_kept_with_what_it_wrote(lakes):
    res = checked_between_two_writes(lakes, {**TOLD, "level": "warn"}, TOLD)
    refused(res, "CHECK_FAILED")
    assert [warning.code for warning in res.warnings] == ["CHECK_WARNING"]
    assert MARKER in json.dumps(res.to_dict()["report"]["verdicts"])  # here, and nowhere else
    kept = the_first_write_alone(lakes)
    assert (kept["status"], kept["error"]["code"]) == ("failed", "CHECK_FAILED")
    checked = kept["steps"][2]
    assert (checked["id"], checked["error"]) == ("s3", {"code": "CHECK_FAILED"})
    found = {"type": "accepted_values", "violations": 3}
    assert checked["findings"] == [
        {"rule": 1, "level": "warn", **found},
        {"rule": 2, "level": "error", **found},
    ]


# once the table has its new version: as the write lets the table go, as its own run is recorded,
# as the index is told of the step, and as the table is linked to the run
AFTER_ITS_COMMIT = ("writing", "finished", "run_went_on", "_link")


@pytest.mark.parametrize("within", AFTER_ITS_COMMIT)
@pytest.mark.parametrize("more", [(), (LAKE,)], ids=["its last step", "a step to come"])
def test_a_write_committed_as_ctrl_c_arrives_is_the_run_s_and_linked_to_it(lakes, within, more):
    """A run with nothing left to do ends as it would have, and one with a step to come stops."""
    ok(run(lakes, LAKE, write("sales.a"), *more))
    log = Path("a", "_delta_log", f"{0:020}.json")
    (first,) = [f for f in map(Path, lake_files(lakes)) if f.match(str(log))]
    second, once = first.with_name(f"{1:020}.json"), itertools.count()

    def committed() -> bool:
        if not second.exists():
            return False
        running = {frame.f_code.co_name for frame, _ in traceback.walk_stack(sys._getframe())}
        return within in running and next(once) == 0

    with ctrl_c_at(committed) as got:
        lakes.dispatch("pipeline.run", name="p")
    assert got.pressed and got.stopped
    newest, _ = past(lakes)
    assert newest["status"] == ("cancelled" if more else "success") and newest["finished_at"]
    assert newest["writes"] == [{"step": "s2", "table": "sales.a", "version": 1, "rows": 6}]
    assert [(step["id"], step["error"]) for step in newest["steps"]][:2] == [
        ("s1", None),
        ("s2", None),
    ]
    assert f"run:{newest['run_id']}" in linked(lakes, "sales.a")
    assert said_of_its_writes(lakes, newest["run_id"]) == (["version 1 of sales.a"] if more else [])
    assert nothing_left(lakes)


def test_ctrl_c_after_the_step_that_failed_leaves_the_run_failed(lakes):
    """It has ended by then, and its error says why, and what it had written."""
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"), BROKEN, LAKE)))
    with ctrl_c_at(lambda: sys._getframe(1).f_locals["code"].co_name == "discard_temp") as got:
        lakes.dispatch("pipeline.run", name="p")
    assert got.pressed and got.stopped
    (kept,) = past(lakes)
    assert (kept["status"], kept["error"]["code"]) == ("failed", "SQL_ERROR")


def test_each_table_is_linked_once_to_the_run_that_wrote_it_and_stays_so_when_it_fails(lakes):
    res = run(lakes, LAKE, write("sales.a"), write("sales.a"), write("sales.b"), BROKEN)
    refused(res, "SQL_ERROR")
    assert linked(lakes, "sales.a") == linked(lakes, "sales.b") == [f"run:{res.run_id}"]
    (kept,) = past(lakes)
    assert [w["table"] for w in kept["writes"]] == ["sales.a", "sales.a", "sales.b"]
    again = run(lakes, LAKE, write("sales.a"))
    ok(again)
    assert set(linked(lakes, "sales.a")) == {f"run:{res.run_id}", f"run:{again.run_id}"}


def test_a_run_that_is_going_shows_what_it_did_so_far(lakes):
    seen: list[dict[str, Any]] = []

    def look(folder: Path) -> None:
        with real_session() as other:
            seen.extend(past(other))
            (line,) = ok(other.dispatch("pipeline.list"))["pipelines"]
            seen.append(line)

    Look.act = look
    ok(run(lakes, LAKE, write("sales.a"), ("look", {})))
    going, line = seen
    assert going["status"] == line["last_status"] == "running" and going["finished_at"] is None
    assert [step["id"] for step in going["steps"]] == ["s1", "s2"]
    assert past(lakes)[0]["status"] == "success"


def test_a_run_whose_process_is_killed_is_ended_once_as_its_session_is_finished(lakes):
    run_and_be_killed(chain(LAKE, write("sales.a"), ("look", {}), write("sales.b")))
    # nobody takes it for one that is running, though nothing has ended it yet
    (kept,) = past(lakes)
    assert (kept["status"], kept["finished_at"]) == ("interrupted", None)
    assert ok(lakes.dispatch("pipeline.list"))["pipelines"][0]["last_status"] == "interrupted"
    assert [w["table"] for w in kept["writes"]] == ["sales.a"]
    assert linked(lakes, "sales.a") == [f"run:{kept['run_id']}"]
    with real_session() as s:
        assert finish_dead_sessions(s) == []
        (ended,) = past(s)
        assert ended == {**kept, "finished_at": ended["finished_at"]} and ended["finished_at"]
        refused(s.dispatch("sessions.finish", token=held_by(s, kept)), "SESSION_NOT_OPEN")
    assert past(lakes) == [ended]  # nothing ends it again


def test_one_killed_as_it_is_planned_is_a_run_too(lakes):
    """Its plan asks about each table, which takes its time. The list must not go on showing the
    success before it."""
    before = run(lakes, ("numbers", {"n": 3}), write("sales.a"))
    ok(before)
    run_and_be_killed(chain(("numbers", {"n": 3}), write("sales.a")), "plan")
    newest, first = past(lakes)
    assert first["run_id"] == before.run_id != newest["run_id"]
    assert (newest["status"], newest["steps"], newest["finished_at"]) == ("interrupted", [], None)
    assert ok(lakes.dispatch("pipeline.list"))["pipelines"][0]["last_status"] == "interrupted"
    with real_session() as s:
        assert finish_dead_sessions(s) == []
        assert past(s)[0]["status"] == "interrupted" and past(s)[0]["finished_at"]


@pytest.mark.parametrize("at", ["artifacts.ensure", "_went_on", "_link"])
def test_what_one_wrote_right_before_it_was_killed_is_the_run_s_and_linked_to_it(lakes, at):
    ok(run(lakes, LAKE, write("sales.a")))
    run_and_be_killed(chain(LAKE, write("sales.b"), write("sales.a")), at)
    with real_session() as s:
        assert finish_dead_sessions(s) == []
        (kept, _) = past(s)
        # the table's own history names the run's write, whatever the index knows
        (version,) = ok(s.dispatch("dataset.history", table="sales.b"))["versions"]
        (maker,) = ok(s.dispatch("runs.makers", runs=[version["run_id"]]))["runs"]
        assert maker["parent_operation"] == "pipeline.run"
        (found,) = ok(s.dispatch("artifacts.find", name="sales.b"))["artifacts"]
        assert linked(s, found["id"]) == [f"run:{kept['run_id']}"]
        assert kept["writes"] == [{"step": "s2", "table": "sales.b", "version": 0, "rows": 6}]
        assert len(linked(s, "sales.a")) == 1  # of the run before
        assert (kept["status"], bool(kept["finished_at"])) == ("interrupted", True)


def test_a_table_that_was_there_names_the_killed_run_s_write_too(lakes):
    ok(run(lakes, LAKE, write("sales.a")))
    run_and_be_killed(chain(LAKE, write("sales.a")), "written")
    with real_session() as s:
        assert finish_dead_sessions(s) == []
        kept, first = past(s)
        assert [one["version"] for one in kept["writes"]] == [1]
        assert set(linked(s, "sales.a")) == {f"run:{one['run_id']}" for one in (kept, first)}
        (table,) = ok(s.dispatch("artifacts.find", name="sales.a"))["artifacts"]
        # for what asks run history when a table was written: the write's own run was killed
        later = [
            one["operation"].strip() for one in ok(s.dispatch("runs.recent", limit=500))["runs"]
            if one["run_id"] > kept["run_id"] and table["id"] in one["artifacts"]
        ]  # fmt: skip
        assert "dataset.register" in later


def test_one_killed_before_it_wrote_is_told_to_have_written_nothing(lakes):
    ok(run(lakes, LAKE, write("sales.a")))
    run_and_be_killed(chain(LAKE, write("sales.a")), "dataset.contract_rules")
    with real_session() as s:
        assert finish_dead_sessions(s) == []
        kept, first = past(s)
        begun = ok(s.dispatch("runs.show", run_id=kept["run_id"]))["children"]
        assert "dataset.write" in [one["operation"].strip() for one in begun]
        assert (kept["writes"], kept["status"]) == ([], "interrupted")
        assert linked(s, "sales.a") == [f"run:{first['run_id']}"]


def test_one_that_had_ended_is_not_ended_again(lakes):
    """Its process was killed as run history was told, so that has it `interrupted`."""
    run_and_be_killed(chain(LAKE, write("sales.a")), "end")
    (kept,) = past(lakes)
    assert kept["status"] == "success" and kept["finished_at"]
    with real_session() as s:
        assert finish_dead_sessions(s) == []
        shown = ok(s.dispatch("runs.show", run_id=kept["run_id"]))
        assert shown["status"] == "interrupted" and past(s) == [kept]


def test_only_the_run_itself_and_run_history_write_the_index(s, tmp_path):
    ok(s.dispatch("pipeline.save", document=document("p")))
    of = ok(s.dispatch("pipeline.show", name="p"))["id"]

    class Meddles(Handler):
        """Another module, which would say how a run went."""

        name, module, safety_tier = "other.meddles", "other", "S1"

        def on_handle(self, request: Any) -> Outcome:
            told = {"run": new_id(), "status": "success", "pipeline": of, "rev": 1}
            res = self.context.dispatch("pipeline.record_run", check=False, **told)
            return Outcome(report={"code": res.errors[0].code if res.errors else None})

    with inline_session(modules=(ModuleSpec("other", ModuleConfig, (Meddles,)),)) as other:
        assert ok(other.dispatch("other.meddles"))["code"] == "NOT_FOR_CALLER"
    assert past(s) == []


def test_one_killed_before_its_pipeline_was_known_is_said_and_is_in_history_alone(lakes):
    """Nothing knew which pipeline it was: what finishes its session says so."""
    run_and_be_killed(chain(LAKE, write("sales.a")), "load")
    with real_session() as s:
        (warning,) = finish_dead_sessions(s)
        (left,) = [
            r["run_id"]
            for r in ok(s.dispatch("runs.list", operation="pipeline.run"))["runs"]
            if r["status"] == "interrupted"
        ]
        assert warning.code == "RUN_NOT_INDEXED" and left in warning.message
        assert f"toft runs show {left}" in warning.hint
        assert past(s) == []


def test_a_dry_run_that_is_killed_is_no_run_and_nothing_is_said_of_it(lakes):
    run_and_be_killed(chain(LAKE, ("look", {})), "look", "dry")
    with real_session() as s:
        assert finish_dead_sessions(s) == [] and past(s) == []


@pytest.mark.parametrize("as_it", ["is planned", "is loaded"])
def test_one_stopped_before_its_first_step_is_kept(lakes, monkeypatch, as_it):
    """Ctrl-C waits while its document is loaded, which tells which pipeline it is."""
    load = SavedPipelines.load

    def stopped(*args: Any, **kwargs: Any) -> Any:
        signal.raise_signal(signal.SIGINT)
        return load(*args, **kwargs) if as_it == "is loaded" else None

    ok(lakes.dispatch("pipeline.save", document=chain(("numbers", {"n": 3}), write("sales.a"))))
    if as_it == "is loaded":
        monkeypatch.setattr(SavedPipelines, "load", stopped)
    else:
        monkeypatch.setattr(Numbers, "planned_classification", stopped)
    with pytest.raises(KeyboardInterrupt):
        lakes.dispatch("pipeline.run", name="p")
    (kept,) = past(lakes)
    assert (kept["status"], kept["steps"]) == ("cancelled", []) and kept["finished_at"]


def test_two_runs_of_one_pipeline_at_once_are_two(lakes):
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"))))
    ready, results = threading.Barrier(2), []

    def one() -> None:
        with real_session() as s:
            ready.wait(60)
            results.append(s.dispatch("pipeline.run", name="p"))

    threads = [threading.Thread(target=one) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(120)
    kept = past(lakes)
    assert {r["run_id"] for r in kept} == {res.run_id for res in results} and len(kept) == 2
    by_id = {res.run_id: res.status for res in results}
    assert all(r["status"] == by_id[r["run_id"]] and r["finished_at"] for r in kept)
    assert "success" in by_id.values()
    wrote = {f"run:{res.run_id}" for res in results if res.report["writes"]}
    assert set(linked(lakes, "sales.a")) == wrote


def test_only_toft_ends_a_run(lakes):
    """Anyone's call of it could say that a failed run went well."""
    res = run(lakes, LAKE, ("half", {"fails": True}))
    (kept,) = past(lakes)
    assert kept["status"] == res.status
    for given in ({"run": res.run_id}, {"run": "x", "pipeline": res.report["id"], "rev": 1}):
        told = lakes.dispatch("pipeline.record_run", status="success", **given)
        assert told.status == "failed" and told.errors[0].hint
    assert past(lakes) == [kept]


def test_an_index_that_can_t_be_written_is_a_warning_and_stops_no_step(lakes, monkeypatch):
    def full(*args: Any, **kwargs: Any) -> None:
        raise HandlerError(ErrorCategory.EXTERNAL, "CATALOG_BUSY", "it is in use", "Wait.")

    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"))))
    with monkeypatch.context() as patched:
        patched.setattr(PipelineCatalog, "run_went_on", full)
        res = lakes.dispatch("pipeline.run", name="p")
    assert res.status == "success"
    assert [w.code for w in res.warnings] == ["STEPS_NOT_KEPT"]  # once, not once a step
    (kept,) = past(lakes)
    assert (kept["status"], kept["steps"]) == ("success", [])


def test_a_start_that_can_t_be_written_is_a_warning_and_the_run_is_kept_all_the_same(
    lakes, monkeypatch
):
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"))))
    real, tries = PipelineCatalog.start_run, itertools.count()

    def busy(self: Any, *given: Any) -> None:
        if next(tries) == 0:
            raise HandlerError(ErrorCategory.EXTERNAL, "CATALOG_BUSY", "it is in use", "Wait.")
        real(self, *given)

    monkeypatch.setattr(PipelineCatalog, "start_run", busy)
    res = lakes.dispatch("pipeline.run", name="p")
    assert res.status == "success" and [w.code for w in res.warnings] == ["START_NOT_RECORDED"]
    assert ids(lakes, "sales.a") == list(range(6))
    (kept,) = past(lakes)
    assert (kept["run_id"], kept["status"]) == (res.run_id, "success")
    assert [step["id"] for step in kept["steps"]] == ["s1", "s2"]


def test_a_run_from_before_the_index_held_steps_is_still_shown(s, tmp_path):
    """The catalog of ticket 82, whose runs had no steps, as this toft opens it."""
    from toft_pipeline import catalog as module

    kept = ok(s.dispatch("pipeline.save", document=chain(("lake", {"table": "a.b"}))))
    path = module.PipelineCatalog.for_tenant(s.context).path
    assert path.is_file()
    with module.PipelineCatalog.for_tenant(s.context) as catalog:
        catalog.start_run("01OLD", kept["id"], 1)
        catalog.end_run("01OLD", "success")
        catalog.execute("ALTER TABLE runs DROP COLUMN steps")
        catalog.execute("ALTER TABLE runs DROP COLUMN writes")
        catalog.execute("ALTER TABLE runs DROP COLUMN error")
        catalog.execute("PRAGMA user_version = 1")
    (old,) = past(s)
    assert (old["run_id"], old["status"]) == ("01OLD", "success")
    assert (old["steps"], old["writes"], old["error"]) == ([], [], None)


@pytest.mark.parametrize("limit", [0, -1])
def test_a_list_of_runs_is_capped(lakes, limit):
    for _ in range(3):
        ok(run(lakes, LAKE))
    assert lake_files(lakes)
    newest = [r["run_id"] for r in past(lakes)]
    assert len(newest) == 3 and newest == sorted(newest, reverse=True)
    two = ok(lakes.dispatch("pipeline.runs", name="p", limit=2))["runs"]
    assert [r["run_id"] for r in two] == newest[:2]
    assert lakes.dispatch("pipeline.runs", name="p", limit=limit).status == "failed"
