"""A library file once it is there: found, shown, renamed with the documents that show it, deleted
and brought back; from a tenant, personal's to read only; and nobody else's scope to change."""

from __future__ import annotations

import shutil
import sqlite3
import stat
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.scoped_paths import ScopedPath
from toft.testing import act_before, inline_session, tenant_command
from toft_docs import clock
from toft_docs.catalog import LIBRARY_IN, DocsCatalog

from .conftest import (
    MODULES,
    TEMPLATES_KEPT,
    catalog_file,
    index_before,
    new,
    ok,
    refused,
    runs,
    show,
)
from .library import PDF, PNG, SLIDES, files, put, stored

WRITES = [
    ("docs.library_rename", {"to": "b.pdf"}),
    ("docs.library_set_source", {"source": "me"}),
    ("docs.library_delete", {}),
    ("docs.library_restore", {}),
]


def listed(s, **params) -> list[dict]:
    return ok(s.dispatch("docs.library_list", **params))["files"]


def titles(s, **params) -> list[str]:
    return [one["title"] for one in listed(s, **params)]


def shown(s, file) -> dict:
    return ok(s.dispatch("docs.library_show", file=file))


def links(s, id_) -> list[tuple[str, str, str]]:
    """The links of an artifact, both ways: the type, the direction, and the other one."""
    found = ok(s.dispatch("artifacts.related", id=id_))["links"]
    return sorted((one["type"], one["direction"], one["id"]) for one in found)


# -- list and show ---------------------------------------------------------------------------


def test_the_list_says_what_each_file_is(s):
    paper = put(s, "paper.pdf", PDF, tags=["kafka"], source="the web")["id"]
    put(s, "Q3.pptx", SLIDES)
    (slides, pdf) = listed(s)
    assert (slides["title"], slides["kind"], slides["type"]) == ("Q3.pptx", "other", "PPTX file")
    assert (pdf["id"], pdf["type"], pdf["bytes"], pdf["tags"], pdf["source"], pdf["missing"]) == (
        paper, "PDF", len(PDF), ["kafka"], "the web", False,
    )  # fmt: skip
    assert titles(s, kind="pdf") == titles(s, tags=["kafka"]) == titles(s, title="PAP")
    assert titles(s, limit=1) == ["Q3.pptx"]
    assert titles(s, status="archived") == titles(s, status="trashed") == []


def test_a_level_with_no_library_lists_none_and_makes_none(s):
    assert listed(s) == []
    assert "library" not in str(ok(s.dispatch("storage.list")))
    e = refused(s.dispatch("docs.library_show", file="paper.pdf"), "LIBRARY_FILE_NOT_FOUND")
    assert "toft docs library-list" in e.hint


def test_show_says_where_it_is_and_what_the_owner_said_of_it(s):
    made = put(s, "paper.pdf", PDF, source="the web", description="First", tags=["a/b"])
    for name in (made["id"], "PAPER.pdf"):
        one = shown(s, name)
        assert (one["title"], one["type"], one["source"]) == ("paper.pdf", "PDF", "the web")
        assert (one["description"], one["tags"], one["status"]) == ("First", ["a/b"], "active")
        assert (one["missing"], one["changed"], one["read_only"]) == (False, False, False)
        assert Path(one["path"]).read_bytes() == PDF
    Path(one["path"]).write_bytes(PDF * 2)
    assert (shown(s, "paper.pdf")["missing"], shown(s, "paper.pdf")["changed"]) == (False, True)
    Path(one["path"]).unlink()
    assert (shown(s, "paper.pdf")["missing"], shown(s, "paper.pdf")["changed"]) == (True, False)
    assert listed(s)[0]["missing"] is True


def test_a_name_that_is_nearly_one_is_suggested_and_another_type_is_no_library_file(s):
    put(s, "paper.pdf", PDF)
    doc = new(s, "Plan")
    e = refused(s.dispatch("docs.library_show", file="papr.pdf"), "LIBRARY_FILE_NOT_FOUND")
    assert "`paper.pdf`" in e.hint
    refused(s.dispatch("docs.library_show", file="Plan"), "LIBRARY_FILE_NOT_FOUND")
    refused(s.dispatch("docs.library_show", file=doc), "NOT_A_LIBRARY_FILE")
    refused(s.dispatch("docs.show", doc=listed(s)[0]["id"]), "NOT_A_DOCUMENT")


def test_reading_the_library_records_no_run(s):
    put(s, "paper.pdf", PDF)
    before = runs()
    for operation, params in [("docs.library_list", {}), ("docs.library_show", {"file": "@last"})]:
        ok(s.read(operation, **params))
        ok(s.dispatch(operation, **params))
    assert runs() == before


# -- links -----------------------------------------------------------------------------------


def test_a_library_file_is_linked_like_any_artifact_and_shows_it_both_ways(s):
    paper, doc = put(s, "paper.pdf", PDF)["id"], new(s, "Plan")
    ok(s.dispatch("artifacts.link", source=paper, type="supports", target=doc))
    assert links(s, paper) == [("supports", "->", doc)]
    assert links(s, doc) == [("supports", "<-", paper)]


def test_a_document_that_shows_a_file_mentions_it_and_the_file_is_stored_once(s):
    paper = put(s, "paper.pdf", PDF)["id"]
    first = new(s, "Plan", text="See:\n\n![[paper.pdf]]\n")
    second = new(s, "Notes", text="![[paper.pdf]] and [[PAPER.PDF|again]]")
    assert links(s, paper) == sorted([("mentions", "<-", first), ("mentions", "<-", second)])
    assert stored() == [PDF]


def test_a_text_that_showed_a_file_before_it_was_there_is_linked_as_it_comes(s):
    doc = new(s, "Plan", text="![[paper.pdf]]")
    assert links(s, doc) == []
    paper = put(s, "paper.pdf", PDF)["id"]
    assert links(s, doc) == [("mentions", "->", paper)]


# -- rename and source -----------------------------------------------------------------------


def test_a_rename_changes_the_embeds_and_the_links_of_the_documents(s):
    paper = put(s, "paper.pdf", PDF)["id"]
    doc = new(s, "Plan", text="![[paper.pdf]] ![[library_file:Paper.pdf]] `![[paper.pdf]]`")
    said = ok(s.dispatch("docs.library_rename", file="paper.pdf", to="Kafka.pdf", dry_run=True))
    assert (said["changed"], said["documents"][0]["title"]) == (1, "Plan")
    assert shown(s, paper)["title"] == "paper.pdf"
    done = ok(s.dispatch("docs.library_rename", file="paper.pdf", to="Kafka.pdf"))
    assert (done["id"], done["title"], done["was"]) == (paper, "Kafka.pdf", "paper.pdf")
    now = show(s, doc)
    assert now["text"] == "![[Kafka.pdf]] ![[library_file:Kafka.pdf]] `![[paper.pdf]]`"
    assert links(s, doc) == [("mentions", "->", paper)]
    assert Path(shown(s, paper)["path"]).name == "paper.pdf"


def test_a_rename_to_a_title_another_has_is_refused_and_a_documents_title_is_not(s):
    put(s, "paper.pdf", PDF)
    put(s, "photo.png", PNG)
    new(s, "Plan")
    for dry_run in (True, False):
        e = refused(
            s.dispatch("docs.library_rename", file="paper.pdf", to="PHOTO.png", dry_run=dry_run),
            "LIBRARY_FILE_EXISTS",
        )
        assert "toft docs library-show" in e.hint
    done = s.dispatch("docs.library_rename", file="paper.pdf", to="Plan")
    assert done.ok and done.report["title"] == "Plan"
    assert [w.code for w in done.warnings] == ["TITLE_SHARED"]


def test_a_rename_changes_what_shows_the_file_and_not_what_names_the_document(s):
    paper, note = put(s, "paper.pdf", PDF)["id"], new(s, "Paper.pdf")
    doc = new(s, "Plan", text="![[paper.pdf]] of [[paper.pdf]] and ![[paper.pdf]]")
    done = ok(s.dispatch("docs.library_rename", file=paper, to="Kafka.pdf"))
    assert [(one["title"], one["links"]) for one in done["documents"]] == [("Plan", 2)]
    assert show(s, doc)["text"] == "![[Kafka.pdf]] of [[paper.pdf]] and ![[Kafka.pdf]]"
    ok(s.dispatch("docs.rename", doc=note, to="Notes on it"))
    assert show(s, doc)["text"] == "![[Kafka.pdf]] of [[Notes on it]] and ![[Kafka.pdf]]"
    assert links(s, doc) == sorted([("mentions", "->", paper), ("mentions", "->", note)])


def test_the_embed_of_a_file_is_what_a_text_here_shows_it_with(s, personal):
    mine = put(personal, "mine.pdf", PDF)["id"]
    assert shown(personal, mine)["embed"] == "![[mine.pdf]]"
    assert shown(s, f"personal:{mine}")["embed"] == "![[personal:mine.pdf]]"
    old = put(s, "paper.pdf", PDF)["id"]
    ok(s.dispatch("artifacts.set_status", id=old, status="archived"))
    assert shown(s, old)["embed"] == "![[paper.pdf]]"
    assert put(s, "paper.pdf", PDF * 2)["embed"] == "![[paper (2).pdf]]"
    assert shown(s, old)["embed"] == "![[paper.pdf]]"
    ok(s.dispatch("docs.library_delete", file=old))
    assert shown(s, old)["embed"] == "![[paper.pdf]]"
    put(s, "paper.pdf", PDF * 3)
    assert shown(s, old)["embed"] is None  # its title is another's


def test_an_older_level_gets_its_library_and_keeps_all_it_had(s):
    doc = new(s, "Plan", text="See [[Other]].")
    new(s, "Other", kind="decision")
    ok(s.dispatch("docs.save", doc=doc, text="See [[Other]] again.", name="second"))
    ok(s.dispatch("docs.daily"))
    ok(s.dispatch("docs.delete", doc=new(s, "Gone")))
    design = ok(s.dispatch("docs.new", title="Extract", template="data pipeline"))["id"]
    ok(s.dispatch("docs.design_add_line", doc=design, text="Ask Ana"))
    ok(s.dispatch("docs.design_tick", doc=design, line=1))
    ok(s.dispatch("docs.design_baseline", doc=design))
    ok(s.dispatch("docs.save", doc=design, text="After it."))
    s.dispatch("docs.set_fields", doc=design, fields={"stage": "designed"}).raise_for_error()

    was = ok(s.dispatch("docs.design_show", doc=design))
    assert (was["stage"], was["baseline"], was["since"], was["ticked"]) == ("designed", 1, 1, 1)
    assert [one["text"] for one in was["checklist"] if one["own"]] == ["Ask Ana"]
    s.close()
    tables = "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
    index = ("documents_search", *DocsCatalog.INDEX.names)  # made again from the texts

    def kept() -> dict[str, list]:
        with closing(sqlite3.connect(catalog_file())) as con:
            names = [name for (name,) in con.execute(tables) if not name.startswith(index)]
            return {name: con.execute(f"SELECT * FROM {name}").fetchall() for name in names}

    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("DROP TABLE library_files")
        con.execute("DROP TABLE starts")
        index_before(con)
        con.execute(f"PRAGMA user_version = {LIBRARY_IN - 1}")
    before = kept()
    has = {"documents", "versions", "mentions", "daily_logs"}
    has |= {"designs", "design_lines", "design_numbers", "design_changes"}
    assert has <= {name for name, rows in before.items() if rows}
    with inline_session("t", modules=MODULES) as later:
        put(later, "paper.pdf", PDF)
        assert ok(later.dispatch("docs.design_show", doc=design)) == was
    after = kept()
    assert len(after.pop("library_files")) == 1
    later_ones = ("starts", "places", *TEMPLATES_KEPT)
    assert [after.pop(name) for name in later_ones] == [[]] * len(later_ones)
    before["designs"] = [(*one, None) for one in before["designs"]]  # of the built-in template
    before["design_changes"] = [(*one, 0) for one in before["design_changes"]]  # in no known order
    assert after == before


def test_what_documents_of_an_older_home_show_is_told_from_what_they_name(s):
    new(s, "Paper.pdf")
    doc = new(s, "Plan", text="![[paper.pdf]] of [[Paper.pdf]]")
    s.close()
    with closing(sqlite3.connect(catalog_file())) as con, con:  # as it was before the library
        con.execute("DROP TABLE library_files")
        con.execute("DROP TABLE starts")
        index_before(con)
        con.execute("UPDATE mentions SET target = 'paper.pdf' WHERE target LIKE '!%'")
        con.execute(f"PRAGMA user_version = {LIBRARY_IN - 1}")
    with inline_session("t", modules=MODULES) as later:
        paper = later.dispatch("docs.library_put", value=PDF, name="paper.pdf").report["id"]
        assert ("mentions", "->", paper) in links(later, doc)
        assert ok(later.dispatch("docs.doctor"))["findings"] == []


def test_the_source_is_set_and_taken_off(s):
    put(s, "paper.pdf", PDF)
    done = ok(s.dispatch("docs.library_set_source", file="paper.pdf", source=" Ann's mail "))
    assert (done["source"], done["was"]) == ("Ann's mail", None)
    assert shown(s, "paper.pdf")["source"] == "Ann's mail"
    ok(s.dispatch("docs.library_set_source", file="paper.pdf", source=""))
    assert shown(s, "paper.pdf")["source"] is None
    e = refused(
        s.dispatch("docs.library_set_source", file="paper.pdf", source="https://a:hunter2@b.c/x"),
        "SECRET_IN_TEXT",
    )
    assert "hunter2" not in f"{e.message}{e.hint}"


# -- the trash ---------------------------------------------------------------------------------


def test_a_deleted_file_comes_back_as_it_was(s):
    paper = put(s, "paper.pdf", PDF, source="the web")["id"]
    doc = new(s, "Plan", text="![[paper.pdf]]")
    gone = ok(s.dispatch("docs.library_delete", file="paper.pdf"))
    assert gone["id"] == paper and gone["restore_by"]
    assert listed(s) == [] and titles(s, status="trashed") == ["paper.pdf"]
    assert stored() == [PDF] and shown(s, paper)["status"] == "trashed"
    e = refused(s.dispatch("docs.library_show", file="paper.pdf"), "LIBRARY_FILE_TRASHED")
    assert f"toft docs library-restore {paper}" in e.hint
    refused(s.dispatch("docs.library_delete", file=paper), "LIBRARY_FILE_TRASHED")
    back = ok(s.dispatch("docs.library_restore", file="paper.pdf"))
    assert (back["id"], back["status"]) == (paper, "active")
    assert shown(s, "paper.pdf")["source"] == "the web"
    assert links(s, doc) == [("mentions", "->", paper)]
    refused(s.dispatch("docs.library_restore", file=paper), "LIBRARY_FILE_NOT_TRASHED")


def test_a_title_taken_since_is_said_as_the_file_comes_back(s):
    old = put(s, "paper.pdf", PDF)["id"]
    ok(s.dispatch("docs.library_delete", file=old))
    put(s, "paper.pdf", PNG)
    e = refused(s.dispatch("docs.library_restore", file=old), "LIBRARY_FILE_EXISTS")
    assert f"toft docs library-restore {old} --as" in e.hint
    assert ok(s.dispatch("docs.library_restore", file=old, as_="Old.pdf"))["title"] == "Old.pdf"


def test_an_archived_file_stays_archived_through_the_trash(s):
    paper = put(s, "paper.pdf", PDF)["id"]
    ok(s.dispatch("artifacts.set_status", id=paper, status="archived"))
    assert listed(s) == [] and titles(s, status="archived") == ["paper.pdf"]
    ok(s.dispatch("docs.library_delete", file=paper))
    assert titles(s, status="archived") == []
    assert ok(s.dispatch("docs.library_restore", file=paper))["status"] == "archived"


@pytest.fixture
def old(s, monkeypatch):
    """A file and a document that were deleted 31 days ago, beside a file deleted today."""
    paper = put(s, "paper.pdf", PDF)["id"]
    new(s, "Plan", text="![[paper.pdf]]")
    now = clock.now()
    with monkeypatch.context() as m:
        m.setattr(clock, "now", lambda: now - timedelta(days=31))
        ok(s.dispatch("docs.library_delete", file=paper))
        ok(s.dispatch("docs.delete", doc="Plan"))
    ok(s.dispatch("docs.library_delete", file=put(s, "photo.png", PNG)["id"]))
    return paper


def test_gc_deletes_the_file_with_its_artifact_after_30_days(s, old):
    refused(s.dispatch("docs.library_restore", file=old), "RESTORE_TOO_LATE")
    said = ok(s.dispatch("docs.gc", dry_run=True))
    assert (said["deleted"], said["files"]) == (1, 1) and stored() == sorted([PDF, PNG])
    done = ok(s.dispatch("docs.gc"))
    assert (done["deleted"], done["files"], done["size"]) == (1, 1, f"{len(PDF)} B")
    assert stored() == [PNG] and len(files()) == 1
    refused(s.dispatch("artifacts.get", id=old), "ARTIFACT_NOT_FOUND")
    refused(s.dispatch("docs.library_show", file=old), "LIBRARY_FILE_NOT_FOUND")


def test_gc_leaves_a_file_that_is_in_use_and_says_so(s, old, monkeypatch):
    def held(self, *_, **__):
        raise PermissionError

    with monkeypatch.context() as m:
        m.setattr(ScopedPath, "unlink", held)
        result = s.dispatch("docs.gc")
    assert result.status is Status.SUCCESS and result.report["files"] == 0
    assert [w.code for w in result.warnings] == ["LIBRARY_FILE_KEPT"] and result.warnings[0].hint
    assert ok(s.dispatch("docs.gc"))["files"] == 1 and stored() == [PNG]


@pytest.mark.parametrize("gone", ["file", "folder", "files"])
def test_gc_forgets_a_file_whose_stored_file_is_gone(s, old, gone):
    path = Path(ok(s.dispatch("docs.library_show", file=old))["path"])
    if gone == "file":
        path.unlink()
    else:
        shutil.rmtree(path.parent if gone == "folder" else path.parent.parent)
    assert ok(s.dispatch("docs.gc"))["files"] == 1
    refused(s.dispatch("docs.library_show", file=old), "LIBRARY_FILE_NOT_FOUND")


def test_gc_deletes_a_read_only_file(s, old):
    Path(ok(s.dispatch("docs.library_show", file=old))["path"]).chmod(stat.S_IREAD)
    assert ok(s.dispatch("docs.gc"))["files"] == 1 and stored() == [PNG]


def test_doctor_names_what_gc_did_not_delete(s, old):
    (note,) = [
        note
        for note in ok(s.dispatch("docs.doctor"))["notes"]
        if note["code"] == "LIBRARY_FILES_PAST_RESTORING"
    ]
    assert old in note["message"] and note["message"].startswith("1 library file(s)")


def test_gc_leaves_a_file_that_somebody_restores_just_then(s, old, monkeypatch):
    def restores() -> None:
        now = clock.now()
        with monkeypatch.context() as m:
            m.setattr(clock, "now", lambda: now - timedelta(days=2))  # the 29th day was its last
            ok(s.dispatch("docs.library_restore", file=old))

    act_before(monkeypatch, DocsCatalog, "library_file", restores)
    assert ok(s.dispatch("docs.gc"))["files"] == 0
    assert ok(s.dispatch("docs.library_show", file=old))["missing"] is False


# -- levels ----------------------------------------------------------------------------------


def test_a_tenant_reads_personals_library_beside_its_own(s, personal):
    mine = put(personal, "mine.pdf", PDF)["id"]
    put(s, "ours.png", PNG)
    assert sorted(titles(s)) == ["ours.png", "personal:mine.pdf"]
    assert titles(s, level="tenant") == ["ours.png"]
    assert titles(s, level="personal") == titles(s, title="min") == ["personal:mine.pdf"]
    for name in ("personal:mine.pdf", f"personal:{mine}"):
        one = shown(s, name)
        assert (one["level"], one["read_only"], one["missing"]) == ("personal", True, False)
        assert Path(one["path"]).read_bytes() == PDF
    assert titles(personal) == ["mine.pdf"]
    refused(personal.dispatch("docs.library_list", level="tenant"), "INVALID_PARAMS")


@pytest.mark.parametrize(("operation", "params"), WRITES)
def test_a_tenant_changes_none_of_personals_files(s, personal, operation, params):
    put(personal, "mine.pdf", PDF)
    refused(s.dispatch(operation, file="personal:mine.pdf", **params), "PERSONAL_READ_ONLY")
    assert titles(personal) == ["mine.pdf"]


def test_a_tenant_puts_no_file_into_personals_library(s, personal, tmp_path):
    mine = Path(put(personal, "mine.pdf", PDF)["path"])
    copy = tmp_path / "mine.pdf"
    mine.rename(copy)
    back = s.dispatch("docs.library_put_back", file="personal:mine.pdf", path=str(copy))
    refused(back, "PERSONAL_READ_ONLY")
    sent = {"file": "personal:mine.pdf", "name": "mine.pdf", "value": PDF}
    refused(s.dispatch("docs.library_put", **sent), "PERSONAL_READ_ONLY")
    refused(
        s.dispatch("docs.library_add", file=str(copy), title="personal:b"), "PERSONAL_READ_ONLY"
    )
    assert not mine.exists() and copy.exists() and files() == []


def test_a_tenant_embeds_personals_file_without_a_copy(s, personal):
    mine = put(personal, "mine.pdf", PDF)["id"]
    doc = new(s, "Plan", text="![[personal:mine.pdf]]")
    assert links(s, doc) == [("mentions", "->", f"personal:{mine}")]
    assert files() == []


@pytest.mark.parametrize(("operation", "params"), WRITES)
def test_an_archived_tenants_library_is_read_only(s, operation, params, tmp_path):
    paper = put(s, "paper.pdf", PDF)["id"]
    file = tmp_path / "b.png"
    file.write_bytes(PNG)
    tenant_command("tenant.archive", name="t")
    with inline_session("t", modules=MODULES) as archived:
        refused(archived.dispatch(operation, file=paper, **params), "TENANT_ARCHIVED")
        refused(archived.dispatch("docs.library_add", file=str(file)), "TENANT_ARCHIVED")
        assert shown(archived, paper)["read_only"] is True and len(listed(archived)) == 1


# -- the scope ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("storage.write_file", {"path": "files/a.txt", "value": b"x"}),
        ("storage.path", {"relative": "files/a.txt", "write": True}),
        ("storage.rename", {"new": "books"}),
        ("storage.trash", {}),
        ("storage.mkdir", {"path": "files/mine"}),
        ("storage.move", {"under": "books"}),
    ],
)
def test_the_librarys_scope_is_the_docs_modules_alone(s, operation, params):
    paper = put(s, "paper.pdf", PDF)
    refused(s.dispatch(operation, scope="library", **params), "SCOPE_OWNED")
    assert stored() == [PDF] and shown(s, paper["id"])["missing"] is False


def test_anybody_reads_the_librarys_scope(s):
    path = Path(put(s, "paper.pdf", PDF)["path"])
    relative = f"files/{path.parent.name}/{path.name}"
    found = s.dispatch("storage.path", scope="library", relative=relative)
    assert found.value.read_bytes() == PDF
