"""The steps that read from outside the lakes: `file`, `source` and `api`. Each is a call of its own
module's `fetch_all`, so what is tested here is what a pipeline adds: what a save refuses, which SQL
and which binds a run asks with, and that the rows arrive in the lake as they were. The files are
real, the database is SQLite and the API a fake one behind httpapi's transport."""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import threading
import time
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft import modules
from toft.contracts import Issue, Status
from toft.core.errors import HandlerError
from toft.dispatch.fetch import TRUNCATED
from toft.testing import add_profile, ctrl_c, http_answer, inline_session, plan_of
from toft_files.types.csv.reader import _File as CsvFile
from toft_pipeline.builder import Pipeline
from toft_pipeline.ops import OPS

from .conftest import ok, refused
from .running import DISTANT, chain, lake_files, temp_scopes
from .test_run_as_a_job import LAKE, past, write
from .test_run_values import everywhere

MARKER = "MARKER-7f3a"
BY_REGION = "SELECT id, amount FROM orders WHERE region = :region ORDER BY id"
EU, US = [1, 3, 4], [2, 5]


def handler_of(operation: str) -> Any:
    return next(h for m in (*modules.MODULES, DISTANT) for h in m.handlers if h.name == operation)


def source(op: str, **args: Any) -> dict[str, Any]:
    return {"op": op, "args": args, "inputs": []}


def save(s: Any, *steps: Any, vars: Mapping[str, Any] = {}, name: str = "p") -> Any:
    return s.dispatch("pipeline.save", document=chain(*steps, vars=vars, name=name))


def went(s: Any, *steps: Any, vars: Mapping[str, Any] = {}) -> Any:
    ok(save(s, *steps))
    return s.dispatch("pipeline.run", name="p", vars=vars)


def rows(s: Any, table: str = "sales.a") -> list[dict[str, Any]]:
    return s.dispatch("dataset.fetch_all", table=table).raise_for_error().value.to_pylist()


def ids(s: Any, table: str = "sales.a") -> list[int]:
    return [row["id"] for row in rows(s, table)]


def one_step_refused(s: Any, op: str, **args: Any) -> Any:
    error = refused(save(s, source(op, **args), write("sales.a")), "INVALID_PIPELINE")
    assert error.message.startswith(f"step `s1` ({op}): ")
    assert MARKER not in f"{error.message}{error.hint}"
    return error


# -- the three of them -------------------------------------------------------------------------


def test_each_reads_through_its_own_module_and_its_rows_reach_a_lake(jobs, local, api, raw):
    raw("2026/rates.csv", "id;rate\n1;0.5\n2;0.25\n")
    api.on("/base/v1/orders", http_answer([{"id": 7}, {"id": 8}]))
    steps = (
        source("file", scope="raw", path="2026/rates.csv", csv={"delimiter": ";"}),
        write("sales.rates"),
        source("source", profile=local, query=BY_REGION, binds={"region": "EU"}),
        write("sales.orders_eu"),
        source("api", profile="crm", path="v1/orders"),
        write("sales.api"),
    )
    res = went(jobs, *steps)
    ok(res)
    assert rows(jobs, "sales.rates") == [{"id": 1, "rate": 0.5}, {"id": 2, "rate": 0.25}]
    assert ids(jobs, "sales.orders_eu") == EU and ids(jobs, "sales.api") == [7, 8]
    children = [c.operation for c in plan_of(jobs, "pipeline.run", name="p").children]
    read = [name for name in children if name.endswith(".fetch_all")]
    assert read == ["files.fetch_all", "db.fetch_all", "httpapi.fetch_all"]
    assert [step["op"] for step in past(jobs)[0]["steps"]][::2] == ["file", "source", "api"]


def test_an_op_says_that_it_needs_a_runtime_when_its_operation_does(jobs):
    """`Op.needs_runtime` is what makes a run a job, and only the operation knows."""
    made = {
        "file": {"scope": "raw", "path": "a.csv"},
        "source": {"profile": "p", "query": "select 1"},
        "api": {"profile": "p", "path": "v1"},
        "lake": {"table": "sales.a"},
        "write": {"table": "sales.a"},
    }
    calling = {name: op for name, op in OPS.items() if op.call is not None and name in made}
    assert calling.keys() == made.keys()
    for name, op in calling.items():
        handler = handler_of(op.call(op.args(**made[name])).operation)
        in_job_only = handler.runs_in == "runtime" and not handler.child_in_runtime
        assert op.needs_runtime(made[name]) is in_job_only or handler.module == "dataset", name
    over_lakes = {"saved_query": "q"}
    assert OPS["source"].call(OPS["source"].args(**over_lakes)).operation == "dataset.fetch_all"
    assert not OPS["source"].needs_runtime(over_lakes)


# -- file --------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["../../secret.csv", "a/../../b/*.csv", "2026/../../x.csv"])
def test_a_path_that_leaves_its_scope_is_refused_before_a_step_runs(jobs, raw, path):
    before = lake_files(jobs)
    res = went(jobs, source("file", scope="raw", path=path), write("sales.a"))
    error = refused(res, "PATH_OUTSIDE_SCOPE")
    assert error.message.startswith("step `s1` (file): ")
    assert past(jobs)[0]["steps"] == [] and lake_files(jobs) == before


@pytest.mark.parametrize(
    "path", ["/etc/rates.csv", "C:/data/rates.csv", "c:rates.csv", "2026\\rates.csv", "//srv/x.csv"]
)
def test_a_path_from_a_root_a_drive_or_with_a_backslash_is_refused_at_save(jobs, path):
    assert "2026/rates.csv" in one_step_refused(jobs, "file", scope="raw", path=path).hint


@pytest.mark.parametrize("path", ["", "2026/"])
def test_a_path_that_names_no_file_is_refused_at_save(jobs, path):
    assert "names no file" in one_step_refused(jobs, "file", scope="raw", path=path).message


def test_a_pattern_reads_every_file_that_matches(jobs, raw):
    for month in (1, 2):
        raw(f"2026/m{month}.csv", f"id\n{month}\n")
    raw("2026/other.txt", "nothing")
    step = source("file", scope="raw", path="2026/m*.csv", add_file_column="from_file")
    ok(went(jobs, step, write("sales.a")))
    assert [(r["id"], r["from_file"]) for r in rows(jobs)] == [
        (1, "2026/m1.csv"),
        (2, "2026/m2.csv"),
    ]


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ({"path": "a.csv", "csv": {"delimeter": ";"}}, "Did you mean `delimiter`?"),
        ({"path": "a.json", "json": {"recrods": "x"}}, "Did you mean `records`?"),
        ({"path": "a.csv", "excel": {"sheet": "Q1"}}, "Remove `excel`"),
        ({"path": "a"}, "Pass format="),
        ({"path": "a.csv", "max_rows": 0}, "Leave it out"),
    ],
)
def test_the_options_of_a_file_are_refused_at_save(jobs, args, said):
    """Ticket 82's review: an option block's own keys, too."""
    assert said in one_step_refused(jobs, "file", scope="raw", **args).hint


def test_the_builder_refuses_an_option_block_at_the_line_that_wrote_it(jobs):
    p = Pipeline("p", operations=jobs.pipeline)
    with pytest.raises(HandlerError, match="unknown field") as e:
        p.file("raw", "a.csv", csv={"delimeter": ";"})
    assert "Did you mean `delimiter`?" in e.value.hint


# -- source ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ({}, "it takes `query` or `saved_query`"),
        ({"query": "select 1", "saved_query": "q"}, "given both"),
        ({"query": " "}, "`query` is empty"),
        ({"query": "select 1", "rev": 1}, "`rev` is a saved query's"),
        ({"query": "select 1", "binds": {"a": [1, 2]}}, "bind `a` takes one value"),
        ({"query": "select 1", "binds": {f"{MARKER} x": 1}}, "bind 1 is not named"),
        ({"query": "select 1", "binds": {"password": "hunter2"}}, "holds one"),
        ({"query": "select 1", "max_rows": -1}, "`max_rows` must be 1 or more"),
    ],
)
def test_what_a_query_step_may_not_hold_is_refused_at_save(jobs, args, said):
    assert said in one_step_refused(jobs, "source", profile="local", **args).message


def test_binds_that_are_not_the_query_s_are_refused_before_a_step_runs(jobs, local):
    first = source("source", profile=local, query="SELECT 1 AS id")
    for binds, said in (
        ({}, "no value is given for `region`"),
        ({"regoin": "EU"}, "`regoin` is not"),
    ):
        wrong = source("source", profile=local, query=BY_REGION, binds=binds)
        error = refused(
            went(jobs, first, write("sales.a"), wrong, write("sales.b")), "BIND_MISMATCH"
        )
        assert said in error.message and error.message.startswith("step `s3` (source): ")
    assert all(run["steps"] == [] for run in past(jobs))


def test_a_run_gives_a_bind_a_value_by_its_name(jobs, local):
    step = source("source", profile=local, query=BY_REGION, binds={"region": "EU"})
    steps = (step, write("sales.a", mode="overwrite"))
    ok(went(jobs, *steps))
    assert ids(jobs) == EU
    res = jobs.dispatch("pipeline.run", name="p", vars={"region": "US"})
    assert ok(res)["variables"] == [{"name": "region", "kind": "bind"}]
    assert ids(jobs) == US
    ok(jobs.dispatch("pipeline.run", name="p"))  # and the next run has the document's own
    assert ids(jobs) == EU


def test_a_job_s_answer_blanks_a_given_value_and_its_rows_are_whole(jobs, local):
    query = "SELECT id, region FROM orders WHERE region = :region"
    step = source("source", profile=local, query=query, binds={"region": None})
    ok(save(jobs, step, write("sales.a")))
    given = {"name": "p", "vars": {"region": "EU"}}
    report = ok(jobs.dispatch("pipeline.run", **given, dry_run=True))
    assert {row["region"] for row in report["samples"]["s1"]} == {"<redacted>"}
    ok(jobs.dispatch("pipeline.run", **given))
    rows = jobs.dispatch("dataset.fetch_all", table="sales.a").value.to_pylist()
    assert {row["region"] for row in rows} == {"EU"}


def test_history_says_what_a_job_refused_though_the_document_binds_a_word_of_it(jobs, local):
    """The owner wrote the value in the document, so it is no secret of the call that plans the
    step's: the refusal of the next step is kept as it was told."""
    step = source("source", profile=local, query=BY_REGION, binds={"region": "north"})
    res = went(jobs, step, write("sales.a"), step, write("north.orders"))
    (told,) = res.errors
    assert "north" in told.message and res.status is Status.FAILED
    (kept,) = ok(jobs.dispatch("runs.show", run_id=res.run_id))["result"]["errors"]
    assert kept["message"] == told.message


def test_a_bind_with_no_value_is_given_by_each_run(jobs, local):
    step = source("source", profile=local, query=BY_REGION, binds={"region": None})
    vars = {"least": None}
    ok(save(jobs, step, ("filter", {"expr": "id >= :least"}), write("sales.a"), vars=vars))
    error = refused(jobs.dispatch("pipeline.run", name="p"), "VARIABLE_NOT_GIVEN")
    assert "the variable `least` and the bind `region` have no value" in error.message
    ok(jobs.dispatch("pipeline.run", name="p", vars={"region": "EU", "least": 2}))
    assert ids(jobs) == [3, 4]
    shown = ok(jobs.dispatch("pipeline.show", name="p"))["variables"]
    assert [(v["name"], v["kind"], v["required"]) for v in shown] == [
        ("least", "scalar", True),
        ("region", "bind", True),
    ]
    ok(save(jobs, step, write("sales.none"), name="q"))
    res = jobs.dispatch("pipeline.run", name="q", vars={"region": None})  # it is meant
    assert res.ok and [w.code for w in res.warnings] == ["NULL_VARIABLE"]


@pytest.mark.parametrize("value", [["EU"], float("nan"), b"EU"])
def test_what_no_source_takes_for_a_bind_is_refused(jobs, local, value):
    step = source("source", profile=local, query=BY_REGION, binds={"region": "EU"})
    ok(save(jobs, step, write("sales.a")))
    res = jobs.dispatch("pipeline.run", name="p", vars={"region": value})
    assert "the bind `region` takes text" in refused(res, "INVALID_VARIABLE").message


def test_a_text_for_a_bind_is_the_number_its_step_has(jobs, local):
    """A text is above every number to SQLite, so the query found no row and nothing said so."""
    query = "SELECT id FROM orders WHERE id >= :least"
    step = source("source", profile=local, query=query, binds={"least": 1})
    ok(save(jobs, step, write("sales.a")))
    ok(jobs.dispatch("pipeline.run", name="p", vars={"least": "3.00"}))
    assert ids(jobs) == [3, 4, 5]
    for given, why in (
        ("three", "the bind `least` is a number in the document, and was given text that is none"),
        ("2.12345678901234567891", "the bind `least` takes text, a number"),  # no float has it
    ):
        res = jobs.dispatch("pipeline.run", name="p", vars={"least": given})
        assert why in refused(res, "INVALID_VARIABLE").message


def test_a_number_said_as_text_for_a_bind_is_kept_nowhere(jobs, local):
    """The source is asked with the number, which is not the text that was given."""
    good, bad = (f"SELECT id FROM {table} WHERE id < :most" for table in ("orders", "nowhere"))
    for name, query in (("good", good), ("bad", bad)):
        step = source("source", profile=local, query=query, binds={"most": 1.5})
        ok(save(jobs, step, ("filter", {"expr": "id < :top"}), write("sales.a"),
                vars={"top": 1.5}, name=name))  # fmt: skip
        for dry_run in (True, False):
            given = {"most": "87654321.250", "top": "98765432.10"}
            res = jobs.dispatch("pipeline.run", name=name, vars=given, dry_run=dry_run)
            assert res.ok is (name == "good")
            said = res.to_dict()
            shown = (said["report"] or {}).pop("variable_values", [])
            assert "7654321" not in json.dumps(said) and "8765432" not in json.dumps(said)
            assert bool(shown) is dry_run  # to whoever runs it
    assert everywhere("7654321") == [] and everywhere("8765432") == []


def test_a_bind_of_two_steps_is_shown_with_each_value_it_has(jobs, local):
    query = "SELECT id FROM orders WHERE id = :one"
    steps = [
        source("source", profile=local, query=query, binds={"one": value})
        for value in (1, True, 1, "1")
    ]
    ok(save(jobs, *(each for step in steps for each in (step, write("sales.a")))))
    shown = ok(jobs.dispatch("pipeline.show", name="p"))["variables"]
    assert [repr(v["value"]) for v in shown] == ["1", "True", "'1'"]


def test_a_name_that_is_no_variable_and_no_bind_is_refused_by_its_place(jobs, local):
    step = source("source", profile=local, query=BY_REGION, binds={"region": "EU"})
    ok(save(jobs, step, write("sales.a"), vars={"least": 1}))
    error = refused(
        jobs.dispatch("pipeline.run", name="p", vars={"regio": "x"}), "UNKNOWN_VARIABLE"
    )
    assert "Did you mean `region`?" in error.hint and "variables are `least`" in error.hint
    error = refused(jobs.dispatch("pipeline.run", name="p", vars={MARKER: "x"}), "UNKNOWN_VARIABLE")
    assert MARKER not in f"{error.message}{error.hint}"


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ({"oracle": {"arraysiz": 5}}, "Did you mean `arraysize`?"),
        ({"postgres": {"statement_timeout": 5}}, "Did you mean `statement_timeout_ms`?"),
        ({"oracle": {"arraysize": "many"}}, "arraysize"),
        ({"oracle": {"arraysize": 0}}, "arraysize"),
        ({"postgres": {MARKER: 1}}, "Valid fields: itersize"),
    ],
    ids=str,
)
def test_an_option_of_a_database_is_tested_as_the_pipeline_is_saved(jobs, local, given, said):
    """Also one of another platform than the profile's, as a run would refuse it too."""
    step = source("source", profile=local, query="SELECT id FROM orders", **given)
    error = refused(save(jobs, step, write("sales.a")), "INVALID_CONFIG")
    assert error.message.startswith("step `s1` (source): ") and said in error.hint
    assert MARKER not in f"{error.message}{error.hint}"
    assert ok(jobs.dispatch("pipeline.list"))["pipelines"] == []


def test_the_options_a_database_has_are_kept_and_reach_it(jobs, local):
    given = {"oracle": {"arraysize": 5}, "postgres": {"itersize": 7}}
    step = source("source", profile=local, query="SELECT id FROM orders", **given)
    ok(went(jobs, step, write("sales.a")))
    kept = ok(jobs.dispatch("pipeline.load", name="p"))["document"]["steps"][0]["args"]
    assert {name: kept[name] for name in given} == given


def test_no_variable_of_the_pipeline_reaches_a_source(jobs, local):
    """Not by a name both have, and not as text: `:region` is the query's own bind."""
    step = source("source", profile=local, query=BY_REGION, binds={"region": "EU"})
    error = refused(save(jobs, step, write("sales.a"), vars={"Region": "US"}), "INVALID_PIPELINE")
    assert "bind `region` has the name of the variable `Region`" in error.message
    unbound = source("source", profile=local, query=BY_REGION)
    error = refused(
        save(jobs, unbound, write("sales.a"), vars={"region": "US"}), "INVALID_PIPELINE"
    )
    assert "`query` names the variable `region`, and no variable reaches a source" in error.message
    ok(save(jobs, unbound, write("sales.a"), vars={"area": "US"}))
    refused(jobs.dispatch("pipeline.run", name="p"), "BIND_MISMATCH")
    text = "SELECT ':region' AS said FROM orders WHERE id = 1 -- not :region"
    said = source("source", profile=local, query=text)
    ok(save(jobs, said, write("sales.a"), vars={"region": "US"}))
    ok(jobs.dispatch("pipeline.run", name="p"))
    assert rows(jobs) == [{"said": ":region"}]


def test_a_value_given_for_a_bind_is_kept_nowhere(jobs, local):
    step = source("source", profile=local, query=BY_REGION, binds={"region": None})
    broken = source(
        "source", profile=local, query="SELECT * FROM nowhere WHERE a = :b", binds={"b": None}
    )
    ok(save(jobs, step, write("sales.a"), broken, write("sales.b")))
    res = jobs.dispatch(
        "pipeline.run", name="p", vars={"region": f"{MARKER}-1", "b": f"{MARKER}-2"}
    )
    assert res.status is Status.FAILED
    assert MARKER not in json.dumps(res.to_dict())
    jobs.dispatch(
        "pipeline.run", name="p", dry_run=True, vars={"region": f"{MARKER}-1", "b": MARKER}
    )
    assert everywhere(MARKER) == []


def test_a_dry_run_reads_the_first_rows_and_a_step_s_own_most_still_holds(jobs, local):
    every = source("source", profile=local, query="SELECT id FROM orders ORDER BY id")
    few = source("source", profile=local, query="SELECT id FROM orders ORDER BY id", max_rows=2)
    document = chain(every, few)
    res = jobs.dispatch("pipeline.run", document=document, dry_run=True, rows=3)
    assert res.ok, res.errors
    assert [(step["rows"], step["first_rows"]) for step in res.report["steps"]] == [
        (3, 3),
        (2, None),
    ]
    assert [w.code for w in res.warnings] == ["FIRST_ROWS_ONLY"]
    ok(went(jobs, few, write("sales.a")))
    assert ids(jobs) == [1, 2]


WRONG = {
    "a scope that is not there": (
        source("file", scope="rwa", path="a.csv"),
        "SCOPE_NOT_FOUND",
    ),
    "a path out of its scope": (
        source("file", scope="raw", path="../a.csv"),
        "PATH_OUTSIDE_SCOPE",
    ),
    "a file that is not there": (source("file", scope="raw", path="no.csv"), "FILE_NOT_FOUND"),
    "a database's profile": (
        source("source", profile="locla", query="select 1 as id"),
        "PROFILE_NOT_FOUND",
    ),
    "an API's profile": (source("api", profile="cmr", path="v1"), "PROFILE_NOT_FOUND"),
    "a profile of another environment": (
        source("api", profile="live", path="v1"),
        "PROFILE_WRONG_ENVIRONMENT",
    ),
    "a lookup": (source("api", profile="crm", path="v1/{{lookup:nope}}"), "LOOKUP_NOT_FOUND"),
    "a table": (source("lake", table="sales.nope"), "TABLE_NOT_FOUND"),
    "a lake": (source("lake", table="sale.orders"), "LAKE_NOT_FOUND"),
}


@pytest.mark.parametrize("what", WRONG)
def test_a_dry_run_says_what_a_real_run_says_is_wrong(jobs, local, api, raw, what):
    """The plan's refusal is lost on no step: it is what its call is answered with in the job."""
    raw("a.csv", "id\n1\n")
    settings = {"base_url": "https://api.test/base", "login": "none"}
    add_profile(jobs, "live", "http", settings=settings, environment="prod")
    step, code = WRONG[what]
    # beside a step that has nothing wrong, so that the run is a job whatever this one is
    fine = source("file", scope="raw", path="a.csv")
    ok(jobs.dispatch("pipeline.save", document=chain(step, fine)))
    real = refused(jobs.dispatch("pipeline.run", name="p"), code)
    dry = refused(jobs.dispatch("pipeline.run", name="p", dry_run=True), code)
    assert (dry.message, dry.category) == (real.message, real.category)

    def way_out(hint: str) -> str:  # without the run it names, which is each one's own
        return hint.partition(" (child run ")[0]

    assert way_out(dry.hint) == way_out(real.hint)


def test_a_dry_run_reads_an_api_s_file_with_its_login(jobs, api):
    """The download is a call of its own that a dry run, elsewhere, plans without the secret."""
    api.on("/base/v1", http_answer(b"id\n1\n2\n", content_type="text/csv"))
    document = chain(source("api", profile="crm", path="v1", format="csv"), write("sales.a"))
    res = ok(jobs.dispatch("pipeline.run", document=document, dry_run=True))
    assert res["samples"]["s1"] == [{"id": 1}, {"id": 2}]


# -- api ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ({"paginate": {"style": "page", "parm": "p"}}, "Did you mean `param`?"),
        ({"paginate": {"style": "cursor"}}, "`path`"),
        ({"paginate": {"style": "link_header"}, "format": "csv"}, "Leave out `paginate`"),
        ({"csv": {"delimiter": ";"}}, "Remove `csv`"),
        ({"format": "csv", "csv": {"delimeter": ";"}}, "Did you mean `delimiter`?"),
    ],
)
def test_the_options_of_a_request_are_refused_at_save(jobs, args, said):
    assert said in one_step_refused(jobs, "api", profile="crm", path="v1", **args).hint


def test_a_request_is_filled_from_its_binds_and_pages_are_read_to_the_end(jobs, api):
    api.on(
        "/base/v1/HN/orders",
        http_answer([{"id": 1}]),
        http_answer([{"id": 2}]),
        http_answer([]),
    )
    step = source(
        "api",
        profile="crm",
        path="v1/{{branch}}/orders",
        params={"since": "{{since}}"},
        binds={"branch": None, "since": "2026-01-01"},
        paginate={"style": "page", "param": "page"},
    )
    ok(went(jobs, step, write("sales.a"), vars={"branch": "HN"}))
    assert ids(jobs) == [1, 2]
    assert api.query(0) == [("since", "2026-01-01"), ("page", "1")]


def test_a_lookup_fills_a_request_and_a_variable_does_not(jobs, api):
    ok(jobs.dispatch("lookups.set", name="branch", data="HN"))
    api.on("/base/v1/HN", http_answer([{"id": 1}]))
    step = source("api", profile="crm", path="v1/{{lookup:branch}}")
    ok(went(jobs, step, write("sales.a")))
    assert ids(jobs) == [1]
    unbound = source("api", profile="crm", path="v1/{{since}}")
    refused(save(jobs, unbound, write("sales.a"), vars={"since": "HN"}), "INVALID_PIPELINE")
    ok(save(jobs, unbound, write("sales.a"), vars={"until": "HN"}))
    refused(jobs.dispatch("pipeline.run", name="p"), "BIND_MISMATCH")
    assert api.targets == ["/base/v1/HN"]


def test_two_files_of_an_api_do_not_take_each_other_s_place(jobs, api):
    """Each is downloaded into the run's one temp scope before it is read."""
    api.on("/base/a", http_answer(b"id\n1\n", content_type="text/csv"))
    api.on("/base/b", http_answer(b"id\n2\n", content_type="text/csv"))
    steps = [
        {"id": step, **source("api", profile="crm", path=path, format="csv")}
        for step, path in (("response", "a"), ("s2", "b"))
    ]
    both = {"id": "both", "op": "union", "args": {}, "inputs": ["response", "s2"]}
    ok(went(jobs, *steps, both, write("sales.a")))
    assert sorted(ids(jobs)) == [1, 2]


# -- a source that is cut ------------------------------------------------------------------------


@pytest.mark.parametrize("status", [Status.PARTIAL, Status.SUCCESS])
def test_a_source_that_gives_a_part_fails_the_run_and_writes_nothing(jobs, monkeypatch, status):
    """The three sources of today give every row or fail, so this one is made up: it says so."""
    fetch_all = handler_of("distant.fetch_all")
    whole = fetch_all.on_handle

    def cut(self: Any, request: Any) -> Any:
        done = whole(self, request)
        warning = Issue(TRUNCATED, "it stopped at 25 rows", "Ask for fewer.")
        return dataclasses.replace(done, status=status, warnings=(*done.warnings, warning))

    monkeypatch.setattr(fetch_all, "on_handle", cut)
    before = lake_files(jobs)
    res = went(jobs, ("far", {"n": 25}), write("sales.orders", mode="overwrite"))
    error = refused(res, "SOURCE_TRUNCATED")
    assert error.message.startswith("step `s1` (far): ") and "max_rows=" in error.hint
    assert lake_files(jobs) == before
    dry = jobs.dispatch("pipeline.run", name="p", dry_run=True, rows=5)
    assert dry.ok, dry.errors  # its cap is the dry run's own
    capped = went(jobs, ("far", {"n": 25, "max_rows": 10}), write("sales.a"))
    assert capped.ok and len(ids(jobs)) == 10


def test_a_source_that_breaks_after_a_million_rows_leaves_nothing_in_a_lake(jobs, local):
    breaks = (
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i <= 1000000) "
        "SELECT i AS id, CASE WHEN i > 1000000 THEN abs(-9223372036854775807 - 1) END AS x FROM n"
    )
    ok(
        went(
            jobs, source("source", profile=local, query="SELECT 1 AS id, 2 AS x"), write("sales.a")
        )
    )
    before = lake_files(jobs)
    res = went(jobs, source("source", profile=local, query=breaks), write("sales.a"))
    assert res.status is Status.FAILED and res.errors[0].message.startswith("step `s1` (source): ")
    assert lake_files(jobs) == before and temp_scopes(jobs) == []
    assert past(jobs)[0]["steps"][0]["error"] is not None


# -- what comes in -------------------------------------------------------------------------------


def test_a_file_that_is_emptied_while_it_is_read_leaves_nothing_in_a_lake(jobs, raw, monkeypatch):
    """What was read before is a part of it, though each of its rows is whole."""
    raw("a.csv", "id\n" + "\n".join(str(n) for n in range(400_000)) + "\n")
    batches = CsvFile.batches

    def emptied(self: CsvFile) -> Any:
        for row, batch in batches(self):
            os.truncate(self.item.os_path(), 0)
            yield row, batch

    ok(save(jobs, source("file", scope="raw", path="a.csv"), write("sales.a")))
    before = lake_files(jobs)
    with monkeypatch.context() as m:
        m.setattr(CsvFile, "batches", emptied)
        e = refused(jobs.dispatch("pipeline.run", name="p"), "SOURCE_CHANGED")
    assert "a.csv changed while it was read" in e.message
    assert lake_files(jobs) == before and temp_scopes(jobs) == []


def test_the_types_of_a_file_reach_the_lake_as_they_are(jobs, raw):
    table = pa.table(
        {
            "amount": pa.array([Decimal("1234567890123456789012345678.0123456789"), None]),
            "at": pa.array([dt.datetime(2026, 3, 1, 12, 30, 0, 1, dt.UTC)] * 2),
            "day": pa.array([dt.date(1, 1, 1), dt.date(9999, 12, 31)]),
            "none": pa.array([None, None], pa.string()),
            "text": pa.array(["\u00e9\x00\u200b", ""]),
            "big": pa.array([2**63 - 1, -(2**63)]),
            "raw": pa.array([b"\x00\xff", b""]),
        }
    )
    raw("odd.parquet", "")
    folder = Path(ok(jobs.dispatch("storage.path", scope="raw"))["path"])
    pq.write_table(table, folder / "odd.parquet")
    step = source("file", scope="raw", path="odd.parquet")
    ok(went(jobs, step, write("sales.a"), ("filter", {"expr": "is_null(none)"}), write("sales.b")))
    for name in ("sales.a", "sales.b"):
        assert rows(jobs, name) == table.to_pylist()
        read = jobs.dispatch("dataset.fetch_all", table=name).value.schema
        assert read.field("amount").type == pa.decimal128(38, 10), name


@pytest.mark.parametrize("again", ["amount", "Amount"])
def test_a_column_that_comes_twice_is_refused(jobs, local, again):
    query = f"SELECT 1 AS amount, 2 AS {again}"
    before = lake_files(jobs)
    res = went(jobs, source("source", profile=local, query=query), write("sales.a"))
    assert res.errors[0].code in ("DUPLICATE_COLUMNS", "DUPLICATE_COLUMN"), res.errors
    assert lake_files(jobs) == before


def test_an_answer_with_no_records_and_no_columns_is_refused(jobs, api):
    api.on("/base/v1", http_answer([]))
    before = lake_files(jobs)
    refused(went(jobs, source("api", profile="crm", path="v1"), write("sales.a")), "NO_RECORDS")
    assert lake_files(jobs) == before


# -- who may ask -----------------------------------------------------------------------------------


def test_two_sources_of_two_environments_are_not_in_one_run(jobs, app_db):
    with inline_session(environment="prod") as s:
        for name, tag in (("live", "prod"), ("trial", "test"), ("any", None)):
            its = {"settings": {"path": str(app_db)}, "classification": "internal"}
            add_profile(s, name, "sqlite", environment=tag, **its)
        one, two, three = (
            source("source", profile=name, query="SELECT 1 AS id")
            for name in ("live", "any", "trial")
        )
        ok(went(s, one, write("sales.a"), two, write("sales.b")))
        before = lake_files(s)
        res = went(s, one, write("sales.a"), three, write("sales.b"))
        assert not res.ok and res.errors[0].message.startswith("step `s3` (source): ")
        assert res.errors[0].code == "PROFILE_WRONG_ENVIRONMENT", res.errors
        assert past(s)[0]["steps"] == [] and lake_files(s) == before


def test_rows_too_strict_for_their_lake_are_refused_before_a_source_is_asked(jobs, api):
    add_profile(
        jobs,
        "secretive",
        "http",
        settings={"base_url": "https://api.test"},
        classification="restricted",
    )
    res = went(jobs, source("api", profile="secretive", path="v1"), write("sales.a"))
    refused(res, "CLASSIFICATION_BLOCKED")
    assert api.sent == []
    res = jobs.dispatch("pipeline.run", name="p", allow_classification="restricted")
    assert not res.ok and api.targets == ["/v1"]  # now it is asked, and has no such path


def test_a_source_is_no_direct_function(jobs):
    table = pa.table({"id": [1]})
    for name in ("file", "source", "api"):
        with pytest.raises(HandlerError) as e:
            getattr(jobs.pipeline, name)(table)
        assert e.value.hint


def test_ctrl_c_in_a_source_ends_the_run_and_what_was_written_stays(jobs, api):
    asked = threading.Event()

    def answer(_request: Any) -> Any:
        """Never comes. It waits where Python hears a Ctrl-C, as this worker is this process: one
        that is stuck in a driver is killed, in tests/unit/runtimes/test_pipeline_jobs.py."""
        asked.set()
        until = time.monotonic() + 60
        while time.monotonic() < until:
            time.sleep(0.01)
        return http_answer([])

    api.on("/base/v1/orders", answer)
    asks = source("api", profile="crm", path="v1/orders")
    ok(save(jobs, LAKE, write("sales.a"), asks, write("sales.b")))
    with ctrl_c(asked.is_set) as stop:
        jobs.dispatch("pipeline.run", name="p")
    assert stop.after < 15
    (run,) = past(jobs)
    assert run["status"] == "cancelled" and [w["table"] for w in run["writes"]] == ["sales.a"]
    assert ids(jobs) == list(range(6)) and temp_scopes(jobs) == []


def test_explain_shows_a_run_with_a_source_as_the_job_it_is(jobs, local):
    ok(save(jobs, source("source", profile=local, query="SELECT 1 AS id"), write("sales.a")))
    report = ok(jobs.dispatch("runtimes.explain", operation="pipeline.run", params={"name": "p"}))
    assert report["runs_in"] == "runtime"
    assert {"dataset.write", "db.fetch_all"} <= set(report["children"])
    assert report["profiles"] == ["local"] and "artifacts.ensure" in report["writes"]
