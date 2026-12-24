"""A value given for a run may be any word, one of the run's own too: its lake, its table, a step.
It is taken out of what a source or a driver says, and never out of the names the run goes by."""

from __future__ import annotations

import json
from typing import Any

import pytest

from .conftest import ok
from .running import chain
from .test_run_as_a_job import linked, past, write
from .test_run_values import everywhere
from .test_steps_sources import rows, save, source

ECHO = "SELECT id, :w AS w FROM orders ORDER BY id"
STEPS = [("load", "source", 5, None), ("s2", "write", 5, None)]
WORDS = ["sales", "sales.a", "a", "load", "s2", "write", "steps", "rows", "table", "success",
         "internal", "p", "2026", 5,
         # and the params of the writes main makes for it
         "name", "type", "kind", "id", "tags", "description", "classification", "source",
         "target"]  # fmt: skip


def named(step: dict[str, Any], id_: str) -> dict[str, Any]:
    return {**step, "id": id_}


def document(binds: dict[str, Any], table: str = "sales.a") -> dict[str, Any]:
    made = chain(source("source", profile="local", query=ECHO, binds=binds), write(table))
    made["steps"][0]["id"] = "load"
    made["steps"][1]["inputs"] = ["load"]
    return made


@pytest.mark.parametrize("value", WORDS, ids=repr)
def test_a_value_that_is_a_word_of_the_run_s_own_changes_nothing_of_it(jobs, local, value):
    ok(jobs.dispatch("pipeline.save", document=document({"w": None})))
    res = jobs.dispatch("pipeline.run", name="p", vars={"w": value})
    assert (res.status, res.errors, res.warnings) == ("success", (), ())
    wrote = [{"step": "s2", "table": "sales.a", "version": 0, "rows": 5}]
    (run,) = past(jobs)
    for told in (res.report, run):
        assert [(s["id"], s["op"], s["rows"], s["error"]) for s in told["steps"]] == STEPS
        assert [dict(line) for line in told["writes"]] == wrote
    assert res.report["name"] == "p" and dict(res.metrics) == {"steps": 2, "rows": 5}
    # its new table has its artifact, and the link to the run
    assert linked(jobs, "sales.a") == [f"run:{res.run_id}"]
    assert {row["w"] for row in rows(jobs)} == {value}
    # what a source says is covered all the same
    dry = ok(jobs.dispatch("pipeline.run", name="p", vars={"w": value}, dry_run=True))
    if isinstance(value, str):
        assert {row["w"] for row in dry["samples"]["load"] if "w" in row} <= {"<redacted>"}
        assert value not in [cell for row in dry["samples"]["load"] for cell in row.values()]


def test_the_runs_it_makes_are_kept_with_the_names_of_their_params(jobs, local):
    """Those the job made itself (the read, the write into the lake) as those main did."""

    def kept(value: str) -> dict[str, set[str]]:
        res = jobs.dispatch("pipeline.run", name="p", vars={"w": value})
        children = ok(jobs.dispatch("runs.show", run_id=res.run_id))["children"]
        shown = [ok(jobs.dispatch("runs.show", run_id=c["run_id"])) for c in children]
        return {run["operation"]: set(run["params"]) for run in shown}

    ok(jobs.dispatch("pipeline.save", document=document({"w": None})))
    kept("the table is new")
    named = kept("no param's name")
    assert {"db.fetch_all", "dataset.write"} <= named.keys()
    for value in ("sql", "binds", "mode", "table"):
        assert kept(value) == named


def test_a_year_in_a_new_table_s_name_is_a_name(jobs, local):
    ok(jobs.dispatch("pipeline.save", document=document({"w": None}, "sales.orders_2026")))
    res = jobs.dispatch("pipeline.run", name="p", vars={"w": "2026"})
    assert (res.status, res.errors) == ("success", ())
    assert past(jobs)[0]["writes"][0]["table"] == "sales.orders_2026"
    assert linked(jobs, "sales.orders_2026") == [f"run:{res.run_id}"]


def test_a_constant_of_the_document_is_no_secret(jobs, local):
    ok(jobs.dispatch("pipeline.save", document=document({"w": "sales"})))
    res = jobs.dispatch("pipeline.run", name="p")
    assert (res.status, res.errors) == ("success", ())
    dry = ok(jobs.dispatch("pipeline.run", name="p", dry_run=True))
    assert {row["w"] for row in dry["samples"]["load"]} == {"sales"}
    # but the same text given for the run is one
    dry = ok(jobs.dispatch("pipeline.run", name="p", dry_run=True, vars={"w": "sales"}))
    assert {row["w"] for row in dry["samples"]["load"]} == {"<redacted>"}
    dry = ok(jobs.dispatch("pipeline.run", name="p", dry_run=True, vars={"w": "MARKER-2"}))
    assert {row["w"] for row in dry["samples"]["load"]} == {"<redacted>"}
    assert everywhere("MARKER-2") == []


def test_a_source_that_fails_says_a_constant_as_it_is_and_a_given_value_never(jobs, local):
    query = "SELECT json_extract(:w, '$.a') AS x FROM orders"
    ok(save(jobs, source("source", profile=local, query=query, binds={"w": "not json"}),
            write("sales.a")))  # fmt: skip
    for given in ({}, {"w": "SECRET-words"}):
        res = jobs.dispatch("pipeline.run", name="p", vars=given)
        said = json.dumps(res.to_dict(), default=str)
        assert not res.ok and "SECRET-words" not in said
        assert "step `s1` (source): " in res.errors[0].message
