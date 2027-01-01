"""The query plugin's fixtures: an inline session in tenant t (`s`; every runtime call runs in
this process) and one in personal beside it (`personal`), both with db, an SQLite database
outside toft with a profile on it (`local`), the CLI on tenant acme (`cli`), and what the tests
share to check a result."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import toft_db
import toft_query
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import TenantCli, add_profile, inline_session, tenant_cli

MODULES = (toft_db.MODULE, toft_query.MODULE)
ORDERS = "SELECT id, amount FROM orders WHERE region = :region ORDER BY id"


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=MODULES) as session:
        yield session


@pytest.fixture
def personal(s) -> Iterator[Session]:
    """A personal session beside `s` (tenant t, which made personal with it)."""
    with inline_session("personal", modules=MODULES) as session:
        yield session


@pytest.fixture
def app_db(tmp_path) -> Path:
    """An SQLite file outside TOFT_HOME: 5 orders, 3 of them in EU."""
    path = tmp_path / "data" / "app.db"
    path.parent.mkdir()
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, region TEXT, amount REAL)")
        rows = [(1, "EU", 10.5), (2, "US", 7.0), (3, "EU", 3.25), (4, "EU", 8.0), (5, "US", 1.0)]
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?)", rows)
    conn.close()
    return path


@pytest.fixture
def local(s, app_db) -> str:
    """Profile `local` on SQLite: its file is `app_db`."""
    add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
    return "local"


@pytest.fixture
def cli(capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` on tenant acme, with this plugin (`toft.testing.tenant_cli`)."""
    return tenant_cli(capsys, monkeypatch, *MODULES)


def ok(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call that succeeded, with no warning."""
    assert result.status is Status.SUCCESS, result.errors
    assert result.warnings == (), result.warnings
    return dict(result.report)


def refused(result: ExecutionResult, code: str) -> Issue:
    """The one error of a call that failed with `code`."""
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code], result.errors
    return result.errors[0]


def save(s: Session, name: str = "orders", sql: str = ORDERS, **params: Any) -> dict[str, Any]:
    """Save SQL under `name`; for SQLite unless `params` give another engine."""
    return ok(s.dispatch("query.save", name=name, sql=sql, **{"engine": "sqlite", **params}))


def names(result: ExecutionResult) -> list[str]:
    """What a list or a search found, in order."""
    return [row["name"] for row in ok(result)["queries"]]


def binds_before(con: sqlite3.Connection) -> None:
    """Make the query catalog one that kept no bind yet."""
    con.execute("DROP TABLE binds")
    con.execute("ALTER TABLE queries DROP COLUMN bound")


def index_before(con: sqlite3.Connection) -> None:
    """Give the query catalog the search index that it had before one found a word without its
    marks (`WITHOUT_MARKS`), and take away what came after that."""
    binds_before(con)
    con.execute("CREATE TEMP TABLE texts AS SELECT rowid AS num, text FROM query_words")
    con.execute("DROP TABLE query_words")
    con.execute(
        "CREATE VIRTUAL TABLE query_search USING fts5(sql, tokenize = "
        "'unicode61 remove_diacritics 2')"
    )
    con.execute("INSERT INTO query_search (rowid, sql) SELECT num, text FROM texts")


def folder(level: str = "t") -> Path:
    """Where a level's SQL files are."""
    return toft_home() / "tenants" / level / "files" / "query"


def files(level: str = "t") -> dict[str, bytes]:
    """The level's SQL files, by their path in the module's scope."""
    found = [p for p in folder(level).rglob("*") if p.is_file()]
    return {p.relative_to(folder(level)).as_posix(): p.read_bytes() for p in found}
