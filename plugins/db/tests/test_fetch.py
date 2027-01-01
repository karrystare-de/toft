"""db.fetch_one, fetch_many and fetch_all: one query, read-only, on the driver's own cursor
(Oracle's arraysize, a PostgreSQL server-side cursor's itersize, an SQLite file opened by the
child db.sqlite), its rows as Arrow of types decided before a row is read. Run inline with
fake drivers."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pytest

from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import ctrl_c_at, failed, ok
from toft_db.types import sqlite

from .fakes import ORACLE_TYPES, PgColumn, Result

NUMBER, VARCHAR = ORACLE_TYPES["DB_TYPE_NUMBER"], ORACLE_TYPES["DB_TYPE_VARCHAR"]
ORA_ORDERS = "SELECT id, amount, note FROM orders WHERE region = :region"
PG_ORDERS = "SELECT id, amount, doc FROM orders WHERE region = %(region)s"
LOCAL_ORDERS = "SELECT id, amount, note FROM orders WHERE amount > :least ORDER BY id"


def ora_orders(n: int) -> Result:
    """`n` orders as Oracle describes and fetches them: NUMBER(10), NUMBER(10,2) as decimals
    (fetch_decimals), and text."""
    description = [
        ("ID", NUMBER, 11, None, 10, 0, False),
        ("AMOUNT", NUMBER, 13, None, 10, 2, True),
        ("NOTE", VARCHAR, 40, 40, None, None, True),
    ]
    return Result(description, [(Decimal(i), Decimal(f"{i}.50"), f"n{i}") for i in range(n)])


def pg_orders(n: int) -> Result:
    """`n` orders as psycopg describes them: int4, numeric(10,2) and json (read as text)."""
    description = [PgColumn("id", 23), PgColumn("amount", 1700, 10, 2), PgColumn("doc", 114)]
    rows = [(i, Decimal(f"{i}.50"), f'{{"i": {i}}}') for i in range(n)]
    return Result(description, rows)


def scope_files() -> list[Path]:
    """Every file in every tenant's scopes: its files and its temp folders."""
    return sorted(
        p
        for p in toft_home().glob("tenants/*/*/**/*")
        if p.is_file() and p.relative_to(toft_home()).parts[2] in ("files", "temp")
    )


@pytest.fixture
def orders_db(app_db) -> Path:
    """The SQLite file with 25 orders."""
    with sqlite3.connect(app_db) as conn:
        conn.executemany(
            "INSERT INTO orders (id, amount, note) VALUES (?, ?, ?)",
            [(i, i + 0.5, None if i % 2 else f"n{i}") for i in range(25)],
        )
    conn.close()
    return app_db


# -- fetch_all -------------------------------------------------------------------------------


@pytest.mark.parametrize("server", ["erp", "shop"])
def test_a_server_is_asked_with_the_day_of_a_date_word(s, request, server):
    """And `@@bob` as the text `@bob`: what the driver binds."""
    profile = request.getfixturevalue(server)
    fake = request.getfixturevalue({"erp": "oracle", "shop": "postgres"}[server])
    sql = ORA_ORDERS if server == "erp" else PG_ORDERS
    fake.queries[sql] = ora_orders(2) if server == "erp" else pg_orders(2)
    fetch = {"profile": profile, "sql": sql, "today": "2026-12-29"}
    done = ok(s.dispatch("db.fetch_all", binds={"region": "@last-month"}, **fetch))
    assert done.report["dates"] == [{"name": "region", "word": "@last-month", "day": "2026-11-01"}]
    ok(s.dispatch("db.fetch_all", binds={"region": "@@bob"}, **{**fetch, "today": None}))
    assert [ran.binds for ran in fake.ran] == [{"region": "2026-11-01"}, {"region": "@bob"}]


def test_fetch_all_on_oracle_reads_arraysize_rows_at_a_time_as_decimals(s, erp, oracle):
    oracle.queries[ORA_ORDERS] = ora_orders(25)
    before = scope_files()
    res = ok(
        s.dispatch(
            "db.fetch_all", profile=erp, sql=ORA_ORDERS, binds={"region": "EU"},
            oracle={"arraysize": 10},
        )
    )  # fmt: skip
    table = res.value
    assert isinstance(table, pa.Table) and table.num_rows == 25 and res.metrics["rows"] == 25
    assert table.schema == pa.schema(
        [("ID", pa.int64()), ("AMOUNT", pa.decimal128(10, 2)), ("NOTE", pa.large_string())]
    )
    assert table.column("AMOUNT")[3].as_py() == Decimal("3.50")
    (ran,) = oracle.ran
    assert ran.binds == {"region": "EU"} and ran.fetches == [10, 10, 10, 10]
    assert ran.options == {"fetch_lobs": False, "fetch_decimals": True}
    sent = [c["sql"] for c in oracle.cursors]
    assert sent == ["SET TRANSACTION READ ONLY", ORA_ORDERS]  # the query in its transaction
    assert oracle.cursors[1]["arraysize"] == 10
    (conn,) = oracle.connections
    assert ran.closed and not ran.cancelled and conn.rollbacks == 1 and conn.closed
    assert res.report["profile"] == erp and res.report["platform"] == "oracle"
    assert scope_files() == before  # the rows are the result: no file in any scope


def test_fetch_all_on_postgres_declares_a_server_cursor_in_a_read_only_transaction(
    s, shop, postgres
):
    postgres.queries[PG_ORDERS] = pg_orders(7)
    res = ok(
        s.dispatch(
            "db.fetch_all", profile=shop, sql=PG_ORDERS, binds={"region": "EU"},
            postgres={"itersize": 3},
        )
    )  # fmt: skip
    table = res.value
    assert table.schema == pa.schema(
        [("id", pa.int32()), ("amount", pa.decimal128(10, 2)), ("doc", pa.large_string())]
    )
    assert table.column("doc")[2].as_py() == '{"i": 2}'
    (ran,) = postgres.ran
    assert ran.binds == {"region": "EU"} and ran.fetches == [3, 3, 3, 3]
    assert ran.options["read_only"] and ran.options["itersize"] == 3
    loaders = ran.options["loaders"]
    assert {114, 199, 2950, 1186} <= set(loaders)  # json, json[], uuid, interval: as text
    assert not {16, 23, 25, 1700} & set(loaders)  # each has an Arrow type of its own
    (conn,) = postgres.connections
    # rolled back, never committed: a pg_notify() the query sent is never delivered
    assert conn.transactions == ["BEGIN READ ONLY", "ROLLBACK"] and conn.closed
    declared = [q for q, _ in conn.queries if q.startswith("DECLARE ")]
    assert len(declared) == 1 and declared[0].endswith(f"CURSOR FOR {PG_ORDERS}")
    assert ran.closed and not ran.cancelled


def test_fetch_all_on_sqlite_reads_the_file_through_its_child_and_types_the_columns(
    s, local, orders_db
):
    res = ok(s.dispatch("db.fetch_all", profile=local, sql=LOCAL_ORDERS, binds={"least": 20}))
    table = res.value
    assert table.schema == pa.schema(
        [("id", pa.int64()), ("amount", pa.float64()), ("note", pa.large_string())]
    )
    assert table.column("id").to_pylist() == [20, 21, 22, 23, 24]
    assert table.column("note").to_pylist() == ["n20", None, "n22", None, "n24"]
    assert res.report["platform"] == "sqlite"


def test_a_query_that_finds_no_rows_is_an_empty_table_with_its_columns(s, erp, oracle):
    oracle.queries[ORA_ORDERS] = ora_orders(0)
    res = ok(s.dispatch("db.fetch_all", profile=erp, sql=ORA_ORDERS, binds={"region": "XX"}))
    assert res.value.num_rows == 0 and res.value.column_names == ["ID", "AMOUNT", "NOTE"]


def test_fetch_all_past_max_rows_is_truncated_and_cancels_the_query(s, erp, oracle):
    oracle.queries[ORA_ORDERS] = ora_orders(25)
    res = s.dispatch(
        "db.fetch_all", profile=erp, sql=ORA_ORDERS, binds={"region": "EU"}, max_rows=5,
        oracle={"arraysize": 10},
    )  # fmt: skip
    assert res.status is Status.PARTIAL and res.value.num_rows == 5
    (warning,) = res.warnings
    assert warning.code == "TRUNCATED"
    assert "db.fetch_many" in warning.hint and "to=" in warning.hint
    (ran,) = oracle.ran
    # max_rows and one more, in one fetch (not arraysize), then closed with rows left
    assert ran.cancelled and ran.fetches == [6]


# -- fetch_one -------------------------------------------------------------------------------


@pytest.mark.parametrize("platform", ["oracle", "postgres"])
def test_fetch_one_is_the_first_row_and_cancels_the_query(s, erp, shop, oracle, postgres, platform):
    server, profile, sql, made = {
        "oracle": (oracle, erp, ORA_ORDERS, ora_orders),
        "postgres": (postgres, shop, PG_ORDERS, pg_orders),
    }[platform]
    server.queries[sql] = made(25)
    knobs = {platform: {"arraysize" if platform == "oracle" else "itersize": 10}}
    res = ok(s.dispatch("db.fetch_one", profile=profile, sql=sql, binds={"region": "EU"}, **knobs))
    assert res.value.num_rows == 1 and res.value.column(0).to_pylist() == [0]
    (ran,) = server.ran
    assert ran.cancelled and ran.fetches == [1]  # one row asked of the server, not arraysize
    if platform == "postgres":
        assert postgres.connections[0].transactions == ["BEGIN READ ONLY", "ROLLBACK"]
        assert ran.options["itersize"] == 1  # FETCH FORWARD 1
    else:
        assert (oracle.cursors[1]["arraysize"], oracle.cursors[1]["prefetchrows"]) == (1, 2)


def test_fetch_all_with_max_rows_fetches_no_more_than_it_keeps(s, erp, oracle):
    oracle.queries[ORA_ORDERS] = ora_orders(25)
    res = s.dispatch("db.fetch_all", profile=erp, sql=ORA_ORDERS, max_rows=4)
    assert res.status is Status.PARTIAL and res.value.num_rows == 4
    assert oracle.cursors[1]["arraysize"] == 5 and oracle.ran[0].fetches == [5]


@pytest.fixture
def mixed_db(app_db) -> Path:
    """The SQLite file with a column whose first two values are integers, then text."""
    with sqlite3.connect(app_db) as conn:
        conn.execute("CREATE TABLE m (v)")
        conn.executemany("INSERT INTO m (v) VALUES (?)", [(1,), (2,), ("x",)])
    conn.close()
    return app_db


MIXED = "SELECT v FROM m ORDER BY rowid"


def test_sqlite_types_a_bounded_fetch_by_the_rows_it_returns(s, local, mixed_db):
    """fetch_one reads one row, so it types from that one, not by scanning the table."""
    res = ok(s.dispatch("db.fetch_one", profile=local, sql=MIXED))
    assert res.value.schema.field("v").type == pa.int64() and not res.warnings
    res = s.dispatch("db.fetch_all", profile=local, sql=MIXED, max_rows=1)  # reads 2
    assert res.status is Status.PARTIAL and res.value.schema.field("v").type == pa.int64()


def test_sqlite_types_an_unbounded_read_from_every_row(s, local, mixed_db):
    res = ok(s.dispatch("db.fetch_all", profile=local, sql=MIXED))
    assert res.value.column("v").to_pylist() == ["1", "2", "x"]
    (warning,) = res.warnings
    assert warning.code == "SQLITE_MIXED_TYPES" and "v:" in warning.message


@pytest.mark.parametrize("far", [2**53 + 1, -(2**53) - 1, 1234567890123456789, -(2**63)])
def test_whole_numbers_that_a_float_would_round_are_text_beside_fractions(s, local, app_db, far):
    """Two ids came back as one number, with no word."""
    with sqlite3.connect(app_db) as conn:
        conn.execute("CREATE TABLE f (v, w)")
        conn.executemany(
            "INSERT INTO f VALUES (?, ?)", [(far, 2**53), (0.5, 0.5), (None, -(2**53))]
        )
    conn.close()
    res = ok(s.dispatch("db.fetch_all", profile=local, sql="SELECT v, w FROM f ORDER BY rowid"))
    assert res.value.column("v").to_pylist() == [str(far), "0.5", None]
    assert res.value.column("w").to_pylist() == [2.0**53, 0.5, -(2.0**53)]  # each as it is
    (warning,) = res.warnings
    assert warning.code == "SQLITE_MIXED_TYPES"
    assert warning.message == (
        "v: holds fractions, and whole numbers that a float would round, so it is read as text"
    )


NOT_UTF8 = {
    "a text and bytes": ["hunter2", b"\xff\xfe"],
    "a number and bytes": [1, b"\xff\xfe"],
    "a text of another encoding": ["cast(x'61e9' as text)"],
}


def of_no_utf8(app_db: Path, held: str, name: str = "v") -> None:
    """A table `b` whose second column, `name`, holds that."""
    q = '"' + name.replace('"', '""') + '"'
    with sqlite3.connect(app_db) as conn:
        conn.execute(f"CREATE TABLE b (id INTEGER PRIMARY KEY, {q})")
        for one in NOT_UTF8[held]:
            made = str(one).startswith("cast(")
            sql = f"INSERT INTO b ({q}) VALUES ({one if made else '?'})"
            conn.execute(sql, () if made else (one,))
    conn.close()


@pytest.mark.parametrize("name", ["v", "order", "Größe", "x" * 250])
@pytest.mark.parametrize("held", NOT_UTF8)
def test_a_column_that_is_no_utf_8_is_named_with_ways_that_read_it(s, local, app_db, held, name):
    """Python's own words have the value, and a part of such a name: they stay out."""
    of_no_utf8(app_db, held, name)
    fetch = {"profile": local, "sql": "SELECT * FROM b ORDER BY id"}
    error = failed(s.dispatch("db.fetch_all", **fetch), "COLUMN_NOT_UTF8")
    assert f"column 2 of the query, `{name}`, holds" in error.message
    assert error.category is ErrorCategory.INVALID_INPUT
    assert not any(part in str(error) for part in ("hunter2", "xff", "xe9", "\ufffd", "61"))
    ways = re.findall(r'(?:CAST|hex)\(".*?\)', error.hint)
    assert len(ways) == 2
    for way in ways:
        read = ok(s.dispatch("db.fetch_all", profile=local, sql=f"SELECT {way} AS w FROM b"))
        assert read.value.num_rows == len(NOT_UTF8[held]) and not read.warnings
    with pytest.raises(HandlerError) as e:
        list(s.db.fetch_many(size=10, **fetch))
    assert e.value.code == "COLUMN_NOT_UTF8"


def test_bytes_that_are_meant_as_bytes_are_not_the_column_that_is_named(s, local, app_db):
    """A BLOB beside the text, with bytes that are no UTF-8 either: it reads as it is."""
    with sqlite3.connect(app_db) as conn:
        conn.execute("CREATE TABLE b (raw BLOB, v TEXT)")
        conn.execute("INSERT INTO b VALUES (x'fffe', cast(x'61e9' as text))")
    conn.close()
    error = failed(s.dispatch("db.fetch_all", profile=local, sql="SELECT * FROM b"),
                   "COLUMN_NOT_UTF8")  # fmt: skip
    assert "column 2 of the query, `v`, holds" in error.message and "raw" not in str(error)
    read = ok(s.dispatch("db.fetch_all", profile=local, sql="SELECT raw FROM b"))
    assert read.value["raw"].to_pylist() == [b"\xff\xfe"]


def test_a_column_whose_name_may_hold_a_value_is_told_by_its_place(s, local, app_db):
    """One with no name of its own is called by its whole text."""
    of_no_utf8(app_db, "a text of another encoding")
    sql = "SELECT id, 'hunter2' || v FROM b"
    error = failed(s.dispatch("db.fetch_all", profile=local, sql=sql), "COLUMN_NOT_UTF8")
    assert "column 2 of the query holds" in error.message
    assert "hunter2" not in str(error) and "hex(that column)" in error.hint


@pytest.mark.parametrize("far", [2**63, -(2**63) - 1, 10**30])
def test_a_whole_number_that_sqlite_has_not_is_refused_as_a_bind(s, local, app_db, far):
    given = {"profile": local, "sql": "SELECT :a AS a, :far AS far"}
    error = failed(
        s.dispatch("db.fetch_all", binds={"a": 1, "far": far}, **given), "VALUE_DOES_NOT_FIT"
    )
    assert "`far`" in error.message and str(far) not in str(error) and "64 bits" in error.message
    edge = {"a": 2**63 - 1, "far": -(2**63)}
    assert ok(s.dispatch("db.fetch_all", binds=edge, **given)).value.to_pylist() == [edge]
    as_text = ok(s.dispatch("db.fetch_all", binds={"a": 1, "far": str(far)}, **given))
    assert as_text.value.column("far").to_pylist() == [str(far)]


def test_a_large_fraction_beside_whole_numbers_stays_a_number(s, local, app_db):
    sql = "SELECT 1 AS v UNION ALL SELECT 1e300 UNION ALL SELECT -2.5e20"
    res = ok(s.dispatch("db.fetch_all", profile=local, sql=sql))
    assert res.value.column("v").to_pylist() == [1.0, 1e300, -2.5e20] and not res.warnings


def test_a_sqlite_cursor_types_from_its_first_batch_and_names_a_later_misfit(s, local, mixed_db):
    cur = s.db.fetch_many(profile=local, sql=MIXED, size=2)
    assert cur.to_arrow().schema.field("v").type == pa.int64()
    with pytest.raises(HandlerError) as e:
        cur.fetch_many()
    assert e.value.code == "VALUE_DOES_NOT_FIT" and "v" in e.value.message
    assert "x" not in e.value.message.replace("fit", "")  # never the value


def test_fetch_one_of_no_rows_is_an_empty_table_with_the_columns(s, local, app_db):
    res = ok(s.dispatch("db.fetch_one", profile=local, sql="SELECT id, note FROM orders"))
    assert res.value.num_rows == 0 and res.value.column_names == ["id", "note"]


# -- fetch_many ------------------------------------------------------------------------------


def test_fetch_many_keeps_one_connection_and_each_step_reads_the_next_rows(s, erp, oracle):
    oracle.queries[ORA_ORDERS] = ora_orders(25)
    cur = ok(
        s.dispatch(
            "db.fetch_many", profile=erp, sql=ORA_ORDERS, binds={"region": "EU"}, size=4,
            oracle={"arraysize": 4},
        )
    )  # fmt: skip
    assert cur.value.column("ID").to_pylist() == [0, 1, 2, 3]
    assert ok(s.next_batch(cur.run_id, 4)).value.column("ID").to_pylist() == [4, 5, 6, 7]
    assert ok(s.next_batch(cur.run_id, 4)).value.column("ID").to_pylist() == [8, 9, 10, 11]
    assert len(oracle.connections) == 1 and not oracle.connections[0].closed
    (ran,) = oracle.ran
    assert not ran.closed
    ok(s.close_cursor(cur.run_id))
    assert ran.cancelled and oracle.connections[0].closed  # close() ended the query


def test_closing_a_postgres_cursor_closes_it_and_rolls_its_transaction_back(s, shop, postgres):
    postgres.queries[PG_ORDERS] = pg_orders(25)
    cur = s.db.fetch_many(
        profile=shop, sql=PG_ORDERS, binds={"region": "EU"}, size=5, postgres={"itersize": 5}
    )
    assert cur.fetch_many().column("id").to_pylist() == [5, 6, 7, 8, 9]
    cur.close()
    (conn,) = postgres.connections
    assert postgres.ran[0].cancelled and conn.transactions[-1] == "ROLLBACK" and conn.closed


def test_a_sqlite_cursor_reads_on_and_closes_the_file(s, local, orders_db):
    cur = s.db.fetch_many(profile=local, sql="SELECT id FROM orders ORDER BY id", size=10)
    assert cur.to_arrow().column("id").to_pylist() == list(range(10))
    assert cur.fetch_many(10).column("id").to_pylist() == list(range(10, 20))
    assert cur.fetch_all().column("id").to_pylist() == list(range(20, 25))
    assert cur.done


# -- what a fetch refuses ------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO orders VALUES (1)",
        "SET default_transaction_read_only = off",
        "BEGIN READ WRITE",
        "  -- a comment first\n  DELETE FROM orders",
        "/* a /* nested */ comment */ UPDATE orders SET note = 'x'",
        "CALL refresh()",
        "",
    ],
)
@pytest.mark.parametrize("platform", ["oracle", "postgres", "sqlite"])
def test_sql_that_is_no_query_is_read_only_sql_while_planning(
    s, erp, shop, local, oracle, postgres, platform, sql
):
    profile = {"oracle": erp, "postgres": shop, "sqlite": local}[platform]
    if platform == "oracle" and sql.startswith("/*"):
        sql = "/* a comment */ UPDATE orders SET note = 'x'"  # Oracle's comments don't nest
    e = failed(s.dispatch("db.fetch_all", profile=profile, sql=sql), "READ_ONLY_SQL")
    assert "one query" in e.hint.lower() or "SELECT" in e.hint
    assert not oracle.connections and not postgres.connections  # refused before connecting


# the reviewer's query: nested inline PL/SQL, which committed a row with no grant needed
NESTED_PLSQL = (
    "SELECT /*+ WITH_PLSQL */ * FROM (WITH FUNCTION g RETURN NUMBER IS PRAGMA "
    "AUTONOMOUS_TRANSACTION; BEGIN INSERT INTO t71 VALUES (96,'nested with fn'); COMMIT; "
    "RETURN 1; END; SELECT g() AS x FROM dual)"
)


@pytest.mark.parametrize(
    "sql",
    [
        NESTED_PLSQL,
        "WITH FUNCTION f RETURN NUMBER IS BEGIN DELETE FROM t; RETURN 1; END; SELECT f FROM dual",
        "SELECT * FROM (WITH PROCEDURE p IS BEGIN NULL; END; SELECT 1 FROM dual)",
        "SELECT /*+ WITH_PLSQL */ 1 FROM dual",  # the hint alone
        "SELECT 1 FROM dual -- with function f return number\n",  # a comment is read too
        "SELECT s71.NEXTVAL FROM dual",  # it advances the sequence, whatever the grants
        'SELECT s71."NEXTVAL" FROM dual',
        "SELECT 'it''s' AS a, s71.nextval FROM dual",  # after a quote that holds a quote
        "SELECT q'[it's]' AS a, s71.NEXTVAL FROM dual",  # after a q-quote
        "SELECT 'x",  # a quote that never ends hides what follows
        "SELECT 1 FROM dual /* a comment that never ends",
        'SELECT "x FROM dual',
    ],
)
def test_oracle_sql_that_declares_plsql_or_advances_a_sequence_is_refused_in_main(
    s, erp, oracle, sql
):
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "READ_ONLY_SQL")
    assert "nested with fn" not in e.message and "t71" not in e.message  # words, no text
    assert not oracle.connections  # refused while planning


@pytest.mark.parametrize(
    "sql",
    [
        "WITH function AS (SELECT 1 AS x FROM dual) SELECT x FROM function",  # a CTE's name
        "SELECT 'WITH FUNCTION f /* -- */' AS x FROM dual",
        "SELECT q'[it's WITH FUNCTION, NEXTVAL]' AS x FROM dual",
        "SELECT q'{a}' || Nq'<b>' || 'NEXTVAL' AS x FROM dual",
        'SELECT "WITH_PLSQL", "nextval" FROM t',  # quoted names of columns
        "SELECT s71.CURRVAL FROM dual",  # reads, never advances
    ],
)
def test_oracle_words_in_quotes_or_names_are_not_refused(s, erp, oracle, sql):
    oracle.queries[sql] = Result([("X", NUMBER, 2, None, 1, 0, False)], [(Decimal(1),)])
    assert ok(s.dispatch("db.fetch_all", profile=erp, sql=sql)).value.num_rows == 1


@pytest.mark.parametrize("verb", ["fetch_one", "fetch_all", "fetch_many"])
def test_a_postgres_superuser_login_is_refused_before_the_query(s, shop, postgres, verb):
    """A superuser may write past a read-only transaction (COPY ... TO PROGRAM, lo_export)."""
    postgres.superuser = True
    postgres.queries[PG_ORDERS] = pg_orders(3)
    e = failed(s.dispatch(f"db.{verb}", profile=shop, sql=PG_ORDERS, binds={"region": "EU"}),
               "SUPERUSER_LOGIN")  # fmt: skip
    assert e.category is ErrorCategory.PERMISSION and "shop" in e.message
    assert "pg_read_all_data" in e.hint and "toft vault edit shop" in e.hint
    assert not postgres.ran and all(c.closed for c in postgres.connections)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT nextval('order_seq')",  # PostgreSQL refuses it too (25006): refused in main
        "SELECT 1 -- one line\r, nextval('order_seq')",  # a \r alone ends the comment there
        "-- one line\rDELETE FROM orders",
        "SELECT $$ x $$, nextval('order_seq')",
        "SELECT 1 /* /* nested */ still a comment",
        "SELECT $tag$ x $$",
    ],
)
def test_postgres_nextval_and_what_never_ends_are_refused_in_main(s, shop, postgres, sql):
    failed(s.dispatch("db.fetch_all", profile=shop, sql=sql), "READ_ONLY_SQL")
    assert not postgres.connections


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT E'it\\'s' AS a, $$ ; DELETE $$ AS b, $q$ x $q$ AS c",
        "SELECT 'a;b' AS a /* /* nested */ still a comment */",
    ],
)
def test_postgres_quotes_and_nested_comments_are_read_as_postgresql_reads_them(
    s, shop, postgres, sql
):
    postgres.queries[sql] = Result([PgColumn("a", 25)], [("x",)])
    assert ok(s.dispatch("db.fetch_all", profile=shop, sql=sql)).value.num_rows == 1


def test_an_oracle_query_runs_in_a_read_only_transaction_that_refuses_for_update(s, erp, oracle):
    from .fakes import OracleDatabaseError

    sql = "SELECT id FROM orders FOR UPDATE"
    oracle.queries[sql] = ora_orders(1)
    oracle.fail[sql] = OracleDatabaseError("ORA-01456: may not perform insert/delete/update")
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "READ_ONLY_SQL")
    assert "ORA-01456" in e.message


def test_a_table_changed_seconds_ago_says_to_run_it_again(s, erp, oracle):
    """A read-only transaction can't read a table whose DDL ran in the last seconds."""
    from .fakes import OracleDatabaseError

    oracle.queries[ORA_ORDERS] = ora_orders(1)
    oracle.fail[ORA_ORDERS] = OracleDatabaseError("ORA-01466: unable to read data - table")
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=ORA_ORDERS), "TABLE_JUST_CHANGED")
    assert "ORA-01466" in e.message and "again" in e.hint


def test_every_read_only_sql_has_one_category_and_one_hint(
    s, erp, shop, local, oracle, postgres, orders_db
):
    """Refused in main, or by each server: one code, one category, one hint."""
    from toft.core.sql import READ_ONLY_SQL

    from .fakes import OracleDatabaseError, PgError

    writes, pg_writes = "SELECT writes() FROM dual", "SELECT writes()"
    oracle.queries[writes] = Result([("X", NUMBER, 2, None, 1, 0, False)], [])
    oracle.fail[writes] = OracleDatabaseError("ORA-14551: cannot perform a DML operation")
    postgres.queries[pg_writes] = Result([PgColumn("x", 23)], [])
    postgres.fail[pg_writes] = PgError("cannot execute INSERT in a read-only transaction", "25006")
    errors = [
        failed(s.dispatch("db.fetch_all", profile=profile, sql=sql), READ_ONLY_SQL)
        for profile, sql in (
            (erp, "DELETE FROM t"), (erp, NESTED_PLSQL), (erp, writes), (shop, pg_writes),
            (local, "SELECT load_extension('x')"),
            (local, "SELECT 1; DELETE FROM orders"),
        )
    ]  # fmt: skip
    # a child's error (SQLite's) names the child run after its hint
    hints = {(e.category, re.sub(r" \(child run \w+\)$", "", e.hint)) for e in errors}
    assert hints == {(errors[0].category, errors[0].hint)}
    assert errors[0].category is ErrorCategory.INVALID_INPUT


def test_an_oracle_write_by_a_function_the_query_calls_is_read_only_sql(s, erp, oracle):
    """A function the query calls writes: Oracle refuses DML inside a query (ORA-14551)."""
    from .fakes import OracleDatabaseError

    sql = "SELECT writes_a_row() FROM dual"
    oracle.queries[sql] = Result([("X", NUMBER, 2, None, 1, 0, False)], [])
    oracle.fail[sql] = OracleDatabaseError("ORA-14551: cannot perform a DML operation inside")
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "READ_ONLY_SQL")
    assert "ORA-14551" in e.message and "cannot perform" not in e.message


def test_a_postgres_write_inside_the_read_only_transaction_is_read_only_sql(s, shop, postgres):
    """psycopg sends the query as DECLARE ... CURSOR FOR, in BEGIN READ ONLY: the server
    refuses a data-modifying WITH there, and any write a function makes (25006)."""
    from .fakes import PgError

    sql = "WITH gone AS (DELETE FROM orders RETURNING id) SELECT id FROM gone"
    postgres.queries[sql] = Result([PgColumn("id", 23)], [])
    postgres.fail[sql] = PgError("cannot execute DELETE in a read-only transaction", "25006")
    e = failed(s.dispatch("db.fetch_all", profile=shop, sql=sql), "READ_ONLY_SQL")
    assert "25006" in e.message and "DELETE" not in e.message


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; DELETE FROM orders",  # a second statement: sqlite3 runs one at a time
        "SELECT * FROM pragma_compile_options",  # a pragma the authorizer does not allow
        "SELECT load_extension('evil')",  # extensions are never enabled
    ],
)
def test_sqlite_runs_one_statement_that_only_reads(s, local, orders_db, sql):
    before = orders_db.read_bytes()
    e = failed(s.dispatch("db.fetch_all", profile=local, sql=sql), "READ_ONLY_SQL")
    assert "refused the query" in e.message
    assert orders_db.read_bytes() == before


@pytest.mark.parametrize(
    ("binds", "said", "kept_out"),
    [
        ({"when": "2026-12-22", "at": object()}, "bind `at`", None),
        ({"region": "EU", "Tr0ub4dor&3 x": 1}, "bind 2", "Tr0ub4dor"),  # a value, maybe
        ({"ghp_abcdefghijklmnopqrstuvwxyz0123456789": [1]}, "bind 1", "ghp_"),  # a token's shape
        ({"ghp_abcdefghijklmnopqrstuvwxyz0123456789": "@x"}, "bind 1", "ghp_"),
    ],
)
def test_binds_that_are_no_json_values_or_names_are_invalid_params(s, erp, binds, said, kept_out):
    """A bind whose name could be a value is named by its place, as run history names it."""
    res = s.dispatch("db.fetch_all", profile=erp, sql=ORA_ORDERS, binds=binds)
    e = failed(res, "INVALID_PARAMS")
    assert said in e.message
    if kept_out is not None:
        assert kept_out not in e.message + e.hint
        with RunCatalog.for_tenant(s.context) as runs:
            assert kept_out not in json.dumps(runs.query("SELECT * FROM runs"), default=str)


def test_a_percent_that_is_no_bind_is_refused_before_psycopg_reads_it_as_one(s, shop, postgres):
    sql = "SELECT id FROM orders WHERE note LIKE 'A%' AND region = %(region)s"
    postgres.queries[sql] = Result([PgColumn("id", 23)], [])
    res = s.dispatch("db.fetch_all", profile=shop, sql=sql, binds={"region": "EU"})
    e = failed(res, "INVALID_PARAMS")
    assert "a % that is no bind" in e.message and "%%" in e.hint
    alone = "SELECT id FROM orders WHERE note LIKE 'A%'"  # sent as it is: each % is itself
    postgres.queries[alone] = Result([PgColumn("id", 23)], [])
    assert s.dispatch("db.fetch_all", profile=shop, sql=alone).ok


@pytest.mark.parametrize(
    ("sql", "said"),
    [
        ("SELECT id, note, id FROM orders", "1 and 3 of the query are both called `id`"),
        ("SELECT * FROM orders a, orders b", "1 and 4 of the query are both called `id`"),
        # what the SQL holds in quotes may be a value, and so may what a column has for its name
        ('SELECT 1 AS "Marker7", 2 AS "Marker7"', "1 and 2 of the query have the same name"),
        ("SELECT 1 AS 'Marker7', 2 AS 'Marker7'", "1 and 2 of the query have the same name"),
        ("SELECT 'Marker7', 'Marker7'", "1 and 2 of the query have the same name"),
        ("SELECT id + 70123, id + 70123 FROM orders", "1 and 2 of the query have the same name"),
    ],
)
def test_two_columns_of_one_name_are_duplicate_columns(s, local, app_db, sql, said):
    e = failed(s.dispatch("db.fetch_all", profile=local, sql=sql), "DUPLICATE_COLUMNS")
    assert e.message == f"columns {said}" and "AS" in e.hint


def test_oracle_and_postgres_say_two_columns_of_one_name_too(s, erp, shop, oracle, postgres):
    sql = 'SELECT a.id, 7 AS "Marker7", \'x\' AS "Marker7" FROM a'
    oracle.queries[sql] = Result([("Marker7", NUMBER, 40, None, 9, 0, True)] * 2, [])
    postgres.queries[sql] = Result([PgColumn("id", 23), PgColumn("id", 23)], [])
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "DUPLICATE_COLUMNS")
    assert e.message == "columns 1 and 2 of the query have the same name"
    e = failed(s.dispatch("db.fetch_all", profile=shop, sql=sql), "DUPLICATE_COLUMNS")
    assert e.message == "columns 1 and 2 of the query are both called `id`"


def test_a_number_with_no_scale_warns_and_reads_at_number_scale(s, erp, oracle):
    sql = "SELECT SUM(amount) AS total FROM orders"
    oracle.queries[sql] = Result([("TOTAL", NUMBER, 40, None, None, None, True)],
                                 [(Decimal("12.125"),)])  # fmt: skip
    res = ok(s.dispatch("db.fetch_all", profile=erp, sql=sql, oracle={"number_scale": 3}))
    assert res.value.schema.field("TOTAL").type == pa.decimal128(38, 3)
    assert [w.code for w in res.warnings] == ["UNCONSTRAINED_NUMBER"]


def test_a_value_that_does_not_fit_names_its_column_never_the_value(s, erp, oracle):
    sql = "SELECT amount FROM orders"
    oracle.queries[sql] = Result([("AMOUNT", NUMBER, 13, None, 10, 2, True)],
                                 [(Decimal("1.987654321"),)])  # fmt: skip
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "VALUE_DOES_NOT_FIT")
    assert "AMOUNT" in e.message and "987654321" not in e.message + e.hint


def test_a_column_type_db_does_not_read_is_column_type_unsupported(s, erp, oracle):
    sql = "SELECT span FROM orders"
    interval = ORACLE_TYPES["DB_TYPE_INTERVAL_DS"]
    oracle.queries[sql] = Result([("SPAN", interval, 20, None, 2, 6, True)], [])
    e = failed(s.dispatch("db.fetch_all", profile=erp, sql=sql), "COLUMN_TYPE_UNSUPPORTED")
    assert "SPAN" in e.message and "Cast" in e.hint


def test_ctrl_c_as_sqlite_asks_what_a_query_may_do_cancels_the_call(s, local):
    """SQLite drops what is raised there, and says that the query asks for more than a read."""

    def at() -> bool:
        frame = sys._getframe()
        while frame is not None and frame.f_code is not sqlite._refuse_changes.__code__:
            frame = frame.f_back
        return frame is not None

    with ctrl_c_at(at, sqlite) as got:
        s.dispatch("db.fetch_all", profile=local, sql="SELECT id FROM orders")
    assert got.pressed and got.stopped
