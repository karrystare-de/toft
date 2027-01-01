"""Whether what a pipeline read is still the newest: the version that each run keeps, and what a
list says of a pipeline by it. The worst it could say is that nothing is newer when something is,
or when nobody can know."""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.core.ages import stamp
from toft.testing import http_answer
from toft_pipeline.document import digest
from toft_pipeline.inputs import Inputs, InputState, NewerTable, in_words
from toft_pipeline.touches import Source, SourceKind

from .conftest import ok, real_session, refused
from .running import Look, NoArgs, chain, orders, run, version_id
from .test_overview import overview, personals  # noqa: F401
from .test_run_index import MARKER, past
from .test_saved import catalog_file, edit

LAKE = ("lake", {"table": "sales.orders"})


def write(table: str = "sales.a", **args: Any) -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table, **args})


def put(s: Any, table: str = "sales.orders", n: int = 3, **more: Any) -> Any:
    return ok(s.dispatch("dataset.write", orders(n), table=table, **more))


def of(s: Any, name: str = "p") -> dict[str, Any]:
    """What a page is told of a pipeline's inputs; the list says the same in a line."""
    told = overview(s)[name]["inputs"]
    assert (told["state"] == "newer") == words(s, name).startswith("Inputs newer: ")
    return told


def words(s: Any, name: str = "p") -> str:
    lines = {line["name"]: line for line in ok(s.read("pipeline.list"))["pipelines"]}
    assert lines[name]["inputs_detail"] == overview(s)[name]["inputs"]  # for a program, all of it
    return lines[name]["inputs"]


def newer(s: Any, name: str = "p") -> list[str]:
    told = of(s, name)
    assert (told["state"] == "newer") == bool(told["newer"])
    return [one["table"] for one in told["newer"]]


def not_known(s: Any, name: str = "p") -> list[tuple[str, str]]:
    return [(one["kind"], one["name"]) for one in of(s, name)["not_known"]]


def kept_no_version() -> None:
    """The runs so far, as a toft before this one kept them."""
    with closing(sqlite3.connect(catalog_file())) as db, db:
        for run_id, text in db.execute("SELECT run_id, steps FROM runs").fetchall():
            steps = json.loads(text)
            for line in steps:
                line.pop("read")
            db.execute("UPDATE runs SET steps = ? WHERE run_id = ?", (json.dumps(steps), run_id))


def table_folder(s: Any, table: str = "orders", scope: str = "work/sales") -> Path:
    return Path(ok(s.dispatch("storage.path", scope=scope))["path"]) / table


# -- what a run keeps ---------------------------------------------------------------------------


def test_a_run_keeps_which_version_each_step_read(lakes):
    first = version_id(lakes, "sales.orders")
    put(lakes)
    cut = {"id": "cut", "op": "slice", "args": {"name": "ids", "from_": "sales.orders@0"}}
    cut["args"]["columns"] = ["id"]
    report = ok(run(lakes, {**cut, "inputs": []}, LAKE, write("sales.a")))
    (kept,) = past(lakes)
    assert [line["read"] for line in kept["steps"]] == [
        {"table": "sales.orders", "version": 0, "version_id": first},
        {"table": "sales.orders", "version": 1, "version_id": version_id(lakes, "sales.orders")},
        None,
    ]
    assert [line["read"] for line in report["steps"]] == [line["read"] for line in kept["steps"]]


def test_a_step_that_read_nothing_says_so(lakes):
    refused(run(lakes, ("lake", {"table": "sales.gone"}), write("sales.a")), "TABLE_NOT_FOUND")
    ok(run(lakes, ("numbers", {"n": 3}), write("sales.a")))
    ran, failed = past(lakes)
    assert failed["steps"] == [] and [line["read"] for line in ran["steps"]] == [None, None]


# -- one lake table -------------------------------------------------------------------------------


def test_nothing_is_newer_right_after_a_run_and_something_once_it_is_written(lakes):
    ok(run(lakes, LAKE, write()))
    (kept,) = past(lakes)
    assert of(lakes) == {
        "state": "none_newer",
        "last_good_at": kept["started_at"],
        "last_good_rev": 1,
        "newer": [],
        "not_known": [],
        "after": [],
    }
    assert words(lakes) == "No input is newer"
    put(lakes)
    (when,) = ok(lakes.read("dataset.newest", tables=["sales.orders"]))["tables"]
    told = of(lakes)
    assert (told["state"], told["last_good_at"]) == ("newer", kept["started_at"])
    assert told["newer"] == [{"table": "sales.orders", "at": when["at"]}]
    clock = datetime.fromisoformat(when["at"]).astimezone().strftime("%H:%M")
    assert words(lakes) == f"Inputs newer: sales.orders, today {clock}"
    ok(lakes.dispatch("pipeline.run", name="p"))
    assert (of(lakes)["state"], newer(lakes)) == ("none_newer", [])


def test_a_version_that_says_an_earlier_time_than_the_run_is_newer_all_the_same(lakes, monkeypatch):
    """Another computer wrote it, or the clock was put back."""
    ok(run(lakes, LAKE, write()))
    put(lakes)
    log = table_folder(lakes) / "_delta_log" / f"{1:020}.json"
    lines = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    for line in lines:
        if "commitInfo" in line:
            line["commitInfo"]["timestamp"] = 1_000
    log.write_text("\n".join(map(json.dumps, lines)), "utf-8")
    assert of(lakes)["newer"] == [{"table": "sales.orders", "at": "1970-01-01T00:00:01+00:00"}]


def test_a_table_that_was_made_anew_is_newer_though_its_version_has_the_same_number(lakes):
    ok(run(lakes, LAKE, write()))
    ok(lakes.dispatch("dataset.drop", table="sales.orders"))
    assert (newer(lakes), not_known(lakes)) == ([], [("table", "sales.orders")])
    assert words(lakes) == "Not known: table sales.orders, which can't be read"
    put(lakes, n=6)
    assert newer(lakes) == ["sales.orders"]


def test_a_table_put_back_to_an_earlier_version_is_newer(lakes):
    """Its folder was copied before the run's version was written, and put back after the run."""
    folder = table_folder(lakes)
    shutil.copytree(folder, folder.with_name("before"))
    put(lakes)
    ok(run(lakes, LAKE, write()))
    assert newer(lakes) == []
    shutil.rmtree(folder)
    folder.with_name("before").rename(folder)
    assert newer(lakes) == ["sales.orders"]


def test_a_table_that_is_damaged_is_not_known_and_hides_no_other(lakes):
    put(lakes, "sales.people")
    ok(run(lakes, LAKE, ("lake", {"table": "sales.people"}), write()))
    (table_folder(lakes) / "_delta_log" / f"{0:020}.json").write_text("{", "utf-8")
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("table", "sales.orders")])
    put(lakes, "sales.people")
    assert (newer(lakes), not_known(lakes)) == (["sales.people"], [("table", "sales.orders")])


def test_when_no_table_can_be_asked_about_the_list_is_there_all_the_same(lakes, monkeypatch):
    ok(run(lakes, LAKE, write()))

    def broken(*_: Any) -> Any:
        raise RuntimeError(MARKER)

    with monkeypatch.context() as patch:
        patch.setattr("toft_dataset.facts.Newest.on_handle", broken)
        assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("table", "sales.orders")])


def test_a_pinned_version_stays_the_newest_that_is_asked_for(lakes):
    ok(run(lakes, ("lake", {"table": "sales.orders@0"}), write()))
    put(lakes)
    assert of(lakes)["state"] == "none_newer"
    ok(lakes.dispatch("dataset.drop", table="sales.orders"))
    put(lakes, n=6)
    assert newer(lakes) == ["sales.orders"]  # version 0 of another table


# -- a table the pipeline writes itself -----------------------------------------------------------


def test_what_a_run_wrote_itself_is_not_newer_than_it(lakes):
    ok(run(lakes, LAKE, ("limit", {"n": 1}), write("sales.orders"), write("sales.orders")))
    assert of(lakes)["state"] == "none_newer"
    put(lakes)
    assert newer(lakes) == ["sales.orders"]


def test_what_another_wrote_between_a_run_s_read_and_its_own_write_is_newer(lakes):
    ok(run(lakes, LAKE, ("limit", {"n": 1}), write("sales.orders")))
    put(lakes)  # version 2
    put(lakes)  # and 3
    wrote = [{"step": "s3", "table": "sales.orders", "version": 3, "rows": 1}]
    later = stamp(datetime.now(UTC) + timedelta(minutes=1))
    edit("UPDATE runs SET writes = ?, finished_at = ?", json.dumps(wrote), later)
    (then,) = ok(lakes.read("dataset.newest", tables=["sales.orders@2"]))["tables"]
    assert of(lakes)["newer"] == [{"table": "sales.orders", "at": then["at"]}]


def test_what_another_wrote_is_newer_though_its_log_entry_is_gone(lakes):
    ok(run(lakes, LAKE, ("limit", {"n": 1}), write("sales.orders")))
    put(lakes)  # version 2
    put(lakes)  # and 3
    wrote = [{"step": "s3", "table": "sales.orders", "version": 3, "rows": 1}]
    later = stamp(datetime.now(UTC) + timedelta(minutes=1))
    edit("UPDATE runs SET writes = ?, finished_at = ?", json.dumps(wrote), later)
    (table_folder(lakes) / "_delta_log" / f"{2:020}.json").unlink()
    assert of(lakes)["newer"] == [{"table": "sales.orders", "at": None}]
    assert words(lakes) == "Inputs newer: sales.orders, at a time not known"


def test_an_own_write_of_a_run_that_says_no_end_is_not_known(lakes):
    ok(run(lakes, LAKE, ("limit", {"n": 1}), write("sales.orders")))
    edit("UPDATE runs SET finished_at = NULL")
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("not_kept", "sales.orders")])


def test_a_failed_run_s_own_write_is_newer_than_the_last_good_run(lakes):
    """It wrote a part, so its table is not as a good run leaves it."""
    steps = (LAKE, ("limit", {"n": 1}), write("sales.orders"))
    ok(run(lakes, *steps))
    ok(lakes.dispatch("pipeline.run", name="p"))
    edit("UPDATE runs SET status = 'failed' WHERE run_id = ?", past(lakes)[0]["run_id"])
    assert newer(lakes) == ["sales.orders"]


def test_a_table_made_anew_with_as_many_versions_as_the_run_wrote_is_newer(lakes):
    ok(run(lakes, LAKE, ("limit", {"n": 1}), write("sales.orders")))
    ok(lakes.dispatch("dataset.drop", table="sales.orders"))
    put(lakes, n=6)
    put(lakes, n=1)
    assert newer(lakes) == ["sales.orders"]


# -- which run ------------------------------------------------------------------------------------


def test_one_that_never_ran_says_so_and_a_dry_run_is_no_run(lakes):
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write())))
    ok(lakes.dispatch("pipeline.run", name="p", dry_run=True))
    assert (of(lakes)["state"], of(lakes)["last_good_at"]) == ("never_ran", None)
    assert words(lakes) == "Never ran"


def test_one_with_no_good_run_says_so(lakes):
    refused(run(lakes, LAKE, ("raw", {"sql": "SELECT nope FROM {0}"}), write()), "SQL_ERROR")
    assert (of(lakes)["state"], words(lakes)) == ("no_good_run", "No run ended well")


def test_a_dry_run_and_a_failed_run_do_not_make_an_input_read(lakes):
    ok(run(lakes, LAKE, write()))
    put(lakes)
    ok(lakes.dispatch("pipeline.run", name="p", dry_run=True))
    assert newer(lakes) == ["sales.orders"]
    ok(lakes.dispatch("pipeline.run", name="p"))
    put(lakes)
    ok(lakes.dispatch("pipeline.run", name="p"))
    edit("UPDATE runs SET status = 'failed' WHERE run_id = ?", past(lakes)[0]["run_id"])
    assert newer(lakes) == ["sales.orders"]


def test_a_good_run_of_another_revision_says_of_which(lakes):
    ok(run(lakes, LAKE, write()))
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, ("limit", {"n": 1}), write())))
    assert (of(lakes)["state"], newer(lakes)) == ("other_revision", [])
    assert words(lakes) == "Its last good run was of revision 1"
    put(lakes)
    assert newer(lakes) == ["sales.orders"]
    ok(lakes.dispatch("pipeline.run", name="p"))
    assert of(lakes)["state"] == "none_newer"
    ok(lakes.dispatch("pipeline.run", name="p", rev=1))  # another one than its name runs, again
    assert (of(lakes)["state"], of(lakes)["last_good_rev"]) == ("other_revision", 1)
    assert words(lakes) == "Its last good run was of revision 1"


@pytest.mark.parametrize("ahead", [timedelta(days=3000), timedelta(minutes=-1)])
def test_a_run_that_a_clock_dated_after_the_later_ones_is_not_the_last(lakes, ahead):
    """This computer's clock ran ahead and was put right. Nor is it once its time has come."""
    ok(run(lakes, LAKE, write()))
    put(lakes)
    ok(lakes.dispatch("pipeline.run", name="p"))
    later, wrong = past(lakes)
    edit("UPDATE runs SET started_at = ? WHERE run_id = ?",
         stamp(datetime.now(UTC) + ahead), wrong["run_id"])  # fmt: skip
    edit("UPDATE runs SET started_at = '2020-01-01T00:00:00.000Z' WHERE run_id = ?",
         later["run_id"])  # fmt: skip
    assert (of(lakes)["state"], of(lakes)["last_good_at"][:4]) == ("none_newer", "2020")
    put(lakes)
    assert newer(lakes) == ["sales.orders"]
    edit("UPDATE runs SET status = 'failed' WHERE run_id = ?", later["run_id"])
    assert of(lakes)["last_good_at"][:4] != "2020"
    line = overview(lakes)["p"]
    assert (line["last"]["run_id"], line["last"]["status"]) == (later["run_id"], "failed")
    assert [one["run_id"] for one in line["before"]] == [wrong["run_id"]]
    (listed,) = lakes.read("pipeline.list").raise_for_error().report["pipelines"]
    assert listed["last_run"] == later["run_id"]


def test_every_read_of_another_revision_s_run_counts(lakes):
    """Which of them the new steps stand for, nobody can tell."""
    put(lakes)
    older = ("lake", {"table": "sales.orders@0"})
    ok(run(lakes, LAKE, older, write()))
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write())))
    assert newer(lakes) == ["sales.orders"]


def test_a_table_that_only_the_new_revision_reads_is_told_by_its_time(lakes):
    put(lakes, "sales.people")
    ok(run(lakes, LAKE, write()))
    people = ("lake", {"table": "sales.people"})
    ok(lakes.dispatch("pipeline.save", document=chain(people, write())))
    assert (of(lakes)["state"], not_known(lakes)) == ("other_revision", [])
    put(lakes, "sales.people")
    assert newer(lakes) == ["sales.people"]
    ok(run(lakes, people, write("sales.b")))
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write())))
    kept_no_version()  # so it may have read any table
    assert (of(lakes)["state"], not_known(lakes)) == (
        "other_revision",
        [("not_kept", "sales.orders")],
    )


def test_a_slice_that_was_given_its_values_read_nothing(lakes):
    cut = {"op": "slice", "inputs": []}
    cut["args"] = {"name": "ids", "from_": "sales.ids", "columns": ["id"]}
    put(lakes, "sales.ids")
    steps = (cut, LAKE, ("filter", {"expr": "id in :ids"}), write())
    ok(run(lakes, *steps))
    assert of(lakes)["state"] == "none_newer"
    ok(lakes.dispatch("pipeline.run", name="p", vars={"ids": [1]}))
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("not_kept", "sales.ids")])
    assert words(lakes) == "Not known: what the last run read of sales.ids"
    put(lakes)
    assert newer(lakes) == ["sales.orders"]
    kept_no_version()  # and an older toft's run doesn't say it either
    assert not_known(lakes) == [("not_kept", "sales.ids")]


# -- a run that kept no version -------------------------------------------------------------------


def test_a_run_of_an_older_toft_may_be_behind_and_never_says_that_it_is_not(lakes):
    ok(run(lakes, LAKE, write()))
    kept_no_version()
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("not_kept", "sales.orders")])
    assert words(lakes) == "Not known: what the last run read of sales.orders"
    put(lakes)
    assert newer(lakes) == ["sales.orders"]
    ok(lakes.dispatch("pipeline.run", name="p"))  # and one run settles it
    assert of(lakes)["state"] == "none_newer"


def test_an_older_table_put_back_after_an_older_run_is_not_known(lakes):
    """Its commit is older than the run, and the run read another version."""
    folder = table_folder(lakes)
    shutil.copytree(folder, folder.with_name("before"))
    put(lakes)
    ok(run(lakes, LAKE, write()))
    kept_no_version()
    shutil.rmtree(folder)
    folder.with_name("before").rename(folder)
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("not_kept", "sales.orders")])


def test_a_pinned_version_of_an_older_run_is_not_known_either(lakes):
    ok(run(lakes, ("lake", {"table": "sales.orders@0"}), write()))
    kept_no_version()
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("not_kept", "sales.orders")])


def test_what_was_committed_as_an_older_run_began_is_newer(lakes):
    """It may have read the version before."""
    ok(run(lakes, LAKE, write()))
    kept_no_version()
    (told,) = ok(lakes.read("dataset.newest", tables=["sales.orders"]))["tables"]
    began = stamp(datetime.fromisoformat(told["at"]))
    edit("UPDATE runs SET started_at = ?", began)
    assert newer(lakes) == ["sales.orders"]
    edit("UPDATE runs SET started_at = ?", stamp(datetime.now(UTC) + timedelta(days=1)))
    assert (newer(lakes), not_known(lakes)) == ([], [("not_kept", "sales.orders")])


def test_an_older_run_s_own_writes_are_not_newer_and_what_another_wrote_meanwhile_is(lakes):
    ok(run(lakes, LAKE, ("limit", {"n": 1}), write("sales.orders")))
    kept_no_version()
    assert (newer(lakes), not_known(lakes)) == ([], [("not_kept", "sales.orders")])
    put(lakes)
    put(lakes)
    wrote = [{"step": "s3", "table": "sales.orders", "version": 3, "rows": 1}]
    later = stamp(datetime.now(UTC) + timedelta(minutes=1))
    edit("UPDATE runs SET writes = ?, finished_at = ?", json.dumps(wrote), later)
    assert newer(lakes) == ["sales.orders"]


def test_a_commit_that_gives_no_time_is_not_known_to_an_older_run(lakes):
    ok(run(lakes, LAKE, write()))
    kept_no_version()
    log = table_folder(lakes) / "_delta_log" / f"{0:020}.json"
    lines = [line for line in log.read_text("utf-8").splitlines() if "commitInfo" not in line]
    log.write_text("\n".join(lines), "utf-8")
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("not_kept", "sales.orders")])


@pytest.mark.parametrize(
    "steps",
    [
        "[]",
        "x",
        '[{"id":"s1","op":"lake","rows":6,"read":7}]',
        '[{"id":"s1","op":"lake","rows":6,"read":{"table":"sales.orders"}}]',
        '[{"id":"s1","op":"lake","rows":6,"read":null}]',
        '[{"id":"s1","op":"lake","rows":6,"read":'
        '{"table":"sales.orders","version":0,"version_id":null}}]',
    ],
)
def test_what_a_hand_wrote_in_the_run_index_is_never_taken_for_a_read(lakes, steps):
    ok(run(lakes, LAKE, write()))
    edit("UPDATE runs SET steps = ?, writes = '[{\"table\": 3}, 4]'", steps)
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("not_kept", "sales.orders")])


# -- what a query over the lakes reads ------------------------------------------------------------


def query(s: Any, sql: str) -> tuple[str, dict[str, Any]]:
    """A step that runs the saved query `q` over the lakes, which has this SQL from now on."""
    ok(s.dispatch("query.save", name="q", sql=sql, engine="lakes"))
    return ("source", {"saved_query": "q"})


def asked(s: Any, sql: str, *steps: Any, **more: Any) -> Any:
    op, args = query(s, sql)
    first = {"id": "q", "op": op, "args": args, "inputs": []}
    return run(s, first, *(steps or (write("hr.a"),)), **more)


def test_a_table_that_a_query_over_the_lakes_reads_is_an_input_like_any_other(lakes):
    put(lakes, "sales.people")
    ok(asked(lakes, "SELECT o.id FROM sales.orders o JOIN sales.people p USING (id)"))
    assert of(lakes)["state"] == "none_newer"
    put(lakes, "sales.other")
    assert of(lakes)["state"] == "none_newer"
    put(lakes, "sales.people")
    assert newer(lakes) == ["sales.people"]
    put(lakes)
    assert sorted(newer(lakes)) == ["sales.orders", "sales.people"]
    ok(lakes.dispatch("pipeline.run", name="p"))
    assert of(lakes)["state"] == "none_newer"


def test_a_version_that_the_query_names_stays_the_newest_that_is_asked_for(lakes):
    ok(asked(lakes, 'SELECT id FROM sales."orders@0"'))
    put(lakes)
    assert of(lakes)["state"] == "none_newer"
    ok(lakes.dispatch("dataset.drop", table="sales.orders"))
    assert not_known(lakes) == [("table", "sales.orders")]
    put(lakes, n=6)
    assert newer(lakes) == ["sales.orders"]  # version 0 of another table


def test_the_newest_and_an_older_version_in_one_query_are_an_input_each(lakes):
    put(lakes)
    both = 'SELECT n.id FROM sales.orders n JOIN sales."orders@0" o USING (id)'
    ok(asked(lakes, both))
    assert of(lakes)["state"] == "none_newer"
    put(lakes)
    assert newer(lakes) == ["sales.orders"]


def test_a_pipeline_that_writes_what_the_query_reads_runs_first(lakes):
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write("sales.a"), name="load")))
    ok(lakes.dispatch("pipeline.run", name="load"))
    ok(asked(lakes, "SELECT id FROM sales.a"))
    assert (of(lakes)["state"], of(lakes)["after"]) == ("none_newer", [])
    put(lakes)
    assert (of(lakes)["state"], of(lakes)["after"]) == ("after", ["load"])


@pytest.mark.parametrize("sql", ["SHOW ALL TABLES", "SELECT 1 AS id FROM duckdb_tables()"])
def test_of_a_query_that_may_read_any_table_nobody_can_tell(lakes, sql):
    ok(asked(lakes, sql))
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("query", "q")])
    assert words(lakes) == "Not known: the tables that query q reads"


def test_a_query_that_reads_no_table_has_none_that_is_newer(lakes):
    ok(asked(lakes, "SELECT 1 AS id"))
    put(lakes)
    assert of(lakes)["state"] == "none_newer"


def test_what_the_query_of_another_revision_read_is_not_known(lakes):
    """It is another text now, and reads another table."""
    put(lakes, "sales.people")
    ok(asked(lakes, "SELECT id FROM sales.orders"))
    op, args = query(lakes, "SELECT id FROM sales.people")
    step = {"id": "q", "op": op, "args": args, "inputs": []}
    saved = lakes.dispatch("pipeline.save", document=chain(step, write("hr.a")))
    assert saved.ok and [w.code for w in saved.warnings] == ["QUERY_PIN_MOVED"]
    put(lakes)
    assert (of(lakes)["state"], not_known(lakes)) == ("other_revision", [("query", "q")])
    assert newer(lakes) == []


@pytest.mark.parametrize("kept", ["3", '"x"', "[3]", '[{"table":"sales.orders"}]', "null"])
def test_what_a_hand_wrote_for_a_query_s_read_is_never_taken_for_one(lakes, kept):
    ok(asked(lakes, "SELECT id FROM sales.orders"))
    steps = '[{"id":"q","op":"source","rows":6,"read":null,"query_read":%s}]' % kept  # noqa: UP031
    edit("UPDATE runs SET steps = ?", steps)
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("query", "q")])


# -- what toft can't know -------------------------------------------------------------------------


def test_a_database_is_not_known_and_a_newer_table_beside_it_is_told(jobs, local):
    ok(jobs.dispatch("query.save", name="all", sql="select id from orders", engine="sqlite"))
    asked = {"profile": "local", "saved_query": "all"}
    source = {"id": "db", "op": "source", "args": asked, "inputs": []}
    ok(run(jobs, source, write(), LAKE, write("sales.b")))
    assert (of(jobs)["state"], not_known(jobs)) == ("not_known", [("database", "local")])
    assert words(jobs) == "Not known: database local"
    put(jobs)
    assert (newer(jobs), not_known(jobs)) == (["sales.orders"], [("database", "local")])


def test_files_are_not_known(jobs, raw):
    raw("orders.csv", "id\n1\n")
    source = {"id": "f", "op": "file", "args": {"scope": "raw", "path": "orders.csv"}, "inputs": []}
    ok(run(jobs, source, write()))
    assert (of(jobs)["state"], not_known(jobs)) == ("not_known", [("files", "raw")])
    assert words(jobs) == "Not known: files in raw"


def test_an_address_and_the_lookup_in_it_are_not_known(jobs, api):
    ok(jobs.dispatch("lookups.set", name="region", data="HN"))
    api.on("/base/v1/HN", http_answer([{"id": 1}]))
    asked = {"profile": "crm", "path": "/v1/{{lookup:region}}"}
    ok(run(jobs, {"id": "a", "op": "api", "args": asked, "inputs": []}, write()))
    assert of(jobs)["state"] == "not_known"
    assert not_known(jobs) == [("address", "crm"), ("lookup", "region")]
    assert words(jobs) == "Not known: address crm; lookup region"


def test_a_lookup_is_not_known(lakes):
    ok(lakes.dispatch("lookups.set", name="least", data=2))
    ok(run(lakes, LAKE, ("filter", {"expr": "amount > lookup('least')"}), write()))
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("lookup", "least")])
    assert words(lakes) == "Not known: lookup least"
    note = ("filter", {"expr": "note != 'lookup'"})  # a word is none
    ok(run(lakes, LAKE, note, write()))
    assert of(lakes)["state"] == "none_newer"


def test_a_step_this_toft_can_t_read_may_read_anything(lakes):
    from toft_pipeline.ops import OPS, Op, OpKind, register

    register(Op("teleport", OpKind.SQL, NoArgs, select=lambda ready: "SELECT * FROM {0}"))
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, ("teleport", {}), write())))
    lakes.dispatch("pipeline.run", name="p")
    del OPS["teleport"]
    good = "UPDATE runs SET status = 'success', steps = ?"
    line = {"id": "s1", "op": "lake", "rows": 6}
    line["read"] = {"table": "sales.orders", "version": 0}
    line["read"]["version_id"] = version_id(lakes, "sales.orders")
    edit(good, json.dumps([line]))
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("step", "s2")])
    assert words(lakes) == "Not known: step s2, which this toft can't read"


def stored(s: Any, *steps: Any) -> None:
    """The latest revision of p, as another toft may have left it: this one saves no such steps."""
    text = json.dumps(chain(*steps))
    edit("UPDATE revisions SET document = ?, sha256 = ?", text, digest(text.encode()))


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("filter", {"expr": "amount > 1", "not_in": "sales.people"}),  # an arg of a later toft
        ("filter", {"expr": "amount > newest_of('sales.people')"}),
        ("filter", {"expr": "amount > lookup('least', 'sales.people', 7)"}),
        ("group_by", {"keys": ["id"], "agg": {"n": "sum(amount) + lookup('sales.people')"}}),
    ],
)
def test_a_step_that_can_t_be_read_in_full_may_read_anything(lakes, op, args):
    ok(run(lakes, LAKE, ("filter", {"expr": "amount > 1"}), write()))
    assert of(lakes)["state"] == "none_newer"
    stored(lakes, LAKE, (op, args), write())
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("step", "s2")])
    assert words(lakes) == "Not known: step s2, which this toft can't read"
    assert not lakes.dispatch("pipeline.run", name="p").ok
    told = ok(lakes.read("pipeline.uses", table="sales.people"))
    assert (told["pipelines"], [one["name"] for one in told["may"]]) == ([], ["p"])
    told = ok(lakes.read("pipeline.uses", table="sales.other"))  # which it does not say
    assert (told["pipelines"], told["may"]) == ([], [])


def test_a_pipeline_that_can_t_be_read_is_not_known_and_hides_no_other(lakes):
    for name in ("good", "p", "other"):
        ok(lakes.dispatch("pipeline.save", document=chain(LAKE, write(), name=name)))
        ok(lakes.dispatch("pipeline.run", name=name))
    changed = "UPDATE revisions SET document = replace(document, 'sales.a', 'sales.z')"
    edit(f"{changed} WHERE pipeline_id = ?", overview(lakes)["p"]["id"])
    edit("UPDATE revisions SET document = 'x', sha256 = ? WHERE pipeline_id = ?",
         digest(b"x"), overview(lakes)["other"]["id"])  # fmt: skip
    for name in ("p", "other"):
        assert (of(lakes, name)["state"], not_known(lakes, name)) == ("not_known", [("steps", "")])
        assert words(lakes, name) == "Not known: its steps can't be read"
    assert of(lakes, "good")["state"] == "none_newer"


def test_pipelines_whose_catalog_is_gone_are_not_known(lakes):
    ok(run(lakes, LAKE, write()))
    lakes.close()
    Path(catalog_file()).unlink()
    from .conftest import real_session

    with real_session() as again:
        assert (of(again)["state"], not_known(again)) == ("not_known", [("steps", "")])
        assert overview(again)["p"]["problem"] is not None


def test_personal_s_are_told_in_personal(lakes, personals):  # noqa: F811
    assert of(lakes, "personal:p")["state"] == "in_personal"
    assert words(lakes, "personal:p") == "Shown in Personal"
    assert of(personals)["state"] == "none_newer"
    ok(personals.dispatch("dataset.write", orders(1), table="mine.days"))
    assert newer(personals) == ["mine.days"]


# -- one after another ----------------------------------------------------------------------------


def made(s: Any, name: str, reads: str, writes: str) -> None:
    steps = (("lake", {"table": reads}), ("limit", {"n": 1}), write(writes))
    document = chain(*steps, name=name)
    ok(s.dispatch("pipeline.save", document=document))
    ok(s.dispatch("pipeline.run", name=name))


def test_one_that_reads_what_another_writes_comes_after_it(lakes):
    made(lakes, "first", "sales.orders", "sales.a")
    made(lakes, "second", "sales.a", "sales.b")
    made(lakes, "third", "sales.b", "sales.c")
    states = {name: of(lakes, name)["state"] for name in ("first", "second", "third")}
    assert set(states.values()) == {"none_newer"}
    put(lakes)
    assert newer(lakes, "first") == ["sales.orders"]
    for name, before in (("second", "first"), ("third", "second")):
        assert (of(lakes, name)["state"], of(lakes, name)["after"]) == ("after", [before])
        assert words(lakes, name) == f"Run first: {before}"
    ok(lakes.dispatch("pipeline.run", name="first"))
    assert newer(lakes, "second") == ["sales.a"]
    assert of(lakes, "third")["after"] == ["second"]


def test_a_circle_of_pipelines_is_told_once_and_ends(lakes):
    put(lakes, "sales.b")
    made(lakes, "one", "sales.b", "sales.a")
    made(lakes, "two", "sales.a", "sales.b")
    assert newer(lakes, "one") == ["sales.b"]
    assert (of(lakes, "two")["state"], of(lakes, "two")["after"]) == ("after", ["one"])
    assert of(lakes, "one")["after"] == ["two"]


def test_one_whose_last_run_failed_has_to_run_first_though_no_input_is_newer(lakes):
    made(lakes, "first", "sales.orders", "sales.a")
    made(lakes, "second", "sales.a", "sales.b")
    ok(lakes.dispatch("pipeline.run", name="first"))
    ok(lakes.dispatch("pipeline.run", name="second"))
    for status in ("failed", "cancelled", "interrupted"):
        edit("UPDATE runs SET status = ? WHERE run_id = ?",
             status, past(lakes, name="first")[0]["run_id"])  # fmt: skip
        assert words(lakes, "second") == "Run first: first"
    ok(lakes.dispatch("pipeline.run", name="first"))
    assert newer(lakes, "second") == ["sales.a"]


def test_one_whose_every_run_failed_has_to_run_first_and_one_nobody_ran_is_a_draft(lakes):
    put(lakes, "sales.a")
    made(lakes, "second", "sales.a", "sales.b")
    draft = chain(LAKE, write(), name="draft")
    ok(lakes.dispatch("pipeline.save", document=draft))
    assert words(lakes, "second") == "No input is newer"
    ok(lakes.dispatch("pipeline.run", name="draft"))
    ok(lakes.dispatch("pipeline.run", name="second"))
    edit("UPDATE runs SET status = 'failed' WHERE pipeline_id = ?", overview(lakes)["draft"]["id"])
    assert of(lakes, "draft")["state"] == "no_good_run"
    assert (of(lakes, "second")["state"], of(lakes, "second")["after"]) == ("after", ["draft"])


def test_one_that_runs_now_goes_first_only_when_it_never_ran_well(lakes):
    put(lakes, "sales.a")
    made(lakes, "second", "sales.a", "sales.b")
    first = chain(LAKE, ("look", {}), write(), name="first")
    ok(lakes.dispatch("pipeline.save", document=first))
    seen: list[str] = []

    def look(folder: Path) -> None:
        with real_session() as other:
            seen.append(words(other, "second"))

    Look.act = look
    ok(lakes.dispatch("pipeline.run", name="first"))
    ok(lakes.dispatch("pipeline.run", name="second"))
    ok(lakes.dispatch("pipeline.run", name="first"))
    assert seen == ["Run first: first", "No input is newer"]


def test_one_that_reads_a_pinned_version_waits_for_nobody_and_none_waits_for_itself(lakes):
    made(lakes, "first", "sales.orders", "sales.a")
    made(lakes, "pinned", "sales.a@0", "sales.b")
    made(lakes, "itself", "sales.a", "sales.a")
    ok(lakes.dispatch("pipeline.run", name="itself"))
    put(lakes)
    assert words(lakes, "pinned") == "No input is newer"
    ok(lakes.dispatch("artifacts.set_status", id=overview(lakes)["first"]["id"], status="archived"))
    put(lakes, "sales.a")
    assert (newer(lakes, "itself"), of(lakes, "itself")["after"]) == (["sales.a"], [])


# -- a table it writes, whose contract looks at another -------------------------------------------


def look_at(s: Any, to: str, of: str, **more: Any) -> None:
    rule = {"type": "relationship", "column": "id", "to": to, "to_column": "id", **more}
    ok(s.dispatch("dataset.contract", table=of, rules=[rule]))


def test_a_pipeline_whose_write_would_be_refused_is_not_known(lakes):
    put(lakes, "sales.people", 6)
    ok(run(lakes, LAKE, write()))
    look_at(lakes, "sales.people", of="sales.a")
    assert (
        of(lakes)["state"] == "none_newer"
    )  # a table that its contract alone looks at is no input
    put(lakes, "sales.people")
    assert of(lakes)["state"] == "none_newer"
    ok(lakes.dispatch("dataset.drop", table="sales.people"))
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("contract", "sales.a")])
    assert words(lakes) == "Not known: the contract of sales.a, which can't be tested"
    refused(lakes.dispatch("pipeline.run", name="p"), "TABLE_NOT_FOUND")
    look_at(lakes, "sales.orders", of="sales.a", level="warn")
    assert of(lakes)["state"] == "none_newer"


def test_a_rule_that_only_warns_lets_the_write_pass(lakes):
    put(lakes, "sales.people", 6)
    ok(run(lakes, LAKE, write()))
    look_at(lakes, "sales.people", of="sales.a", level="warn")
    ok(lakes.dispatch("dataset.drop", table="sales.people"))
    assert of(lakes)["state"] == "none_newer"
    assert lakes.dispatch("pipeline.run", name="p").ok


def test_a_contract_that_can_t_be_read_or_asked_about_is_not_known(lakes, monkeypatch):
    ok(run(lakes, LAKE, write()))

    def broken(*_: Any) -> Any:
        raise RuntimeError(MARKER)

    with monkeypatch.context() as patch:
        patch.setattr("toft_dataset.facts.Contracts.on_handle", broken)
        assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("contract", "sales.a")])
    look_at(lakes, "sales.orders", of="sales.a")
    with closing(sqlite3.connect(catalog_file().with_name("dataset.sqlite"))) as db, db:
        db.execute("UPDATE entries SET rules_json = '{'")
    assert (of(lakes)["state"], not_known(lakes)) == ("not_known", [("contract", "sales.a")])


# -- as it is said --------------------------------------------------------------------------------


CASES = Path(__file__).parents[3] / "console" / "tests" / "inputs.json"


def test_the_console_says_it_in_the_same_words():
    """`console/tests/pipelinewords.test.ts` reads these cases with the page's own words. A time in
    them is of the clock of who reads it."""

    def moment(at: str | None) -> str | None:
        return at and datetime.fromisoformat(at).astimezone(UTC).isoformat()

    told = json.loads(CASES.read_text("utf-8"))
    states, kinds = set(), set()
    for case in told["cases"]:
        given, now = case["inputs"], moment(case.get("now", told["now"]))
        newer = [NewerTable(table=t["table"], at=moment(t["at"])) for t in given.pop("newer", [])]
        unknown = [Source(**{**one, "kind": SourceKind(one["kind"])})
                   for one in given.pop("not_known", [])]  # fmt: skip
        given |= {"state": InputState(given["state"]), "after": tuple(given.get("after", ()))}
        inputs = Inputs(**given, newer=tuple(newer), not_known=tuple(unknown))
        assert in_words(inputs, datetime.fromisoformat(now)) == case["said"]
        states.add(inputs.state)
        kinds |= {one.kind for one in unknown}
    assert (states, kinds) == (set(InputState), set(SourceKind))  # each of them has words


def test_it_starts_nothing_and_leaves_no_run(lakes):
    ok(run(lakes, LAKE, write()))
    put(lakes)
    before = ok(lakes.dispatch("runs.list", limit=100))["runs"]
    of(lakes)
    after = ok(lakes.dispatch("runs.list", limit=100))["runs"]
    assert len(after) == len(before) and len(past(lakes)) == 1
    lines = ok(lakes.dispatch("pipeline.list", inputs=False))["pipelines"]
    assert [(line["inputs"], line["inputs_detail"]) for line in lines] == [(None, None)]


def test_a_value_of_a_pipeline_is_in_no_line(lakes):
    ok(run(lakes, LAKE, ("filter", {"expr": f"note != '{MARKER}'"}), write()))
    put(lakes)
    for operation in ("pipeline.list", "pipeline.overview"):
        assert MARKER not in json.dumps(ok(lakes.read(operation)))
