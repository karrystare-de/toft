"""A saved query on Oracle and PostgreSQL, through db and its tests' fake drivers: what each
driver gets is the SQL as it was saved and the values under the names it declares."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from toft.testing import add_profile

from .conftest import refused, save

SECRET = "pw-72-marker"
FAKES = Path(__file__).parents[2] / "db" / "tests" / "fakes.py"
ORACLE_SQL = "SELECT id FROM orders WHERE region = :Region AND day >= TO_DATE(:day, 'HH24:MI')"
PG_SQL = "SELECT id FROM orders WHERE region = %(region)s AND day::date > '12:30' AND n LIKE 'a%%'"


@pytest.fixture
def fakes(monkeypatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("toft_db_fakes", FAKES)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # its dataclasses look it up there
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def oracle(s, fakes, monkeypatch):
    server = fakes.OracleServer(password=SECRET)
    monkeypatch.setitem(sys.modules, "oracledb", server.module())
    settings = {"dsn": "db1:1521/ORCL", "user": "scott"}
    add_profile(s, "erp", "oracle", secret=SECRET, settings=settings)
    number = fakes.ORACLE_TYPES["DB_TYPE_NUMBER"]
    server.queries[ORACLE_SQL] = fakes.Result(
        [("ID", number, 3, None, 3, 0, False)], [(1,), (2,), (3,)]
    )
    return server


@pytest.fixture
def postgres(s, fakes, monkeypatch):
    server = fakes.PgServer(password=SECRET)
    for name, module in server.modules().items():
        monkeypatch.setitem(sys.modules, name, module)
    settings = {"host": "db2", "database": "shop", "user": "app"}
    add_profile(s, "shop", "postgres", secret=SECRET, settings=settings)
    server.queries[PG_SQL] = fakes.Result([fakes.PgColumn("id", 23)], [(1,), (2,), (3,)])
    return server


def test_oracle_gets_the_values_under_the_names_the_sql_declares(s, oracle):
    assert save(s, sql=ORACLE_SQL, engine="oracle")["binds"] == ["Region", "day"]
    binds = {"REGION": "EU", "DAY": "09:30"}  # Oracle reads a name in any case
    for verb in ("fetch_one", "fetch_all"):
        got = s.dispatch(f"query.{verb}", name="orders", profile="erp", binds=binds)
        assert got.ok, got.errors
    cur = s.dispatch("query.fetch_many", name="orders", profile="erp", binds=binds, size=2)
    assert s.next_batch(cur.run_id, 2).value.column("ID").to_pylist() == [3]
    assert [(ran.sql, ran.binds) for ran in oracle.ran] == [
        (ORACLE_SQL, {"Region": "EU", "day": "09:30"})
    ] * 3


def test_postgres_gets_the_values_and_a_colon_is_no_bind(s, postgres):
    assert save(s, sql=PG_SQL, engine="postgres")["binds"] == ["region"]
    got = s.dispatch("query.fetch_all", name="orders", profile="shop", binds={"region": "EU"})
    assert got.ok and got.value.num_rows == 3
    assert [(ran.sql, ran.binds) for ran in postgres.ran] == [(PG_SQL, {"region": "EU"})]
    save(s, name="colon", sql="SELECT id FROM orders WHERE region = :region", engine="postgres")
    res = s.dispatch("query.fetch_all", name="colon", profile="shop", binds={"region": "EU"})
    assert "%(name)s" in refused(res, "BIND_MISMATCH").hint
    assert len(postgres.ran) == 1  # it never reached the server


def test_a_query_for_one_server_never_runs_on_another(s, oracle, postgres):
    save(s, sql=ORACLE_SQL, engine="oracle")
    binds = {"region": "EU", "day": "09:30"}
    res = s.dispatch("query.fetch_all", name="orders", profile="shop", binds=binds)
    assert "`shop` is on postgres" in refused(res, "ENGINE_MISMATCH").message
    assert oracle.ran == [] and postgres.ran == []
