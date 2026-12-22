"""A bound value is in no result's words, no error, no run, no log and no file. A marker is
given as a bind to every verb, succeeding and refused, right and in the wrong place; then every
result, every run and log row, everything logged or written to fd 1 and 2, and every byte under
TOFT_HOME is searched for it. A literal in the saved SQL is the owner's text and is kept: with
the query, and by db's run of it."""

from __future__ import annotations

import json
import logging

from toft.contracts import ExecutionResult
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import add_profile, inline_session

from .conftest import MODULES, save

BOUND = "bound-4e1c-Value"
SQL = "SELECT id FROM orders WHERE region = :region OR :region IS NOT NULL ORDER BY id"


def text_of(res: ExecutionResult) -> str:
    issues = " ".join(f"{i.message} {i.hint}" for i in (*res.errors, *res.warnings))
    return json.dumps(res.to_dict(), default=str) + repr(res) + issues


def run_rows(s) -> str:
    with RunCatalog.for_tenant(s.context) as cat:
        rows = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    return json.dumps(rows, default=str)


def everywhere() -> list[str]:
    """The files under TOFT_HOME that hold the marker, its temp scopes included."""
    found = (p for p in sorted(toft_home().rglob("*")) if p.is_file())
    return [str(p) for p in found if BOUND.encode() in p.read_bytes()]


def test_no_run_of_a_saved_query_writes_a_bound_value_anywhere(app_db, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    results: dict[str, ExecutionResult] = {}
    with inline_session(modules=MODULES) as s:
        add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
        add_profile(s, "gone", "sqlite", settings={"path": str(app_db.with_name("no.db"))})
        save(s, sql=SQL)
        save(s, name="broken", sql="SELECT nothing FROM orders WHERE region = :region")
        save(s, name="write", sql="DELETE FROM orders WHERE region = :region")
        save(s, name="other", sql=SQL, engine="oracle")
        cases = {
            "good": {"name": "orders"},
            "wrong-bind": {"name": "orders", "binds": {"regoin": BOUND}},
            "one-more": {"name": "orders", "binds": {"region": BOUND, "day": BOUND}},
            "value-as-name": {"name": "orders", "binds": {BOUND: 1, f"region={BOUND}": 2}},
            "no-value": {"name": "orders", "binds": {"region": [BOUND]}},
            "db-error": {"name": "broken"},
            "no-query": {"name": "write"},
            "other-engine": {"name": "other"},
            "no-database": {"name": "orders", "profile": "gone"},
            "no-revision": {"name": "orders", "rev": 9},
        }
        for case, given in cases.items():
            for verb in ("fetch_one", "fetch_all", "fetch_many"):
                params = {"profile": "local", "binds": {"region": BOUND}, **given}
                if verb == "fetch_many":
                    params["size"] = 2
                res = results[f"{verb} {case}"] = s.dispatch(f"query.{verb}", **params)
                if verb == "fetch_many" and res.ok:
                    results["next"] = s.next_batch(res.run_id, 1)
                    results["close"] = s.close_cursor(res.run_id)
        rows = run_rows(s)
    good = {what for what, res in results.items() if res.ok}
    assert good == {"fetch_one good", "fetch_all good", "fetch_many good", "next", "close"}
    assert results["fetch_all good"].value.num_rows == 5  # the database got the value
    for what, res in results.items():
        assert BOUND not in text_of(res), what
    assert BOUND not in rows and BOUND not in caplog.text
    out, err = capfd.readouterr()
    assert BOUND not in out + err
    assert everywhere() == []
    names = {res.errors[0].code for res in results.values() if not res.ok}
    assert {"BIND_MISMATCH", "ENGINE_MISMATCH", "READ_ONLY_SQL", "QUERY_NOT_FOUND"} <= names


def test_a_literal_in_the_saved_sql_is_the_owner_s_text_and_is_kept(app_db):
    literal = "literal-77-of-the-owner"
    with inline_session(modules=MODULES) as s:
        add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
        save(s, sql=f"SELECT id FROM orders WHERE region = '{literal}'")
        assert s.dispatch("query.fetch_all", name="orders", profile="local").ok
        shown = s.dispatch("query.show", name="orders").report["sql"]
        rows = run_rows(s)
    assert literal in shown and literal in rows
