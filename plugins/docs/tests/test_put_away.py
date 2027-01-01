"""The trash and the archive: a deleted document comes back whole within 30 days, an archived one
is only out of sight, and what the artifacts module does to either leaves it whole."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

import toft_docs.trash
from toft.contracts import ExecutionResult, Status
from toft.core.ages import time_of
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.handler import HandlerContext
from toft.testing import act_before
from toft_docs.catalog import DocsCatalog

from .conftest import TEXT, catalog_file, new, ok, refused, rows, show, titles


@pytest.fixture
def clock(monkeypatch):
    """The docs module's clock, which a test moves: `clock(days=31)`."""
    at = [datetime(2026, 3, 1, 12, tzinfo=UTC)]
    monkeypatch.setattr("toft_docs.clock.now", lambda: at[0])

    def move(**by) -> None:
        at[0] += timedelta(**by)

    return move


def locked() -> HandlerError:
    return HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "another process writes", "Again.")


def raising(error: Callable[[], BaseException]) -> Callable[[], None]:
    def act() -> None:
        raise error()

    return act


def attempt(call: Callable[[], ExecutionResult]) -> ExecutionResult | None:
    try:
        return call()
    except KeyboardInterrupt:
        return None


def status(s, id_):
    return ok(s.dispatch("artifacts.get", id=id_))["status"]


# -- the trash --------------------------------------------------------------------------------


def test_a_deleted_document_comes_back_with_its_text_versions_and_draft(s):
    id_ = new(s, tags=["oracle"])
    ok(s.dispatch("docs.save", doc=id_, text="second", name="kept"))
    ok(s.dispatch("docs.draft", id=id_, text="typed", base=2))
    result = s.dispatch("docs.delete", doc="extract by scn")
    assert result.artifacts == (id_,) and ok(result)["restore_by"]
    assert titles(s.dispatch("docs.list")) == [] and status(s, id_) == "archived"
    assert titles(s.dispatch("docs.list", status="archived")) == []  # it is in the trash instead
    assert titles(s.dispatch("docs.list", status="all")) == []
    (gone,) = ok(s.dispatch("docs.list", status="trashed"))["documents"]
    assert (gone["title"], gone["status"]) == ("Extract by SCN", "trashed") and gone["restore_by"]
    assert show(s, id_)["text"] == "typed"  # by its id it can still be read
    back = ok(s.dispatch("docs.restore", doc="Extract by SCN"))
    assert (back["id"], back["version"], back["draft"]) == (id_, 2, True)
    shown = show(s, id_)
    assert (shown["text"], shown["tags"], shown["restore_by"]) == ("typed", ["oracle"], None)
    assert [v["name"] for v in ok(s.dispatch("docs.versions", doc=id_))["versions"]] == [
        "kept", None,
    ]  # fmt: skip
    assert status(s, id_) == "active" and titles(s.dispatch("docs.list")) == ["Extract by SCN"]


def test_a_document_in_the_trash_is_not_written_and_says_how_to_bring_it_back(s):
    id_ = new(s)
    ok(s.dispatch("docs.delete", doc=id_))
    for operation, params in (
        ("docs.save", {"text": "x"}),
        ("docs.rename", {"to": "Y"}),
        ("docs.set_kind", {"kind": "idea"}),
        ("docs.archive", {}),
        ("docs.delete", {}),
    ):
        for doc in (id_, "Extract by SCN"):
            e = refused(s.dispatch(operation, doc=doc, **params), "DOCUMENT_TRASHED")
            assert f"toft docs restore {id_}" in e.hint
    refused(s.dispatch("docs.draft", id=id_, text="x", base=1), "DOCUMENT_TRASHED")
    refused(s.dispatch("docs.show", doc="Extract by SCN"), "DOCUMENT_TRASHED")


def test_a_document_can_be_restored_for_thirty_days_and_no_longer(s, clock):
    id_ = new(s)
    ok(s.dispatch("docs.delete", doc=id_))
    clock(days=30)  # to the second: 30 times 24 hours, whatever the clocks here did
    ok(s.dispatch("docs.restore", doc=id_))
    ok(s.dispatch("docs.delete", doc=id_))
    clock(days=30, seconds=1)
    e = refused(s.dispatch("docs.restore", doc=id_), "RESTORE_TOO_LATE")
    assert f"toft docs show {id_}" in e.hint
    assert show(s, id_)["text"] == TEXT


def test_the_time_in_the_trash_is_kept_in_utc(s, clock):
    doc = new(s)
    ok(s.dispatch("docs.delete", doc=doc))
    ((at,),) = rows("SELECT trashed_at FROM documents")
    assert at.endswith("+00:00") and time_of(at) == "2026-03-01T12:00:00.000+00:00"
    assert show(s, doc)["deleted_at"] == at


def test_restoring_a_document_whose_title_was_taken_needs_another(s):
    old, _ = new(s, "Plan", "old"), ok(s.dispatch("docs.delete", doc="Plan"))
    other = new(s, "plan", "new")
    e = refused(s.dispatch("docs.restore", doc=old), "DOCUMENT_EXISTS")
    assert other in e.hint and "--as" in e.hint
    assert show(s, old)["status"] == "trashed"  # as it was
    refused(s.dispatch("docs.restore", doc=old, as_="PLAN"), "DOCUMENT_EXISTS")
    taken = new(s, "Taken")
    e = refused(s.dispatch("docs.restore", doc=old, as_="taken"), "DOCUMENT_EXISTS")
    assert taken in e.hint
    assert show(s, old)["title"] == "Plan"  # it never had the other
    assert rows("SELECT * FROM former_names", module="artifacts") == []
    assert ok(s.dispatch("docs.restore", doc=old, as_="Old plan"))["title"] == "Old plan"
    assert sorted(titles(s.dispatch("docs.list"))) == ["Old plan", "Taken", "plan"]


def test_one_title_twice_in_the_trash_is_told_apart_by_id(s):
    ids = []
    for text in ("one", "two"):
        ids.append(new(s, "Plan", text))
        ok(s.dispatch("docs.delete", doc="Plan"))
    e = refused(s.dispatch("docs.restore", doc="plan"), "DOCUMENT_AMBIGUOUS")
    assert all(id_ in e.hint for id_ in ids)
    ok(s.dispatch("docs.restore", doc=ids[0]))
    assert show(s, "plan")["text"] == "one"


def test_restoring_what_was_not_deleted_is_refused(s):
    id_ = new(s)
    refused(s.dispatch("docs.restore", doc=id_), "DOCUMENT_NOT_TRASHED")
    refused(s.dispatch("docs.restore", doc="Extract by SCN"), "DOCUMENT_NOT_TRASHED")
    refused(s.dispatch("docs.restore", doc="Nothing"), "DOCUMENT_NOT_FOUND")


def test_an_archived_document_that_was_deleted_comes_back_archived(s):
    id_ = new(s)
    ok(s.dispatch("docs.archive", doc=id_))
    ok(s.dispatch("docs.delete", doc=id_))
    assert ok(s.dispatch("docs.restore", doc=id_))["status"] == "archived"
    assert titles(s.dispatch("docs.list", status="archived")) == ["Extract by SCN"]


def test_gc_deletes_for_good_only_what_is_past_restoring(s, clock):
    old, keep = new(s, "Old"), new(s, "Keep")
    linked = new(s, "Linked")
    ok(s.dispatch("artifacts.link", source=linked, type="mentions", target=old))
    ok(s.dispatch("docs.delete", doc=old))
    clock(days=20)
    ok(s.dispatch("docs.delete", doc=keep))
    clock(days=11)
    done = {"deleted": 1, "files": 0, "size": "0 B"}
    said = ok(s.dispatch("docs.gc", dry_run=True))
    (one,) = said["documents"]
    assert (one["id"], one["title"]) == (old, "Old") and one["deleted_at"]
    assert said == {**done, "dry_run": True, "documents": [one], "library": []}
    assert show(s, old)["title"] == "Old"
    assert ok(s.dispatch("docs.gc")) == {**done, "dry_run": False}
    refused(s.dispatch("docs.show", doc=old), "DOCUMENT_NOT_FOUND")
    assert rows("SELECT count(*) FROM versions WHERE document_id = ?", old) == [(0,)]
    assert show(s, keep)["status"] == "trashed"
    assert ok(s.dispatch("docs.gc"))["deleted"] == 0


def test_gc_leaves_a_document_that_is_just_being_restored(s, clock, monkeypatch):
    """A restore that began in the last moment it could is not overtaken by a gc in the first."""
    id_ = new(s)
    ok(s.dispatch("docs.delete", doc=id_))
    clock(days=30, milliseconds=-20)
    real = toft_docs.trash.activate

    def slowly(*args):
        real(*args)
        clock(milliseconds=40)
        assert ok(s.dispatch("docs.gc"))["deleted"] == 0

    monkeypatch.setattr(toft_docs.trash, "activate", slowly)
    ok(s.dispatch("docs.restore", doc=id_))
    assert (show(s, id_)["text"], show(s, id_)["status"]) == (TEXT, "active")


def test_gc_leaves_a_document_that_came_back_since_it_looked(s, clock, monkeypatch):
    ids = [new(s, f"Doc {n}") for n in range(2)]
    for id_ in ids:
        ok(s.dispatch("docs.delete", doc=id_))
    clock(days=31)
    real = HandlerContext.dispatch

    def dispatch(self, operation, **params):
        done = real(self, operation, **params)
        if operation == "artifacts.remove":  # the first is going: meanwhile the other is back
            with DocsCatalog.for_tenant(s.context) as catalog:
                catalog.set_trashed(next(i for i in ids if i != params["id"]), None)
        return done

    monkeypatch.setattr(HandlerContext, "dispatch", dispatch)
    assert ok(s.dispatch("docs.gc"))["deleted"] == 1
    assert len(rows("SELECT id FROM documents")) == 1
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


def test_search_finds_no_document_in_the_trash(s):
    for title in ("Active walnut", "Archived walnut", "Deleted walnut"):
        new(s, title)
    ok(s.dispatch("docs.archive", doc="Archived walnut"))
    ok(s.dispatch("docs.delete", doc="Deleted walnut"))

    def found() -> set[str]:
        return {r["name"] for r in ok(s.dispatch("artifacts.search", text="walnut"))["artifacts"]}

    assert found() == {"Active walnut", "Archived walnut"}
    ok(s.dispatch("docs.restore", doc="Deleted walnut"))
    assert "Deleted walnut" in found()


def words_left(*words: str) -> set[str]:
    """Which of `words` some file of the docs catalog holds: the search index keeps the start of a
    word once for those that share it, so each is looked for by its end too."""
    files = [p.read_bytes().lower() for p in catalog_file().parent.glob("docs.sqlite*")]
    ends = {word: (word.encode(), word[2:].encode()) for word in words}
    return {word for word, parts in ends.items() for data in files if any(p in data for p in parts)}


WORDS = ("zebrafish", "quixotic", "plutonium")


def two_past_restoring(s, clock) -> None:
    for title, text in (("First", "zebrafish"), ("Second", "quixotic")):
        id_ = new(s, title, f"{text} " * 50)
        ok(s.dispatch("docs.save", doc=id_, text=f"plutonium of {title}"))
        ok(s.dispatch("docs.delete", doc=id_))
    clock(days=31)
    assert words_left(*WORDS) == set(WORDS)


def test_gc_leaves_no_word_of_what_it_deletes(s, clock):
    keep = new(s, "Keep", "something else")
    two_past_restoring(s, clock)
    with DocsCatalog(catalog_file()) as open_elsewhere:  # a console: the log beside stays too
        open_elsewhere.ids()
        assert ok(s.dispatch("docs.gc"))["deleted"] == 2
        assert words_left(*WORDS) == set()
    assert show(s, keep)["text"] == "something else"


@pytest.mark.parametrize("cut", [KeyboardInterrupt, locked])
def test_a_gc_cut_off_as_it_clears_the_words_deletes_nothing_halfway(s, clock, monkeypatch, cut):
    two_past_restoring(s, clock)
    with monkeypatch.context() as patched:
        act_before(patched, DocsCatalog, "forget_words", raising(cut))
        result = attempt(lambda: s.dispatch("docs.gc"))
        assert not (result and result.ok)
    gone = len(rows("SELECT id FROM documents")) == 0
    assert not gone and words_left(*WORDS) == set(WORDS)
    assert ok(s.dispatch("docs.gc"))["deleted"] == 2
    assert words_left(*WORDS) == set()


def test_each_gc_clears_the_words_that_an_earlier_one_left(s, clock, monkeypatch):
    two_past_restoring(s, clock)
    with monkeypatch.context() as patched:
        patched.setattr(DocsCatalog, "forget_words", lambda self: None)
        ok(s.dispatch("docs.gc"))
        assert words_left(*WORDS)
    assert ok(s.dispatch("docs.gc", dry_run=True))["deleted"] == 0
    assert words_left(*WORDS)
    assert ok(s.dispatch("docs.gc"))["deleted"] == 0
    assert words_left(*WORDS) == set()


def test_a_gc_that_fails_says_how_many_it_deleted(s, clock, monkeypatch):
    two_past_restoring(s, clock)
    monkeypatch.setattr("toft_docs.trash.AT_ONCE", 1)
    with monkeypatch.context() as patched:
        act_before(
            patched, DocsCatalog, "forget_words",
            lambda: act_before(patched, DocsCatalog, "forget_words", raising(locked)),
        )  # fmt: skip
        result = s.dispatch("docs.gc")
    assert result.status is Status.PARTIAL and result.report["deleted"] == 1
    (error,) = result.errors
    assert error.code == "CATALOG_BUSY" and "toft docs gc" in error.hint
    assert len(rows("SELECT id FROM documents")) == 1
    assert ok(s.dispatch("docs.gc"))["deleted"] == 1
    assert words_left(*WORDS) == set()


def test_gc_with_a_damaged_index_deletes_and_says_that_words_may_be_left(s, clock):
    two_past_restoring(s, clock)
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute("DELETE FROM documents_words_data")
        con.commit()
    result = s.dispatch("docs.gc")
    assert result.report["deleted"] == 2
    (warning,) = result.warnings
    assert warning.code == "SEARCH_INDEX_STALE" and "deleted" in warning.message
    assert "docs doctor --repair" in warning.hint
    assert s.dispatch("docs.doctor", repair=True).ok
    assert words_left(*WORDS) == set()


def test_gc_on_a_level_with_no_document_makes_nothing(s):
    assert ok(s.dispatch("docs.gc"))["deleted"] == 0
    assert ok(s.dispatch("docs.list"))["documents"] == []


# -- the archive ------------------------------------------------------------------------------


def test_archiving_hides_a_document_and_can_be_undone(s):
    id_ = new(s, kind="idea")
    ok(s.dispatch("docs.set_fields", doc=id_, fields={"stage": "building"}))
    assert ok(s.dispatch("docs.archive", doc="Extract by SCN"))["status"] == "archived"
    assert ok(s.dispatch("docs.archive", doc=id_))["status"] == "archived"  # again: nothing new
    assert titles(s.dispatch("docs.list")) == []
    assert titles(s.dispatch("docs.list", status="archived")) == ["Extract by SCN"]
    assert show(s, "extract by scn")["status"] == "archived"  # its title still finds it
    ok(s.dispatch("docs.save", doc=id_, text="it can still be written"))
    ok(s.dispatch("docs.unarchive", doc=id_))
    assert titles(s.dispatch("docs.list")) == ["Extract by SCN"]
    assert show(s, id_)["fields"] == {"stage": "building"}  # the stage it had
    refused(s.dispatch("docs.unarchive", doc=id_), "DOCUMENT_NOT_ARCHIVED")


def test_a_title_names_the_active_document_before_an_archived_one(s):
    old = new(s, "Plan", "old")
    ok(s.dispatch("docs.archive", doc=old))
    now = new(s, "Plan", "new")
    assert show(s, "plan")["id"] == now
    e = refused(s.dispatch("docs.unarchive", doc=old), "DOCUMENT_EXISTS")
    assert now in e.hint and f"toft docs rename {old}" in e.hint
    ok(s.dispatch("docs.archive", doc=now))
    e = refused(s.dispatch("docs.show", doc="Plan"), "DOCUMENT_AMBIGUOUS")
    assert old in e.hint and now in e.hint


def test_a_rename_never_replaces_a_title_someone_else_just_gave(s, monkeypatch):
    """Two at once, of the document "Plan": the second finds that it has no such title now."""
    id_ = new(s, "Plan")
    real, theirs = HandlerContext.dispatch, "Theirs, walnut"

    def dispatch(self, operation, **params):
        if operation == "artifacts.rename" and params["name"] == "Mine":
            with ThreadPoolExecutor(1) as other:  # a call of its own, as another program's
                ok(other.submit(s.dispatch, "docs.rename", doc=id_, to=theirs).result())
        return real(self, operation, **params)

    monkeypatch.setattr(HandlerContext, "dispatch", dispatch)
    e = refused(s.dispatch("docs.rename", doc="Plan", to="Mine"), "DOCUMENT_RENAMED")
    assert id_ in e.hint and "walnut" not in f"{e.message} {e.hint}"
    assert show(s, id_)["title"] == theirs
    assert "walnut" not in str(
        [rows(f"SELECT * FROM {t}", module="runs") for t in ("runs", "logs")]
    )


# -- what the artifacts module's operations do to one -----------------------------------------


def test_a_trashed_document_whose_artifact_is_active_is_still_in_the_trash(s):
    id_ = new(s)
    ok(s.dispatch("docs.delete", doc=id_))
    refused(s.dispatch("artifacts.set_status", id=id_, status="active"), "ARTIFACT_TRASHED")
    with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con, con:
        con.execute("UPDATE artifacts SET status = 'active', archived_because = NULL")  # before
    assert ok(s.dispatch("artifacts.whereabouts", id=id_))["state"] == "trash"
    assert titles(s.dispatch("docs.list")) == []
    assert titles(s.dispatch("docs.list", status="trashed")) == ["Extract by SCN"]
    refused(s.dispatch("docs.save", doc=id_, text="x"), "DOCUMENT_TRASHED")
    other = new(s)  # its title is free, as it is deleted
    assert show(s, "Extract by SCN")["id"] == other
    assert show(s, id_)["status"] == "trashed"


def test_a_link_to_a_document_in_the_trash_stays_and_is_whole_again(s):
    source, id_ = new(s, "Source"), new(s, "Target")
    ok(s.dispatch("artifacts.link", source=source, type="mentions", target=id_))

    def ends() -> list[tuple[str, str]]:
        links = ok(s.dispatch("artifacts.related", id=source))["links"]
        return [(link["name"], link["status"]) for link in links]

    ok(s.dispatch("docs.delete", doc=id_))
    assert ends() == [("Target", "archived")] and ok(s.dispatch("artifacts.doctor"))["found"] == 0
    ok(s.dispatch("docs.restore", doc=id_, as_="Target again"))
    assert ends() == [("Target again", "active")]


def test_the_owner_only_artifact_operations_leave_a_document_alone(s):
    id_ = new(s)
    refused(s.dispatch("artifacts.rename", id=id_, name="Other"), "NOT_OWNER")
    refused(s.dispatch("artifacts.remove", id=id_), "NOT_OWNER")
    refused(s.dispatch("artifacts.update", id=id_, kind="idea"), "NOT_OWNER")
    assert show(s, id_)["title"] == "Extract by SCN"


def test_a_superseded_document_is_hidden_and_can_come_back(s):
    old, better = new(s, "Old way"), new(s, "Better way")
    ok(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=better))
    assert titles(s.dispatch("docs.list")) == ["Better way"]
    assert titles(s.dispatch("docs.list", status="superseded")) == ["Old way"]
    ok(s.dispatch("docs.delete", doc=old))
    assert ok(s.dispatch("docs.restore", doc=old))["status"] == "superseded"
    ok(s.dispatch("docs.unarchive", doc=old))
    assert sorted(titles(s.dispatch("docs.list"))) == ["Better way", "Old way"]
