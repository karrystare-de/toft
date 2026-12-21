"""db against real databases: probe, list and show through the inline executor and the real
driver. Each needs a disposable database, named by environment variables, and is skipped
without them; never point one at a database you care about (each makes and drops a table).

    TOFT_TEST_ORACLE_DSN=localhost:1521/FREEPDB1 TOFT_TEST_ORACLE_USER=toft_it \\
    TOFT_TEST_ORACLE_PASSWORD=... uv run pytest -m "integration and oracle" plugins/db

    TOFT_TEST_POSTGRES_HOST=localhost TOFT_TEST_POSTGRES_DATABASE=toft_it \\
    TOFT_TEST_POSTGRES_USER=toft_it TOFT_TEST_POSTGRES_PASSWORD=... \\
    uv run pytest -m "integration and postgres" plugins/db

TOFT_TEST_POSTGRES_PORT is 5432 when unset."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

import toft_db
from toft.session import Session
from toft.testing import add_profile, inline_session

from .conftest import failed, ok

TABLE = "TOFT_IT_ORDERS"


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
            conn.cursor().execute(
                f"CREATE TABLE {TABLE} (id NUMBER(10) PRIMARY KEY, note VARCHAR2(40 CHAR))"
            )
        add_profile(session, "erp", "oracle", secret=env["ORACLE_PASSWORD"], settings=login)
        yield "erp"
        with oracledb.connect(password=env["ORACLE_PASSWORD"], **login) as conn:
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

    def test_a_wrong_password_is_login_failed(self, session, erp):
        add_profile(session, "wrong", "oracle", secret="not-the-password",
                    settings={"user": os.environ["TOFT_TEST_ORACLE_USER"],
                              "dsn": os.environ["TOFT_TEST_ORACLE_DSN"]})  # fmt: skip
        error = failed(session.dispatch("db.probe", profile="wrong"), "LOGIN_FAILED")
        assert "ORA-01017" in error.message


@pytest.mark.integration
@pytest.mark.postgres
class TestPostgres:
    @pytest.fixture
    def shop(self, session) -> Iterator[str]:
        psycopg = pytest.importorskip("psycopg")
        env = _env("POSTGRES_HOST", "POSTGRES_DATABASE", "POSTGRES_USER", "POSTGRES_PASSWORD")
        settings = {
            "host": env["POSTGRES_HOST"],
            "port": int(os.environ.get("TOFT_TEST_POSTGRES_PORT") or 5432),
            "database": env["POSTGRES_DATABASE"],
            "user": env["POSTGRES_USER"],
        }
        login = {k: v for k, v in settings.items() if k != "database"}
        dbname, password = settings["database"], env["POSTGRES_PASSWORD"]
        with psycopg.connect(dbname=dbname, password=password, autocommit=True, **login) as conn:
            conn.execute(f"CREATE TABLE {TABLE.lower()} (id integer PRIMARY KEY, note varchar(40))")
        add_profile(session, "shop", "postgres", secret=password, settings=settings)
        yield "shop"
        with psycopg.connect(dbname=dbname, password=password, autocommit=True, **login) as conn:
            conn.execute(f"DROP TABLE {TABLE.lower()}")

    def test_probe_list_and_show(self, session, shop):
        report = ok(session.dispatch("db.probe", profile=shop)).report
        assert report["ok"] is True and "connect" in report["may"] and report["server"]
        listed = ok(session.dispatch("db.list", profile=shop, pattern="toft_it_*")).report
        assert [o["name"] for o in listed["objects"]] == [TABLE.lower()]
        shown = ok(session.dispatch("db.show", profile=shop, object=TABLE)).report
        assert [c["name"] for c in shown["columns"]] == ["id", "note"]
        assert shown["columns"][1]["type"] == "character varying(40)"
        assert "PRIMARY KEY (id)" in shown["ddl"]

    def test_a_wrong_password_is_login_failed(self, session, shop):
        settings = {
            "host": os.environ["TOFT_TEST_POSTGRES_HOST"],
            "port": int(os.environ.get("TOFT_TEST_POSTGRES_PORT") or 5432),
            "database": os.environ["TOFT_TEST_POSTGRES_DATABASE"],
            "user": os.environ["TOFT_TEST_POSTGRES_USER"],
        }
        add_profile(session, "wrong", "postgres", secret="not-the-password", settings=settings)
        failed(session.dispatch("db.probe", profile="wrong"), "LOGIN_FAILED")
