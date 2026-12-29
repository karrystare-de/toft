"""Renaming a document: the texts that name it say its new title, each as a new version, and keep
their links; one that stops halfway goes on; and a text that was being written meanwhile has the
new title too (ticket 52, criterion 7)."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts.owners import Rename
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import LONGEST, target_of
from toft.core.params import describe
from toft.session import operations
from toft.testing import act_before, ctrl_c
from toft_docs import clock, writing
from toft_docs.catalog import LIBRARY_IN, DocsCatalog

from .conftest import catalog_file, index_before, new, ok, refused, rows, show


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


def test_a_new_title_that_texts_link_to_already_is_told(s):
    """Those links are the renamed document's then, and no rename tells them apart again."""
    ok(s.dispatch("storage.create", scope="sales", kind="project"))
    a = new(s, "A", "the project [[sales]], the document [[Orders]]")
    b = new(s, "B", "to be written: [[Sales]]")
    new(s, "C", "[[scope:sales]] [[Sales 2]] `[[sales]]`")
    orders = new(s, "Orders")
    for dry_run in (True, False):
        done = s.dispatch("docs.rename", doc="Orders", to="Sales", dry_run=dry_run)
        assert done.ok and changed(done.report) == {"A": 1}
        assert [w.code for w in done.warnings] == ["TITLE_LINKED_ALREADY"]
        assert "2 document(s)" in done.warnings[0].message and "scope:" in done.warnings[0].hint
    assert links(s, a) == links(s, b) == [orders]
    assert changed(rename(s, "Sales", "Orders")) == {"A": 2, "B": 1}  # as it was told


def test_a_title_the_document_had_is_its_own(s):
    new(s, "Orders")
    gone = new(s, "A", "see [[Orders]]")
    ok(s.dispatch("docs.delete", doc=gone))
    rename(s, "Orders", "Sales")
    ok(s.dispatch("docs.restore", doc=gone))
    rename(s, "Sales", "Orders")  # and says nothing of A, which means it all the time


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
    assert said["renamed"] is True
    assert text(s, written) == said["text"]
    more = f"{said['text']} more"
    said = ok(s.dispatch("docs.save", doc=written, text=more, base=said["edit"], writer="w",
                         number=3))  # fmt: skip
    assert "text" not in said and text(s, written) == more
    assert links(s, written) == [show(s, "Sales")["id"]]


def test_a_page_that_waited_for_no_answer_is_still_the_writer_after_a_rename(s, written):
    ok(s.dispatch("docs.draft", id=written, text="see [[Orders]] and", base=1, writer="w",
                  number=2))  # fmt: skip
    rename(s, "Orders", "Sales")
    said = ok(s.dispatch("docs.draft", id=written, text="see [[Orders]] and so", base=1,
                         writer="w", number=3))  # fmt: skip
    assert said["kept"] and text(s, written) == "see [[Sales]] and so"
    late = s.dispatch("docs.draft", id=written, text="see", base=1, writer="w", number=2)
    assert late.report["kept"] is False and text(s, written) == "see [[Sales]] and so"


def test_a_link_that_would_name_another_document_stays_as_it_is(s):
    orders, other = new(s, "Orders"), new(s, "Plan#Set up")
    a, b = new(s, "A", "see [[Orders#Set up]]"), new(s, "B", "[[Orders]], [[Orders#Set up]]")
    for dry_run in (True, False):
        assert changed(rename(s, "Orders", "Plan", dry_run=dry_run)) == {"B": 1}
    assert text(s, a) == "see [[Orders#Set up]]" and text(s, b) == "[[Plan]], [[Orders#Set up]]"
    assert links(s, a) == links(s, b) == [orders] and other != orders
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


def test_a_link_that_would_get_too_long_to_be_one_stays_as_it_is(s):
    orders = new(s, "Orders")
    long = f"see [[Orders#{'h' * (LONGEST - 20)}]]"
    a, b = new(s, "A", long), new(s, "B", f"{long} and [[Orders]]")
    assert changed(rename(s, "Orders", "S" * 100)) == {"B": 1}
    assert text(s, a) == long and text(s, b) == f"{long} and [[{'S' * 100}]]"
    assert links(s, a) == links(s, b) == [orders]
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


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


def test_a_repaired_rename_links_the_text_to_the_renamed_one_again(s, monkeypatch):
    """Until then its old title is the scope's of that name, as an active one goes before one that
    had it."""
    orders, a = new(s, "Orders"), new(s, "A", "see [[Orders]]")
    ok(s.dispatch("storage.create", scope="orders", kind="project"))
    with monkeypatch.context() as patched:
        act_before(patched, DocsCatalog, "add_version", locked)
        s.dispatch("docs.rename", doc="Orders", to="Sales")
    assert text(s, a) == "see [[Orders]]" and links(s, a) not in ([], [orders])
    ok(s.dispatch("docs.doctor", repair=True))
    assert text(s, a) == "see [[Sales]]" and links(s, a) == [orders]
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
    for dry_run in (True, False):
        done = rename(s, "Sales", "Income", dry_run=dry_run)
        assert changed(done) == {"Text 0": 1, "Text 1": 1}
    assert {text(s, id_) for id_ in ids} == {"see [[Income]]"}


def stop() -> None:
    raise RuntimeError("stopped here")


def halfway(s, monkeypatch, doc: str, to: str) -> None:
    """Rename a document in a process that is killed before the first text says the new title."""
    with monkeypatch.context() as patched:
        act_before(patched, DocsCatalog, "add_version", stop)
        s.dispatch("docs.rename", doc=doc, to=to)
    with closing(sqlite3.connect(catalog_file())) as con:
        assert con.execute("UPDATE renamings SET stopped = 0 WHERE edit IS NULL").rowcount
        con.commit()


def before_the_library() -> None:
    """Make the docs catalog one of the toft before the library: it has no files, and keeps what a
    text shows as if the text named it."""
    as_named = "substr({0}, 4, length({0}) - 5)"
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute(
            f"UPDATE OR IGNORE mentions SET target = {as_named.format('target')} "
            "WHERE target LIKE '![[%'"
        )
        con.execute("DELETE FROM mentions WHERE target LIKE '![[%'")
        for change, targets in con.execute("SELECT change, targets FROM renamings").fetchall():
            old = {target_of(was): target_of(now) for was, now in json.loads(targets).items()}
            con.execute(
                "UPDATE renamings SET targets = ? WHERE change = ?", (json.dumps(old), change)
            )
        con.execute("DROP TABLE library_files")
        con.execute("DROP TABLE starts")
        index_before(con)
        con.execute(f"PRAGMA user_version = {LIBRARY_IN - 1}")
        con.commit()


def repaired(s, monkeypatch) -> None:
    with monkeypatch.context() as patched:
        later(patched, minutes=5)
        ok(s.dispatch("docs.doctor", repair=True))
        assert ok(s.dispatch("docs.doctor"))["found"] == 0


def put_away(s, operation: str, title: str = "B", **params: Any) -> str:
    id_ = new(s, title, **params)
    ok(s.dispatch(operation, doc=id_))
    return id_


# who can have the title B when the document that had it is C: made ready before, then given it
TAKERS: dict[str, tuple[Callable[..., Any], Callable[..., Any]]] = {
    "renamed": (lambda s: new(s, "X"), lambda s, x, folder: rename(s, x, "B")),
    "new": (lambda s: None, lambda s, x, folder: new(s, "B")),
    "added": (lambda s: None, lambda s, x, folder: added(s, folder)),
    "restored": (lambda s: put_away(s, "docs.delete"),
                 lambda s, x, folder: ok(s.dispatch("docs.restore", doc=x))),
    "restored as": (lambda s: put_away(s, "docs.delete", "X"),
                    lambda s, x, folder: ok(s.dispatch("docs.restore", doc=x, as_="B"))),
    "listed again": (lambda s: put_away(s, "docs.archive"),
                     lambda s, x, folder: ok(s.dispatch("docs.unarchive", doc=x))),
    "given a stage": (lambda s: put_away(s, "docs.archive", kind="idea"),
                      lambda s, x, folder: ok(s.dispatch("docs.set_fields", doc=x,
                                                         fields={"stage": "building"}))),
}  # fmt: skip


def added(s, folder: Path) -> None:
    (folder / "B.md").write_text("text", encoding="utf-8")
    ok(s.dispatch("docs.add", file=folder / "B.md"))


@pytest.mark.parametrize("how", TAKERS)
def test_a_title_goes_to_another_once_no_text_says_it_for_the_one_that_had_it(
    s, monkeypatch, tmp_path, how
):
    ready, take = TAKERS[how]
    other = ready(s)
    y = new(s, "B")
    a = new(s, "A", "it is [[B]], [[document:b#Set up]]")
    assert links(s, a) == [y]
    halfway(s, monkeypatch, y, "C")
    take(s, other, tmp_path)
    assert text(s, a) == "it is [[C]], [[document:C#Set up]]" and links(s, a) == [y]
    ok(s.dispatch("docs.save", doc=a, text="now the other: [[B]]"))
    repaired(s, monkeypatch)
    assert text(s, a) == "now the other: [[B]]" and links(s, a) == [show(s, "B")["id"]]


@pytest.mark.parametrize("said", ["![[B]]", "[[B]] and ![[B#Set up]]", "[[B]]"])
def test_one_that_an_older_toft_left_halfway_changes_what_a_text_shows_too(s, monkeypatch, said):
    y = new(s, "B")
    a = new(s, "A", said)
    halfway(s, monkeypatch, y, "C")
    before_the_library()
    repaired(s, monkeypatch)
    assert text(s, a) == said.replace("[[B", "[[C") and links(s, a) == [y]


def test_two_names_of_one_text_stay_two(s, monkeypatch):
    x, y = new(s, "A"), new(s, "B")
    d = new(s, "D", "x is [[A]], y is [[B]]")
    halfway(s, monkeypatch, y, "C")
    for dry_run in (True, False):  # what it does of the one before is told too
        assert changed(rename(s, x, "B", dry_run=dry_run)) == {"D": 2}
    assert text(s, d) == "x is [[B]], y is [[C]]"
    repaired(s, monkeypatch)
    assert text(s, d) == "x is [[B]], y is [[C]]" and set(links(s, d)) == {x, y}


def test_a_name_that_is_another_modules_meanwhile_stays_its_where_it_was_written_since(
    s, monkeypatch
):
    """No other module finishes a rename before it gives a name to something."""
    y = new(s, "B")
    a, b, c = (new(s, title, "see [[B]]") for title in ("One", "Two", "Three"))
    halfway(s, monkeypatch, y, "C")
    ok(s.dispatch("docs.save", doc=c, text="see [[B]] and more"))
    ok(s.dispatch("storage.create", scope="b", kind="project"))
    ok(s.dispatch("docs.save", doc=b, text="now the project [[B]], and [[C]]"))
    (scope,) = [i for i in links(s, b) if i != y]
    repaired(s, monkeypatch)
    assert text(s, a) == "see [[C]]" and links(s, a) == [y]  # what it meant when it was renamed
    assert text(s, b) == "now the project [[B]], and [[C]]" and links(s, b) == sorted([scope, y])
    assert text(s, c) == "see [[B]] and more"  # who meant what when, nothing says


def test_a_title_waits_only_for_the_texts_that_say_it(s, monkeypatch):
    y = new(s, "B")
    a = new(s, "A", "see [[B]]")
    halfway(s, monkeypatch, y, "C")
    with monkeypatch.context() as patched:
        real = DocsCatalog.add_version

        def busy(self, id_: str, version: int, *args: Any, **kwargs: Any) -> None:
            if id_ == a:
                locked()
            real(self, id_, version, *args, **kwargs)

        patched.setattr(DocsCatalog, "add_version", busy)
        new(s, "Another")
        refused(s.dispatch("docs.new", title="b", text="mine"), "CATALOG_BUSY")
        refused(s.dispatch("docs.rename", doc="Another", to="B"), "CATALOG_BUSY")
    assert text(s, a) == "see [[B]]" and links(s, a) == [y]
    new(s, "B")
    assert text(s, a) == "see [[C]]" and links(s, a) == [y]


def test_a_longer_title_that_a_changed_link_would_name_is_left_alone(s, monkeypatch):
    y = new(s, "B")
    a = new(s, "A", "see [[B#notes]]")
    halfway(s, monkeypatch, y, "C")
    sharp = new(s, "C#notes")
    repaired(s, monkeypatch)
    assert text(s, a) == "see [[B#notes]]" and links(s, a) == [y] != [sharp]


def test_a_text_someone_writes_in_as_it_is_changed_is_looked_at_again(s, monkeypatch):
    y, x = new(s, "B"), new(s, "X")
    a = new(s, "A", "see [[B]]")
    real, once = writing.reworded, []

    def meanwhile(text: str, targets: Any) -> str:
        if not once:
            once.append(1)
            ok(s.dispatch("docs.save", doc=a, text="see [[B]] and [[X]]"))
        return real(text, targets)

    with monkeypatch.context() as patched:
        patched.setattr(writing, "reworded", meanwhile)
        assert changed(rename(s, y, "C")) == {"A": 1}
    assert text(s, a) == "see [[C]] and [[X]]" and set(links(s, a)) == {x, y}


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


@pytest.mark.parametrize("operation", ["docs.new", "docs.rename"])
@pytest.mark.parametrize("away, word", [("docs.archive", "archived"), ("docs.delete", "trash")])
def test_the_title_of_one_put_away_is_free_and_the_help_says_so(s, operation, away, word):
    ok(s.dispatch(away, doc=new(s, "Plan")))
    renames = operation == "docs.rename"
    given = {"doc": new(s, "Draft"), "to": "Plan"} if renames else {"title": "Plan"}
    ok(s.dispatch(operation, **given))
    info = next(o for o in operations() if o.name == operation)
    field = "to" if renames else "title"
    assert word in next(f.help for f in describe(info.params_cls) if f.name == field)


def test_the_help_says_first_that_it_writes_in_other_documents(cli, capsys):
    with pytest.raises(SystemExit):
        cli("docs", "rename", "--help")
    out = capsys.readouterr().out
    assert "other documents" in next(line for line in out.splitlines() if "another title" in line)
    assert "--dry-run" in out
