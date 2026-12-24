"""A variable's value is in no result's words, no error, no run, no log and no file. A marker is
given to runs that succeed and that fail, in the right place and in the wrong one; then every
result, everything logged or written to fd 1 and 2, and every byte under TOFT_HOME is searched
for it. What is written in the document is its owner's saved text, and is kept with it. Only the
answer of a dry run shows the values, to whoever runs it."""

from __future__ import annotations

import dataclasses
import json
import logging
import sys
from typing import Any

import pytest

from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home

from .conftest import ok, refused
from .running import Look, chain, ids, orders, run

MARKER = "SECRET123-of-a-run"
SHOWN = "variable_values"
LAKE = ("lake", {"table": "sales.orders"})


def text_of(res: ExecutionResult) -> str:
    issues = " ".join(f"{i.message} {i.hint}" for i in (*res.errors, *res.warnings))
    return json.dumps(res.to_dict(), default=str) + repr(res) + issues


def everywhere(marker: str) -> list[str]:
    """The files under TOFT_HOME that hold the marker: catalogs, lakes, logs and temp scopes. A
    lock's file is empty, and on Windows not to be read while it is held."""
    files = [p for p in sorted(toft_home().rglob("*")) if p.is_file()]
    found = [p for p in files if p.suffix != ".lock"]
    assert any("_delta_log" in p.parts for p in found) and any(p.suffix == ".sqlite" for p in found)
    assert all(p.stat().st_size <= 1 for p in files if p.suffix == ".lock")
    return [str(p) for p in found if marker.encode() in p.read_bytes()]


def kept_as(s: Any, name: str, expr: str, **vars: Any) -> None:
    steps = (LAKE, ("filter", {"expr": expr}), ("write", {"table": f"sales.{name}"}))
    ok(s.dispatch("pipeline.save", document=chain(*steps, name=name, vars=vars)))


def test_no_run_of_a_pipeline_writes_a_variable_s_value_anywhere(lakes, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    kept_as(lakes, "good", "note != :since", since=None)
    kept_as(lakes, "cast", "cast(:since, 'integer') == id", since=None)
    kept_as(lakes, "types", "day > :since", since=None)
    kept_as(lakes, "pattern", "regexp_extract(note, :since) == 'a'", since=None)
    broken = chain(LAKE, ("raw", {"sql": "SELECT nope, $since FROM {0}"}), name="broken",
                   vars={"since": None})  # fmt: skip
    ok(lakes.dispatch("pipeline.save", document=broken))
    cases: dict[str, dict[str, Any]] = {
        "good": {"name": "good"},
        "cast": {"name": "cast"},
        "types": {"name": "types"},
        "pattern": {"name": "pattern", "vars": {"since": f"({MARKER}"}},
        "broken": {"name": "broken"},
        "unknown": {"name": "good", "vars": {"sinse": MARKER}},
        "one-more": {"name": "good", "vars": {"since": MARKER, "day": MARKER}},
        "value-as-name": {"name": "good", "vars": {MARKER: 1, f"since={MARKER}": 2}},
        "list": {"name": "good", "vars": {"since": [MARKER]}},
        "object": {"name": "good", "vars": {"since": {"a": MARKER}}},
        "no-pipeline": {"name": "gone"},
        "no-revision": {"name": "good", "rev": 9},
        "with-rows": {"name": "good", "rows": 5},
        "not-a-dict": {"name": "good", "vars": MARKER},
        "pairs": {"name": "good", "vars": [f"since={MARKER}"]},
    }
    results: dict[str, ExecutionResult] = {}
    for case, given in cases.items():
        for dry_run in (False, True):
            params = {"vars": {"since": MARKER}, "dry_run": dry_run, **given}
            res = results[f"{case} {dry_run}"] = lakes.dispatch("pipeline.run", **params)
            explain = {"operation": "pipeline.run", "params": params}
            results[f"explain {case} {dry_run}"] = lakes.dispatch("runtimes.explain", **explain)
            results[f"show {case} {dry_run}"] = lakes.dispatch("runs.show", run_id=res.run_id)
            again = lakes.dispatch("runs.rerun", run_id=res.run_id)
            results[f"rerun {case} {dry_run}"] = again
        saved = {"name": case, "operation": "pipeline.run", "params": params}
        results[f"preset {case}"] = lakes.dispatch("runs.preset_save", **saved)
    results["runs"] = lakes.dispatch("runs.list", limit=200)
    results["found"] = lakes.dispatch("runs.list", limit=200, search=MARKER[:9])
    results["past"] = lakes.dispatch("pipeline.runs", name="good")
    good = {
        what.split()[0] for what, r in results.items() if r.ok and r.operation == "pipeline.run"
    }
    assert "good" in good and ids(lakes, "sales.good") == list(range(6))
    codes = {r.errors[0].code for r in results.values() if r.errors}
    assert {"SQL_ERROR", "UNKNOWN_VARIABLE", "INVALID_VARIABLE", "INVALID_PARAMS"} <= codes
    # a dry run shows whoever runs it the values, in one place, and nothing else ever does
    dry = {what for what, res in results.items() if MARKER in str(res.report.get(SHOWN))}
    assert "good True" in dry and dry <= {f"{case} True" for case in cases}
    for what, res in results.items():
        rest = {key: value for key, value in res.report.items() if key != SHOWN}
        assert MARKER not in text_of(dataclasses.replace(res, report=rest)), what
    assert MARKER not in caplog.text
    out, err = capfd.readouterr()
    assert MARKER not in out + err
    assert everywhere(MARKER) == []


def test_a_value_that_a_step_s_own_code_says_is_taken_out_of_history(lakes):
    """`vars` are bound values: whatever quotes one, the Dispatcher takes it out."""

    def says(folder: Any) -> None:
        print(f"wrote {MARKER}", file=sys.stderr)
        raise HandlerError(ErrorCategory.EXTERNAL, "SAID_SO", f"no room for {MARKER}", "Ask.")

    Look.act = says
    res = run(lakes, LAKE, ("filter", {"expr": "note != :v"}), ("look", {}), vars={"v": MARKER})
    assert res.errors[0].code == "SAID_SO"
    log = ok(lakes.dispatch("runs.log", run_id=res.run_id))["log"]
    shown = text_of(lakes.dispatch("runs.show", run_id=res.run_id))
    assert "wrote <redacted>" in log and "no room for <redacted>" in shown
    assert everywhere(MARKER) == []


def test_a_re_run_takes_the_values_again_and_keeps_none(lakes):
    kept_as(lakes, "good", "id > :least", least=None)
    first = lakes.dispatch("pipeline.run", name="good", vars={"least": 4})
    ok(first)
    error = refused(lakes.dispatch("runs.rerun", run_id=first.run_id), "MISSING_PARAMS")
    assert "`vars`" in error.message
    more = {"params": {"vars": {"least": 3}}}
    assert lakes.dispatch("runs.rerun", run_id=first.run_id, **more).ok
    assert sorted(ids(lakes, "sales.good")) == [4, 5, 5]


def test_a_run_with_no_variables_is_re_run_as_it_was(lakes):
    ok(lakes.dispatch("pipeline.save", document=chain(LAKE, ("write", {"table": "sales.b"}))))
    first = lakes.dispatch("pipeline.run", name="p")
    assert lakes.dispatch("runs.rerun", run_id=first.run_id).ok
    assert len(ids(lakes, "sales.b")) == 12


def test_a_text_written_in_the_document_is_kept_with_it_and_not_in_run_history(lakes, capfd):
    """It is what the owner saved, so the pipeline, its artifact and a diff show it. A run of
    the pipeline tells its name and revision."""
    kept_as(lakes, "own", f"note != '{MARKER}'")
    kept_as(lakes, "own", f"note != '{MARKER}' and id > 1")
    res = lakes.dispatch("pipeline.run", name="own")
    ok(res)
    shown = lakes.dispatch("pipeline.show", name="own")
    assert MARKER in json.dumps(shown.to_dict())
    assert MARKER in json.dumps(ok(lakes.dispatch("pipeline.diff", name="own", a=1, b=2)))
    assert MARKER not in text_of(res)
    runs = ok(lakes.dispatch("runs.list", limit=200))["runs"]
    for past in runs:
        assert MARKER not in text_of(lakes.dispatch("runs.show", run_id=past["run_id"])), past
    assert {p.rsplit("catalogs", 1)[-1].strip("\\/") for p in everywhere(MARKER)} <= {
        "pipeline.sqlite",
        "pipeline.sqlite-wal",
    }


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_variable_that_has_no_value_is_refused_and_a_null_given_is_said(lakes, dry_run):
    """A comparison with null is never true, so either would keep no rows and say nothing."""
    kept_as(lakes, "x", "id > :least", least=None)
    res = lakes.dispatch("pipeline.run", name="x", dry_run=dry_run)
    error = refused(res, "VARIABLE_NOT_GIVEN")
    assert "`least`" in error.message and "--var least=VALUE" in error.hint
    assert ("p.dry_run(vars={'least': ...})" if dry_run else "p.run(least=...)") in error.hint
    res = lakes.dispatch("pipeline.run", name="x", vars={"least": None}, dry_run=dry_run)
    assert res.ok and [w.code for w in res.warnings] == ["NULL_VARIABLE"]
    assert "(is_null(:least) or ...)" in res.warnings[0].hint
    assert res.report["steps"][1]["rows"] == 0
    # what the hint says of a test for it holds
    kept_as(lakes, "y", "is_null(:least) or id > :least", least=None)
    res = lakes.dispatch("pipeline.run", name="y", vars={"least": None}, dry_run=dry_run)
    assert res.report["steps"][1]["rows"] == 6


def test_a_variable_takes_what_a_notebook_and_json_have_and_a_table_none(lakes):
    import datetime as dt
    from decimal import Decimal

    kept_as(lakes, "x", "day >= :since and amount < :most", since=None, most=5)
    given = {"since": dt.date(2026, 3, 4), "most": Decimal("4.5")}
    assert ok(lakes.dispatch("pipeline.run", name="x", vars=given))["steps"][1]["rows"] == 2
    given = {"since": "2026-03-04"}
    assert ok(lakes.dispatch("pipeline.run", name="x", vars=given))["steps"][1]["rows"] == 2
    res = lakes.dispatch("pipeline.run", name="x", vars={"since": orders(2)})
    assert res.status == "failed" and res.errors[0].hint


def test_a_list_variable_has_the_document_s_values_or_a_list_of_the_run_s(lakes):
    kept_as(lakes, "x", "id in :few", few=[1, 2])
    one = lakes.dispatch("pipeline.run", name="x", vars={"few": 1})
    assert "`few` takes a list" in refused(one, "INVALID_VARIABLE").message
    assert ok(lakes.dispatch("pipeline.run", name="x"))["steps"][1]["rows"] == 2
    given = {"few": [3]}
    assert ok(lakes.dispatch("pipeline.run", name="x", vars=given))["steps"][1]["rows"] == 1
