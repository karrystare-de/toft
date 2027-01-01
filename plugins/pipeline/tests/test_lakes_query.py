"""A `source` step that runs a saved query over the lake tables: with no profile, in main as well as
in a job, and a run keeps what the query read. The lake `hr` is the strictest there is, and a
query's rows are as strict as that, so they are written there."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from toft.testing import plan_of

from .conftest import ok, refused
from .running import chain, ids, lake_files, orders, temp_scopes, version_id
from .test_one_version_a_run import TABLE as ORDERS
from .test_one_version_a_run import meanwhile
from .test_run_as_a_job import past, write
from .test_run_values import everywhere
from .test_saved_queries import keep, source

BIG = "SELECT id, amount FROM sales.orders WHERE amount >= $least ORDER BY id"
MARKER = "MARKER-5c1e"
INTO = write("hr.a", mode="overwrite")


def step(**args: Any) -> dict[str, Any]:
    return source("source", **{"saved_query": "big", "binds": {"least": 2}, **args})


def save(s: Any, *steps: Any, name: str = "p") -> Any:
    return s.dispatch("pipeline.save", document=chain(*(steps or (step(), INTO)), name=name))


def run(s: Any, **params: Any) -> Any:
    return s.dispatch("pipeline.run", name="p", **params)


def put(s: Any, n: int, table: str = "sales.orders") -> None:
    ok(s.dispatch("dataset.write", orders(n), table=table, mode="overwrite"))


@pytest.fixture(params=["main", "a job"])
def both(request) -> Any:
    """A session in which the pipeline runs in main, where no runtime can be started, and one in
    which a file beside the query makes the run a job: with the steps before the query's."""
    if request.param == "main":
        return request.getfixturevalue("lakes"), ()
    raw = request.getfixturevalue("raw")
    raw("a.csv", "id\n1\n")
    return request.getfixturevalue("jobs"), (source("file", scope="raw", path="a.csv"),)


# -- a run ---------------------------------------------------------------------------------------


def test_it_is_read_in_main_and_in_a_job_and_the_run_keeps_what_it_read(both, request):
    s, before = both
    keep(s, BIG, name="big", engine="lakes")
    ok(save(s, *before, step(), INTO))
    told = ok(s.dispatch("runtimes.explain", operation="pipeline.run", params={"name": "p"}))
    assert told["runs_in"] == ("runtime" if before else "main")
    children = [child.operation for child in plan_of(s, "pipeline.run", name="p").children]
    assert "dataset.fetch_all" in children and "db.fetch_all" not in children
    report = ok(run(s))
    assert ids(s, "hr.a") == [2, 3, 4, 5]
    at = {"table": ORDERS, "version": 0, "version_id": version_id(s, ORDERS), "names": False}
    (kept,) = past(s)
    for lines in (report["steps"], kept["steps"]):
        read = lines[len(before)]
        assert (read["op"], read["rows"], read["query_read"]) == ("source", 4, [at])
        assert read["read"] is None and lines[-1]["query_read"] is None
    assert ok(run(s, vars={"least": 4})) and ids(s, "hr.a") == [4, 5]
    assert temp_scopes(s) == []


def test_a_rerun_reads_the_revision_the_pipeline_was_saved_with(lakes):
    keep(lakes, BIG, name="big", engine="lakes")
    ok(save(lakes))
    keep(lakes, BIG.replace(">=", "<"), name="big", engine="lakes")
    ok(run(lakes))
    assert ids(lakes, "hr.a") == [2, 3, 4, 5]
    assert [w.code for w in save(lakes).warnings] == ["QUERY_PIN_MOVED"]
    ok(run(lakes))
    assert ids(lakes, "hr.a") == [0, 1]


def test_a_dry_run_reads_the_first_rows_and_a_step_s_own_most_still_holds(lakes):
    keep(lakes, BIG, name="big", engine="lakes")
    ok(save(lakes, step(max_rows=3), INTO))
    dry = lakes.dispatch("pipeline.run", name="p", dry_run=True, rows=2)
    assert [row["id"] for row in dry.report["samples"]["s1"]] == [2, 3]
    assert [w.code for w in dry.warnings] == ["FIRST_ROWS_ONLY"]
    ok(run(lakes))
    assert ids(lakes, "hr.a") == [2, 3, 4]


def test_it_reads_what_a_step_before_it_wrote(lakes):
    keep(lakes, "SELECT id FROM hr.a", name="big", engine="lakes")
    ok(lakes.dispatch("dataset.write", orders(1), table="hr.a"))
    lakes_own = [{"op": "lake", "args": {"table": t}, "inputs": []} for t in ("hr.a", ORDERS)]
    ok(save(lakes, *lakes_own, INTO, step(binds={}), write("hr.c")))
    ok(run(lakes))
    assert ids(lakes, "hr.c") == [0, 1, 2, 3, 4, 5]


def test_it_is_said_when_it_and_another_step_read_two_versions_of_a_table(lakes):
    """Somebody else writes between the two; an older version that the query names is no other."""
    both_of = 'SELECT n.id FROM sales.orders n JOIN sales."orders@0" o ON n.id = o.id'
    keep(lakes, both_of, name="big", engine="lakes")
    meanwhile(lakes)
    look = {"id": "look", "op": "look", "args": {}, "inputs": ["a"]}
    lake = {"id": "a", "op": "lake", "args": {"table": ORDERS}, "inputs": []}
    ok(save(lakes, lake, look, {"id": "q", **step(binds={})}, INTO))
    done = run(lakes)
    assert sorted(ids(lakes, "hr.a")) == [0, 1, 2]
    (told,) = done.warnings
    assert told.code == "TWO_VERSIONS_READ"
    for part in ("step `q` (source)", "version 1 of sales.orders", "step `a` (lake)", "version 0"):
        assert part in told.message
    read = next(line for line in done.report["steps"] if line["id"] == "q")["query_read"]
    assert [(r["table"], r["version"], r["names"]) for r in read] == [
        (ORDERS, 1, False),
        (ORDERS, 0, True),
    ]


def test_its_rows_are_as_strict_as_the_strictest_lake_it_can_see(lakes):
    keep(lakes, BIG, name="big", engine="lakes")
    ok(save(lakes, step(), write("sales.a")))
    before = lake_files(lakes)
    error = refused(run(lakes), "CLASSIFICATION_BLOCKED")
    assert "confidential" in error.message and lake_files(lakes) == before
    assert past(lakes)[0]["steps"] == []  # as it was planned


def test_a_date_word_of_its_binds_is_the_day_of_the_run(lakes):
    sql = "SELECT id FROM sales.orders WHERE day = $day ORDER BY id"
    keep(lakes, sql, name="big", engine="lakes")
    ok(save(lakes, step(binds={"day": None}), INTO))
    done = run(lakes, vars={"day": "@yesterday"}, today="2026-03-04")
    assert ids(lakes, "hr.a") == [2]
    (said,) = done.report["dates"]
    assert (said["name"], said["word"], said["day"]) == ("day", "@yesterday", "2026-03-03")
    ok(run(lakes, vars={"day": "2026-03-05"}))
    assert ids(lakes, "hr.a") == [4]


# -- what is refused -----------------------------------------------------------------------------


def test_what_the_step_may_not_say_is_refused_as_it_is_saved(lakes):
    keep(lakes, BIG, name="big", engine="lakes")
    keep(lakes, "SELECT 1 AS id", name="of-a-file", engine="sqlite")
    sql = {"saved_query": None, "query": BIG}
    for args, code, said in (
        ({"profile": "erp"}, "ENGINE_MISMATCH", "Leave the profile out"),
        ({"saved_query": "of-a-file", "binds": {}}, "PROFILE_REQUIRED", "toft vault list"),
        (sql, "INVALID_PIPELINE", "--engine lakes"),
        ({"oracle": {"x": 1}}, "INVALID_PIPELINE", "`oracle`"),
        ({"postgres": {"x": 1}}, "INVALID_PIPELINE", "`postgres`"),
        ({"binds": {}}, "BIND_MISMATCH", "`least`"),
        ({"binds": {"least": 1, "most": 1}}, "BIND_MISMATCH", "`least`"),
        ({"binds": {"least": 1, MARKER: 1}}, "INVALID_PIPELINE", "bind 2"),
    ):
        error = refused(save(lakes, step(**args), INTO), code)
        assert error.message.startswith("step `s1` (source): "), code
        assert said in f"{error.message} {error.hint}", (code, error)
        assert MARKER not in f"{error.message} {error.hint}"


def test_a_query_that_is_another_s_now_is_refused_before_a_row_is_read(lakes):
    """A document that was never saved has the query as it is now, whatever it is written for."""
    keep(lakes, "SELECT 1 AS id", name="big", engine="sqlite")
    draft = chain(step(binds={}), INTO)
    error = refused(
        lakes.dispatch("pipeline.run", document=draft, dry_run=True), "PROFILE_REQUIRED"
    )
    assert error.message.startswith("step `s1` (source): ")


def test_a_table_that_is_not_there_is_told_with_the_closest_name_and_nothing_is_written(both):
    s, before = both
    keep(s, "SELECT id\nFROM sales.order", name="big", engine="lakes")
    ok(save(s, *before, step(binds={}), INTO))
    for dry in (True, False):
        error = refused(run(s, dry_run=dry), "NO_SUCH_TABLE")
        assert "line 2: sales.order: " in error.message
        assert 'Did you mean "sales"."orders"?' in error.hint


def test_no_file_and_no_other_level_is_reached_from_a_step(both, tmp_path):
    s, before = both
    secret = tmp_path / "secret.csv"
    secret.write_text(f"a\n{MARKER}\n", encoding="utf-8")
    place = secret.as_posix()
    for sql, code in (
        (f"SELECT * FROM read_csv('{place}')", "SQL_SANDBOX_REFUSED"),
        (f"SELECT * FROM '{place}'", "SQL_SANDBOX_REFUSED"),
        ("SELECT * FROM query_table($least)", None),
        (f"ATTACH '{place}' AS other", "READ_ONLY_SQL"),
    ):
        keep(s, sql, name="big", engine="lakes")
        binds = {"least": place} if code is None else {}
        ok_or_moved = save(s, *before, step(binds=binds), INTO)
        assert ok_or_moved.ok, ok_or_moved.errors
        done = run(s)
        assert not done.ok, sql
        assert code is None or [e.code for e in done.errors] == [code], (sql, done.errors)
        assert MARKER not in f"{done.errors}"


def test_a_value_given_for_a_bind_is_kept_nowhere(both, caplog, capfd):
    s, before = both
    caplog.set_level(logging.DEBUG)
    keep(s, "SELECT id FROM sales.orders WHERE note != $v", name="good", engine="lakes")
    keep(s, "SELECT id FROM sales.orders WHERE id = $v", name="cast", engine="lakes")
    keep(s, "SELECT noet FROM sales.orders WHERE note = $v", name="column", engine="lakes")
    told = {}
    for name in ("good", "cast", "column"):
        ok(save(s, *before, step(saved_query=name, binds={"v": None}), INTO))
        told[name] = run(s, vars={"v": MARKER})
    assert told["good"].ok and not told["cast"].ok and not told["column"].ok
    out, err = capfd.readouterr()
    assert MARKER not in caplog.text + out + err + "".join(map(repr, told.values()))
    assert everywhere(MARKER) == []


# -- in Python -----------------------------------------------------------------------------------


def test_the_builder_takes_it_with_no_profile(lakes):
    keep(lakes, BIG, name="big", engine="lakes")
    p = lakes.pipeline.Pipeline("p")
    p.source(saved_query="big", binds={"least": 3}).write("hr.a")
    p.save()
    p.run()
    assert ids(lakes, "hr.a") == [3, 4, 5]
