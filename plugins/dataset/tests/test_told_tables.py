"""Which tables a query over the lakes reads is told from its text, without asking DuckDB
(`toft.core.sql_text.lake_tables`). Here DuckDB is asked: each of its own functions that stands in a
FROM and each of its words, so that what a later version of it adds is seen."""

from __future__ import annotations

from typing import Any

import duckdb
import pytest

from toft.core.sql_text import MAKE_ROWS, lake_tables

GIVEN = [
    "('sales.orders')",
    "('sales.orders', id)",
    "('FROM sales.orders')",
    "(['sales.orders'])",
    '("sales.orders")',
    "(sales.orders)",
    "(sales.orders, id)",
]
CHANGES_THE_CONNECTION = ("enable_", "disable_")


@pytest.fixture
def con():
    with duckdb.connect(config={"threads": 1, "enable_external_access": "false"}) as it:
        it.execute("CREATE SCHEMA sales; CREATE TABLE t AS SELECT 7 AS a")
        yield it


def said(con: duckdb.DuckDBPyConnection, sql: str) -> Any:
    try:
        return con.execute(sql).fetchmany(5)
    except duckdb.Error as exc:
        return type(exc).__name__, str(exc)


def is_told(sql: str) -> bool:
    told = lake_tables(sql)
    return told.others or ("sales", "orders") in told.ones


def test_every_function_of_duckdb_that_reads_the_table_it_is_given_is_told(con):
    """One that says something else once the table is there reads it."""
    listed = con.execute(
        "SELECT DISTINCT function_name FROM duckdb_functions() "
        "WHERE function_type IN ('table', 'table_macro') ORDER BY 1"
    ).fetchall()
    functions = [name for (name,) in listed if not name.startswith(CHANGES_THE_CONNECTION)]
    asked = [(name, f"FROM {name}{given}") for name in functions for given in GIVEN]
    before = [said(con, sql) for _, sql in asked]
    con.execute("CREATE TABLE sales.orders AS SELECT 1 AS id, 'EU' AS region")
    reading = {}
    for (name, sql), was in zip(asked, before, strict=True):
        if said(con, sql) != was:
            reading[sql] = name
    assert {"query", "query_table", "histogram", "pragma_table_info"} <= set(reading.values())
    assert [sql for sql in reading if not is_told(sql)] == []
    assert set(functions) >= MAKE_ROWS and not MAKE_ROWS & set(reading.values())


def test_no_word_of_duckdb_ends_the_tables_where_it_is_one_s_name(con):
    """A word that ends a FROM (`where`) is none that a table may be called without quotes."""
    con.execute("CREATE TABLE sales.orders AS SELECT 1 AS id")
    words = [w for (w,) in con.execute("SELECT keyword_name FROM duckdb_keywords()").fetchall()]
    forms = [
        "FROM t {}, query_table('sales.orders')",
        "FROM t AS {}, query_table('sales.orders')",
        "FROM {}: t, query_table('sales.orders')",
    ]
    asked = [form.format(word) for word in words for form in forms]
    read = [sql for sql in asked if said(con, sql) == [(7, 1)]]
    assert len(read) > len(words)
    assert [sql for sql in read if not is_told(sql)] == []
