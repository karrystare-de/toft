"""SQL over lake tables: `dataset.fetch_*(sql=...)`, through the Dispatcher.

One SELECT runs over every active lake's tables, each a view "<alias>"."<table>", on a DuckDB
connection of the call's own, locked in by toft.core.sql's sandbox. The statement test runs
where the read runs: in main for a call from main (ADR 0004), in the job's runtime for a
job's step. The result is as strict as the strictest lake the query can see (fail-closed).
"""

from __future__ import annotations

import _thread
import decimal
import json
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import deltalake
import pyarrow as pa
import pytest

import toft_dataset
from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params, describe
from toft.core.sql import sandbox_statements
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import FetchConfig, Handler, ModuleSpec, Outcome, Planner, Request, Returns
from toft.dispatch.values import temp_scope
from toft.testing import folder_link, inline_session, plan_of, start_kernel
from toft_dataset import handlers

from .conftest import (
    LINK_KINDS,
    as_json,
    error,
    lake_folder,
    lake_table_artifacts,
    ok,
    orders,
    read,
    write,
)

SENTINEL = "ROW-SENTINEL-7d3f"
VERBS = ("dataset.fetch_one", "dataset.fetch_many", "dataset.fetch_all")


def sql(s, query: str, **params: Any):
    return s.dispatch("dataset.fetch_all", sql=query, **params)


def customers(*names: str) -> pa.Table:
    return pa.table({"id": pa.array(range(len(names)), pa.int64()), "name": list(names)})


def with_lakes(s: Any) -> Any:
    """`sales` (work/sales, internal) with orders, and `crm` (confidential) with customer."""
    ok(write(s, "sales.orders", orders(2)))
    ok(s.dispatch("storage.create", scope="crm", kind="lake", classification="confidential"))
    ok(write(s, "crm.customer", customers("An", "Bình")))
    return s


@pytest.fixture
def lakes(s):
    return with_lakes(s)


@pytest.fixture
def plan_only(monkeypatch):
    """Call it to make reading the source fail the call: a refusal seen after that came
    before any row was read, or any runtime ran."""

    def ran(*args, **kwargs):
        raise AssertionError("the call read its source")

    return lambda: monkeypatch.setattr(handlers.Rows, "batches", ran)


def fetch_all_params() -> type[Params]:
    (verb,) = [h for h in toft_dataset.MODULE.handlers if h.name == "dataset.fetch_all"]
    return verb.params_cls


def test_table_and_sql_together_refused(lakes, plan_only):
    plan_only()
    for verb in VERBS:
        for params, says in (
            ({"table": "sales.orders", "sql": "SELECT 1"}, "not both"),
            ({}, "a table or an SQL query"),
        ):
            e = error(lakes.dispatch(verb, **params))
            assert (e.code, e.category) == ("TABLE_OR_SQL", ErrorCategory.INVALID_INPUT), verb
            assert says in e.message and "table=" in e.hint and "sql=" in e.hint
        for blank in ("", "  \n"):
            e = error(lakes.dispatch(verb, sql=blank))
            assert (e.code, e.message) == ("INVALID_PARAMS", "`sql` is empty"), verb
            assert "SELECT" in e.hint
    # a job's step is refused as it is planned, before any ticket is made
    with pytest.raises(HandlerError) as refused:
        plan_of(lakes, "dataset.fetch_all", table="sales.orders", sql="SELECT 1")
    assert refused.value.code == "TABLE_OR_SQL"


def test_sql_plans_one_lake_list_and_a_read_path_per_active_lake(lakes):
    ok(lakes.dispatch("storage.create", scope="old", kind="lake"))
    ok(lakes.dispatch("storage.mark", scope="old", status="archived"))
    plan = plan_of(lakes, "dataset.fetch_all", sql="SELECT 1")
    calls = [a.call for a in plan.answers]
    (listed,) = [c.params for c in calls if c.operation == "storage.list"]
    assert listed["kind"] == "lake"
    paths = [c.params for c in calls if c.operation == "storage.path"]
    assert sorted(p["scope"] for p in paths) == ["crm", "work/sales"]  # not the archived one
    assert all((p["relative"], p["write"]) == ("", False) for p in paths)  # each lake's folder
    assert {c.operation for c in calls} == {"storage.list", "storage.path"}  # no scratch


def test_sql_help_names_the_views_and_utc():
    fields = {f.name: f for f in describe(fetch_all_params())}
    help_ = fields["sql"].help
    assert '"alias"."table"' in help_ and "UTC" in help_ and "SELECT" in help_
    assert "every active lake's tables" in help_  # an archived lake is not visible
    assert fields["table"].positional and not fields["table"].required


def test_single_select_enforced(lakes):
    for query in (
        "INSERT INTO sales.orders SELECT * FROM sales.orders",
        "CREATE TABLE t AS SELECT 1",
        "DROP VIEW sales.orders",
        "PRAGMA version",
        "SET threads = 1",
        "CALL pragma_version()",
        "SELECT 1; SELECT 2",
        # the multi-statement exploit (#104): replace a view between two harmless SELECTs
        "SELECT 1; CREATE OR REPLACE VIEW sales.orders AS SELECT 666 AS id; SELECT 1",
        "-- only a comment",
        "EXPLAIN SELECT * FROM sales.orders",
        "PIVOT sales.orders ON id USING count(*)",  # DuckDB finds the values first: MULTI
        # one SELECT whose WITH changes data: the INSERT would run (ticket 33's review)
        "WITH t AS (INSERT INTO sales.orders SELECT * FROM sales.orders RETURNING *) "
        "SELECT * FROM t",
        "SELECT * FROM (WITH d AS (DELETE FROM crm.customer RETURNING *) SELECT * FROM d)",
    ):
        for verb in VERBS:
            res = lakes.dispatch(verb, sql=query)
            e = error(res)
            assert (e.code, e.category) == ("READ_ONLY_SQL", ErrorCategory.INVALID_INPUT), query
            assert "one SELECT" in e.hint and res.value is None
            assert "dataset.write_query puts the rows of a SELECT in one" in e.hint, query
            assert ("IN (" in e.hint) == query.startswith("PIVOT"), query
    # #104 as first found: a query meant to be wrapped in SELECT ... FROM (<sql>)
    wrapped = (
        "SELECT * FROM data WHERE false); CREATE OR REPLACE VIEW sales.orders AS "
        "SELECT 666 AS id; SELECT * FROM (SELECT 1 WHERE false"
    )
    e = error(sql(lakes, wrapped))
    assert e.code == "SQL_NOT_READ" and e.message.startswith("line 1: `)`: ")
    back = ok(sql(lakes, "SELECT max(id) AS m FROM sales.orders")).value
    assert back.to_pylist() == [{"m": 1}]  # the view is the table's, as before
    for query in (
        "SELECT 1;",
        "WITH t AS (SELECT id FROM sales.orders) SELECT count(*) AS n FROM t",
        "FROM sales.orders SELECT id",
        "PIVOT sales.orders ON id IN (0, 1) USING count(*)",  # its values listed: a SELECT
    ):
        assert ok(sql(lakes, query)).value.num_rows >= 1, query


def test_sql_run_from_inside_a_select_changes_nothing(lakes):
    """DuckDB runs SQL text from inside a SELECT (`query`, `json_execute_serialized_sql`),
    which the statement test never sees. It finds nothing to change: the views are the only
    tables, over Arrow data, and no setting can change."""
    serialized = (
        "json_serialize_sql('WITH t AS (DELETE FROM sales.orders RETURNING *) SELECT * FROM t')"
    )
    for query in (
        "SELECT * FROM query('WITH t AS (INSERT INTO sales.orders VALUES (9) RETURNING *) "
        "SELECT * FROM t')",
        "SELECT * FROM query('SET enable_external_access = true')",
        f"SELECT * FROM json_execute_serialized_sql({serialized})",
        "SELECT * FROM query('SELECT * FROM read_text(''x'')')",
    ):
        refused = ("SQL_ERROR", "SQL_SANDBOX_REFUSED", "NO_SUCH_TABLE")
        assert error(sql(lakes, query)).code in refused, query
    assert ok(sql(lakes, "SELECT count(*) AS n FROM sales.orders")).value.to_pylist() == [{"n": 2}]
    setting = "SELECT current_setting('enable_external_access') AS on"
    assert ok(sql(lakes, setting)).value.to_pylist() == [{"on": False}]


def test_join_across_two_lakes(lakes):
    out = ok(
        sql(
            lakes,
            "SELECT o.id, c.name FROM sales.orders o JOIN crm.customer c USING (id) ORDER BY o.id",
        )
    )
    assert out.value.to_pylist() == [{"id": 0, "name": "An"}, {"id": 1, "name": "Bình"}]
    shown = {
        name: ok(lakes.dispatch("dataset.show", table=name)).report["version_id"]
        for name in ("crm.customer", "sales.orders")
    }
    assert dict(out.report) == {
        "versions": {"crm.customer": 0, "sales.orders": 0},
        "version_ids": shown,
        "strictest_lake": "crm",
        "read": "crm.customer@0 (the newest then), sales.orders@0 (the newest then)",
    }
    assert out.classification == "confidential"
    quoted = ok(sql(lakes, 'SELECT count(*) AS n FROM "crm"."customer"')).value
    assert quoted.to_pylist() == [{"n": 2}]
    # a view reads its table's latest version
    ok(write(lakes, "sales.orders", orders(1)))
    again = ok(sql(lakes, "SELECT count(*) AS n FROM sales.orders"))
    assert again.value.to_pylist() == [{"n": 3}]
    assert again.report["versions"] == {"sales.orders": 1}


def test_s_dataset_fetch_all_takes_sql(lakes):
    got = lakes.dataset.fetch_all(sql="SELECT id FROM sales.orders ORDER BY id")
    assert got.column("id").to_pylist() == [0, 1]


def test_result_classification_strictest(lakes):
    """Fail-closed: the level of every lake the query can see, even for SELECT 1."""
    for query in ("SELECT id FROM sales.orders", "SELECT 1 AS x"):
        assert ok(sql(lakes, query)).classification == "confidential", query
        one = ok(lakes.dispatch("dataset.fetch_one", sql=query))
        assert one.classification == "confidential"
        opened = ok(lakes.dispatch("dataset.fetch_many", sql=query, size=1))
        if not opened.report["done"]:
            closed = lakes.close_cursor(opened.run_id)
            assert closed.classification == "confidential"
    # a cursor that is done when it opens (its first take read past the last row) closes at
    # once: its result carries the level
    done = ok(lakes.dispatch("dataset.fetch_many", sql="SELECT 1 AS x", size=10))
    assert done.report["done"] and done.value.to_pylist() == [{"x": 1}]
    assert done.classification == "confidential"
    ok(lakes.dispatch("storage.create", scope="secret", kind="lake"))
    ok(lakes.dispatch("storage.mark", scope="secret", classification="restricted"))
    restricted = ok(sql(lakes, "SELECT 1"))  # a lake with no table
    assert restricted.classification == "restricted"
    assert restricted.report["strictest_lake"] == "secret"
    # a table fetch keeps its own lake's level
    assert ok(read(lakes, "sales.orders")).classification == "internal"


def test_with_no_lake_a_query_is_internal_and_names_none():
    with inline_session(modules=(toft_dataset.MODULE,)) as s:
        res = ok(sql(s, "SELECT 1 AS x"))
    assert res.value.to_pylist() == [{"x": 1}] and res.classification == "internal"
    assert dict(res.report) == {"versions": {}, "version_ids": {}}


def test_an_archived_lake_is_not_visible(lakes):
    ok(lakes.dispatch("storage.mark", scope="crm", status="archived"))
    e = error(sql(lakes, "SELECT * FROM crm.customer"))
    assert e.code == "NO_SUCH_TABLE" and "crm.customer" in e.message
    assert ok(sql(lakes, "SELECT 1")).classification == "internal"  # only sales is left


def test_timestamps_stay_utc(lakes):
    """DuckDB's session time zone is the host's unless it is set (TZ in the process does not
    reach it): the sandbox sets UTC, whatever the host's zone."""
    query = "SELECT ts, now() AS at, current_setting('TimeZone') AS tz FROM sales.orders"
    out = ok(sql(lakes, query))
    assert out.value.column("tz").to_pylist() == ["UTC", "UTC"]
    assert out.value.schema.field("ts").type == pa.timestamp("us", "UTC")
    assert out.value.schema.field("at").type.tz == "UTC"
    assert out.value.column("ts").to_pylist() == orders(2).column("ts").to_pylist()


def test_read_text_refused_by_sandbox(lakes):
    log = lake_folder(lakes) / "orders" / "_delta_log" / "00000000000000000000.json"
    quoted = str(log).replace("'", "''")
    res = sql(lakes, f"SELECT * FROM read_text('{quoted}')")
    e = error(res)
    assert (e.code, e.category) == ("SQL_SANDBOX_REFUSED", ErrorCategory.PERMISSION)
    assert "the tables and views the query is given" in e.hint and str(log) not in as_json(res)


def test_the_calls_temp_folder_is_not_readable(lakes):
    """DuckDB may write its spill files and nothing else: no folder is allowed, so a query
    cannot list or read its call's temp folder (DuckDB allows only its own spill folder)."""
    temp = "parse_dirpath(current_setting('temp_directory'))"  # <the call's temp>/duckdb
    for query in (
        f"SELECT * FROM glob({temp} || '/*')",
        f"SELECT * FROM read_text({temp} || '/*')",
    ):
        res = sql(lakes, query)
        e = error(res)
        assert (e.code, e.category) == ("SQL_SANDBOX_REFUSED", ErrorCategory.PERMISSION), query
        assert "tenants" not in as_json(res)  # no path of the tenant's: the hint names none


def test_no_extension_or_file_access(lakes, tmp_path):
    """Lake tables are read through Arrow; DuckDB itself may not load extensions or touch
    files: reading one is the sandbox's refusal, anything but a SELECT the statement test's."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "in.csv").write_text("x\n1\n", encoding="utf-8")
    table = lake_folder(lakes) / "orders"

    def q(path: Path) -> str:
        return str(path).replace("'", "''")

    for query in (
        f"SELECT * FROM read_csv('{q(outside / 'in.csv')}')",
        f"SELECT * FROM read_parquet('{q(table)}/*.parquet')",
        f"SELECT * FROM glob('{q(outside)}/*')",
        f"SELECT * FROM '{q(outside / 'in.csv')}'",
    ):
        assert error(sql(lakes, query)).code == "SQL_SANDBOX_REFUSED", query
    for query in (
        f"COPY (SELECT * FROM crm.customer) TO '{q(outside / 'leak.csv')}'",
        f"ATTACH '{q(outside / 'x.duckdb')}' AS x",
        "INSTALL delta",
        "LOAD delta",
        "SET enable_external_access = true",
    ):
        assert error(sql(lakes, query)).code == "READ_ONLY_SQL", query
    assert sorted(p.name for p in outside.iterdir()) == ["in.csv"]  # nothing written


def test_sql_error_keeps_values_out_of_history(lakes):
    ok(write(lakes, "crm.customer", customers(SENTINEL, f"O'{SENTINEL}")))
    results = []
    for query in (
        "SELECT CAST(name AS INT) FROM crm.customer",
        "SELECT CAST(name AS INT) AS v FROM crm.customer ORDER BY v",
        "SELECT strptime(name, '%Y') FROM crm.customer",
        "SELECT error(name) FROM crm.customer",
        "SELECT CAST(name AS DATE) FROM crm.customer WHERE id = 1",
        # the value comes last of many rows: the cast fails while the result streams
        "SELECT CAST(CASE WHEN r.i < 300000 THEN '1' ELSE c.name END AS INT) AS v "
        "FROM range(300001) r(i), (SELECT name FROM crm.customer WHERE id = 0) c",
    ):
        res = sql(lakes, query)
        e = error(res)
        assert (e.code, e.category) == ("SQL_ERROR", ErrorCategory.INVALID_INPUT), query
        assert "row values" in e.message, query
        results += [res, lakes.dispatch("dataset.fetch_one", sql=query)]
    # the last one failed while its rows streamed: Arrow's OSError, DuckDB's kind recovered
    assert "(Conversion Error)" in e.message, e.message
    assert "casts" in e.hint and "runtime" not in e.hint  # it ran in main
    for res in results:  # a fetch_one may stop before the failing row
        assert SENTINEL not in as_json(res) and SENTINEL not in repr(res)
    home = Path(os.environ["TOFT_HOME"])
    catalogs = [p for p in home.rglob("*.sqlite*") if p.is_file()]
    assert catalogs  # so the assertion below reads something
    assert all(SENTINEL.encode() not in p.read_bytes() for p in catalogs)
    # errors about the SQL itself say its line and its word, so they can be fixed
    e = error(sql(lakes, "SELECT nme FROM crm.customer"))
    assert "nme" in e.message and "toft dataset show" in e.hint


def test_run_history_keeps_the_query_with_its_secrets_scrubbed(lakes):
    """The owner's call (2026-12-22): run history keeps a fetch's SQL, so a run says what it
    read. It goes through the secret scrubber first: a token, a connection string or a
    password quoted in it is hidden, the rest kept as typed."""
    token = "ghp_" + "a1B2c3D4e5" * 4  # a GitHub token's shape
    query = (
        "SELECT count(*) AS n FROM crm.customer "
        f"WHERE name NOT IN ('{token}', 'postgresql://ann:pw@db/x') AND name <> 'password=hunter22'"
    )
    res = ok(sql(lakes, query))
    run = ok(lakes.dispatch("runs.show", run_id=res.run_id)).report
    assert run["params"]["sql"] == (
        "SELECT count(*) AS n FROM crm.customer "
        "WHERE name NOT IN ('<redacted>', '<connection string>') AND name <> 'password=<redacted>'"
    )
    home = Path(os.environ["TOFT_HOME"])
    runs = sqlite3.connect(home / "tenants" / "t" / "catalogs" / "runs.sqlite")
    try:
        kept = repr(runs.execute("SELECT * FROM runs").fetchall())
    finally:
        runs.close()
    assert "crm.customer" in kept
    assert token not in kept and "hunter22" not in kept and "ann:pw" not in kept


def test_an_unknown_view_gets_close_names(lakes):
    for query, near in (
        ("SELECT * FROM sales.orderz", '"sales"."orders"'),
        ("SELECT * FROM orderz", '"sales"."orders"'),
        ("SELECT * FROM sale.orders", '"sales"."orders"'),
        ("SELECT * FROM crm.custmer", '"crm"."customer"'),
        ("SELECT sales.orderz.id FROM sales.orders", '"sales"."orders"'),
    ):
        e = error(sql(lakes, query))
        assert (e.code, e.category) == ("NO_SUCH_TABLE", ErrorCategory.INVALID_INPUT), query
        assert f"Did you mean {near}?" in e.hint, (query, e.hint)
        assert "toft dataset tables" in e.hint
    e = error(sql(lakes, "SELECT * FROM nothing_like_it"))
    assert '"crm"."customer", "sales"."orders"' in e.hint and "Did you mean" not in e.hint


def test_a_missing_function_is_not_in_the_sandbox(lakes):
    """An extension's function (delta_scan) or a misspelt one is not a missing column: the
    hint says the sandbox runs DuckDB's built-in functions only."""
    for query, name in (
        ("SELECT * FROM delta_scan('x')", "delta_scan"),
        ("SELECT lenght('abc') AS n", "lenght"),
        ("SELECT bogus_sum(id) FROM sales.orders", "bogus_sum"),
    ):
        e = error(sql(lakes, query))
        assert (e.code, e.category) == ("NO_SUCH_FUNCTION", ErrorCategory.INVALID_INPUT), query
        assert name in e.message, query
        assert "not available in the SQL sandbox" in e.hint and "built-in" in e.hint, e.hint
        assert "columns" not in e.hint, query


def test_broken_table_is_skipped(lakes):
    (lake_folder(lakes) / "broken" / "_delta_log").mkdir(parents=True)
    damaged = lake_folder(lakes) / "damaged"
    ok(write(lakes, "sales.damaged", orders(1, note=SENTINEL)))
    (damaged / "_delta_log" / "00000000000000000000.json").write_bytes(SENTINEL.encode())
    res = ok(sql(lakes, "SELECT count(*) AS n FROM sales.orders"))
    assert res.value.to_pylist() == [{"n": 2}] and res.warnings == ()  # it names neither
    res = ok(sql(lakes, "SHOW TABLES"))
    skipped = {w.message.split(" ")[0]: w for w in res.warnings}
    assert sorted(skipped) == ["sales.broken", "sales.damaged"]
    for name, w in skipped.items():
        assert w.code == "TABLE_SKIPPED" and f"toft dataset fetch-one {name}" in w.hint
        assert f"({error(lakes.dispatch('dataset.fetch_one', table=name)).code})" in w.message
    assert "(TABLE_UNREADABLE)" in skipped["sales.damaged"].message
    assert "(TABLE_NOT_FOUND)" in skipped["sales.broken"].message
    assert SENTINEL not in as_json(res)
    assert sorted(res.report["versions"]) == ["crm.customer", "sales.orders"]
    gone = sql(lakes, "SELECT * FROM sales.broken")  # a skipped table is no view
    assert error(gone).code == "NO_SUCH_TABLE" and '"broken"' not in error(gone).hint
    assert gone.warnings == (skipped["sales.broken"],)
    # the cursor reports the skipped tables when it closes
    opened = ok(lakes.dispatch("dataset.fetch_many", sql="FROM duckdb_types()", size=2))
    closed = lakes.close_cursor(opened.run_id)
    assert [w.code for w in closed.warnings] == ["TABLE_SKIPPED", "TABLE_SKIPPED"]


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_link_in_a_lake_is_skipped_not_every_query_broken(lakes, tmp_path, kind):
    """A link planted in a lake's folder leads out of its scope: it is no table the query can
    see, and one broken entry does not break every query."""
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "_delta_log").mkdir(parents=True)  # looks like a table, outside the lake
    folder_link(lake_folder(lakes) / "linked", elsewhere, kind)
    for query, rows in (
        ("SELECT 1 AS x", [{"x": 1}]),
        ("SELECT count(*) AS n FROM crm.customer", [{"n": 2}]),
        ("SELECT count(*) AS n FROM sales.orders", [{"n": 2}]),
    ):
        res = ok(sql(lakes, query))
        assert res.value.to_pylist() == rows and res.warnings == (), query
    named, every = sql(lakes, "SELECT * FROM sales.linked"), ok(sql(lakes, "SHOW TABLES"))
    assert error(named).code == "NO_SUCH_TABLE"
    for res in (named, every):
        (w,) = res.warnings
        assert w.code == "TABLE_SKIPPED" and w.message.startswith("sales.linked "), w
        assert "(PATH_OUTSIDE_SCOPE)" in w.message and str(elsewhere) not in as_json(res)
    assert sorted(every.report["versions"]) == ["crm.customer", "sales.orders"]


def test_a_link_to_a_table_of_the_lake_is_no_second_table(lakes):
    folder_link(lake_folder(lakes) / "copy", lake_folder(lakes) / "orders")
    res = ok(sql(lakes, "SHOW TABLES"))
    (w,) = res.warnings
    assert w.code == "TABLE_SKIPPED" and w.message.startswith("sales.copy ")
    assert "(TABLE_IS_LINK)" in w.message and "sales.copy" not in res.report["versions"]


def test_a_table_whose_data_file_is_gone_is_skipped(lakes):
    """A view whose files are gone would fail every query that reads it, or none that the
    log's statistics prune: the table is skipped instead, as for a damaged log."""
    for data in (lake_folder(lakes) / "orders").glob("*.parquet"):
        data.unlink()
    assert ok(sql(lakes, "SELECT count(*) AS n FROM crm.customer")).warnings == ()
    (w,) = ok(sql(lakes, "SHOW TABLES")).warnings
    assert w.code == "TABLE_SKIPPED" and w.message.startswith("sales.orders ")
    assert "(TABLE_UNREADABLE)" in w.message


def test_results_stream_in_batches_and_honour_max_rows(lakes):
    query = "SELECT * FROM range(25) t(i) ORDER BY i"
    opened = ok(lakes.dispatch("dataset.fetch_many", sql=query, size=10))
    assert opened.value.column("i").to_pylist() == list(range(10))
    nxt = lakes.next_batch(opened.run_id)
    assert nxt.value.column("i").to_pylist() == list(range(10, 20))
    lakes.close_cursor(opened.run_id)
    capped = sql(lakes, query, max_rows=5)
    assert capped.status is Status.PARTIAL and capped.value.num_rows == 5
    assert [w.code for w in capped.warnings] == ["TRUNCATED"]
    empty = ok(sql(lakes, "SELECT id, note FROM sales.orders WHERE false")).value
    assert empty.num_rows == 0 and empty.column_names == ["id", "note"]
    assert ok(lakes.dispatch("dataset.fetch_one", sql=query)).value.to_pylist() == [{"i": 0}]


def test_the_rows_stream_in_batches_of_the_modules_fetch_size():
    from toft_dataset.configs import DatasetConfig

    with inline_session(modules=(toft_dataset.MODULE,), dataset=DatasetConfig(fetch_size=4)) as s:
        cur = ok(s.dispatch("dataset.fetch_many", sql="SELECT * FROM range(10) t(i)"))
        assert cur.value.num_rows == 4  # a cursor's size defaults to fetch_size
        closed = s.close_cursor(cur.run_id)
    assert closed.metrics["rows"] == 4


def test_fetch_all_sql_to_carries_the_level_into_the_write(lakes):
    query = "SELECT id, name FROM crm.customer"
    refused = sql(lakes, query, to="sales.copy")
    e = error(refused)
    assert (e.code, e.category) == ("CLASSIFICATION_BLOCKED", ErrorCategory.PERMISSION)
    assert "--allow-classification confidential" in e.hint
    assert "lake crm, the strictest lake the query can see" in e.hint
    assert lake_table_artifacts(lakes) == ["crm.customer", "sales.orders"]
    res = ok(sql(lakes, query, to="sales.copy", allow_classification="confidential"))
    assert res.classification == "confidential" and res.value is None
    written = res.report["written"]
    assert (written["table"], written["rows"], written["created"]) == ("sales.copy", 2, True)
    assert written["classification_override"]["value"] == "confidential"
    assert ok(read(lakes, "sales.copy")).value.equals(customers("An", "Bình"))
    # into the confidential lake itself, nothing needs allowing
    assert ok(sql(lakes, "SELECT * FROM sales.orders", to="crm.orders")).ok


def test_a_write_into_a_laxer_lake_is_refused_before_a_row_is_read(lakes, monkeypatch):
    """From main, fetch_all(to=)'s level is known from the lake list before anything is read:
    a write it would refuse is refused first, so no temp scope is made, no table is opened
    and no query runs; a table fetch's too."""
    import deltalake

    opened: list[str] = []
    real = deltalake.DeltaTable.__init__

    def table(self, path, *args, **kwargs):
        opened.append(str(path))
        real(self, path, *args, **kwargs)

    monkeypatch.setattr(deltalake.DeltaTable, "__init__", table)
    temp_root = TenantContext.at(toft_home(), "t").temp
    before = sorted(temp_root.rglob("*")) if temp_root.is_dir() else []
    for res in (
        sql(lakes, "SELECT count(*) AS n FROM range(300000000) t(i)", to="sales.copy"),
        sql(lakes, "SELECT * FROM crm.customer", to="sales.copy"),
        read(lakes, "crm.customer", to="sales.copy"),
    ):
        e = error(res)
        assert (e.code, e.category) == ("CLASSIFICATION_BLOCKED", ErrorCategory.PERMISSION)
        assert "--allow-classification confidential" in e.hint
    assert opened == []
    assert (sorted(temp_root.rglob("*")) if temp_root.is_dir() else []) == before
    made = [r["operation"] for r in ok(lakes.dispatch("runs.recent")).report["runs"]]
    assert "storage.temp_create" not in made and "dataset.write" not in made
    e = error(read(lakes, "crm.customer", to="nolake.copy"))  # nor into a lake that is not
    assert e.code == "LAKE_NOT_FOUND" and opened == []


def test_the_sandbox_locks_every_setting(tmp_path):
    """Lifecycle, on the engine's own connection: once it is open, no setting changes, so a
    later statement (a pipeline's, a rule's) cannot undo the sandbox."""
    import duckdb as real

    from toft_dataset.types.duckdb import engine

    elsewhere = str(tmp_path / "elsewhere").replace("'", "''")
    con = engine.sandboxed(temp_scope(str(tmp_path / "temp"), writable=True))
    try:
        for statement in (
            "SET autoload_known_extensions = true",
            "SET autoinstall_known_extensions = true",
            "SET TimeZone = 'Asia/Ho_Chi_Minh'",
            "RESET TimeZone",
            "SET python_scan_all_frames = true",
            "SET python_enable_replacements = true",
            f"SET extension_directory = '{elsewhere}'",
            f"SET home_directory = '{elsewhere}'",
            f"SET secret_directory = '{elsewhere}'",
            f"SET temp_directory = '{elsewhere}'",
            f"SET allowed_directories = ['{elsewhere}']",
            "SET enable_external_access = true",
            "SET memory_limit = '64GB'",
            "SET lock_configuration = false",
        ):
            with pytest.raises(real.Error, match="Cannot change"):
                con.execute(statement)
        assert con.execute("SELECT current_setting('TimeZone')").fetchall() == [("UTC",)]
    finally:
        con.close()


REPEATED = "PLANTED7f3e"
REPEATS = [  # what DuckDB 2.0's own words repeat
    "SELECT struct_extract({{'a': 1}}, '{0}')",
    "SELECT {{'a': 1}}['{0}']",
    "SELECT list_aggregate([1], '{0}')",
    "SELECT * FROM query_table('{0}')",
    "SELECT current_setting('{0}')",
    "SELECT nextval('{0}')",
    'SELECT json_transform(note, \'{{"a": "{0}"}}\') FROM sales.orders',
    "SELECT from_json(note, '\"{0}\"') FROM sales.orders",
    "SELECT * FROM sales.orders USING SAMPLE '{0}'",
    "SELECT COLUMNS('{0}') FROM sales.orders",
    "SELECT COLUMNS('({0}') FROM sales.orders",
    "SELECT note->>'$.[{0}' FROM sales.orders",
    "SELECT json_extract(note, ['$.[{0}']) FROM sales.orders",
    "SELECT * FROM json_each('{{}}', '$.[{0}')",
    "SELECT * FROM '{0}.xyz'",
    "SELECT row('{0}').x",
    "SELECT MAP{{'{0}': 1}}.b.c",
    "SELECT union_extract(union_value(a := 1), '{0}')",
    "SELECT * FROM pragma_table_info('{0}')",
    "SELECT * EXCLUDE ('{0}') FROM sales.orders",
    "SELECT * FROM sales.orders PIVOT (sum(id) FOR note IN ('{0}', '{0}'))",
]


@pytest.mark.parametrize("form", REPEATS)
def test_no_text_of_a_query_s_is_kept_when_it_fails(lakes, form, capfd):
    """Neither in the answer nor in what the run keeps of it, and none of DuckDB's words. (The
    query itself is kept, as what the call was given.)"""
    res = sql(lakes, form.format(REPEATED))
    e = error(res)
    assert e.category is ErrorCategory.INVALID_INPUT and "Error: " not in e.message
    shown = dict(ok(lakes.dispatch("runs.show", run_id=res.run_id)).report)
    given = (shown.pop("params")["sql"], shown.pop("about"))
    assert all("PLANTED" in text for text in given)
    log = ok(lakes.dispatch("runs.log", run_id=res.run_id)).to_dict()
    said = json.dumps([res.to_dict(), shown, log], default=str) + capfd.readouterr().err
    assert "PLANTED" not in said and "7f3e" not in said


def test_a_python_variable_is_no_table(tmp_path):
    """DuckDB's Python client reads an Arrow table in the calling frame as a table of that
    name; the sandbox reads none, so a query sees the lakes' views alone."""
    import duckdb as real

    from toft_dataset.types.duckdb import engine

    def selected(db: Any) -> Any:
        leaked = pa.table({"secret": [SENTINEL]})  # in this frame, where the query runs
        return db.sql("SELECT * FROM leaked").fetchall(), leaked

    con = engine.sandboxed(temp_scope(str(tmp_path / "temp"), writable=True))
    try:
        with pytest.raises(real.CatalogException):
            con.run(selected)
    finally:
        con.close()


_DRAWS = """
import os, sys
from pathlib import Path
import duckdb  # finds `first` as the process's stdout
from toft.core.sql import sandboxed

def connect():
    con = duckdb.connect()
    con.execute("SET progress_bar_time = 0")  # draw at once, not after two seconds
    return con

con = sandboxed(connect, None)
os.dup2(int(sys.argv[1]), 1)  # `first` is closed, so the next file may get its number
files = [open(f"{n}.txt", "wb") for n in range(6)]
con.run(lambda c: c.execute("SELECT count(DISTINCT md5(i::VARCHAR)) FROM range(200000) t(i)"))
con.close()
print([file.name for file in files if os.path.getsize(file.name)])
"""


def test_duckdb_draws_no_progress_bar(tmp_path):
    """DuckDB draws one of its own in a process without a script: a prompt, a notebook, a test's
    worker. On Windows it draws to the handle that was stdout as it was loaded. When stdout is
    swapped later, that handle's number may be another file's: its own spill file, once, which
    it then called corrupt."""
    start = (
        "import os, sys; second = os.dup(1); first = os.open('first', os.O_CREAT | os.O_WRONLY); "
        f"os.dup2(first, 1); os.close(first); sys.argv[1] = str(second); exec({_DRAWS!r})"
    )
    done = subprocess.run(
        [sys.executable, "-c", start, "second"], cwd=tmp_path, capture_output=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == [b"[]"]


@pytest.mark.parametrize("widgets", [False, True], ids=["as toft installs it", "with ipywidgets"])
def test_a_cell_of_a_notebook_reads_the_lakes_and_draws_nothing(main, tmp_path, widgets):
    """In a kernel DuckDB would draw its bar with ipywidgets. Without them it draws none, and
    refuses every setting of the bar, the one that turns it off too."""
    ok(write(main, "sales.orders", orders(2)))
    if widgets:  # a stand-in: DuckDB only asks whether it can be loaded
        (tmp_path / "ipywidgets.py").write_text("", encoding="utf-8")
    bar = "SELECT current_setting('enable_progress_bar') AS bar, count(*) AS n FROM sales.orders"
    cells = [
        "import toft; s = toft.init(tenant='t')",
        f"rows = s.dataset.fetch_all(sql={bar!r}).to_pylist()",
        "assert rows == [{'bar': False, 'n': 2}], rows",
    ]
    manager, client = start_kernel(cwd=str(tmp_path))
    try:
        for cell in cells:
            said = client.execute_interactive(cell, timeout=60, output_hook=lambda _: None)
            assert said["content"]["status"] == "ok", said["content"]["evalue"]
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)


@pytest.fixture
def little_memory(monkeypatch):
    """DuckDB with so little memory that a sort of a million rows spills."""
    from toft.core import sql

    def small(*places):  # a test-only memory limit, set before the sandbox's lock
        *sets, lock = sandbox_statements(*places)
        return [*sets, "SET memory_limit = '32MB'", "SET threads = 1", lock]

    monkeypatch.setattr(sql, "sandbox_statements", small)


def _spilled() -> list[Path]:
    return [p for p in toft_home().rglob("*") if p.is_file() and "duckdb_temp" in p.name]


def test_spill_in_temp_scope(lakes, little_memory, monkeypatch, tmp_path):
    """A sort bigger than DuckDB's memory spills, and only into the call's temp scope: from
    main, one storage makes for the call and removes when its cursor closes."""
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)  # DuckDB's own default spill folder is <cwd>/.tmp
    temp_root = TenantContext.at(toft_home(), "t").temp
    before = {p.name for p in temp_root.iterdir()} if temp_root.is_dir() else set()
    query = "SELECT i, md5(i::VARCHAR) AS h FROM range(1000000) t(i) ORDER BY h"
    opened = ok(lakes.dispatch("dataset.fetch_many", sql=query, size=10))
    try:
        assert opened.value.num_rows == 10
        spilled = _spilled()
        assert spilled, "the sort did not spill"
        for path in spilled:
            assert path.is_relative_to(temp_root) and path.parent.name == "duckdb", path
        assert list(cwd.iterdir()) == []
    finally:
        closed = lakes.close_cursor(opened.run_id)
    assert closed.status is Status.SUCCESS, closed.errors
    assert not _spilled()
    assert {p.name for p in temp_root.iterdir()} == before  # the call's scope is gone


@pytest.mark.parametrize("told", [False, True])
def test_a_stopped_query_leaves_nothing_of_what_it_spilled(lakes, little_memory, told):
    """By Ctrl-C, or as its session is told to stop: once the sort has spilled, long before its
    hundred million rows are sorted."""
    scopes = TenantContext.at(toft_home(), "t").temp / "scopes"
    there: list[Path] = []

    def press() -> None:
        until = time.monotonic() + 30
        while not there and time.monotonic() < until:
            time.sleep(0.02)
            there.extend(_spilled())
        lakes.interrupt() if told else _thread.interrupt_main()

    query = (
        'SELECT o.id, md5(i::VARCHAR) AS h FROM sales."orders@0" o, range(100000000) t(i) '
        "ORDER BY h"
    )
    pressing = threading.Thread(target=press)
    pressing.start()
    with pytest.raises(KeyboardInterrupt):
        lakes.dispatch("dataset.fetch_many", sql=query, size=10)
    pressing.join()
    assert there and all(path.is_relative_to(scopes) for path in there)
    assert not _spilled() and list(scopes.iterdir()) == []
    if not told:  # that is for good, and only for a session that is then closed
        got = ok(sql(lakes, "SELECT count(*) AS n FROM sales.orders"))
        assert got.value["n"].to_pylist() == [2]


def test_without_duckdb_the_call_says_how_to_install_it(lakes, monkeypatch):
    monkeypatch.setitem(sys.modules, "duckdb", None)  # importing it raises ImportError
    e = error(sql(lakes, "SELECT 1"))
    assert (e.code, e.category) == ("NOT_INSTALLED", ErrorCategory.UNSUPPORTED)
    assert "queried with SQL" in e.message
    assert (
        "uv sync --all-packages --extra all" in e.hint
        and "toft runtimes install RUNTIME dataset" in e.hint
    )
    assert ok(read(lakes, "sales.orders")).value.num_rows == 2  # a table read needs none


# -- in a job: the statement test runs in the job's runtime --------------------------------


@dataclass(frozen=True, kw_only=True)
class JobQueryParams(Params):
    sql: str = field(metadata={"help": "The SELECT the job's step runs over the lakes."})
    to: str | None = field(default=None, metadata={"help": "The lake table its rows go to."})


def _fetch(params: JobQueryParams) -> dict[str, Any]:
    return {"sql": params.sql} | ({"to": params.to} if params.to is not None else {})


class JobQuery(Handler):
    """Run one SELECT over the lakes as a job's step (a fixture, as the pipeline's sql
    step will). Its report adds where it ran: the job's temp scope, from its ticket."""

    name = "querier.query"
    module = "querier"
    params_cls = JobQueryParams
    safety_tier = "S1"
    runs_in = "runtime"
    returns = Returns.VALUE

    @classmethod
    def plan(cls, params: JobQueryParams, planner: Planner) -> None:
        planner.child("dataset.fetch_all", **_fetch(params))

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch("dataset.fetch_all", **_fetch(request.params))  # or raises
        planned = request.planned
        return Outcome(
            report={**res.report, "job_temp": None if planned is None else planned.temp},
            warnings=res.warnings,
            value=res.value,
            classification=res.classification,
        )


QUERIER = ModuleSpec("querier", FetchConfig, (JobQuery,))


@pytest.fixture
def job() -> Iterator[Any]:
    """A session with the lakes and a runtime module whose step runs an SQL fetch."""
    with inline_session(modules=(toft_dataset.MODULE, QUERIER)) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        yield with_lakes(session)


def test_a_jobs_query_is_tested_and_read_in_its_runtime(job):
    res = ok(job.dispatch("querier.query", sql="SELECT id FROM sales.orders ORDER BY id"))
    assert res.value.column("id").to_pylist() == [0, 1]
    assert res.classification == "confidential" and res.report["strictest_lake"] == "crm"
    temp = ok(job.dispatch("querier.query", sql="SELECT current_setting('temp_directory') AS t"))
    spill = Path(temp.value.column("t")[0].as_py())
    assert temp.report["job_temp"] is not None  # the step ran in the job, from its ticket
    assert spill.name == "duckdb" and spill.parent == Path(temp.report["job_temp"])
    e = error(job.dispatch("querier.query", sql="SELECT 1; DROP VIEW sales.orders"))
    assert e.code == "READ_ONLY_SQL"


def test_a_jobs_query_into_a_laxer_lake_is_refused_before_it_starts(job, plan_only):
    """fetch_all(sql=..., to=...) as a job's step: refused while planning, so no runtime
    starts and the query never runs, and the refusal names the lake that set the level."""
    plan_only()
    e = error(job.dispatch("querier.query", sql="SELECT * FROM sales.orders", to="sales.copy"))
    assert (e.code, e.category) == ("CLASSIFICATION_BLOCKED", ErrorCategory.PERMISSION)
    assert "lake crm, the strictest lake the query can see" in e.hint
    assert "AssertionError" not in e.message
    assert lake_table_artifacts(job) == ["crm.customer", "sales.orders"]


# -- values the log's statistics leave out or round ----------------------------------------------


@pytest.mark.parametrize("kind", [pa.float64(), pa.float32()], ids=str)
@pytest.mark.parametrize("nested", [False, True], ids=["column", "struct"])
def test_a_filter_finds_nan_and_the_infinities(t, kind, nested):
    """Delta's statistics of a file leave NaN out and hold an infinity as null; a scan that
    passed over files by them would lose these rows, or keep a NaN no filter asked for. Each
    write is one file. To DuckDB NaN is above every number, infinity included."""
    inf, nan = math.inf, math.nan
    first = 0
    for file in ([nan, 5.0, 5.0], [1.0, 2.0], [inf, -inf, nan], [None, 3.0]):
        values: list[Any] = [None if v is None else {"x": v} for v in file] if nested else file
        column = pa.array(values, pa.struct([("x", kind)]) if nested else kind)
        rows = pa.table({"id": pa.array(range(first, first + len(file)), pa.int64()), "f": column})
        ok(write(t, "sales.f", rows))
        first += len(file)
    f = "f.x" if nested else "f"
    expected = {
        f"{f} < 3": [3, 4, 6],
        f"{f} <= 5": [1, 2, 3, 4, 6, 9],
        f"{f} = 5": [1, 2],
        f"{f} <> 5": [0, 3, 4, 5, 6, 7, 9],
        f"{f} > 5": [0, 5, 7],
        f"NOT ({f} <= 5)": [0, 5, 7],
        f"{f} = 'infinity'": [5],
        f"isnan({f})": [0, 7],
        f"{f} IS NULL": [8],
    }
    for where, ids in expected.items():
        found = sql(t, f"SELECT id FROM sales.f WHERE {where} ORDER BY id").raise_for_error()
        assert found.value["id"].to_pylist() == ids, where


def test_a_partitioned_table_of_another_tool_keeps_its_partitions_values(t):
    """They are in the log only, not in the files."""
    ok(write(t, "sales.p", pa.table({"id": [0], "f": [0.0], "day": ["z"]})))
    folder = lake_folder(t) / "p"
    shutil.rmtree(folder)
    rows = {"id": [1, 2, 3], "f": [math.nan, 5.0, 6.0], "day": ["a", "b", None]}
    deltalake.write_deltalake(str(folder), pa.table(rows), partition_by=["day"])
    everything = sql(t, "SELECT id, day FROM sales.p ORDER BY id").raise_for_error().value
    assert everything.to_pydict() == {"id": [1, 2, 3], "day": ["a", "b", None]}
    for where, ids in {"day = 'a'": [1], "day IS NULL": [3], "f > 5": [1, 3]}.items():
        found = sql(t, f"SELECT id FROM sales.p WHERE {where} ORDER BY id").raise_for_error()
        assert found.value["id"].to_pylist() == ids, where


def test_a_filter_finds_long_decimals(t):
    """The log holds a decimal's smallest and largest as a JSON number, right to some 15 digits."""
    kind = pa.decimal128(18, 4)
    ends = [decimal.Decimal("99999999999999.9999"), decimal.Decimal("99999999999999.9998")]
    small = decimal.Decimal("0.1000")
    for n, amounts in enumerate(([ends[0], small], [ends[1]], [small])):
        ids = pa.array(range(10 * n, 10 * n + len(amounts)), pa.int64())
        ok(write(t, "sales.d", pa.table({"id": ids, "amount": pa.array(amounts, kind)})))
    for where, ids in {
        f"amount = {ends[0]}": [0],
        f"amount >= {ends[1]}": [0, 10],
        f"amount < {ends[0]}": [1, 10, 20],
        f"amount = {small}": [1, 20],
    }.items():
        found = sql(t, f"SELECT id FROM sales.d WHERE {where} ORDER BY id").raise_for_error()
        assert found.value["id"].to_pylist() == ids, where


@pytest.mark.parametrize(
    "left_out", [["minValues", "maxValues"], ["maxValues"], ["minValues", "maxValues", "nullCount"]]
)
@pytest.mark.parametrize("column", ["flag", "n"])
def test_a_filter_finds_rows_whose_ends_another_tool_left_out_of_the_log(t, column, left_out):
    """Spark says how many flags are null, not the smallest and the largest, and a program may say
    nothing of a column. Arrow was given a null for what is missing, which no value passes."""
    ok(write(t, "sales.s", pa.table({"id": [0], "flag": [True], "n": [1]})))
    folder = lake_folder(t) / "s"
    shutil.rmtree(folder)
    rows = pa.table({"id": [1, 2, 3], "flag": [True, False, None], "n": [1, 0, None]})
    deltalake.write_deltalake(str(folder), rows)
    (entry,) = (folder / "_delta_log").glob("*.json")
    lines = [json.loads(line) for line in entry.read_text(encoding="utf-8").splitlines()]
    (add,) = (line["add"] for line in lines if "add" in line)
    stats = json.loads(add["stats"])
    for part in left_out:
        del stats[part][column]
    add["stats"] = json.dumps(stats)
    entry.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    first = {"flag": "flag = true", "n": "n > 0"}[column]
    for where, ids in {first: [1], f"{column} is null": [3], "id = 2": [2]}.items():
        found = sql(t, f"SELECT id FROM sales.s WHERE {where}").raise_for_error()
        assert found.value["id"].to_pylist() == ids, where


@pytest.mark.parametrize("left_out", [["minValues", "maxValues"], ["maxValues"],
                                      ["minValues", "maxValues", "nullCount"]])  # fmt: skip
@pytest.mark.parametrize("ends", ["none", "of a field in it"])
def test_a_filter_on_a_struct_finds_rows_whose_ends_another_tool_left_out(t, ends, left_out):
    """Spark says nothing of a struct of flags, nor of what comes after a table's first 32 columns.
    So `a is null` found no row, and `a is not null` each of them."""
    kind = pa.struct([("ok", pa.bool_()), ("in", pa.struct([("n", pa.int64())]))])
    values = pa.array([{"ok": True, "in": {"n": 1}}, None, {"ok": None, "in": None}], kind)
    ok(write(t, "sales.s", pa.table({"id": [1, 2, 3], "a": values})))
    (entry,) = (lake_folder(t) / "s" / "_delta_log").glob("*.json")
    lines = [json.loads(line) for line in entry.read_text(encoding="utf-8").splitlines()]
    (add,) = (line["add"] for line in lines if "add" in line)
    stats = json.loads(add["stats"])
    for part in left_out:
        of = stats[part] if ends == "none" else stats[part]["a"]
        del of["a" if ends == "none" else "in"]
    add["stats"] = json.dumps(stats)
    entry.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    for where, ids in {
        "a is null": [2],
        "a is not null": [1, 3],
        "a.ok": [1],
        "id = 3": [3],
        'a."in".n is null': [2, 3],
        "a <> {'ok': false, 'in': null}": [1, 3],
    }.items():
        found = sql(t, f"SELECT id FROM sales.s WHERE {where} ORDER BY id").raise_for_error()
        assert found.value["id"].to_pylist() == ids, where


def test_a_struct_costs_no_query_the_log_s_ends(t):
    """A query by another column passes over a file as ever, though in one of them each field of the
    struct is null: here one that can't be read, which says so when it is opened."""
    kind = pa.struct([("ok", pa.bool_()), ("tags", pa.list_(pa.string()))])
    rows = pa.table({"id": [1, 2], "a": pa.array([{"ok": True}, {"ok": None}], kind)})
    ok(write(t, "sales.s", rows))
    before = set(lake_folder(t).rglob("*.parquet"))
    late_rows = {"id": [101, 102], "a": pa.array([{"ok": None}, {"ok": None}], kind)}
    ok(write(t, "sales.s", pa.table(late_rows)))
    (late,) = set(lake_folder(t).rglob("*.parquet")) - before
    late.write_bytes(b"x" * late.stat().st_size)
    found = sql(t, "SELECT id FROM sales.s WHERE id < 10 ORDER BY id").raise_for_error()
    assert found.value["id"].to_pylist() == [1, 2]


def test_a_column_that_is_all_null_costs_no_query_the_log_s_ends(t):
    """The log has none for it, rightly. A query by another column passes over a file as ever: here
    one that can't be read, which says so when it is opened."""
    rows = pa.table({"id": [1, 2], "note": pa.array([None, None], pa.string())})
    ok(write(t, "sales.s", rows))
    before = set(lake_folder(t).rglob("*.parquet"))
    ok(write(t, "sales.s", rows.set_column(0, "id", pa.array([101, 102]))))
    (late,) = set(lake_folder(t).rglob("*.parquet")) - before
    late.write_bytes(b"x" * late.stat().st_size)
    found = sql(t, "SELECT id FROM sales.s WHERE id < 10 ORDER BY id").raise_for_error()
    assert found.value["id"].to_pylist() == [1, 2]
    assert error(sql(t, "SELECT id FROM sales.s")).code == "TABLE_UNREADABLE"


LEFT_OPEN = """
import toft
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig

toft.init(vault=VaultConfig(secret_store=MemorySecrets()))
held = toft.dataset.fetch_many(sql="SELECT * FROM sales.orders ORDER BY id")
print(held.fetch_many(10).num_rows, flush=True)
"""


def test_a_script_that_ends_with_a_cursor_half_read_ends(main, tmp_path):
    """As a notebook's last cell leaves one, or a script that forgets to close it."""
    ok(write(main, "sales.orders", orders(200_000)))
    main.close()
    done = subprocess.run(
        [sys.executable, "-c", LEFT_OPEN],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,
    )
    assert (done.returncode, done.stdout, done.stderr) == (0, "10\n", "")
