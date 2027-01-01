"""`query.reads`: which saved queries over the lakes read a table. A list that leaves one out sends
somebody to drop a table that is in use, so what can't be told is said."""

from __future__ import annotations

import pytest

from toft.testing import inline_session

from .conftest import folder, ok, refused, save
from .test_lakes import MODULES


@pytest.fixture
def s():
    with inline_session(modules=MODULES) as session:
        yield session


def reads(s, texts=(), **asked):
    told = ok(s.read("query.reads", texts=texts, **(asked or {"table": "sales.orders"})))
    queries = [(q["name"], q["unsure"] is None) for q in told["queries"]]
    return queries, [t["reads"] for t in told["texts"]]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sales.orders",
        'SELECT * FROM "Sales"."Orders"',
        "SELECT 1 WHERE EXISTS (FROM sales . orders)",
        'SELECT * FROM sales."orders@3" o',
        "SELECT * FROM memory.sales.orders",
        "-- of a day\nWITH o AS (SELECT * FROM hr.people JOIN sales.orders USING (id)) FROM o",
    ],
)
def test_a_table_is_found_however_it_is_written(s, sql):
    save(s, "q", sql, engine="lakes")
    assert reads(s)[0] == reads(s, table="SALES.orders@1")[0] == reads(s, lake="sales")[0]
    assert reads(s) == ([("q", True)], [])


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sales.orders_eu",
        "SELECT * FROM hr.orders",
        "SELECT 'sales.orders' AS said -- sales.orders",
        "SELECT sales, orders FROM hr.people",
    ],
)
def test_another_table_or_a_word_in_a_text_is_none(s, sql):
    save(s, "q", sql, engine="lakes")
    assert reads(s) == ([], [])


def why(s, **asked):
    """Why nobody can tell of a query, by its name; None of one that is sure."""
    told = ok(s.read("query.reads", **(asked or {"table": "sales.orders"})))
    return {q["name"]: q["unsure"] for q in told["queries"]}


@pytest.mark.parametrize(
    "sql",
    [
        "FROM query_table($t)",
        "SELECT * FROM query($t)",
        "FROM histogram('sales.orders', id)",
        "FROM hr.people, histogram_values($t, id)",
        "FROM pragma_table_info('sales.orders')",
    ],
)
def test_of_a_name_that_is_a_value_nobody_can_tell(s, sql):
    save(s, "q", sql, engine="lakes")
    assert reads(s)[0] == reads(s, lake="crm")[0] == [("q", False)]
    assert why(s) == why(s, lake="crm") == {"q": "by_value"}
    save(s, "q", f"{sql} JOIN sales.orders USING (id)", engine="lakes")
    assert reads(s)[0] == [("q", True)] and why(s) == {"q": None}


def test_the_latest_revision_says_it_and_each_text_that_is_asked_about(s):
    first = save(s, "q", "SELECT * FROM sales.orders", engine="lakes")["sha256"]
    second = save(s, "q", "SELECT * FROM sales.other", engine="lakes")["sha256"]
    assert reads(s, texts=(first, second, "0" * 64)) == ([], [True, False, None])
    ok(s.dispatch("query.rename", name="q", to="r"))  # its texts are the same
    assert reads(s, texts=(second, first), table="sales.other") == ([("r", True)], [True, False])


def test_a_query_of_a_database_reads_no_lake_and_an_archived_one_runs_no_more(s):
    save(s, "db", "SELECT * FROM sales.orders", engine="postgres")
    gone = save(s, "old", "SELECT * FROM sales.orders", engine="lakes")
    ok(s.dispatch("artifacts.set_status", id=gone["id"], status="archived"))
    assert reads(s, texts=(gone["sha256"],)) == ([], [True])  # a pipeline may run it yet


def test_a_text_that_is_gone_may_read_anything(s):
    sha256 = save(s, "q", "SELECT * FROM hr.people", engine="lakes")["sha256"]
    for file in folder().rglob("*.sql"):
        file.write_text("SELECT 2", encoding="utf-8")
    assert reads(s, texts=(sha256,)) == ([("q", False)], [None])
    assert why(s) == {"q": "no_text"}
    for file in folder().rglob("*.sql"):
        file.unlink()
    assert why(s) == why(s, lake="hr") == {"q": "no_text"}


def test_a_level_without_queries_has_none(s):
    assert reads(s, texts=("0" * 64,)) == ([], [None])


def test_a_tenant_s_query_reads_no_table_of_personal_s(s):
    save(s, "q", "SELECT * FROM sales.orders", engine="lakes")
    assert reads(s, table="personal:sales.orders") == ([], [])
    with inline_session("personal", modules=MODULES) as personal:
        save(personal, "own", "SELECT * FROM sales.orders", engine="lakes")
        assert reads(personal, table="personal:sales.orders") == ([("own", True)], [])
    assert reads(s) == ([("q", True)], [])


def test_it_takes_one_of_the_two(s):
    for asked in ({}, {"table": "a.b", "lake": "a"}):
        refused(s.read("query.reads", **asked), "INVALID_PARAMS")
