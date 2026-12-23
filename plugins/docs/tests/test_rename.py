"""Renaming a document: the texts that name it say its new title, each as a new version, and keep
their links; one that stops halfway goes on; and a text that was being written meanwhile has the
new title too (ticket 52, criterion 7)."""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from datetime import timedelta
from typing import Any

import pytest

from toft.artifacts.owners import Rename
from toft.core.errors import ErrorCategory, HandlerError
from toft.testing import act_before, ctrl_c
from toft_docs import clock
from toft_docs.catalog import DocsCatalog

from .conftest import catalog_file, new, ok, refused, rows, show


def links(s, id_: str) -> list[str]:
    found = ok(s.dispatch("artifacts.related", id=id_, direction="out"))["links"]
    return [row["id"] for row in found]


def text(s, id_: str) -> str:
    return show(s, id_)["text"]


def rename(s, doc: str, to: str, **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("docs.rename", doc=doc, to=to, **params))


def changed(report: dict[str, Any]) -> dict[str, int]:
    return {one["title"]: one["links"] for one in report["documents"]}


def test_each_text_that_names_it_is_a_new_version_with_its_new_title(s):
    orders = new(s, "Orders")
    a = new(s, "A", "see [[Orders]], [[orders#Set up]] and [[Orders|the load]]")
    b = new(s, "B", "a [[document:Orders]] and `[[Orders]]`\n\n```\n[[Orders]]\n```\n![[Orders]]")
    other = new(s, "C", "Orders and [[Orders 2]]")
    before = {id_: ok(s.dispatch("artifacts.related", id=id_))["links"] for id_ in (a, b)}
    done = rename(s, "Orders", "Daily [x] load")
    assert (done["id"], done["title"], done["was"]) == (orders, "Daily [x] load", "Orders")
    assert changed(done) == {"A": 3, "B": 2} and done["changed"] == 2 and not done["dry_run"]
    assert text(s, a) == (
        r"see [[Daily \[x\] load]], [[Daily \[x\] load#Set up]] and [[Daily \[x\] load|the load]]"
    )
    assert text(s, b) == (
        "a [[document:Daily \\[x\\] load]] and `[[Orders]]`\n\n```\n[[Orders]]\n```\n"
        "![[Daily \\[x\\] load]]"
    )
    assert [show(s, id_)["latest"] for id_ in (a, b, other, orders)] == [2, 2, 1, 1]
    after = {id_: ok(s.dispatch("artifacts.related", id=id_))["links"] for id_ in (a, b)}
    assert [one["link_id"] for one in after[a]] == [one["link_id"] for one in before[a]]
    assert links(s, a) == links(s, b) == [orders]
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


def test_a_dry_run_says_which_and_changes_nothing(s):
    orders, a = new(s, "Orders"), new(s, "A", "see [[Orders]]")
    new(s, "Taken")
    said = rename(s, "Orders", "Sales", dry_run=True)
    assert changed(said) == {"A": 1} and said["dry_run"] and said["changed"] == 1
    assert (show(s, orders)["title"], show(s, a)["latest"]) == ("Orders", 1)
    refused(s.dispatch("docs.rename", doc="Orders", to="taken", dry_run=True), "DOCUMENT_EXISTS")
    assert rows("SELECT * FROM renamings") == []


def test_a_name_that_means_another_stays(s):
    new(s, "C")
    sharp = new(s, "C# notes")
    a = new(s, "A", "[[C]] [[C# notes]] [[scope:C]]")
    ok(s.dispatch("storage.create", scope="c", kind="project"))
    rename(s, "C", "D")
    assert text(s, a) == "[[D]] [[C# notes]] [[scope:C]]"
    rename(s, sharp, "D# notes")
    assert text(s, a) == "[[D]] [[D# notes]] [[scope:C]]"


def test_an_archived_text_is_changed_and_one_in_the_trash_keeps_its_link(s):
    orders = new(s, "Orders")
    archived, trashed = new(s, "Old", "see [[Orders]]"), new(s, "Gone", "see [[Orders]]")
    ok(s.dispatch("docs.archive", doc=archived))
    ok(s.dispatch("docs.delete", doc=trashed))
    assert changed(rename(s, "Orders", "Sales")) == {"Old": 1}
    ok(s.dispatch("docs.restore", doc=trashed))
    assert text(s, trashed) == "see [[Orders]]" and links(s, trashed) == [orders]
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


def test_a_document_that_names_itself(s):
    a = new(s, "A", "I am [[A]]")
    assert changed(rename(s, "A", "B")) == {"B": 1}
    assert text(s, a) == "I am [[B]]"


def test_a_draft_is_changed_and_is_a_version_then(s):
    new(s, "Orders")
    a = new(s, "A", "text")
    ok(s.dispatch("docs.draft", id=a, text="text, see [[Orders]]", base=1))
    assert changed(rename(s, "Orders", "Sales")) == {"A": 1}
    now = show(s, a)
    assert (now["text"], now["draft"], now["latest"]) == ("text, see [[Sales]]", False, 2)


def test_taking_a_rename_back_puts_the_names_back_and_not_what_was_written_since(s):
    orders, a = new(s, "Orders"), new(s, "A", "see [[Orders]]")
    rename(s, "Orders", "Sales")
    ok(s.dispatch("docs.save", doc=a, text="see [[Sales]] and more"))
    rename(s, "Sales", "Orders")
    assert text(s, a) == "see [[Orders]] and more" and links(s, a) == [orders]


def test_a_new_title_that_a_text_names_already_is_linked(s):
    a = new(s, "A", "see [[Sales]]")
    orders = new(s, "Orders")
    rename(s, "Orders", "Sales")
    assert links(s, a) == [orders]


def test_a_title_that_is_taken_changes_no_text(s):
    new(s, "Orders")
    new(s, "Sales")
    a = new(s, "A", "see [[Orders]]")
    refused(s.dispatch("docs.rename", doc="Orders", to="Sales"), "DOCUMENT_EXISTS")
    assert show(s, a)["latest"] == 1 and rows("SELECT * FROM renamings") == []


# -- what was being written meanwhile ------------------------------------------------------------


@pytest.fixture
def written(s) -> str:
    """A document that a page writes in: `w` sent its second text, with a link to Orders."""
    new(s, "Orders")
    a = new(s, "A", "see [[Orders]]")
    ok(s.dispatch("docs.draft", id=a, text="see [[Orders]] an", base=1, writer="w", number=1))
    return a


def test_a_page_that_was_writing_goes_on_with_the_new_title_in_its_text(s, written):
    base = show(s, written)["edit"]
    rename(s, "Orders", "Sales")
    typed = "see [[Orders]] and [[orders#Set up]]"
    said = ok(s.dispatch("docs.draft", id=written, text=typed, base=base, writer="w", number=2))
    # exactly the links that were changed: one typed just now is not known by its new title
    assert said["kept"] and said["text"] == "see [[Sales]] and [[orders#Set up]]"
    assert text(s, written) == said["text"]
    more = f"{said['text']} more"
    said = ok(s.dispatch("docs.save", doc=written, text=more, base=said["edit"], writer="w",
                         number=3))  # fmt: skip
    assert "text" not in said and text(s, written) == more
    assert links(s, written) == [show(s, "Sales")["id"]]


def test_a_text_that_was_opened_and_not_written_yet_goes_on_too(s):
    new(s, "Orders")
    a = new(s, "A", "see [[Orders]]")
    rename(s, "Orders", "Sales")
    rename(s, "Sales", "Income")
    said = ok(s.dispatch("docs.draft", id=a, text="see [[Orders]]!", base=1, writer="w", number=1))
    assert said["text"] == "see [[Income]]!"  # each rename since then


def test_another_change_since_then_is_no_rename(s, written):
    base = show(s, written)["edit"]
    rename(s, "Orders", "Sales")
    ok(s.dispatch("docs.save", doc=written, text="someone else's"))
    said = s.dispatch("docs.draft", id=written, text="mine", base=base, writer="w", number=2)
    refused(said, "DRAFT_STALE")
    assert text(s, written) == "someone else's"


def test_show_says_that_only_names_changed_since_an_edit(s, written):
    edit = show(s, written)["edit"]
    assert show(s, written, unless_edit=edit)["renamed"] is False
    rename(s, "Orders", "Sales")
    now = show(s, written, unless_edit=edit)
    assert now["renamed"] is True and now["text"] == "see [[Sales]] an"
    ok(s.dispatch("docs.save", doc=written, text="other"))
    assert show(s, written, unless_edit=edit)["renamed"] is False
    assert show(s, written)["renamed"] is False


def test_a_text_written_between_two_steps_of_a_rename_is_not_lost(s, monkeypatch):
    new(s, "Orders")
    a = new(s, "A", "see [[Orders]]")

    def writes() -> None:
        ok(s.dispatch("docs.save", doc=a, text="see [[Orders]] and more"))

    with monkeypatch.context() as patched:
        act_before(patched, Rename, "run", writes)
        rename(s, "Orders", "Sales")
    assert text(s, a) == "see [[Sales]] and more"


# -- stopped halfway --------------------------------------------------------------------------


def later(monkeypatch, **by: float) -> None:
    now = clock.now
    monkeypatch.setattr(clock, "now", lambda: now() + timedelta(**by))


def test_one_that_is_stopped_goes_on_with_the_doctor(s, monkeypatch):
    orders = new(s, "Orders")
    ids = [new(s, f"Text {i}", "see [[Orders]]") for i in range(30)]
    real, done = DocsCatalog.add_version, []

    def counted(*args: Any, **kwargs: Any) -> None:
        real(*args, **kwargs)
        done.append(1)
        time.sleep(0.01)  # so that a press comes between two

    with monkeypatch.context() as patched:
        patched.setattr(DocsCatalog, "add_version", counted)
        with ctrl_c(lambda: len(done) >= 5):
            s.dispatch("docs.rename", doc="Orders", to="Sales")
    assert show(s, orders)["title"] == "Sales"
    texts = [text(s, id_) for id_ in ids]
    left = texts.count("see [[Orders]]")
    assert 0 < left < 30 and texts.count("see [[Sales]]") == 30 - left
    assert all(links(s, id_) == [orders] for id_ in ids)  # by the title it had
    (one,) = s.dispatch("docs.doctor").report["findings"]
    assert one["code"] == "DOCUMENT_RENAME_UNFINISHED"
    assert f"{left} document" in one["what"] and one["fix"] == "toft docs doctor --repair"
    ok(s.dispatch("docs.doctor", repair=True))
    assert {text(s, id_) for id_ in ids} == {"see [[Sales]]"}
    assert all(links(s, id_) == [orders] for id_ in ids)
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


def test_one_whose_process_was_killed_is_found_a_minute_later(s, monkeypatch):
    new(s, "Orders")
    a = new(s, "A", "see [[Orders]]")
    with monkeypatch.context() as patched:
        act_before(patched, DocsCatalog, "add_version", stop)
        s.dispatch("docs.rename", doc="Orders", to="Sales")
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute("UPDATE renamings SET stopped = 0")  # which a killed one could not say
        con.commit()
    assert ok(s.dispatch("docs.doctor"))["found"] == 0  # another process may be at it
    with monkeypatch.context() as patched:
        later(patched, minutes=5)
        assert s.dispatch("docs.doctor").report["found"] == 1
        ok(s.dispatch("docs.doctor", repair=True))
    assert text(s, a) == "see [[Sales]]"


def test_the_next_rename_of_it_goes_on_first(s, monkeypatch):
    new(s, "Orders")
    ids = [new(s, f"Text {i}", "see [[Orders]]") for i in range(2)]
    with monkeypatch.context() as patched:
        act_before(patched, DocsCatalog, "add_version", stop)
        s.dispatch("docs.rename", doc="Orders", to="Sales")
    rename(s, "Sales", "Income")
    assert {text(s, id_) for id_ in ids} == {"see [[Income]]"}


def stop() -> None:
    raise RuntimeError("stopped here")


def test_one_that_never_got_its_title_changes_no_text_later(s, monkeypatch):
    new(s, "Orders")
    a = new(s, "A", "see [[Orders]]")
    with monkeypatch.context() as patched:
        act_before(patched, Rename, "run", interrupt)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("docs.rename", doc="Orders", to="Sales")
    with monkeypatch.context() as patched:
        later(patched, minutes=5)
        ok(s.dispatch("docs.doctor", repair=True))
        assert ok(s.dispatch("docs.doctor"))["found"] == 0
    assert text(s, a) == "see [[Orders]]" and show(s, "Orders")["title"] == "Orders"


def interrupt() -> None:
    raise KeyboardInterrupt


def test_a_text_that_cant_be_changed_is_told_and_the_others_are(s, monkeypatch):
    new(s, "Orders")
    ids = [new(s, f"Text {i}", "see [[Orders]]") for i in range(3)]
    with monkeypatch.context() as patched:
        act_before(patched, DocsCatalog, "add_version", locked)
        said = s.dispatch("docs.rename", doc="Orders", to="Sales")
    assert said.ok and [w.code for w in said.warnings] == ["DOCUMENT_RENAME_UNFINISHED"]
    assert "toft docs doctor --repair" in said.warnings[0].hint
    assert sorted(text(s, id_) for id_ in ids) == [
        "see [[Orders]]", "see [[Sales]]", "see [[Sales]]",
    ]  # fmt: skip
    ok(s.dispatch("docs.doctor", repair=True))
    assert {text(s, id_) for id_ in ids} == {"see [[Sales]]"}


def locked() -> None:
    raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "another process writes", "Again.")


def test_what_a_rename_leaves_to_do_goes_with_its_document(s, monkeypatch):
    new(s, "Orders")
    a = new(s, "A", "see [[Orders]]")
    with monkeypatch.context() as patched:
        act_before(patched, DocsCatalog, "add_version", locked)
        s.dispatch("docs.rename", doc="Orders", to="Sales")
    assert s.dispatch("docs.doctor").report["found"] == 1
    ok(s.dispatch("docs.delete", doc=a))
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


def test_the_notes_of_a_rename_are_not_kept_for_ever(s, monkeypatch):
    new(s, "Orders")
    new(s, "A", "see [[Orders]]")
    rename(s, "Orders", "Sales")
    assert len(rows("SELECT * FROM renamings")) == 1
    with monkeypatch.context() as patched:
        later(patched, days=2)
        rename(s, "Sales", "Income")
        assert len(rows("SELECT * FROM renamings")) == 1


def test_run_history_holds_neither_title(s):
    new(s, "zebra-crossing")
    new(s, "A", "see [[zebra-crossing]]")
    rename(s, "zebra-crossing", "giraffe-neck")
    with closing(sqlite3.connect(catalog_file(module="runs"))) as con:
        kept = str(con.execute("SELECT * FROM runs").fetchall())
    assert "zebra" not in kept and "giraffe" not in kept


def test_a_personal_document_is_renamed_in_personals_texts_only(s, personal):
    new(personal, "Orders")
    mine = new(personal, "Mine", "see [[Orders]] and [[personal:Orders]]")
    ours = new(s, "Ours", "see [[personal:Orders]]")
    assert changed(rename(personal, "Orders", "Sales")) == {"Mine": 2}
    assert text(personal, mine) == "see [[Sales]] and [[personal:Sales]]"
    assert text(s, ours) == "see [[personal:Orders]]"
    refused(s.dispatch("docs.rename", doc="personal:Sales", to="X"), "PERSONAL_READ_ONLY")
