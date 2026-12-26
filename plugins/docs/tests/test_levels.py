"""Tenants, personal and the archive: a tenant reads personal's documents and never writes them,
personal sees no tenant's, and an archived tenant is read-only."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from toft.testing import inline_session, tenant_command

from .conftest import MODULES, TEXT, catalog_file, new, ok, refused, show, titles

WRITES = [
    ("docs.save", {"text": "x"}),
    ("docs.save", {}),
    ("docs.name_version", {"of_version": 1, "name": "x"}),
    ("docs.rename", {"to": "Y"}),
    ("docs.set_kind", {"kind": "idea"}),
    ("docs.set_fields", {"fields": {"status": "accepted"}}),
    ("docs.delete", {}),
    ("docs.restore", {}),
    ("docs.archive", {}),
    ("docs.unarchive", {}),
]


def test_a_tenant_reads_personals_documents_beside_its_own(s, personal):
    mine = new(personal, "Mine", kind="decision", tags=["me"])
    ok(personal.dispatch("docs.save", doc=mine, text="second"))
    new(s, "Ours")
    lines = ok(s.dispatch("docs.list"))["documents"]
    assert [(one["title"], one["level"], one["id"]) for one in lines][1:] == [
        ("personal:Mine", "personal", f"personal:{mine}")
    ]
    assert titles(s.dispatch("docs.list", level="tenant")) == ["Ours"]
    assert titles(s.dispatch("docs.list", level="personal", title="min")) == ["personal:Mine"]
    for doc in ("personal:mine", f"personal:{mine}"):
        shown = show(s, doc)
        assert (shown["text"], shown["level"], shown["read_only"]) == ("second", "personal", True)
        assert shown["fields"] == {"status": "proposed"}
        assert len(ok(s.dispatch("docs.versions", doc=doc))["versions"]) == 2
        assert ok(s.dispatch("docs.diff", doc=doc))["b"] == 2
    e = refused(s.dispatch("docs.show", doc="personal:Mne"), "DOCUMENT_NOT_FOUND")
    assert "Did you mean `personal:Mine`?" in e.hint


@pytest.mark.parametrize("module", ["artifacts", "docs"])
def test_personals_document_that_cant_be_read_yet_is_not_said_to_be_none(s, personal, module):
    mine = new(personal, "Mine")
    personal.close()
    with closing(sqlite3.connect(catalog_file("personal", module))) as con:
        con.execute("PRAGMA user_version = 1")
        con.commit()
    for doc in ("personal:Mine", f"personal:{mine}"):
        for operation in ("docs.show", "docs.versions"):
            e = refused(s.dispatch(operation, doc=doc), "CATALOG_OUTDATED")
            assert "toft --tenant personal" in e.hint


@pytest.mark.parametrize(
    ("typed", "meant"),
    [("mine", "personal:Mine"), ("Min", "personal:Mine"), ("Mnie", "personal:Mine"),
     ("plan", "personal:Plan"), ("pla", "Plan B")],
)  # fmt: skip
def test_a_title_only_personal_has_is_named_with_its_level(s, personal, typed, meant):
    new(personal, "Mine")
    new(personal, "Plan")
    new(s, "Plan B")
    e = refused(s.dispatch("docs.show", doc=typed), "DOCUMENT_NOT_FOUND")
    assert f"Did you mean `{meant}`?" in e.hint


@pytest.mark.parametrize("title", ["personal:New", " personal:New"])
def test_a_title_that_names_personal_is_no_way_to_write_there(s, personal, tmp_path, title):
    file = tmp_path / "a.md"
    file.write_text("x", encoding="utf-8")
    id_ = new(s, "Ours")
    for operation, params in [
        ("docs.new", {"title": title}),
        ("docs.add", {"file": str(file), "title": title}),
        ("docs.rename", {"doc": id_, "to": title}),
    ]:
        refused(s.dispatch(operation, **params), "PERSONAL_READ_ONLY")
    ok(s.dispatch("docs.delete", doc=id_))
    refused(s.dispatch("docs.restore", doc=id_, as_=title), "PERSONAL_READ_ONLY")
    # in personal itself no title starts so: every tenant would take it for another's
    refused(personal.dispatch("docs.new", title=title), "INVALID_PARAMS")


@pytest.mark.parametrize(("operation", "params"), WRITES)
def test_a_tenant_never_writes_personals_documents(s, personal, operation, params):
    mine = new(personal, "Mine", kind="decision")
    for doc in ("personal:Mine", f"personal:{mine}", "personal:nothing"):
        e = refused(s.dispatch(operation, doc=doc, **params), "PERSONAL_READ_ONLY")
        assert "personal session" in e.hint and "promote" in e.hint
    refused(s.dispatch("docs.draft", id=f"personal:{mine}", text="x", base=1), "PERSONAL_READ_ONLY")
    assert show(personal, mine)["text"] == TEXT and show(personal, mine)["draft"] is False


def test_the_sessions_personal_facade_reads_and_never_writes(s, personal):
    new(personal, "Mine")
    assert ok(s.personal.dispatch("docs.show", doc="Mine"))["text"] == TEXT
    refused(s.personal.dispatch("docs.new", title="X"), "PERSONAL_READ_ONLY")
    refused(s.personal.dispatch("docs.save", doc="Mine", text="x"), "PERSONAL_READ_ONLY")


def test_a_personal_session_sees_no_tenants_documents(s, personal):
    ours = new(s, "Ours")
    assert titles(personal.dispatch("docs.list")) == []
    for doc in ("Ours", ours):
        refused(personal.dispatch("docs.show", doc=doc), "DOCUMENT_NOT_FOUND")
    e = refused(personal.dispatch("docs.list", level="tenant"), "INVALID_PARAMS")
    assert "--tenant" in e.hint
    new(personal, "Mine")
    assert ok(personal.dispatch("docs.save", doc="personal:Mine", text="its own"))["new"]
    with inline_session("u", modules=MODULES) as other:
        assert titles(other.dispatch("docs.list", level="tenant")) == []


def test_an_archived_tenant_is_read_and_not_written(s):
    id_ = new(s, "Ours", kind="decision")
    tenant_command("tenant.archive", name="t")
    with inline_session("t", modules=MODULES) as archived:
        assert titles(archived.dispatch("docs.list")) == ["Ours"]
        assert show(archived, id_)["text"] == TEXT and show(archived, id_)["read_only"] is True
        ok(archived.dispatch("docs.versions", doc=id_))
        assert ok(archived.dispatch("docs.doctor"))["found"] == 0
        refused(archived.dispatch("docs.new", title="X"), "TENANT_ARCHIVED")
        refused(archived.dispatch("docs.draft", id=id_, text="x", base=1), "TENANT_ARCHIVED")
        refused(archived.dispatch("docs.doctor", repair=True), "TENANT_ARCHIVED")
        refused(archived.dispatch("docs.gc"), "TENANT_ARCHIVED")
        for operation, params in WRITES:
            refused(archived.dispatch(operation, doc=id_, **params), "TENANT_ARCHIVED")


@pytest.mark.parametrize("module", ["docs", "artifacts"])
@pytest.mark.parametrize("harm", ["older", "broken"])
def test_personals_catalogs_never_break_the_tenants_list(s, personal, module, harm):
    new(personal, "Mine")
    new(s, "Ours")
    personal.close()
    file = catalog_file("personal", module)
    if harm == "older":
        with closing(sqlite3.connect(file)) as con:
            con.execute("PRAGMA user_version = 0")
            con.commit()
    else:
        for beside in file.parent.glob(f"{file.name}-*"):
            beside.unlink()
        file.write_bytes(b"not a catalog" * 1000)
    result = s.dispatch("docs.list")
    assert result.ok and [d["title"] for d in result.report["documents"]] == ["Ours"]
    assert result.warnings and all("personal" in w.message for w in result.warnings)
    assert all(w.hint for w in result.warnings)
    assert show(s, "Ours")["text"] == TEXT


def test_personal_without_a_document_yet_is_an_empty_list(s, personal):
    new(s, "Ours")
    assert titles(s.dispatch("docs.list")) == ["Ours"]
    refused(s.dispatch("docs.show", doc="personal:Mine"), "DOCUMENT_NOT_FOUND")
    assert not catalog_file("personal").exists()
