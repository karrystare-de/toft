"""The list of documents: what each filter leaves, in what order, and what a line says."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from toft.core.ids import new_id

from .conftest import catalog_file, new, ok, refused, rows, show, titles


def test_a_line_says_what_a_list_shows(s):
    a = new(s, "A decision", kind="decision", tags=["oracle/scn", "q3"])
    b = new(s, "A note")
    ok(s.dispatch("artifacts.link", source=b, type="mentions", target=a))
    ok(s.dispatch("docs.draft", id=a, text="typed", base=1))
    lines = {line["title"]: line for line in ok(s.dispatch("docs.list"))["documents"]}
    one = lines["A decision"]
    assert one | {"updated": None, "mark": None} == {
        "title": "A decision", "kind": "decision", "state": "proposed",
        "tags": ["oracle/scn", "q3"], "links": 1, "version": 1, "draft": True, "status": "active",
        "updated": None, "mark": None, "restore_by": None, "level": "tenant", "id": a,
    }  # fmt: skip
    assert (lines["A note"]["state"], lines["A note"]["draft"]) == (None, False)


def test_the_last_changed_is_first(s):
    ids = [new(s, t) for t in ("B", "a", "C")]
    assert titles(s.dispatch("docs.list")) == ["C", "a", "B"]
    ok(s.dispatch("docs.save", doc=ids[0], text="new text"))
    assert titles(s.dispatch("docs.list")) == ["B", "C", "a"]
    ok(s.dispatch("docs.set_fields", doc=new(s, "D", kind="decision"),
                  fields={"status": "accepted"}))  # fmt: skip
    ok(s.dispatch("docs.set_kind", doc=ids[1], kind="idea"))
    assert titles(s.dispatch("docs.list")) == ["a", "D", "B", "C"]
    assert titles(s.dispatch("docs.list", sort="title")) == ["a", "B", "C", "D"]
    assert titles(s.dispatch("docs.list", limit=2)) == ["a", "D"]


def test_by_title_personals_stand_by_their_own(s, personal):
    for level, title in ((s, "Alpha"), (personal, "Beta"), (s, "Zeta"), (personal, "gamma")):
        new(level, title)
    assert titles(s.dispatch("docs.list", sort="title")) == [
        "Alpha", "personal:Beta", "personal:gamma", "Zeta",
    ]  # fmt: skip


def test_each_filter_narrows_the_list(s):
    new(s, "Orders load", kind="runbook", tags=["oracle/scn"])
    new(s, "Orders idea", kind="idea")
    new(s, "Straße", tags=["Oracle"])
    assert titles(s.dispatch("docs.list", kind="Runbook")) == ["Orders load"]
    assert titles(s.dispatch("docs.list", title="ORDERS")) == ["Orders idea", "Orders load"]
    assert titles(s.dispatch("docs.list", title="strasse")) == ["Straße"]
    assert titles(s.dispatch("docs.list", tags=["oracle"])) == ["Straße", "Orders load"]
    assert titles(s.dispatch("docs.list", stage="captured")) == ["Orders idea"]
    assert titles(s.dispatch("docs.list", title="nothing")) == []
    refused(s.dispatch("docs.list", kind="runbok"), "KIND_UNKNOWN")
    assert titles(s.dispatch("docs.list", without_kind="Runbook")) == ["Straße", "Orders idea"]
    assert titles(s.dispatch("docs.list", without_kind="note", limit=1)) == ["Orders idea"]
    e = refused(s.dispatch("docs.list", without_kind="dayly log"), "KIND_UNKNOWN")
    assert "daily log" in str(e.hint)
    refused(s.dispatch("docs.list", stage="done"), "INVALID_PARAMS")
    refused(s.dispatch("docs.list", limit=0), "INVALID_PARAMS")


def test_only_documents_are_listed(s):
    ok(s.dispatch("storage.create", scope="raw"))
    assert titles(s.dispatch("docs.list")) == []
    assert not catalog_file().exists()  # a read makes no catalog
    e = refused(s.dispatch("docs.show", doc="raw"), "DOCUMENT_NOT_FOUND")
    assert "docs list" in e.hint
    scope = ok(s.dispatch("artifacts.find", type="scope"))["artifacts"][0]["id"]
    refused(s.dispatch("docs.show", doc=scope), "NOT_A_DOCUMENT")


def test_deleted_documents_take_no_place_of_others_in_a_short_list(s):
    ids = [new(s, f"D{n}") for n in range(6)]
    for id_ in ids[3:]:
        ok(s.dispatch("docs.archive", doc=id_))
        ok(s.dispatch("docs.delete", doc=id_))
    for id_ in ids[:3]:
        ok(s.dispatch("docs.archive", doc=id_))
    ok(s.dispatch("artifacts.tag", id=ids[4], tags=["newest"]))
    ok(s.dispatch("artifacts.tag", id=ids[5], tags=["newest"]))
    assert titles(s.dispatch("docs.list", status="archived", limit=2)) == ["D2", "D1"]


def test_a_title_a_word_away_is_offered(s):
    new(s, "Extract by SCN")
    e = refused(s.dispatch("docs.show", doc="Extract by SNC"), "DOCUMENT_NOT_FOUND")
    assert "Did you mean `Extract by SCN`?" in e.hint


def test_a_part_of_a_title_offers_the_shortest_that_holds_it(s, personal):
    new(s, "Kafka naming of the topics of the retail domain")
    new(s, "How we came to our Kafka naming")
    new(personal, "Kafka")
    e = refused(s.dispatch("docs.show", doc="kafka n"), "DOCUMENT_NOT_FOUND")
    assert "Did you mean `How we came to our Kafka naming`?" in e.hint
    e = refused(s.dispatch("docs.show", doc="personal:kaf"), "DOCUMENT_NOT_FOUND")
    assert "Did you mean `personal:Kafka`?" in e.hint
    assert "Did you mean" not in refused(s.dispatch("docs.show", doc=""), "DOCUMENT_NOT_FOUND").hint


def test_no_text_of_a_document_is_read_for_a_list(s):
    """`text` is the last column of its table, so a long one is kept apart from its row."""
    new(s)
    for table in ("versions", "drafts"):
        assert rows(f"SELECT name FROM pragma_table_info('{table}')")[-1] == ("text",)


def copies(id_: str, count: int) -> list[str]:
    """`count` more documents as `id_` is, each changed a moment after it: what years of a daily
    title leave. Written into the catalogs, as making each takes too long here."""
    ids = [new_id() for _ in range(count)]
    for module, table, key in (
        ("artifacts", "artifacts", "id"),
        ("docs", "documents", "id"),
        ("docs", "versions", "document_id"),
    ):
        with closing(sqlite3.connect(catalog_file(module=module))) as con:
            names = [c[1] for c in con.execute(f"PRAGMA table_info({table})") if c[1] != key]
            columns = ", ".join(names)
            for one in ids:
                con.execute(
                    f"INSERT INTO {table} ({key}, {columns}) "
                    f"SELECT ?, {columns} FROM {table} WHERE {key} = ?", (one, id_),
                )  # fmt: skip
            con.commit()
    return ids


@pytest.mark.parametrize("status", ["archived", "trashed"])
def test_a_title_is_the_active_documents_however_many_others_have_it(s, status):
    active = new(s, "Standup", "the active one")
    other = new(s, "tmp", "an old one")
    ok(s.dispatch("docs.archive", doc=other))
    ok(s.dispatch("docs.rename", doc=other, to="Standup"))
    if status == "trashed":
        ok(s.dispatch("docs.delete", doc=other))
    copies(other, 250)
    assert show(s, "standup")["id"] == active
    assert ok(s.dispatch("docs.save", doc="Standup", text="more"))["id"] == active
    assert active in refused(s.dispatch("docs.new", title="Standup"), "DOCUMENT_EXISTS").hint
    ok(s.dispatch("docs.archive", doc=active))
    result = s.dispatch("docs.save", doc="Standup", text="x")
    if status == "archived":
        assert "252 documents archived" in refused(result, "DOCUMENT_AMBIGUOUS").message
    else:  # the only one that is not in the trash
        assert ok(result)["id"] == active
