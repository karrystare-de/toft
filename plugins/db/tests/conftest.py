"""The db plugin's fixtures: an inline session (every runtime call runs in this process), the
fake drivers installed in `sys.modules`, and a profile on each platform."""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

import toft_db
from toft.session import Session
from toft.testing import TenantCli, add_profile, inline_session, refused_imports, tenant_cli

from .fakes import OracleServer, PgServer

SECRET = "pw-7f3a-marker"  # a profile's password: no output may hold it


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_db.MODULE,)) as session:
        yield session


DRIVERS = ("oracledb", "psycopg")


@pytest.fixture
def no_drivers() -> Iterator[None]:
    """No db driver installed, as in main or in a runtime built without the platform's
    feature: each import of one fails."""
    with refused_imports(DRIVERS):
        yield


@pytest.fixture
def oracle(monkeypatch) -> OracleServer:
    """A fake Oracle server behind a fake `oracledb`; its login is SCOTT with SECRET."""
    server = OracleServer(password=SECRET)
    monkeypatch.setitem(sys.modules, "oracledb", server.module())
    return server


@pytest.fixture
def postgres(monkeypatch) -> PgServer:
    """A fake PostgreSQL server behind a fake `psycopg`; its login is app with SECRET."""
    server = PgServer(password=SECRET)
    for name, module in server.modules().items():
        monkeypatch.setitem(sys.modules, name, module)
    return server


@pytest.fixture
def erp(s, oracle) -> str:
    """Profile erp on oracle: dsn db1:1521/ORCL, user scott."""
    add_profile(
        s, "erp", "oracle", secret=SECRET, settings={"dsn": "db1:1521/ORCL", "user": "scott"}
    )
    return "erp"


@pytest.fixture
def shop(s, postgres) -> str:
    """Profile shop on postgres: host db2, database shop, user app."""
    add_profile(
        s,
        "shop",
        "postgres",
        secret=SECRET,
        settings={"host": "db2", "database": "shop", "user": "app"},
    )
    return "shop"


@pytest.fixture
def app_db(tmp_path) -> Path:
    """An SQLite file outside TOFT_HOME, with a table, an index, a view and a trigger."""
    path = tmp_path / "data" / "app.db"
    path.parent.mkdir()
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE orders (id INTEGER PRIMARY KEY, amount REAL NOT NULL DEFAULT 0,
                                 note TEXT);
            CREATE INDEX orders_amount ON orders (amount);
            CREATE VIEW big AS SELECT id FROM orders WHERE amount > 100;
            CREATE TRIGGER orders_note AFTER INSERT ON orders BEGIN SELECT 1; END;
            """
        )
    conn.close()
    return path


@pytest.fixture
def local(s, app_db) -> str:
    """Profile local on sqlite: its file is `app_db`."""
    add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
    return "local"


@pytest.fixture
def cli(capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` on tenant acme, with this plugin (`toft.testing.tenant_cli`)."""
    return tenant_cli(capsys, monkeypatch, toft_db.MODULE)
