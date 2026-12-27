"""The search index in the artifacts catalog: a catalog ticket 13 made gains it, built from
its rows, and a change that fails leaves the rows and the index as they were (ticket 14,
criterion 1)."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from toft.artifacts.catalog import MIGRATIONS, WITHOUT_MARKS, ArtifactCatalog
from toft.cli import main
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session
from toft.testing import damage_page

from .conftest import err, ok, reg


def catalog_path(home: Path, tenant: str = "acme") -> Path:
    return home / "tenants" / tenant / "catalogs" / "artifacts.sqlite"


TEXT = "rowid, name, description, tags, name_key"


def in_step(path: Path) -> bool:
    """Whether the index holds each artifact's text as its row holds it, but for the letters that
    its tokenizer keeps, no more, and its words are those of that text (FTS5's integrity check)."""
    con = sqlite3.connect(path, autocommit=True)
    try:
        held = con.execute(f"SELECT {TEXT} FROM artifacts_words ORDER BY rowid").fetchall()
        rows = con.execute(
            "SELECT rowid, name, description, "
            "(SELECT group_concat(value, ', ') FROM json_each(tags)), name_key "
            "FROM artifacts ORDER BY rowid"
        ).fetchall()
        con.execute("INSERT INTO artifacts_words (artifacts_words) VALUES ('integrity-check')")
    finally:
        con.close()
    letters = str.maketrans({"đ": "d", "Đ": "D", "ß": "ss", "ẞ": "ss"})
    said = [(row[0], *(v and v.translate(letters) for v in row[1:])) for row in rows]
    return held == said and bool(rows)


class Ticket13(ArtifactCatalog):
    """The artifacts catalog as ticket 13 made it: its first migration only."""

    MIGRATIONS = MIGRATIONS[:1]


def found(s, text: str, **kw) -> list[tuple[str, str]]:
    hits = ok(s.dispatch("artifacts.search", text=text, **kw))["artifacts"]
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


class Ticket14(ArtifactCatalog):
    """The artifacts catalog as ticket 14 left it: its first two migrations."""

    MIGRATIONS = MIGRATIONS[:2]


def test_a_catalog_ticket_14_made_keeps_its_views_and_is_searched_by_parts(home):
    with Ticket14(catalog_path(home)) as old:
        old.execute(
            "INSERT INTO artifacts (id, type, module, name, name_key, description, tags, "
            "created_at, updated_at) VALUES ('01OLD', 'report', 'maker', 'plum ledger', "
            "'plum ledger', 'orchard figures', '[\"harvest\"]', '2026-12-01', '2026-12-01')"
        )
        old.execute(
            "INSERT INTO views (id, kind, name, created_at, updated_at) "
            "VALUES ('01V', 'view', 'weekly', '2026-12-01', '2026-12-01')"
        )
    with Session("acme") as s:
        for part in ("orch", "harv", "edge"):
            hits = ok(s.dispatch("artifacts.search", text=part, part=True))["artifacts"]
            assert [r["id"] for r in hits] == ["01OLD"], part
        (view,) = ok(s.dispatch("artifacts.views"))["views"]
        assert (view["name"], view["pinned"]) == ("weekly", False)
        made = s.dispatch("artifacts.tag", id="01OLD", tags=["late"])
        ok(s.dispatch("artifacts.undo", run_id=made.run_id))
    assert in_step(catalog_path(home))


class WithMarks(ArtifactCatalog):
    """The artifacts catalog before its index found a word without its marks."""

    MIGRATIONS = MIGRATIONS[: WITHOUT_MARKS - 1]


KILLED = """
import sys, time
from pathlib import Path
from toft.artifacts.catalog import ArtifactCatalog
from toft.core.sizes import Progress

def add(progress, n):
    print("halfway", flush=True)
    time.sleep(60)

Progress.add = add
ArtifactCatalog(Path(sys.argv[1])).open()
"""


def opened(catalog: ArtifactCatalog) -> ArtifactCatalog:
    """The catalog, open: Windows holds a file that a killed process had mapped a moment longer."""
    deadline = time.monotonic() + 10
    while True:
        try:
            catalog.open()
            return catalog
        except HandlerError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


@pytest.mark.parametrize("version", [WITHOUT_MARKS - 2, WITHOUT_MARKS - 1])
def test_a_step_that_is_killed_leaves_the_catalog_as_it_was_and_begins_again(home, version):
    """A real process, ended in the middle of making the index again. The step before, which has a
    place for what is typed and not saved, is done by then, also when both are due at once: what is
    typed into it before the next try stays, and is in no index."""

    class Before(ArtifactCatalog):
        MIGRATIONS = MIGRATIONS[:version]

    path = catalog_path(home)
    with Before(path) as old, old.transaction():
        for n in range(1500):
            old.execute(
                "INSERT INTO artifacts (id, type, module, name, name_key, tags, created_at, "
                "updated_at) VALUES (?, 'report', 'maker', ?, ?, ?, '2026-12-01', '2026-12-01')",
                (f"01OLD{n:04}", f"Đơn hàng {n}", f"đơn hàng {n}", json.dumps(["đối soát"])),
            )
    child = subprocess.Popen(
        [sys.executable, "-c", KILLED, str(path)], stdout=subprocess.PIPE, text=True
    )
    try:
        assert child.stdout is not None and child.stdout.readline() == "halfway\n"
    finally:
        child.kill()
        child.communicate()
    with opened(WithMarks(path)) as before:  # one of the next version it would refuse
        matching = "SELECT count(*) AS n FROM artifacts_search WHERE artifacts_search MATCH ?"
        assert before.one(matching, ("đơn",)) == {"n": 1500}
        assert before.one(matching, ("don",)) == {"n": 0}
        typed = {"text": "giá vốn"}
        before.put_draft(before.draft("artifacts.describe", "01OLD0000"), typed, None, None, None)
    with Session("acme") as s:
        assert len(found(s, "doi don", limit=2000)) == 1500
        assert found(s, "gia") == found(s, "giá vốn") == []
        with ArtifactCatalog(path) as after:
            assert after.draft("artifacts.describe", "01OLD0000").texts == typed
        assert ok(s.dispatch("artifacts.doctor"))["findings"] == []
    assert in_step(path)


@pytest.mark.parametrize("part", ["data", "idx", "content", "docsize", "config"])
def test_a_damaged_page_in_the_index_from_before_stops_no_step(home, part):
    path = catalog_path(home)
    with WithMarks(path) as old:
        old.execute(
            "INSERT INTO artifacts (id, type, module, name, name_key, tags, created_at, "
            "updated_at) VALUES ('01OLD', 'report', 'maker', 'Đơn hàng', 'đơn hàng', '[]', "
            "'2026-12-01', '2026-12-01')"
        )
    damage_page(path, f"artifacts_search_{part}")
    with Session("acme") as s:
        assert [id_ for id_, _ in found(s, "don")] == ["01OLD"]
        ok(s.dispatch("artifacts.describe", id="01OLD", text="đối soát"))
        assert [id_ for id_, _ in found(s, "doi don")] == ["01OLD"]
        assert ok(s.dispatch("artifacts.doctor"))["findings"] == []
    assert in_step(path)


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
    b = reg(s, "Café notes")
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
            "UPDATE artifacts_words SET description = 'vineyard' WHERE name = 'plum ledger'"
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


REPAIR = "toft artifacts doctor --repair"


def damage(path: Path, statement: str) -> None:
    con = sqlite3.connect(path, autocommit=True)
    try:
        con.execute(statement)
    finally:
        con.close()


# Each way the search index can break while the artifacts stay whole, and what then fails
# (else a search silently misses artifacts): a search, and a change (its trigger writes the
# index).
DAMAGE = {
    "a block zeroed": ("UPDATE artifacts_words_data SET block = zeroblob(length(block)) "
                       "WHERE id > 10", ("search",)),
    "its list of parts zeroed": ("UPDATE artifacts_words_data SET block = "
                                 "zeroblob(length(block)) WHERE id = 10", ("search", "describe")),
    "blocks deleted": ("DELETE FROM artifacts_words_data WHERE id > 10", ("search",)),
    "a trigger dropped": ("DROP TRIGGER artifacts_search_change", ()),
    "the index dropped": ("DROP TABLE artifacts_words", ("search", "describe")),
}  # fmt: skip


@pytest.mark.parametrize("how", DAMAGE)
def test_doctor_finds_a_damaged_search_index_and_repair_rebuilds_it(s, home, how):
    statement, failing = DAMAGE[how]
    a = reg(s, "walnut ledger", description="orchard figures", tags=["harvest"])
    reg(s, "almond sheet", description="old crop")
    damage(catalog_path(home), statement)
    calls = {"search": {"text": "orchard"}, "describe": {"id": a, "text": "orchard notes"}}
    for op in failing:  # the artifacts are whole: rebuild the index, never restore a backup
        e = err(s.dispatch(f"artifacts.{op}", **calls[op]), "SEARCH_INDEX_STALE")
        assert REPAIR in e.hint and "backup" not in e.hint
    found = s.dispatch("artifacts.doctor")
    assert [w.code for w in found.warnings] == ["SEARCH_INDEX_STALE"], found.errors
    assert "--repair" in (found.warnings[0].hint or "")
    repaired = ok(s.dispatch("artifacts.doctor", repair=True))["repaired"]
    assert [(r["code"], r["outcome"]) for r in repaired] == [("SEARCH_INDEX_STALE", "fixed")]
    assert [r["id"] for r in ok(s.dispatch("artifacts.search", text="orchard"))["artifacts"]] == [a]
    ok(s.dispatch("artifacts.describe", id=a, text="pecan figures"))  # kept in step again
    assert [r["id"] for r in ok(s.dispatch("artifacts.search", text="pecan"))["artifacts"]] == [a]
    assert in_step(catalog_path(home))
    assert s.dispatch("artifacts.doctor").warnings == ()


@pytest.mark.parametrize("how", ["a block zeroed", "blocks deleted"])
def test_personal_s_damaged_index_is_left_out_of_a_tenant_s_search(home, how):
    with Session("personal") as p:
        reg(p, "plum notes", "note")
    damage(catalog_path(home, "personal"), DAMAGE[how][0])
    with Session("acme") as s:
        mine = reg(s, "plum pie")
        result = s.dispatch("artifacts.search", text="plum")
        assert [r["id"] for r in ok(result)["artifacts"]] == [mine]
        (w,) = result.warnings
        assert w.code == "SEARCH_INDEX_STALE"
        assert "toft --tenant personal artifacts doctor --repair" in (w.hint or "")


UPGRADE = "toft --tenant personal artifacts doctor"


def outdate(path: Path) -> None:
    """Mark a catalog as an older toft left it, a version behind this toft's (its tables
    stay: a tenant only reads it)."""
    con = sqlite3.connect(path, autocommit=True)
    try:
        con.execute(f"PRAGMA user_version = {len(MIGRATIONS) - 1}")
    finally:
        con.close()


def left_out(result) -> None:
    """`result` succeeded, with one warning: personal is left out, and how to bring it in."""
    assert result.ok, result.errors
    (w,) = result.warnings
    assert w.code == "CATALOG_OUTDATED" and UPGRADE in (w.hint or ""), result.warnings


def test_every_read_from_a_tenant_leaves_an_outdated_personal_out_with_one_warning(home):
    """A tenant reads personal's catalog read-only, so it never migrates it: until a personal
    session opens it, every read from a tenant leaves personal out, with a warning that says
    how to bring it in; only a read that names a personal artifact stops."""
    with Session("personal") as p:
        theirs = reg(p, "plum notes", "note")
    with Session("acme") as s:
        mine = reg(s, "plum pie")
        link = {"source": mine, "type": "references", "target": f"personal:{theirs}"}
        ok(s.dispatch("artifacts.link", **link))
    outdate(catalog_path(home, "personal"))
    with Session("acme") as s:
        result = s.dispatch("artifacts.search", text="plum")
        left_out(result)
        assert [r["id"] for r in result.report["artifacts"]] == [mine]
        for args in ({}, {"id": mine, "depth": 2}):
            result = s.dispatch("artifacts.graph", **args)
            left_out(result)
            assert [n["id"] for n in result.report["nodes"]] == [mine]
        result = s.dispatch("artifacts.related", id=mine, depth=2)
        left_out(result)
        (line,) = result.report["links"]
        assert (line["id"], line["status"]) == (f"personal:{theirs}", "unread")
        left_out(s.dispatch("artifacts.find", name="personal:"))
        assert s.dispatch("artifacts.find").warnings == ()  # the tenant's alone: personal unread
        left_out(s.dispatch("artifacts.names"))
        e = err(s.dispatch("artifacts.get", id=f"personal:{theirs}"), "CATALOG_OUTDATED")
        assert UPGRADE in e.hint
        found = s.dispatch("artifacts.doctor")
        left_out(found)  # a finding, never a failure; the link to personal is not broken
        assert [f["code"] for f in found.report["findings"]] == ["CATALOG_OUTDATED"]
        repaired = s.dispatch("artifacts.doctor", repair=True)
        assert [r["outcome"] for r in repaired.report["repaired"]] == ["failed"]
        assert UPGRADE in repaired.errors[0].hint
        assert ok(s.dispatch("artifacts.get", id=mine))["links_out"] == 1  # none dropped


def old_personal(home: Path) -> None:
    """Personal's catalog as ticket 13 made it, holding one note, plum (`01OLD`)."""
    with Ticket13(catalog_path(home, "personal")) as old:
        old.execute(
            "INSERT INTO artifacts (id, type, module, name, name_key, created_at, updated_at) "
            "VALUES ('01OLD', 'note', 'maker', 'plum', 'plum', '2026-12-01', '2026-12-01')"
        )


def test_the_command_the_warning_names_brings_personal_back_into_a_tenant_s_reads(home, capsys):
    old_personal(home)
    with Session("acme") as s:
        left_out(s.dispatch("artifacts.search", text="plum"))
    assert main(UPGRADE.split()[1:]) == 0
    capsys.readouterr()
    with Session("acme") as s:
        result = s.dispatch("artifacts.search", text="plum")
        assert result.warnings == ()
        assert [r["id"] for r in ok(result)["artifacts"]] == ["personal:01OLD"]


def test_personal_s_old_catalog_is_brought_up_to_date_by_a_personal_session(home):
    """A catalog ticket 13 made, in personal: left out from a tenant until a personal session
    migrates it."""
    old_personal(home)
    with Session("acme") as s:
        mine = reg(s, "plum pie")
        result = s.dispatch("artifacts.search", text="plum")
        left_out(result)
        assert [r["id"] for r in result.report["artifacts"]] == [mine]
    with Session("personal") as p:
        assert [r["id"] for r in ok(p.dispatch("artifacts.search", text="plum"))["artifacts"]] == [
            "01OLD"
        ]
    with Session("acme") as s:
        found = ok(s.dispatch("artifacts.search", text="plum", level="personal"))["artifacts"]
        assert [r["id"] for r in found] == ["personal:01OLD"]
