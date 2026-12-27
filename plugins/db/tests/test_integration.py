"""db against real databases: probe, list, show, the fetch verbs and a download through the
inline executor and the real driver, and a write through a query's own SQL refused. Each
needs a disposable database, named by environment variables, and is skipped without them;
never point one at a database you care about (each makes and drops a table, and on
PostgreSQL a role: the user given must be a superuser or have CREATEROLE).

    TOFT_TEST_ORACLE_DSN=localhost:1521/FREEPDB1 TOFT_TEST_ORACLE_USER=toft_it \\
    TOFT_TEST_ORACLE_PASSWORD=... uv run pytest -m "integration and oracle" plugins/db

    TOFT_TEST_POSTGRES_HOST=localhost TOFT_TEST_POSTGRES_DATABASE=toft_it \\
    TOFT_TEST_POSTGRES_USER=toft_it TOFT_TEST_POSTGRES_PASSWORD=... \\
    uv run pytest -m "integration and postgres" plugins/db

TOFT_TEST_POSTGRES_PORT is 5432 when unset."""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import Iterator
from typing import Any

import pyarrow.parquet as pq
import pytest

import toft_db
from toft.core.errors import Place
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import add_profile, failed, inline_session, ok

TABLE = "TOFT_IT_ORDERS"
WRITES = "TOFT_WRITES_A_ROW"  # a function that inserts a row: no query may call it and write
ROWS = [(i, f"note {i}") for i in range(1, 8)]
READER = "toft_it_reader"  # PostgreSQL: the profile's role, made and dropped by the fixture


def _fetch_and_download(session, profile: str, sql: str, ddl_of: str) -> None:
    """Every fetch verb and a download of rows and of DDL, against the 7 rows of ROWS; `sql`
    takes the bind `least` (3)."""
    binds = {"least": 3}
    table = ok(session.dispatch("db.fetch_all", profile=profile, sql=sql, binds=binds)).value
    assert table.column(0).to_pylist() == [3, 4, 5, 6, 7]
    one = ok(session.dispatch("db.fetch_one", profile=profile, sql=sql, binds=binds)).value
    assert one.num_rows == 1 and one.column(1).to_pylist() == ["note 3"]
    cur = ok(session.dispatch("db.fetch_many", profile=profile, sql=sql, binds=binds, size=2))
    assert cur.value.column(0).to_pylist() == [3, 4]
    assert ok(session.next_batch(cur.run_id, 2)).value.column(0).to_pylist() == [5, 6]
    ok(session.close_cursor(cur.run_id))
    part = session.dispatch("db.fetch_all", profile=profile, sql=sql, binds=binds, max_rows=2)
    assert part.value.num_rows == 2 and [w.code for w in part.warnings] == ["TRUNCATED"]
    ok(session.dispatch("storage.create", scope="exports"))
    got = ok(session.dispatch("db.download", profile=profile, sql=sql, binds=binds,
                              to_scope="exports", to_name="orders.parquet"))  # fmt: skip
    assert got.report["files"][0]["action"] == "written"
    folder = toft_home() / "tenants" / "t" / "files" / "exports"
    assert pq.read_table(folder / "orders.parquet").num_rows == 5
    ddl = ok(session.dispatch("db.download", profile=profile, objects=(ddl_of,), format="sql",
                              to_scope="exports"))  # fmt: skip
    (row,) = ddl.report["files"]
    assert "CREATE TABLE" in (folder / row["to_name"]).read_text(encoding="utf-8")


def _names(session, profile: str, table: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The names loaded, `table`'s columns too: the kept report, and `table`'s row in it."""
    done = ok(session.dispatch("db.load_names", profile=profile)).report
    report = ok(session.dispatch("db.names", profile=profile)).report
    assert report["count"] == done["tables"] == len(report["tables"])
    (row,) = [t for t in report["tables"] if t["name"] == table]
    assert row["columns"] is None
    ok(session.dispatch("db.load_columns", profile=profile, table=row["number"]))
    (row,) = ok(session.dispatch("db.names", profile=profile, since=report["mark"])).report[
        "tables"
    ]
    return dict(report), row


def _says_where(session, profile: str, bind: str) -> None:
    """The line and the word of a wrong name, a wrong table and a text that cannot be read, with
    letters of several bytes, a tab, a bind and a \r\n before them; `bind` as the platform
    writes one. The line is said though it is the bound value too, in run history as well."""
    before = f"SELECT id, 'Hà Nội \U0001f600' AS n,\r\n\t{bind} AS b,\r\n\t"
    for sql, code, said, at in (
        (f"{before}regin\r\nFROM {TABLE}", "NO_SUCH_COLUMN", "line 3: regin: ", Place(3, 2, 5)),
        (
            f"{before}id AS i\r\nFROM toft_none",
            "NO_SUCH_TABLE",
            "line 4: toft_none: ",
            Place(4, 6, 9),
        ),
        (
            f"{before}id AS i\r\nFROM {TABLE} WHERE )",
            "BRACKET_MISSING",
            "line 4: `)`: ",
            Place(4, 27, 1),
        ),
    ):
        res = session.dispatch("db.fetch_all", profile=profile, sql=sql, binds={"least": 3})
        error = failed(res, code)
        assert error.message.startswith(said) and error.at == at, error
        run = ok(session.dispatch("runs.show", run_id=res.run_id)).report
        assert run["result"]["errors"][0]["message"] == error.message


def _count(session, profile: str) -> int:
    sql = f"SELECT COUNT(*) AS n FROM {TABLE}"
    return ok(session.dispatch("db.fetch_one", profile=profile, sql=sql)).value.column(0)[0].as_py()


def _settled(session, profile: str) -> None:
    """Wait until the table just made can be read: Oracle's read-only transaction refuses a
    table whose DDL ran in the last seconds (TABLE_JUST_CHANGED), as the hint says."""
    sql = f"SELECT COUNT(*) AS n FROM {TABLE}"
    for _ in range(30):
        res = session.dispatch("db.fetch_one", profile=profile, sql=sql)
        if res.ok:
            return
        (error,) = res.errors
        assert error.code == "TABLE_JUST_CHANGED", error
        time.sleep(1)
    pytest.fail(f"{TABLE} was still TABLE_JUST_CHANGED after 30 seconds")


def _env(*names: str) -> dict[str, str]:
    found = {name: os.environ.get(f"TOFT_TEST_{name}", "") for name in names}
    missing = [f"TOFT_TEST_{n}" for n, v in found.items() if not v]
    if missing:
        pytest.skip(f"set {', '.join(missing)} to run against a disposable database")
    return found


@pytest.fixture
def session() -> Iterator[Session]:
    with inline_session(modules=(toft_db.MODULE,)) as s:
        yield s


@pytest.mark.integration
@pytest.mark.oracle
class TestOracle:
    @pytest.fixture
    def erp(self, session) -> Iterator[str]:
        oracledb = pytest.importorskip("oracledb")
        env = _env("ORACLE_DSN", "ORACLE_USER", "ORACLE_PASSWORD")
        login = {"user": env["ORACLE_USER"], "dsn": env["ORACLE_DSN"]}
        with oracledb.connect(password=env["ORACLE_PASSWORD"], **login) as conn:
            cur = conn.cursor()
            cur.execute(f"CREATE TABLE {TABLE} (id NUMBER(10) PRIMARY KEY, note VARCHAR2(40 CHAR))")
            cur.executemany(f"INSERT INTO {TABLE} VALUES (:1, :2)", ROWS)
            cur.execute(
                f"CREATE OR REPLACE FUNCTION {WRITES} RETURN NUMBER IS BEGIN "
                f"INSERT INTO {TABLE} VALUES (99, 'written'); RETURN 1; END;"
            )
            conn.commit()
        add_profile(session, "erp", "oracle", secret=env["ORACLE_PASSWORD"], settings=login)
        _settled(session, "erp")
        yield "erp"
        with oracledb.connect(password=env["ORACLE_PASSWORD"], **login) as conn:
            conn.cursor().execute(f"DROP FUNCTION {WRITES}")
            conn.cursor().execute(f"DROP TABLE {TABLE} PURGE")

    def test_probe_list_and_show(self, session, erp):
        report = ok(session.dispatch("db.probe", profile=erp)).report
        assert report["ok"] is True and "connect" in report["may"] and report["server"]
        listed = ok(session.dispatch("db.list", profile=erp, pattern="toft_it_*")).report
        assert [o["name"] for o in listed["objects"]] == [TABLE]
        shown = ok(session.dispatch("db.show", profile=erp, object=TABLE.lower())).report
        assert [c["name"] for c in shown["columns"]] == ["ID", "NOTE"]
        assert shown["columns"][1]["type"] == "VARCHAR2(40 CHAR)"
        assert f'CREATE TABLE "{report["schema"]}"."{TABLE}"' in shown["ddl"]

    def test_the_names_that_are_kept_are_the_login_s_own_first(self, session, erp):
        report, row = _names(session, erp, TABLE)
        assert (row["schema"], row["own"], row["type"]) == (None, True, "table")
        assert row["columns"] == [
            {"name": "ID", "type": "NUMBER(10)"}, {"name": "NOTE", "type": "VARCHAR2(40 CHAR)"},
        ]  # fmt: skip
        assert report["tables"][0]["own"] is True  # whatever schemas sort before it
        assert {t["type"] for t in report["tables"]} <= {"table", "view", "materialized view"}
        ran = f"SELECT {row['columns'][0]['name'].lower()} FROM {row['name'].lower()}"
        ok(session.dispatch("db.fetch_all", profile=erp, sql=ran))  # as an editor writes it

    def test_a_wrong_password_is_login_failed(self, session, erp):
        add_profile(session, "wrong", "oracle", secret="not-the-password",
                    settings={"user": os.environ["TOFT_TEST_ORACLE_USER"],
                              "dsn": os.environ["TOFT_TEST_ORACLE_DSN"]})  # fmt: skip
        error = failed(session.dispatch("db.probe", profile="wrong"), "LOGIN_FAILED")
        assert "ORA-01017" in error.message

    def test_fetch_and_download(self, session, erp):
        sql = f"SELECT id, note FROM {TABLE} WHERE id >= :least ORDER BY id"
        _fetch_and_download(session, erp, sql, TABLE.lower())

    def test_a_wrong_statement_says_where(self, session, erp):
        _says_where(session, erp, "TO_CHAR(:least)")

    def test_a_write_through_the_query_is_refused(self, session, erp):
        for sql in (
            f"DELETE FROM {TABLE}",  # refused in main: no query
            "SET TRANSACTION READ WRITE",
            f"WITH FUNCTION f RETURN NUMBER IS BEGIN DELETE FROM {TABLE}; RETURN 1; END; "
            "SELECT f FROM dual",
            # nested, with a hint: an autonomous transaction would commit its own insert
            f"SELECT /*+ WITH_PLSQL */ * FROM (WITH FUNCTION g RETURN NUMBER IS PRAGMA "
            f"AUTONOMOUS_TRANSACTION; BEGIN INSERT INTO {TABLE} VALUES (96, 'nested'); COMMIT; "
            "RETURN 1; END; SELECT g() AS x FROM dual)",
        ):
            failed(session.dispatch("db.fetch_all", profile=erp, sql=sql), "READ_ONLY_SQL")
        # the read-only transaction: a row lock is a write
        locks = f"SELECT id FROM {TABLE} FOR UPDATE"
        e = failed(session.dispatch("db.fetch_all", profile=erp, sql=locks), "READ_ONLY_SQL")
        assert "ORA-01456" in e.message
        two = f"SELECT 1 FROM dual; DELETE FROM {TABLE}"
        e = failed(session.dispatch("db.fetch_all", profile=erp, sql=two), "SQL_NOT_READ")
        assert e.message == "line 1: DELETE: only one statement runs at a time (ORA-03405)"
        assert _count(session, erp) == len(ROWS)
        e = failed(session.dispatch("db.fetch_all", profile=erp, sql=f"SELECT {WRITES} FROM dual"),
                   "READ_ONLY_SQL")  # fmt: skip
        assert "ORA-14551" in e.message
        assert _count(session, erp) == len(ROWS)


@pytest.mark.integration
@pytest.mark.postgres
class TestPostgres:
    @pytest.fixture
    def admin(self) -> dict[str, Any]:
        """The login the environment names, which makes the table and the reader role."""
        pytest.importorskip("psycopg")
        env = _env("POSTGRES_HOST", "POSTGRES_DATABASE", "POSTGRES_USER", "POSTGRES_PASSWORD")
        return {
            "host": env["POSTGRES_HOST"],
            "port": int(os.environ.get("TOFT_TEST_POSTGRES_PORT") or 5432),
            "dbname": env["POSTGRES_DATABASE"],
            "user": env["POSTGRES_USER"],
            "password": env["POSTGRES_PASSWORD"],
        }

    @pytest.fixture
    def shop(self, session, admin) -> Iterator[str]:
        """Profile `shop`: a role of its own, no superuser (a query with one is refused), that
        may write the table, so what refuses a write is the read-only session, not a grant."""
        import psycopg
        from psycopg import sql as pgsql

        t, reader, password = TABLE.lower(), READER, secrets.token_urlsafe(24)
        with psycopg.connect(autocommit=True, **admin) as conn:
            conn.execute(f"CREATE TABLE {t} (id integer PRIMARY KEY, note varchar(40))")
            with conn.cursor() as cur:
                cur.executemany(f"INSERT INTO {t} VALUES (%s, %s)", ROWS)
            conn.execute(
                f"CREATE FUNCTION {WRITES.lower()}() RETURNS integer LANGUAGE sql AS "
                f"$$ INSERT INTO {t} VALUES (99, 'written') RETURNING 1 $$"
            )
            conn.execute(pgsql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                pgsql.Identifier(reader), pgsql.Literal(password)))  # fmt: skip
            conn.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {reader}")
        settings = {k: admin[k] for k in ("host", "port")}
        settings.update(database=admin["dbname"], user=reader)
        add_profile(session, "shop", "postgres", secret=password, settings=settings)
        yield "shop"
        with psycopg.connect(autocommit=True, **admin) as conn:
            conn.execute(f"DROP FUNCTION {WRITES.lower()}()")
            conn.execute(f"DROP TABLE {t}")
            conn.execute(f"DROP OWNED BY {reader}")
            conn.execute(f"DROP ROLE {reader}")

    def test_probe_list_and_show(self, session, shop):
        report = ok(session.dispatch("db.probe", profile=shop)).report
        assert report["ok"] is True and "connect" in report["may"] and report["server"]
        listed = ok(session.dispatch("db.list", profile=shop, pattern="toft_it_*")).report
        assert [o["name"] for o in listed["objects"]] == [TABLE.lower()]
        shown = ok(session.dispatch("db.show", profile=shop, object=TABLE)).report
        assert [c["name"] for c in shown["columns"]] == ["id", "note"]
        assert shown["columns"][1]["type"] == "character varying(40)"
        assert "PRIMARY KEY (id)" in shown["ddl"]

    def test_the_names_that_are_kept_come_in_batches(self, session, shop, admin):
        import psycopg

        t, extra, count = TABLE.lower(), "toft_it_z", 1_200
        with psycopg.connect(autocommit=True, **admin) as conn:
            conn.execute(f"CREATE SCHEMA {extra}")
            conn.execute(f"GRANT USAGE ON SCHEMA {extra} TO {READER}")
            conn.execute(
                f"DO $$ BEGIN FOR i IN 1..{count} LOOP "
                f"EXECUTE format('CREATE TABLE {extra}.t%s (id integer)', i); END LOOP; END $$"
            )
        try:
            report, row = _names(session, shop, t)
        finally:
            with psycopg.connect(autocommit=True, **admin) as conn:
                for i in range(1, count + 1, 100):  # a transaction holds so many locks at most
                    gone = ", ".join(f"{extra}.t{n}" for n in range(i, i + 100))
                    conn.execute(f"DROP TABLE {gone}")
                conn.execute(f"DROP SCHEMA {extra}")
        assert (row["schema"], row["own"], row["type"]) == ("public", True, "table")
        assert row["columns"] == [
            {"name": "id", "type": "integer"}, {"name": "note", "type": "character varying(40)"},
        ]  # fmt: skip
        assert report["tables"][0]["own"] is True
        assert sum(t["schema"] == extra for t in report["tables"]) == count

    def test_a_wrong_password_is_login_failed(self, session, shop, admin):
        settings = {"host": admin["host"], "port": admin["port"], "database": admin["dbname"],
                    "user": READER}  # fmt: skip
        add_profile(session, "wrong", "postgres", secret="not-the-password", settings=settings)
        failed(session.dispatch("db.probe", profile="wrong"), "LOGIN_FAILED")

    def test_fetch_and_download(self, session, shop):
        sql = f"SELECT id, note FROM {TABLE.lower()} WHERE id >= %(least)s ORDER BY id"
        _fetch_and_download(session, shop, sql, TABLE.lower())

    def test_a_wrong_statement_says_where(self, session, shop):
        _says_where(session, shop, "%(least)s::text")

    def test_a_write_through_the_query_is_refused(self, session, shop):
        """Each way out of a read-only session: refused in main (no query), or by the server
        (DECLARE takes one SELECT with no data-modifying WITH; the transaction is READ ONLY
        and stays so)."""
        t = TABLE.lower()
        for sql in (
            "SET default_transaction_read_only = off",
            "BEGIN READ WRITE",
            f"DELETE FROM {t}",
        ):
            failed(session.dispatch("db.fetch_all", profile=shop, sql=sql), "READ_ONLY_SQL")
        writes = f"{WRITES.lower()}()"
        refused = {  # what the server answers each, by SQLSTATE
            f"WITH gone AS (DELETE FROM {t} RETURNING id) SELECT id FROM gone": "0A000",
            f"SELECT 1; DELETE FROM {t}": "42601",  # DECLARE takes one statement
            f"SELECT 1 FROM {t}; SET default_transaction_read_only = off": "42601",
            "SELECT set_config('transaction_read_only', 'off', true)": "25001",
            f"SELECT set_config('default_transaction_read_only', 'off', false), {writes}": "25006",
        }
        for sql, sqlstate in refused.items():
            (error,) = session.dispatch("db.fetch_all", profile=shop, sql=sql).errors
            assert sqlstate in error.message, (sql, error)
            own = {"0A000": "DB_FAILED", "42601": "SQL_NOT_READ"}.get(sqlstate, "READ_ONLY_SQL")
            assert error.code == own, (sql, error)
        e = failed(session.dispatch("db.fetch_all", profile=shop, sql=f"SELECT {WRITES.lower()}()"),
                   "READ_ONLY_SQL")  # fmt: skip
        assert "25006" in e.message
        assert _count(session, shop) == len(ROWS)

    def test_a_notify_from_a_query_is_never_delivered(self, session, shop, admin):
        """NOTIFY is allowed in a read-only transaction and sent only when it commits: the
        session always rolls back, so a listener never hears it."""
        import psycopg

        with psycopg.connect(autocommit=True, **admin) as listener:
            listener.execute("LISTEN toft_it")
            sql = "SELECT pg_notify('toft_it', 'from the query') AS sent"
            assert ok(session.dispatch("db.fetch_all", profile=shop, sql=sql)).value.num_rows == 1
            listener.execute("SELECT pg_notify('toft_it', 'control')")  # one it does hear
            heard = [n.payload for n in listener.notifies(timeout=3.0, stop_after=2)]
        assert heard == ["control"]

    def test_a_superuser_login_is_refused_and_probe_warns(self, session, shop, admin):
        import psycopg

        with psycopg.connect(autocommit=True, **admin) as conn:
            row = conn.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
            if not row.fetchone()[0]:
                pytest.skip(f"{admin['user']} is no superuser")
        settings = {"host": admin["host"], "port": admin["port"], "database": admin["dbname"],
                    "user": admin["user"]}  # fmt: skip
        add_profile(session, "admin", "postgres", secret=admin["password"], settings=settings)
        for verb in ("db.fetch_all", "db.fetch_one"):
            failed(session.dispatch(verb, profile="admin", sql="SELECT 1 AS x"), "SUPERUSER_LOGIN")
        probed = ok(session.dispatch("db.probe", profile="admin"))
        assert [w.code for w in probed.warnings] == ["SUPERUSER_LOGIN"]
