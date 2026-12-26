"""`db.screen`: whether a text only reads, told by the text alone. The Scratch page asks it before
it asks for a yes on production, so it refuses what a fetch would leave to the server."""

from __future__ import annotations

import pytest

from toft.testing import failed, ok

ENGINES = ("oracle", "postgres", "sqlite")


def screened(s, sql: str, platform: str):
    return s.read("db.screen", sql=sql, platform=platform)


@pytest.mark.parametrize("platform", ENGINES)
@pytest.mark.parametrize(
    ("sql", "word"),
    [
        ("DELETE FROM orders", "DELETE"),
        ("MERGE INTO orders USING x ON (1 = 1) WHEN MATCHED THEN DELETE", "MERGE"),
        ("PRAGMA user_version = 7", "PRAGMA"),
        ("ATTACH 'x.db' AS x", "ATTACH"),
        ("COPY orders TO PROGRAM 'cat'", "COPY"),
        ("EXPLAIN ANALYZE DELETE FROM orders", "EXPLAIN"),
        ("-- only reads\nTRUNCATE TABLE orders", "TRUNCATE"),
        ("WITH gone AS (DELETE FROM orders RETURNING id) SELECT id FROM gone", "DELETE"),
        ("WITH a AS (SELECT 1), b AS (/* x */ INSERT INTO t VALUES (1) RETURNING 1) SELECT 1",
         "INSERT"),
        ("WITH a AS MATERIALIZED (UPDATE t SET a = 1 RETURNING a) SELECT a FROM a", "UPDATE"),
        ("WITH a AS NOT MATERIALIZED (MERGE INTO t USING s ON (true)) SELECT 1", "MERGE"),
        ("SELECT * FROM (WITH d AS (DELETE FROM t RETURNING 1) SELECT * FROM d) x", "DELETE"),
        ("WITH a AS (SELECT 1 AS id) DELETE FROM orders WHERE id IN (SELECT id FROM a)", "DELETE"),
        ("WITH a AS (SELECT 1) UPDATE orders SET id = 2", "UPDATE"),
        ("WITH a AS (SELECT 1), b(x) AS (SELECT 2) INSERT INTO orders SELECT x FROM b", "INSERT"),
        ("WITH a AS (SELECT 1) REPLACE INTO orders SELECT 1", "REPLACE"),
        ("WITH a AS (SELECT 1) MERGE INTO t USING a ON (true) WHEN MATCHED THEN DELETE", "MERGE"),
        ("WITH RECURSIVE a(id) AS (SELECT 1) CYCLE id SET looped USING path DELETE FROM t",
         "DELETE"),
        ("WITH a AS (WITH b AS (SELECT 1) DELETE FROM t RETURNING 1) SELECT 1", "DELETE"),
        ("WITH a AS (WITH b AS (SELECT 1) UPDATE t SET a = 1 RETURNING a) SELECT 1", "UPDATE"),
        ("SELECT * FROM (WITH a AS (WITH b AS (SELECT 1), c AS (SELECT 2) DELETE FROM t) SELECT 1)",
         "DELETE"),
        ("SELECT id INTO copied FROM orders", "INTO"),
        ("SELECT id INTO TEMP copied FROM orders", "INTO"),
        ("SELECT id FROM orders FOR UPDATE", "FOR UPDATE"),
        ("SELECT id FROM orders FOR NO KEY UPDATE SKIP LOCKED", "FOR UPDATE"),
        ("SELECT id FROM orders FOR KEY SHARE", "FOR SHARE"),
        ("SELECT * FROM (SELECT id FROM orders FOR UPDATE) x", "FOR UPDATE"),
        ("(SELECT id FROM orders) FOR SHARE", "FOR SHARE"),
        ("WITH a AS ((SELECT id FROM orders) FOR UPDATE) SELECT 1", "FOR UPDATE"),
        ("SELECT 1; DELETE FROM orders", "more than one"),
        ("SELECT 1;;\n-- and\nSELECT 2", "more than one"),
    ],
)  # fmt: skip
def test_what_does_more_than_read_is_refused_by_its_text(s, platform, sql, word):
    e = failed(screened(s, sql, platform), "READ_ONLY_SQL")
    assert word in e.message
    assert "orders" not in e.message and "copied" not in e.message  # words of SQL, no name
    assert "database's own tools" in e.hint


@pytest.mark.parametrize("platform", ENGINES)
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM orders",
        "SELECT id FROM orders;",
        "SELECT id FROM orders ; -- the end\n",
        "SELECT 'DELETE FROM x; INTO', \"INTO\" FROM orders -- ; DELETE",
        "WITH delete_me AS (SELECT 1 AS id) SELECT id FROM delete_me",
        "WITH a AS (SELECT count(*) deleted, 'UPDATE t SET' b FROM t) SELECT * FROM a",
        "WITH a AS (SELECT 1), b AS (SELECT 2) SELECT (SELECT count(*) FROM a) FROM b",
        "SELECT o.updated, o.for_update FROM orders o ORDER BY 1",
        "SELECT REPLACE(note, 'a', 'b') FROM orders",
        "WITH a AS (SELECT 1) SELECT REPLACE('a', 'b', 'c') FROM a",
        "WITH a AS (WITH b AS (SELECT 1 AS id) SELECT id FROM b) SELECT id FROM a",
        "SELECT * FROM orders PIVOT (SUM(amount) FOR share IN (1, 2))",
    ],
)
def test_what_only_reads_is_let_through(s, platform, sql):
    assert ok(screened(s, sql, platform)).report == {}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) delete FROM t",  # DELETE and UPDATE are names on PostgreSQL
        "WITH a AS (SELECT 1) SELECT count(*) delete FROM a",
        "WITH delete AS (SELECT 1), update AS (SELECT 2) SELECT * FROM delete, update",
        "SELECT t.into, 1 AS into FROM t",
        "SELECT * FROM json_to_record('{}') AS (update text, delete int)",
        "SELECT substring(a FOR 3), extract(day FROM b) FROM t",
        "SELECT substring(name FOR share) FROM t",
        "WITH a AS (WITH b AS (SELECT 1) SELECT count(*) delete FROM b) SELECT * FROM a",
        "VALUES (1), (2)",
        "TABLE orders",
    ],
)
def test_a_name_that_is_a_word_elsewhere_is_no_change_on_postgresql(s, sql):
    ok(screened(s, sql, "postgres"))


def test_the_refusal_says_where_the_word_stands(s):
    e = failed(screened(s, "WITH a AS (SELECT 1)\n  DELETE FROM t", "postgres"), "READ_ONLY_SQL")
    assert (e.at.line, e.at.column, e.at.length) == (2, 3, 6)


def test_a_platform_that_is_no_database_s_is_refused(s):
    failed(screened(s, "SELECT 1", "sftp"), "INVALID_PARAMS")


def test_it_leaves_no_run_and_needs_no_profile(s):
    ok(screened(s, "SELECT 1", "oracle"))
    assert not s.read("runs.list", operation="db.screen").report["runs"]
