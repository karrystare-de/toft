"""The search index in the artifacts catalog: a catalog ticket 13 made gains it, built from
its rows, and a change that fails leaves the rows and the index as they were (ticket 14,
criterion 1)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from toft.artifacts.catalog import MIGRATIONS, ArtifactCatalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session

from .conftest import ok, reg


def catalog_path(home: Path, tenant: str = "acme") -> Path:
    return home / "tenants" / tenant / "catalogs" / "artifacts.sqlite"


TEXT = "rowid, name, description, tags, name_key"


def in_step(path: Path) -> bool:
    """Whether the index holds each artifact's text as its row holds it, no more, and its
    words are those of that text (FTS5's integrity check)."""
    con = sqlite3.connect(path, autocommit=True)
    try:
        held = con.execute(f"SELECT {TEXT} FROM artifacts_search ORDER BY rowid").fetchall()
        rows = con.execute(
            "SELECT rowid, name, description, "
            "(SELECT group_concat(value, ', ') FROM json_each(tags)), name_key "
            "FROM artifacts ORDER BY rowid"
        ).fetchall()
        con.execute("INSERT INTO artifacts_search (artifacts_search) VALUES ('integrity-check')")
    finally:
        con.close()
    return held == rows and bool(rows)


class Ticket13(ArtifactCatalog):
    """The artifacts catalog as ticket 13 made it: its first migration only."""

    MIGRATIONS = MIGRATIONS[:1]


def found(s, text: str) -> list[tuple[str, str]]:
    hits = ok(s.dispatch("artifacts.search", text=text))["artifacts"]
    return [(r["id"], r["snippet"]) for r in hits]


def test_a_catalog_ticket_13_made_gains_the_index_built_from_its_rows(home):
    rows = [("plum ledger", "orchard figures", ["harvest"]), ("second", None, ["Stra\u00dfe"])]
    with Ticket13(catalog_path(home)) as old:
        for n, (name, text, tags) in enumerate(rows):
            old.execute(
                "INSERT INTO artifacts (id, type, module, name, name_key, description, tags, "
                "created_at, updated_at) VALUES (?, 'report', 'maker', ?, ?, ?, ?, ?, ?)",
                (f"01OLD{n}", name, name, text, json.dumps(tags), "2026-12-01", "2026-12-01"),
            )
    with Session("acme") as s:
        assert found(s, "orchard") == [("01OLD0", "**orchard** figures")]
        assert found(s, "harvest") == [("01OLD0", "**harvest**")]
        # a tag JSON keeps as "Stra\\u00dfe", indexed as the text it holds
        assert found(s, "STRAßE") == [("01OLD1", "**Stra\u00dfe**")]
        assert ok(s.dispatch("artifacts.get", id="01OLD0"))["kind"] is None
    con = sqlite3.connect(catalog_path(home))
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    finally:
        con.close()
    assert in_step(catalog_path(home))


def test_a_failed_change_leaves_the_rows_and_the_index_as_they_were(s, home):
    """Each write to the rows updates the index in the same statement (a trigger), so there is
    no moment between the two: a transaction that fails takes back both."""
    a = reg(s, "plum ledger", description="orchard figures", tags=["harvest"])
    catalog = ArtifactCatalog.for_tenant(TenantContext.at(toft_home(), "acme"))
    with catalog, pytest.raises(HandlerError), catalog.transaction():
        catalog.change(a, description="vineyard figures", tags=["pressing"], name="pecan")
        catalog.delete(a)
        raise HandlerError(ErrorCategory.INTERNAL, "CRASH", "stopped between two writes", "-")
    found = ok(s.dispatch("artifacts.search", text="orchard harvest plum"))["artifacts"]
    assert [r["id"] for r in found] == [a]
    for word in ("vineyard", "pressing", "pecan"):
        assert ok(s.dispatch("artifacts.search", text=word))["artifacts"] == []
    assert in_step(catalog_path(home))


def test_every_change_keeps_the_index_in_step(s, home):
    a = reg(s, "plum ledger", description="orchard figures", tags=["harvest", "oracle/perf"])
    b = reg(s, "Café notes", "note")
    ok(s.dispatch("artifacts.tag", id=a, tags=["Straße"]))
    ok(s.dispatch("artifacts.untag", id=a, tags=["harvest"]))
    ok(s.dispatch("artifacts.describe", id=b, text="multi\nline text"))
    ok(s.dispatch("artifacts.set_stage", id=b, stage="archived"))
    ok(s.dispatch("maker.call", op="artifacts.rename", args={"id": a, "name": "pecan ledger"}))
    ok(s.dispatch("maker.call", op="artifacts.remove", args={"id": b}))
    assert in_step(catalog_path(home))


def test_doctor_finds_an_index_out_of_step_and_repair_writes_it_again(s, home):
    a = reg(s, "plum ledger", description="orchard figures")
    con = sqlite3.connect(catalog_path(home), autocommit=True)
    try:  # as a VACUUM that renumbered the rows would leave it
        con.execute(
            "UPDATE artifacts_search SET description = 'vineyard' WHERE name = 'plum ledger'"
        )
    finally:
        con.close()
    assert [r["id"] for r in ok(s.dispatch("artifacts.search", text="vineyard"))["artifacts"]] == [
        a
    ]
    found = s.dispatch("artifacts.doctor")
    assert [w.code for w in found.warnings] == ["SEARCH_INDEX_STALE"]
    assert "--repair" in (found.warnings[0].hint or "")
    repaired = ok(s.dispatch("artifacts.doctor", repair=True))["repaired"]
    assert [(r["code"], r["outcome"]) for r in repaired] == [("SEARCH_INDEX_STALE", "fixed")]
    assert ok(s.dispatch("artifacts.search", text="vineyard"))["artifacts"] == []
    assert [r["id"] for r in ok(s.dispatch("artifacts.search", text="orchard"))["artifacts"]] == [a]
    assert in_step(catalog_path(home))
    assert s.dispatch("artifacts.doctor").warnings == ()


def test_personal_s_old_catalog_is_brought_up_to_date_by_a_personal_session(home):
    """A tenant reads personal's catalog read-only, so it never migrates it: until personal's
    own session opens it, a search or graph from a tenant leaves personal out, with a warning
    that says how to bring it in."""
    with Ticket13(catalog_path(home, "personal")) as old:
        old.execute(
            "INSERT INTO artifacts (id, type, module, name, name_key, created_at, updated_at) "
            "VALUES ('01OLD', 'note', 'maker', 'plum', 'plum', '2026-12-01', '2026-12-01')"
        )
    with Session("acme") as s:
        mine = reg(s, "plum pie")
        for op, args in (("artifacts.search", {"text": "plum"}), ("artifacts.graph", {})):
            result = s.dispatch(op, **args)
            (w,) = result.warnings
            assert w.code == "CATALOG_OUTDATED" and "personal session" in (w.hint or "")
            rows = ok(result)["artifacts" if op == "artifacts.search" else "nodes"]
            assert [r["id"] for r in rows] == [mine]  # the tenant's own, still
    with Session("personal") as p:
        assert [r["id"] for r in ok(p.dispatch("artifacts.search", text="plum"))["artifacts"]] == [
            "01OLD"
        ]
    with Session("acme") as s:
        found = ok(s.dispatch("artifacts.search", text="plum", level="personal"))["artifacts"]
        assert [r["id"] for r in found] == ["personal:01OLD"]
