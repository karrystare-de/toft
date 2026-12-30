"""Running a saved query: fetch_one, fetch_all and fetch_many go through db, with its rules,
its level and its rows, and nothing gets round them."""

from __future__ import annotations

import json
import signal

import pytest

from toft.api import Cursor
from toft.contracts import Status
from toft.dispatch import ended_run
from toft.runs.catalog import RunHistory
from toft.testing import add_profile

from .conftest import folder, ok, refused, save

EU = [{"id": 1, "amount": 10.5}, {"id": 3, "amount": 3.25}, {"id": 4, "amount": 8.0}]


def runs(s) -> list[tuple[str, str | None]]:
    """Every run: its operation and its parent's."""
    rows = ok(s.dispatch("runs.list", limit=200, all=True))["runs"]
    shown = [ok(s.dispatch("runs.show", run_id=r["run_id"])) for r in rows]
    by_id = {r["run_id"]: r["operation"] for r in shown}
    return [(r["operation"], by_id.get(r["parent_run_id"])) for r in shown]


# -- each verb -------------------------------------------------------------------------------


def test_fetch_one_and_fetch_all_give_db_s_rows(s, local):
    save(s)
    one = s.dispatch("query.fetch_one", name="orders", profile=local, binds={"region": "EU"})
    assert one.value.to_pylist() == EU[:1]
    all_ = s.dispatch("query.fetch_all", name="orders", profile=local, binds={"region": "EU"})
    assert all_.value.to_pylist() == EU
    report = ok(all_)
    assert (report["query"], report["rev"], report["engine"]) == ("orders", 1, "sqlite")
    assert (report["profile"], report["platform"], all_.metrics["rows"]) == ("local", "sqlite", 3)
    assert all_.artifacts == ()  # a read: it touches nothing
    assert ("db.fetch_all", "query.fetch_all") in runs(s)
    table = s.query.fetch_all(name="orders", profile=local, binds={"region": "US"})
    assert table.num_rows == 2


def test_an_older_revision_runs_when_it_is_asked_for(s, local):
    save(s, sql="SELECT 1 AS n")
    save(s, sql="SELECT 2 AS n")
    for rev, n in ((None, 2), (1, 1)):
        got = s.dispatch("query.fetch_one", name="orders", profile=local, rev=rev)
        assert got.value.to_pylist() == [{"n": n}] and got.report["rev"] == (rev or 2)
    refused(s.dispatch("query.fetch_one", name="orders", profile=local, rev=3), "QUERY_NOT_FOUND")


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
def test_a_name_that_is_another_query_s_now_is_refused_by_the_id_of_the_one_meant(s, local, verb):
    mine = save(s, sql="SELECT 1 AS n")["id"]
    ok(s.dispatch("query.rename", name="orders", to="older"))
    theirs = save(s, sql="SELECT 2 AS n")["id"]
    call = {"name": "orders", "profile": local, "rev": 1}
    for operation, given in (
        (f"query.{verb}", {**call, "id": mine}),
        ("runtimes.explain", {"operation": f"query.{verb}", "params": {**call, "id": mine}}),
    ):
        why = refused(s.dispatch(operation, **given), "QUERY_REPLACED")
        assert "nothing ran" in why.message and "toft query list" in why.hint
    assert not [op for op, _ in runs(s) if op.startswith("db.fetch")]
    done = s.dispatch(f"query.{verb}", **call, id=theirs)
    assert ok(done)["id"] == theirs


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
def test_the_revision_its_caller_saw_runs_and_is_no_part_of_the_call(s, local, verb):
    """As a query's page runs it: the text that it shows, also when another was saved since."""
    id_ = save(s, sql="SELECT 1 AS n FROM nothing")["id"]
    call = {"name": "orders", "profile": local}
    at_a_time = {"size": 200} if verb == "fetch_many" else {}  # nor is that
    failed = s.dispatch(f"query.{verb}", **call, **at_a_time, id=id_, seen=1)
    save(s, sql="SELECT 2 AS n")
    assert not failed.ok and not s.dispatch(f"query.{verb}", **call, id=id_, seen=1).ok
    well = s.dispatch(f"query.{verb}", **call)
    assert ok(well)["rev"] == 2
    said = ok(s.read("runs.failures", since="2020-01-01T00:00:00+00:00"))["failures"]
    # a cursor has a run of its own, which the query's one handed it to: both ran well since
    assert {one["operation"] for one in said} == {f"query.{verb}", well.operation}
    assert all(one["ran_well"] is not None for one in said)
    assert {o["ran_well"]["run_id"] for o in said if o["operation"] == well.operation} == {
        well.run_id
    }
    why = refused(s.dispatch(f"query.{verb}", **call, rev=1, seen=1), "INVALID_PARAMS")
    assert "`rev`" in why.message and "`seen`" in why.message


def test_a_fetch_made_again_never_runs_another_query_that_has_the_name_by_now(s, local):
    """As the page's Re-run: a run of the page says which query it was of."""
    mine = save(s, sql="SELECT 1 AS n")["id"]
    first = s.dispatch("query.fetch_all", name="orders", profile=local, id=mine, seen=1)
    save(s, sql="SELECT 2 AS n")
    assert s.dispatch("runs.rerun", run_id=first.run_id).value.to_pylist() == [{"n": 2}]
    ok(s.dispatch("query.rename", name="orders", to="older"))
    save(s, sql="SELECT 3 AS n")
    refused(s.dispatch("runs.rerun", run_id=first.run_id), "QUERY_REPLACED")


def test_fetch_all_stops_at_max_rows_and_says_what_to_do_with_a_saved_query(s, local):
    save(s)
    got = s.dispatch(
        "query.fetch_all", name="orders", profile=local, binds={"region": "EU"}, max_rows=2
    )
    assert got.status is Status.PARTIAL and got.value.num_rows == 2
    (warning,) = got.warnings
    assert warning.code == "TRUNCATED"
    assert "query.fetch_all stopped" in warning.message and "query.fetch_many" in warning.hint
    assert "db." not in warning.message + warning.hint


def test_fetch_many_gives_a_cursor_the_caller_steps_and_closes(s, local):
    save(s)
    call = {"name": "orders", "profile": local, "binds": {"region": "EU"}, "size": 1}
    res = s.dispatch("query.fetch_many", **call)
    assert res.value.to_pylist() == EU[:1]
    assert (res.report["query"], res.report["rev"]) == ("orders", 1)
    # the cursor is the db call's own run: db.fetch_many opened it at the top level
    assert (res.operation, res.report["cursor"]) == ("db.fetch_many", res.run_id)
    second = s.next_batch(res.run_id, 1)
    assert second.ok and second.value.to_pylist() == EU[1:2]
    assert s.close_cursor(res.run_id).ok
    refused(s.next_batch(res.run_id, 1), "CURSOR_NOT_FOUND")
    ran = runs(s)
    assert ("query.fetch_many", None) in ran and ("db.fetch_many", None) in ran


def test_two_queries_read_at_once_are_told_apart_in_the_history(s, local):
    """Their db runs have the same profile, and history keeps no SQL."""
    save(s)
    save(s, name="by-day")
    cursors = [
        s.dispatch("query.fetch_many", name=name, profile=local, binds={"region": "EU"}, size=1)
        for name in ("orders", "by-day")
    ]
    listed = ok(s.dispatch("runs.list", operation="db.fetch_many", wide=True))["runs"]
    assert {r["run_id"]: (r["about"], r["status"]) for r in listed} == {
        cursors[0].run_id: ("orders", "running"),
        cursors[1].run_id: ("by-day", "running"),
    }
    shown = ok(s.dispatch("runs.show", run_id=cursors[0].run_id))
    handing = ok(s.dispatch("runs.show", run_id=shown["handed_by"]))
    assert (handing["operation"], handing["handed_to"]) == ("query.fetch_many", cursors[0].run_id)
    for cur in cursors:
        assert s.close_cursor(cur.run_id).ok


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
def test_explain_says_what_the_db_call_beneath_would_need(s, local, verb):
    """The query itself runs in main, and a runtime is made all the same."""
    save(s)
    call = {"name": "orders", "profile": local, "binds": {"region": "EU-planted"}}
    res = s.dispatch("runtimes.explain", operation=f"query.{verb}", params=call)
    told = ok(res)
    assert (told["operation"], told["runs_in"]) == (f"query.{verb}", "main")
    assert told["calls"] == f"db.{verb}"
    assert told["profiles"] == ["local"] and "db" in " ".join(told["features"])
    assert f"runs db.{verb} in a runtime" in told["note"] and "uses no runtime" not in told["note"]
    assert "EU-planted" not in str(res) and "SELECT" not in str(res)
    assert not [op for op, _ in runs(s) if op.startswith("db.fetch")]
    # what the call would refuse is refused here too
    save(s, name="erp", sql="SELECT 1 FROM dual", engine="oracle")
    for change, code in (
        ({"name": "none"}, "QUERY_NOT_FOUND"),
        ({"name": "erp", "binds": {}}, "ENGINE_MISMATCH"),
        ({"binds": {}}, "BIND_MISMATCH"),
    ):
        res = s.dispatch("runtimes.explain", operation=f"query.{verb}", params=call | change)
        refused(res, code)


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
def test_a_run_db_refuses_is_a_failed_run_of_the_query(s, local, verb):
    save(s, sql="DELETE FROM orders")
    res = s.dispatch(f"query.{verb}", name="orders", profile=local)
    e = refused(res, "READ_ONLY_SQL")
    assert res.operation == f"query.{verb}"
    told = {r["operation"]: r for r in ok(s.dispatch("runs.list", all=True))["runs"]}
    assert told[f"query.{verb}"]["status"] == told[f"db.{verb}"]["status"] == "failed"
    assert f"(child run {told[f'db.{verb}']['run_id']})" in e.hint
    assert "db.fetch" not in e.message + e.hint


def test_an_error_of_db_s_names_the_operation_the_owner_ran(s, local):
    """fetch_all's own refusals say which verb to use instead."""
    save(s)
    call = {"name": "orders", "profile": local, "binds": {"region": "EU"}}
    e = refused(s.dispatch("query.fetch_all", **call, to="lk.eu", max_rows=2), "INVALID_PARAMS")
    assert "query.fetch_many" in e.hint and "db.fetch" not in e.message + e.hint


def test_a_notebook_reads_a_saved_query_s_cursor_in_batches(s, local):
    save(s)
    with s.query.fetch_many(name="orders", profile=local, binds={"region": "EU"}, size=2) as cur:
        assert isinstance(cur, Cursor)
        assert cur.to_arrow().to_pylist() == EU[:2]
        assert cur.fetch_all().to_pylist() == EU[2:] and cur.done
    assert cur.closed


def test_a_fetch_writes_every_row_to_a_lake_table(s, local):
    save(s)
    ok(s.dispatch("storage.create", scope="lake", kind="lake", alias="lk"))
    got = s.dispatch(
        "query.fetch_all", name="orders", profile=local, binds={"region": "EU"}, to="lk.eu",
        allow_classification="internal",
    )  # fmt: skip
    assert got.ok, got.errors
    assert got.report["written"]["rows"] == 3 and got.report["query"] == "orders"


def test_ctrl_c_once_its_rows_are_in_the_table_comes_too_late(s, local, monkeypatch, capsys):
    """A run that is `cancelled` would be made again, and an append has its rows twice then."""
    save(s)
    ok(s.dispatch("storage.create", scope="lake", kind="lake", alias="lk"))
    real = RunHistory.finished

    def finished(self, result, *args, **kwargs):
        real(self, result, *args, **kwargs)
        if result.operation == "db.fetch_all":
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(RunHistory, "finished", finished)
    with pytest.raises(KeyboardInterrupt) as stop:
        s.dispatch(
            "query.fetch_all", name="orders", profile=local, binds={"region": "EU"}, to="lk.eu",
            allow_classification="internal",
        )  # fmt: skip
    done = ended_run(stop.value, "query.fetch_all")
    assert done.ok and done.report["written"]["version"] == 0
    said = "query.fetch_all had ended (success) before it was stopped: version 0 of lk.eu stands"
    assert said in capsys.readouterr().err
    kept = ok(s.dispatch("runs.show", run_id=done.run_id))
    assert (kept["operation"], kept["status"]) == ("query.fetch_all", "success")


# -- refusals, before db is asked --------------------------------------------------------------


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
def test_binds_that_are_not_the_sql_s_are_refused_before_db_is_asked(s, local, verb):
    save(s)
    for binds, said in (({}, "`region`"), ({"region": "EU", "day": 1}, "`day`")):
        res = s.dispatch(f"query.{verb}", name="orders", profile=local, binds=binds)
        e = refused(res, "BIND_MISMATCH")
        assert said in e.message and "EU" not in e.message
    assert not [op for op, _ in runs(s) if op.startswith("db.fetch")]


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
def test_a_profile_on_another_platform_is_refused_before_db_is_asked(s, local, verb):
    save(s, sql="SELECT 1 FROM dual", engine="oracle")
    e = refused(s.dispatch(f"query.{verb}", name="orders", profile=local), "ENGINE_MISMATCH")
    assert "oracle" in e.message and "`local` is on sqlite" in e.message
    assert "toft vault list" in e.hint
    assert not [op for op, _ in runs(s) if op.startswith("db.fetch")]
    refused(s.dispatch(f"query.{verb}", name="orders", profile="none"), "PROFILE_NOT_FOUND")


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "SELECT 1; DELETE FROM orders",
        "SELECT 1 /* ; */; -- \nDROP TABLE orders",
        "/* SELECT */ UPDATE orders SET amount = 0",
        "WITH x AS (SELECT 1) DELETE FROM orders",
        "PRAGMA writable_schema = 1",
    ],
)
def test_saved_sql_that_is_no_query_is_refused_by_db(s, local, verb, sql):
    """A save keeps what the owner writes; db reads it as it reads SQL typed by hand."""
    save(s, sql=sql)
    refused(s.dispatch(f"query.{verb}", name="orders", profile=local), "READ_ONLY_SQL")
    save(s, name="count", sql="SELECT count(*) AS n, sum(amount) AS total FROM orders")
    got = s.dispatch("query.fetch_one", name="count", profile=local)
    assert got.value.to_pylist() == [{"n": 5, "total": 29.75}]


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
def test_a_file_changed_by_hand_never_reaches_the_database(s, local, verb):
    save(s, sql="SELECT 1 AS n")
    next(folder().rglob("1.sql")).write_text("SELECT 2 AS n", encoding="utf-8")
    refused(s.dispatch(f"query.{verb}", name="orders", profile=local), "QUERY_CORRUPT")


def test_the_profile_s_level_is_the_rows_level(s, app_db):
    add_profile(
        s, "secretdb", "sqlite", settings={"path": str(app_db)}, classification="restricted"
    )
    save(s)
    for verb in ("fetch_one", "fetch_all"):
        got = s.dispatch(f"query.{verb}", name="orders", profile="secretdb", binds={"region": "EU"})
        assert got.ok and got.classification == "restricted"


def test_what_db_refuses_of_its_own_params_reaches_the_caller(s, local):
    save(s, sql="SELECT 1")
    for verb, param in (("fetch_all", "max_rows"), ("fetch_many", "size")):
        res = s.dispatch(f"query.{verb}", name="orders", profile=local, **{param: 0})
        refused(res, "INVALID_PARAMS")


def test_history_says_which_query_and_revision_ran(s, local):
    save(s)
    res = s.dispatch("query.fetch_all", name="orders", profile=local, binds={"region": "EU"})
    run = ok(s.dispatch("runs.show", run_id=res.run_id))
    assert (run["result"]["report"]["query"], run["result"]["report"]["rev"]) == ("orders", 1)
    assert json.dumps(run["params"]["binds"]).count("EU") == 0
