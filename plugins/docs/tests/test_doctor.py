"""`docs.doctor`: nothing on a healthy level, and each thing out of step found, then mended."""

from __future__ import annotations

import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from toft.contracts import ExecutionResult
from toft.testing import inline_session

from .conftest import MODULES, TEXT, catalog_file, new, ok, refused, show, titles


def sql(module: str, statement: str, *args: object, checks: bool = True) -> None:
    with closing(sqlite3.connect(catalog_file(module=module))) as con:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute(f"PRAGMA ignore_check_constraints = {not checks}")
        con.execute(statement, args)
        con.commit()


def without_text(id_: str, table: str = "documents", column: str = "id") -> None:
    """Leave the document as one that never got its text: nor has the search index its words."""
    sql("docs", f"DELETE FROM {table} WHERE {column} = ?", id_)
    for index in ("documents_words", "documents_marks"):
        sql("docs", f"INSERT INTO {index} ({index}) VALUES ('rebuild')")


@pytest.fixture
def later(monkeypatch) -> None:
    """The docs module's clock an hour on: what stopped halfway did not just start."""
    monkeypatch.setattr("toft_docs.clock.now", lambda: datetime.now(UTC) + timedelta(hours=1))


def codes(result: ExecutionResult) -> list[str]:
    assert result.ok and all(w.hint for w in result.warnings)
    assert result.report["found"] == len(result.warnings)
    return [w.code for w in result.warnings]


def mended(s) -> None:
    done = s.dispatch("docs.doctor", repair=True)
    assert [one["outcome"] for one in done.report["repaired"]] == ["fixed"] * done.report["found"]
    assert codes(s.dispatch("docs.doctor")) == []


def test_an_index_that_only_lacks_the_marks_of_a_text_is_a_finding(s):
    """No search fails for it: what has them is then not the first."""
    new(s, "One", "Đối soát")
    drop = "INSERT INTO documents_marks (documents_marks, rowid, text) VALUES ('delete', 1, ?)"
    sql("docs", drop, "Đối soát")
    assert titles(s.dispatch("docs.search", text="đối")) == ["One"]
    assert codes(s.dispatch("docs.doctor")) == ["SEARCH_INDEX_STALE"]
    mended(s)


def test_a_healthy_level_has_nothing_out_of_step(s, personal):
    assert codes(s.dispatch("docs.doctor")) == []  # no document yet: it makes no catalog
    assert not catalog_file().exists()
    new(personal, "Mine")
    id_ = new(s, kind="idea")
    ok(s.dispatch("docs.archive", doc=id_))
    ok(s.dispatch("docs.delete", doc=new(s, "Gone")))
    assert ok(s.dispatch("docs.doctor")) == {"found": 0, "findings": []}
    assert ok(personal.dispatch("docs.doctor")) == {"found": 0, "findings": []}


def test_a_document_with_no_text_is_listed_with_a_warning_and_gets_its_template(s, later):
    id_ = new(s, "Half", kind="decision")
    without_text(id_)
    result = s.dispatch("docs.list")
    assert [w.code for w in result.warnings] == ["DOCUMENT_UNFINISHED"]
    assert [(d["title"], d["version"]) for d in result.report["documents"]] == [("Half", None)]
    for operation in ("docs.show", "docs.versions", "docs.diff", "docs.save"):
        e = refused(s.dispatch(operation, doc="Half"), "DOCUMENT_UNFINISHED")
        assert "docs doctor --repair" in e.hint
    assert codes(s.dispatch("docs.doctor")) == ["DOCUMENT_UNFINISHED"]
    mended(s)
    assert "## Consequences" in show(s, id_)["text"]


def test_a_document_another_process_is_making_is_not_taken_for_a_half_made_one(s):
    """`doctor --repair` would give it a template, and its maker would find the title taken."""
    id_ = new(s, "Now")
    without_text(id_)
    assert codes(s.dispatch("docs.doctor", repair=True)) == []
    result = s.dispatch("docs.list")
    assert result.warnings == () and result.report["documents"][0]["version"] is None


def test_a_document_with_no_text_is_finished_by_making_it_again(s):
    id_ = new(s, "Half")
    without_text(id_)
    made = ok(s.dispatch("docs.new", title="half", kind="idea", text="mine", tags=["a"],
                         description="d"))  # fmt: skip
    assert made["id"] == id_
    shown = show(s, id_)
    assert (shown["text"], shown["kind"], shown["tags"], shown["description"]) == (
        "mine", "idea", ["a"], "d",
    )  # fmt: skip
    assert shown["fields"] == {"stage": "captured"}


def test_a_document_with_no_text_can_be_deleted(s):
    id_ = new(s, "Half")
    without_text(id_)
    assert "note" in ok(s.dispatch("docs.delete", doc="Half"))
    assert titles(s.dispatch("docs.list", status="all")) == []


def test_a_text_whose_artifact_is_gone_is_listed_again(s):
    kept, trashed = new(s, "Kept"), new(s, "Trashed", "in the trash")
    ok(s.dispatch("docs.save", doc=kept, text="second"))
    ok(s.dispatch("docs.delete", doc=trashed))
    sql("artifacts", "DELETE FROM artifacts WHERE type = 'document'")
    refused(s.dispatch("docs.show", doc=kept), "DOCUMENT_UNREGISTERED")
    assert codes(s.dispatch("docs.doctor")) == ["DOCUMENT_UNREGISTERED"] * 2
    mended(s)
    assert titles(s.dispatch("docs.list")) == [f"Recovered document {kept}"]
    back = show(s, f"Recovered document {kept}")
    assert (back["text"], back["versions"]) == ("second", 2)
    assert show(s, back["id"], from_version=1)["text"] == TEXT
    ok(s.dispatch("docs.restore", doc=f"Recovered document {trashed}"))


def test_a_trashed_document_still_listed_as_an_artifact_is_hidden_again(s):
    id_ = new(s)
    ok(s.dispatch("docs.delete", doc=id_))
    # as an earlier toft let `artifacts.set_status` do
    active = "UPDATE artifacts SET status = 'active', archived_because = NULL WHERE id = ?"
    sql("artifacts", active, id_)
    assert codes(s.dispatch("docs.doctor")) == ["DOCUMENT_TRASH_STALE"]
    mended(s)
    assert ok(s.dispatch("artifacts.get", id=id_))["status"] == "archived"
    ok(s.dispatch("docs.restore", doc=id_))


def test_a_document_past_restoring_is_a_note_and_no_finding(s):
    ok(s.dispatch("docs.delete", doc=new(s)))
    sql("docs", "UPDATE documents SET trashed_at = '2020-01-01T00:00:00.000+00:00'")
    result = s.dispatch("docs.doctor")
    assert codes(result) == []
    (note,) = result.report["notes"]
    assert "toft docs gc" in note["hint"]
    ok(s.dispatch("docs.gc"))
    assert ok(s.dispatch("docs.doctor")) == {"found": 0, "findings": []}


def test_a_gc_that_stopped_halfway_is_finished_by_the_next(s):
    id_ = new(s)
    ok(s.dispatch("docs.delete", doc=id_))
    sql("docs", "UPDATE documents SET trashed_at = '2020-01-01T00:00:00.000+00:00'")
    sql("artifacts", "DELETE FROM artifacts WHERE id = ?", id_)
    assert codes(s.dispatch("docs.doctor")) == []
    assert ok(s.dispatch("docs.gc"))["deleted"] == 1


def test_personals_older_catalog_is_found_from_a_tenant(s, personal):
    new(personal, "Mine")
    personal.close()
    with closing(sqlite3.connect(catalog_file("personal"))) as con:
        con.execute("PRAGMA user_version = 0")
        con.commit()
    result = s.dispatch("docs.doctor")
    assert codes(result) == ["CATALOG_OUTDATED"]
    assert "--tenant personal docs list" in result.warnings[0].hint
    done = s.dispatch("docs.doctor", repair=True)  # only a personal session can
    assert [e.code for e in done.errors] == ["CATALOG_OUTDATED"]
    with inline_session("personal", modules=MODULES) as again:
        again.dispatch("docs.list")


def test_a_document_whose_versions_are_gone_is_one_with_no_text(s, later):
    id_ = new(s, "Half", kind="decision")
    other = new(s, "Whole")
    ok(s.dispatch("docs.draft", id=id_, text="typed", base=1))
    without_text(id_, "versions", "document_id")
    for operation in ("docs.show", "docs.versions", "docs.save", "docs.edit"):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("toft_docs.editing.at_terminal", lambda: True)
            patch.setenv("EDITOR", sys.executable)
            refused(s.dispatch(operation, doc="Half"), "DOCUMENT_UNFINISHED")
    refused(s.dispatch("docs.draft", id=id_, text="x", base=1), "DOCUMENT_NOT_FOUND")
    assert [w.code for w in s.dispatch("docs.list").warnings] == ["DOCUMENT_UNFINISHED"]
    assert codes(s.dispatch("docs.doctor")) == ["DOCUMENT_UNFINISHED"]
    mended(s)
    assert (show(s, id_)["text"], show(s, id_)["draft"]) == ("typed", True)
    assert "## Consequences" in show(s, id_, from_version=1)["text"]
    assert show(s, other)["text"] == TEXT


@pytest.mark.parametrize(
    ("column", "value"),
    [("fields", "[1]"), ("fields", "{"), ("fields", "7"), ("trashed_at", "not a date"),
     ("trashed_at", "2026-99-99T00:00:00.000+00:00"), ("trashed_at", "12:00")],
)  # fmt: skip
def test_a_damaged_row_breaks_no_list_and_the_doctor_mends_it(s, column, value):
    id_ = new(s, "Damaged", kind="decision")
    whole = new(s, "Whole")
    gone = new(s, "Gone")
    ok(s.dispatch("docs.delete", doc=gone))
    change = f"UPDATE documents SET {column} = ? WHERE id = ?"
    with pytest.raises(sqlite3.IntegrityError):  # no other program puts one there
        sql("docs", change, value, id_)
    sql("docs", change, value, id_, checks=False)
    assert "Whole" in titles(s.dispatch("docs.list"))
    assert "Gone" in titles(s.dispatch("docs.list", status="trashed"))
    assert show(s, whole)["text"] == TEXT and show(s, id_)["text"] == TEXT
    trashed = column == "trashed_at"
    assert show(s, id_)["status"] == ("trashed" if trashed else "active")
    ok(s.dispatch("docs.gc"))  # it is not taken for one that was deleted long ago
    assert "DOCUMENT_DAMAGED" in codes(s.dispatch("docs.doctor"))
    mended(s)
    shown = show(s, id_)
    assert (shown["text"], shown["fields"]) == (TEXT, {"status": "proposed"})
    if trashed:
        assert ok(s.dispatch("docs.restore", doc=id_))["status"] == "active"
