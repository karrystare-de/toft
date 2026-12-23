"""The docs plugin's fixtures: an inline session in tenant t (`s`), one in personal beside it
(`personal`), the CLI on tenant acme (`cli`), and what the tests share to make a document and to
check a result."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

import toft_docs
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.tenant import toft_home
from toft.session import Session, TenantCommands
from toft.testing import TenantCli, inline_session, tenant_cli

MODULES = (toft_docs.MODULE,)
TEXT = "## Problem\n\nThe reload takes 3 h 40 min.\n"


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
def cli(capsys, monkeypatch) -> TenantCli:
    """`cli(*argv, tty=False)` on tenant acme, with this plugin (`toft.testing.tenant_cli`)."""
    return tenant_cli(capsys, monkeypatch, *MODULES)


def ok(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call that succeeded, with no warning."""
    assert result.status is Status.SUCCESS, result.errors
    assert result.warnings == (), result.warnings
    return dict(result.report)


def not_kept(result: ExecutionResult) -> dict[str, Any]:
    """The report of a call whose text came late, which a warning says, not only the report."""
    assert result.status is Status.SUCCESS, result.errors
    assert [w.code for w in result.warnings] == ["TEXT_NOT_KEPT"] and result.warnings[0].hint
    assert result.report["kept"] is False
    return dict(result.report)


def refused(result: ExecutionResult, code: str) -> Issue:
    """The one error of a call that failed with `code`, which says how to fix it."""
    assert result.status is Status.FAILED, result.report
    assert [e.code for e in result.errors] == [code], result.errors
    assert result.errors[0].hint, result.errors[0]
    return result.errors[0]


def new(s: Session, title: str = "Extract by SCN", text: str | None = TEXT, **params: Any) -> str:
    """Make a document; its id."""
    return ok(s.dispatch("docs.new", title=title, text=text, **params))["id"]


def show(s: Session, doc: str, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("docs.show", doc=doc, **params))


def titles(result: ExecutionResult) -> list[str]:
    """What a list found, in order."""
    return [row["title"] for row in ok(result)["documents"]]


def catalog_file(level: str = "t", module: str = "docs") -> Path:
    return toft_home() / "tenants" / level / "catalogs" / f"{module}.sqlite"


def rows(sql: str, *args: Any, level: str = "t", module: str = "docs") -> list[tuple[Any, ...]]:
    """What a plain SQLite tool reads of a level's catalog."""
    with closing(sqlite3.connect(catalog_file(level, module))) as con:
        return con.execute(sql, args).fetchall()


def runs(level: str = "t") -> list[tuple[Any, ...]]:
    """Every run of the level: its operation and its caller, oldest first."""
    return rows("SELECT operation, caller FROM runs ORDER BY rowid", level=level, module="runs")


def tenant_command(operation: str, **params: Any) -> None:
    """A tenant command (`tenant.archive`), as `toft tenant ...` runs it."""
    with TenantCommands() as tenants:
        done = tenants.dispatch(operation, **params)
    assert done.status is Status.SUCCESS, done.errors
    said = ["SECRETS_STAY"] if operation == "tenant.archive" else []
    assert [warning.code for warning in done.warnings] == said
