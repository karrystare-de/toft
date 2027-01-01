"""A saved query over the lake tables (`--engine lakes`): all that a saved query has, run by the
dataset module with no profile."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from datetime import date

import pyarrow as pa
import pytest

import toft_dataset
import toft_db
import toft_query
from toft.contracts import Status
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.session import Session
from toft.testing import answer_prompts, inline_session, tenant_cli

from .conftest import files, ok, refused, save

MODULES = (toft_db.MODULE, toft_query.MODULE, toft_dataset.MODULE)
BOUND = "bound-4e1c-Value"
OF_REGION = "SELECT id, amount FROM sales.orders WHERE region = $region ORDER BY id"
VERBS = ("fetch_one", "fetch_all", "fetch_many")
EU = [{"id": 1, "amount": 10.5}, {"id": 3, "amount": 3.25}, {"id": 4, "amount": 8.0}]


def with_orders(s: Session) -> Session:
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
    rows = pa.table(
        {
            "id": pa.array([1, 2, 3, 4, 5], pa.int64()),
            "region": ["EU", "US", "EU", "EU", "US"],
            "amount": [10.5, 7.0, 3.25, 8.0, 1.0],
            "day": pa.array([date(2026, 11, d) for d in (1, 2, 3, 29, 30)], pa.date32()),
        }
    )
    assert s.dispatch("dataset.write", rows, table="sales.orders").ok
    return s


@pytest.fixture
def s() -> Iterator[Session]:
    """Tenant t with the lake `sales` and its table `orders`."""
    with inline_session(modules=MODULES) as session:
        yield with_orders(session)


@pytest.fixture
def cli(capsys, monkeypatch):
    return tenant_cli(capsys, monkeypatch, *MODULES)


def keep(s, name="of-region", sql=OF_REGION, **params):
    return save(s, name, sql, engine="lakes", **params)


def fetch(s, verb="fetch_all", name="of-region", **params):
    return s.dispatch(f"query.{verb}", name=name, **{"binds": {"region": "EU"}, **params})


# -- what a saved query has ----------------------------------------------------------------------


def test_it_runs_by_the_dataset_module_with_no_profile(s):
    made = keep(s)
    done = fetch(s)
    assert done.value.to_pylist() == EU
    report = ok(done)
    assert (report["query"], report["id"], report["rev"]) == ("of-region", made["id"], 1)
    assert report["engine"] == "lakes" and "profile" not in report
    assert report["read"] == "sales.orders@0 (the newest then)"  # what its rows are of
    assert fetch(s, "fetch_one").value.to_pylist() == EU[:1]
    assert s.query.fetch_all(name="of-region", binds={"region": "US"}).num_rows == 2
    kept = ok(s.dispatch("runs.show", run_id=done.run_id))
    under = [ok(s.dispatch("runs.show", run_id=c["run_id"])) for c in kept["children"]]
    (child,) = (one for one in under if one["operation"].startswith("dataset."))
    assert child["operation"] == "dataset.fetch_all" and child["params"]["sql"] == OF_REGION
    assert kept["result"]["report"]["read"] == child["result"]["report"]["read"] == report["read"]


def test_a_cursor_of_it_is_datasets_and_goes_on_from_batch_to_batch(s):
    keep(s)
    first = fetch(s, "fetch_many", size=2)
    assert first.operation == "dataset.fetch_many" and first.value.to_pylist() == EU[:2]
    assert s.next_batch(first.run_id).value.to_pylist() == EU[2:]


def test_it_has_revisions_a_diff_a_name_and_an_end_as_any_other(s):
    made = keep(s, description="Orders of a region")
    other = OF_REGION.replace("ORDER BY id", "ORDER BY amount")
    assert keep(s, sql=other)["rev"] == 2
    diff = ok(s.dispatch("query.diff", name="of-region", a=1, b=2))
    assert (diff["engine"], diff["added"], diff["removed"]) == ("lakes", 1, 1)
    assert [r["id"] for r in fetch(s, rev=1).value.to_pylist()] == [1, 3, 4]
    assert [r["id"] for r in fetch(s).value.to_pylist()] == [3, 4, 1]
    shown = ok(s.dispatch("query.show", name="of-region"))
    assert (shown["engine"], shown["binds"], shown["count"]) == ("lakes", ["region"], 2)
    ok(s.dispatch("query.rename", name="of-region", to="by-region"))
    refused(fetch(s), "QUERY_NOT_FOUND")
    assert fetch(s, name="by-region", id=made["id"]).ok
    (line,) = ok(s.dispatch("query.list"))["queries"]
    assert (line["name"], line["engine"]) == ("by-region", "lakes")
    (hit,) = ok(s.dispatch("query.search", text="sales orders amount"))["queries"]
    assert hit["name"] == "by-region"
    ok(s.dispatch("artifacts.tag", id=made["id"], tags=["daily"]))
    ok(s.dispatch("artifacts.set_status", id=made["id"], status="archived"))
    refused(fetch(s, name="by-region"), "QUERY_NOT_FOUND")
    assert ok(s.dispatch("query.list"))["queries"] == []


def test_a_preset_of_it_runs_it_and_a_run_of_it_is_made_again(s):
    keep(s, sql="SELECT id FROM sales.orders WHERE day >= $first ORDER BY id")
    call = {"name": "of-region", "binds": {"first": "@last-month"}}
    ok(s.dispatch("runs.preset_save", name="month", operation="query.fetch_all", params=call))
    done = s.dispatch("runs.preset_run", name="month")
    assert done.status is Status.SUCCESS and done.report["dates"][0]["word"] == "@last-month"
    first = fetch(s, binds={"first": "@last-month"}, today="2026-12-29")
    assert first.value["id"].to_pylist() == [1, 2, 3, 4, 5]
    assert s.dispatch("runs.rerun", run_id=first.run_id).report["dates"] == first.report["dates"]


def test_its_draft_and_what_it_was_run_with_last_are_kept(s):
    made = keep(s)
    ok(s.dispatch("query.draft", of="new", sql="SELECT 1", name="next", engine="lakes"))
    (draft,) = ok(s.dispatch("query.drafts"))["drafts"]
    assert (draft["name"], draft["engine"]) == ("next", "lakes")
    ok(s.dispatch("query.remember", of=made["id"], size=50, kinds={"region": "text"}))
    assert ok(s.dispatch("query.typed", of=made["id"]))["run"]["size"] == 50
    found = ok(s.read("query.binds", sql=OF_REGION, engine="lakes"))
    assert found["binds"] == ["region"]


def test_an_engine_is_a_querys_for_good_and_never_a_profiles_platform(s):
    keep(s)
    e = refused(save_as(s, "of-region", "sqlite"), "ENGINE_MISMATCH")
    assert "lakes" in e.message and "--engine lakes" in e.hint
    save(s, "on-a-file", "SELECT 1", engine="sqlite")
    refused(save_as(s, "on-a-file", "lakes"), "ENGINE_MISMATCH")


def save_as(s, name, engine):
    return s.dispatch("query.save", name=name, sql="SELECT 2", engine=engine)


def test_the_rows_of_it_go_into_a_lake_table(s):
    keep(s)
    done = fetch(s, to="sales.eu")
    assert ok(done)["written"]["rows"] == 3
    assert s.dispatch("dataset.fetch_all", table="sales.eu").value.num_rows == 3


def test_one_of_personals_is_copied_before_it_runs(s):
    with inline_session("personal", modules=MODULES) as personal:
        keep(with_orders(personal))
        assert fetch(personal).value.to_pylist() == EU
    refused(fetch(s, name="personal:of-region"), "PERSONAL_NOT_COPIED")
    ok(s.dispatch("tenant.use_here", name="personal:of-region"))
    assert fetch(s).value.to_pylist() == EU
    assert ok(s.dispatch("query.show", name="of-region"))["engine"] == "lakes"


# -- what is refused -----------------------------------------------------------------------------


@pytest.mark.parametrize("verb", VERBS)
def test_a_profile_is_for_a_query_of_a_platform_and_for_no_other(s, verb):
    keep(s)
    save(s, "on-a-file", "SELECT 1", engine="sqlite")
    asked = {"operation": f"query.{verb}", "params": {"name": "of-region", "profile": "erp"}}
    for refusal in (fetch(s, verb, profile="erp"), s.dispatch("runtimes.explain", **asked)):
        e = refused(refusal, "ENGINE_MISMATCH")
        assert "reads the lakes" in e.message and "Leave the profile out" in e.hint
    e = refused(fetch(s, verb, name="on-a-file", binds={}), "PROFILE_REQUIRED")
    assert "sqlite" in e.message and "toft vault list" in e.hint


@pytest.mark.parametrize("verb", VERBS)
def test_a_table_that_is_not_there_is_told_with_the_closest_name(s, verb):
    keep(s, sql="SELECT o.id FROM sales.orders o\nJOIN sales.order p ON p.id = o.id")
    e = refused(fetch(s, verb, binds={}), "NO_SUCH_TABLE")
    assert e.message.startswith("line 2: sales.order: ")
    assert 'Did you mean "sales"."orders"?' in e.hint


def test_an_explain_says_that_it_runs_in_main(s):
    keep(s)
    asked = {"name": "of-region", "binds": {"region": "EU"}}
    told = ok(s.dispatch("runtimes.explain", operation="query.fetch_all", params=asked))
    assert told["runs_in"] == "main"


def test_what_dataset_says_is_said_of_the_saved_query(s):
    keep(s)
    done = fetch(s, max_rows=1)
    (warning,) = done.warnings
    assert warning.code == "TRUNCATED" and "dataset.fetch" not in warning.message + warning.hint
    assert "query.fetch_many" in warning.message + warning.hint


def test_a_value_is_in_no_run_no_log_no_error_and_no_file(caplog, capfd):
    caplog.set_level(logging.DEBUG)
    results = {}
    with inline_session(modules=MODULES) as s:
        with_orders(s)
        keep(s, "good", "SELECT id FROM sales.orders WHERE region = $v OR $v IS NOT NULL")
        keep(s, "no-number", "SELECT id FROM sales.orders WHERE id = $v")
        keep(s, "no-column", "SELECT regin FROM sales.orders WHERE region = $v")
        keep(s, "no-table", "SELECT id FROM query_table($v)")
        cases = {
            "good": {},
            "no-number": {},
            "no-column": {},
            "no-table": {},
            "good of another name": {"binds": {"w": BOUND, BOUND: 1}},
            "good of two": {"binds": {"v": [BOUND]}},
            "good with a profile": {"profile": "erp"},
        }
        for case, given in cases.items():
            for verb in VERBS:
                params = {"binds": {"v": BOUND}, **given}
                params |= {"size": 2} if verb == "fetch_many" else {}
                name = case.partition(" ")[0]
                results[f"{case} {verb}"] = s.dispatch(f"query.{verb}", name=name, **params)
        cursor = results["good fetch_many"].run_id
        results["next"] = s.next_batch(cursor)
        with RunCatalog.for_tenant(s.context) as cat:
            rows = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    assert {w for w, r in results.items() if r.ok} == {*(f"good {v}" for v in VERBS), "next"}
    for what, res in results.items():
        assert BOUND not in json.dumps(res.to_dict(), default=str) + repr(res), what
    out, err = capfd.readouterr()
    assert BOUND not in json.dumps(rows, default=str) + caplog.text + out + err
    kept = (p for p in toft_home().rglob("*") if p.is_file())
    assert [str(p) for p in kept if BOUND.encode() in p.read_bytes()] == []


# -- the catalog of an older toft -----------------------------------------------------------------


def dumped() -> list[str]:
    path = toft_home() / "tenants" / "t" / "catalogs" / "query.sqlite"
    with sqlite3.connect(path) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()
        # but the search index's own pages, which it lays out anew as it grows
        lines = [line for line in conn.iterdump() if '"query_words_' not in line]
    conn.close()
    return [str(version), *lines]


def test_a_query_of_a_profile_is_not_changed_by_one_byte(s):
    """No new version of the catalog either: an older toft opens what this one wrote."""
    save(s, "on-a-file", "SELECT :a", engine="sqlite", description="Of a file")
    before, texts = dumped(), files()
    keep(s)
    fetch(s)
    ok(s.dispatch("query.rename", name="of-region", to="of-a-region"))
    after = dumped()
    assert [line for line in before if line not in after] == []
    assert {path: text for path, text in files().items() if path in texts} == texts


# -- in a terminal -------------------------------------------------------------------------------


def test_a_terminal_saves_runs_and_asks_for_a_profile_only_where_one_is_needed(cli, monkeypatch):
    with inline_session("acme", modules=MODULES) as acme:
        with_orders(acme)
    code, out, err = cli("query", "save", "of-region", OF_REGION, "--engine", "lakes")
    assert code == 0, out + err
    asked = answer_prompts(monkeypatch)
    call = ("query", "fetch-all", "of-region", "--binds", "region=EU")
    code, out, err = cli(*call, tty=True)
    assert code == 0 and "10.5" in out and asked == [], out + err
    assert cli("query", "save", "on-a-file", "SELECT 1", "--engine", "sqlite")[0] == 0
    asked = answer_prompts(monkeypatch, "nowhere")
    code, out, err = cli("query", "fetch-all", "on-a-file", tty=True)
    assert code != 0 and [one.split(" ")[0] for one in asked] == ["profile"]
    assert "on-a-file" in err and "nowhere" in err
    code, out, err = cli("query", "fetch-all", "on-a-file")
    assert code != 0 and "PROFILE_REQUIRED" in err and "vault list" in err
