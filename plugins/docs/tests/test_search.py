"""`docs.search`: documents found by the words of their last version, the best first, narrowed by
what their artifacts say; the search index in step with every change of a document (ticket 52,
criteria 1 and 2)."""

from __future__ import annotations

import json
import sqlite3
import time
import unicodedata
from contextlib import closing
from typing import Any

import pytest

from toft.contracts import ExecutionResult
from toft.testing import damage_page, inline_session, tenant_command
from toft_docs.catalog import MIGRATIONS, WITHOUT_MARKS

from .conftest import MODULES, catalog_file, index_before, new, ok, refused, rows, runs, show


def found(s, text: str, **params: Any) -> list[str]:
    """The titles a search finds, the best first."""
    return [one["title"] for one in hits(s.dispatch("docs.search", text=text, **params))]


def hits(result: ExecutionResult) -> list[dict[str, Any]]:
    return ok(result)["documents"]


def test_a_search_gives_ranked_documents_with_the_words_marked(s):
    often = new(s, "Reload", "The reload of orders. Orders reload hourly.\n\nOrders again.",
                kind="runbook", tags=["oracle/scn", "q3"])  # fmt: skip
    new(s, "Design", "A long text about something else. " * 30 + "It names orders once.")
    new(s, "Stock", "Nothing of it.")
    first, second = hits(s.dispatch("docs.search", text="ORDERS"))
    assert (first["title"], second["title"]) == ("Reload", "Design")
    assert first | {"updated": None} == {
        "title": "Reload", "kind": "runbook", "stage": None, "status": "active",
        "tags": ["oracle/scn", "q3"], "updated": None, "level": "tenant", "id": often,
        "snippet": "The reload of **orders**. **Orders** reload hourly. **Orders** again.",
    }  # fmt: skip
    assert "names **orders** once" in second["snippet"] and len(second["snippet"]) < 200
    assert found(s, "orders hourly") == ["Reload"]  # every word
    assert found(s, "orders stock") == found(s, "zebra") == []
    assert found(s, "orders", limit=1) == ["Reload"]


def test_a_word_may_stand_in_the_title_when_another_is_in_the_text(s, personal):
    new(s, "Kafka topics", "Named by domain.\n\nRetention is seven days.", tags=["bus"])
    new(s, "Both here", "The retention of a Kafka topic.")
    new(s, "Kafka retention", "Kafka only.")
    new(s, "Kafka", "Nothing of it.")
    new(personal, "My Kafka", "A retention of my own.")
    said = {one["title"]: one["snippet"] for one in
            hits(s.dispatch("docs.search", text="retention kafka"))}  # fmt: skip
    assert next(iter(said)) == "Both here"  # that has all of them in its text
    assert set(said) == {"Both here", "Kafka topics", "Kafka retention", "personal:My Kafka"}
    assert said["Kafka topics"] == "Named by domain. **Retention** is seven days."
    # by any part of the title, as the list of documents has it, and by a start in the text
    assert set(found(s, "afka reten", part=True)) == {"Kafka topics", "personal:My Kafka"}
    # one that the list has by its title stands there alone
    beyond = found(s, "retention kafka", beyond_titles=True)
    assert set(beyond) == {"Both here", "Kafka topics", "personal:My Kafka"}
    assert found(s, "retention kafka", tags=["bus"]) == ["Kafka topics"]
    assert found(s, "retention kafka", level="personal") == ["personal:My Kafka"]
    assert found(s, "retention kafka", limit=1) == ["Both here"]
    # none of them in the text, or one nowhere
    assert found(s, "kafka topics zebra") == found(s, "topics zebra") == []
    ok(s.dispatch("docs.delete", doc="Kafka topics"))
    assert "Kafka topics" not in found(s, "retention kafka")


def test_of_those_the_one_with_the_most_words_in_its_text_comes_first(s):
    new(s, "Topics", "Kafka has a retention of seven days.")
    new(s, "Kafka retention", "Each topic has its own.")  # changed last, and has one of them
    assert found(s, "kafka retention topic", part=True) == ["Topics", "Kafka retention"]


def test_any_case_and_any_accent_finds_a_word_and_syntax_is_only_text(s):
    new(s, "Vi", "Đơn hàng của khách\n\nError ORA-01031 in a_b")
    for text in ("hang", "HÀNG", "ora-01031", "a_b", 'hang" OR "zebra', "NEAR(hang)"):
        assert found(s, text) == ([] if "OR" in text or "NEAR" in text else ["Vi"]), text


@pytest.mark.parametrize("typed", ["doi soat don hang", "hang DOI", "đối soát đơn hàng"])
def test_words_are_found_without_their_marks_in_any_order(s, typed):
    new(s, "As it is", "Bảng Đối soát đơn hàng tuần này")
    new(s, "Loose marks", unicodedata.normalize("NFD", "Bảng Đối soát đơn hàng tuần này"))
    new(s, "Other", "Đối soát kho")
    for part in (False, True):
        said = {one["title"]: one["snippet"] for one in
                hits(s.dispatch("docs.search", text=typed, part=part))}  # fmt: skip
        assert set(said) == {"As it is", "Loose marks"}
        assert said["As it is"] == said["Loose marks"]  # the text's own letters, marks and all
        assert "**Đối**" in said["As it is"] and "**hàng** tuần này" in said["As it is"]


@pytest.mark.parametrize("part", [False, True])
def test_what_has_the_marks_as_they_were_typed_comes_first(s, personal, part):
    new(s, "Often", "doi doi doi")
    new(s, "Hill", "đồi")
    new(s, "Loose", unicodedata.normalize("NFD", "một bản đối chiếu " + "dài " * 40))
    new(personal, "Mine", "đối tác")
    first = found(s, "đối", part=part)
    assert set(first[:2]) == {"Loose", "personal:Mine"} and set(first[2:]) == {"Often", "Hill"}
    assert set(found(s, "đối", part=part, limit=2)) == {"Loose", "personal:Mine"}
    assert found(s, "doi", part=part)[0] == "Often"  # no mark typed: the best first


@pytest.mark.parametrize("word", ["Caféガイド", "éがい", "éa\u19b0b"])
def test_marks_that_the_index_cannot_look_for_cost_no_answer(s, word):
    """A letter of a newer Unicode than FTS5 knows (the last one) parts a word there."""
    new(s, "Has it", f"und {word} hier")
    assert found(s, word) == found(s, word, part=True) == ["Has it"]


@pytest.mark.parametrize("level", ["tenant", "personal"])
def test_a_search_goes_on_without_the_index_that_only_orders(s, personal, level):
    new(s if level == "tenant" else personal, "One", "đối soát")
    with closing(sqlite3.connect(catalog_file("t" if level == "tenant" else level))) as con, con:
        con.execute("DROP TABLE documents_marks")
    assert len(found(s, "đối")) == 1


def test_the_marks_of_a_new_version_are_those_that_count(s):
    id_ = new(s, "One", "đối")
    new(s, "Two", "doi")
    ok(s.dispatch("docs.draft", id=id_, text="đồi", base=1))
    ok(s.dispatch("docs.save", doc=id_))
    assert found(s, "đồi") == ["One", "Two"]
    ok(s.dispatch("docs.draft", id=id_, text="none of it", base=2))
    ok(s.dispatch("docs.save", doc=id_))
    assert found(s, "đối") == ["Two"]
    assert ok(s.dispatch("docs.doctor"))["findings"] == []


def from_before(*statements: str) -> None:
    """The level's catalog as it was before its index found a word without its marks, and then
    changed by these `statements` of another program."""
    with closing(sqlite3.connect(catalog_file())) as con, con:
        index_before(con)
        for statement in statements:
            con.execute(statement)
        con.execute(f"PRAGMA user_version = {WITHOUT_MARKS - 1}")


def test_a_catalog_from_before_finds_a_word_without_its_marks(s, monkeypatch):
    new(s, "One", "Đối soát đơn hàng")
    new(s, "Two", "Đối soát kho")
    from_before()

    def stopped(progress: object, n: int) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr("toft.core.sizes.Progress.add", stopped)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("docs.search", text="don")
    assert rows("PRAGMA user_version") == [(WITHOUT_MARKS - 1,)]
    matching = "SELECT count(*) FROM documents_search WHERE documents_search MATCH ?"
    assert rows(matching, "đối") == [(2,)] and rows(matching, "doi") == [(0,)]
    assert found(s, "don") == ["One"] and set(found(s, "doi soat")) == {"One", "Two"}
    assert ok(s.dispatch("docs.doctor"))["findings"] == []


def test_a_version_without_its_document_stops_no_step(s):
    """Another program deleted the document's row alone: foreign keys are off there."""
    for title in ("One", "Two", "Three"):
        new(s, title, "Đối soát đơn hàng")
    from_before("DELETE FROM documents WHERE rowid = 2")
    assert found(s, "doi soat") == ["Three", "One"]
    new(s, "Four", "đơn")
    assert set(found(s, "don")) == {"One", "Three", "Four"}
    ok(s.dispatch("docs.doctor", repair=True))
    assert set(found(s, "don")) == {"One", "Three", "Four"}


@pytest.mark.parametrize("part", ["data", "idx", "docsize", "config"])
def test_a_damaged_page_in_the_index_from_before_stops_no_step(s, part):
    new(s, "One", "Đối soát")
    from_before()
    damage_page(catalog_file(), f"documents_search_{part}")
    assert found(s, "doi") == ["One"]
    new(s, "Two", "đối")
    assert len(found(s, "doi")) == 2
    assert ok(s.dispatch("docs.doctor"))["findings"] == []


@pytest.mark.parametrize("table", ["versions", "sqlite_autoindex_versions_1"])
def test_texts_with_a_damaged_page_stop_no_step(s, table):
    """The documents whose text can be read are opened as before it."""
    new(s, "One", "Đối soát")
    from_before()
    damage_page(catalog_file(), table)
    s.dispatch("docs.search", text="doi")
    assert rows("PRAGMA user_version") == [(len(MIGRATIONS),)]


def test_an_older_toft_that_is_still_open_puts_no_word_into_the_new_index(s):
    """It opened the catalog before the step, and does not look at its version again: its version
    of a text is kept, without the index, which the doctor then makes again."""
    new(s, "One", "Đối soát")
    with closing(sqlite3.connect(catalog_file())) as old:
        for words in ("INSERT INTO documents_search (rowid, text) VALUES (9, 'đơn')",
                      "INSERT INTO documents_search (documents_search, rowid, text) "
                      "VALUES ('delete', 1, 'Đối soát')"):  # fmt: skip
            with pytest.raises(sqlite3.OperationalError, match="no such table"):
                old.execute(words)
    assert found(s, "doi") == ["One"]


def test_the_start_of_a_word_is_enough_while_it_is_typed(s):
    new(s, "Reload", "The reload of **Orders** daily")
    assert found(s, "ord") == []
    (one,) = hits(s.dispatch("docs.search", text="rel ord", part=True))
    assert one["snippet"] == "The **reload** of **Orders** daily"
    assert found(s, "rders", part=True) == []


def test_each_filter_leaves_what_it_says(s, personal):
    new(personal, "Mine", "orders", kind="idea", tags=["me"])
    a = new(s, "A", "orders", kind="design", tags=["oracle/scn"])
    b = new(s, "B", "orders", kind="note", tags=["q3"])
    s.dispatch("docs.set_fields", doc=a, fields={"stage": "building"}).raise_for_error()
    with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con:
        con.execute("UPDATE artifacts SET updated_at = '2020-01-01T00:00:00.000+00:00', "
                    "unsorted = 1 WHERE id = ?", (b,))  # fmt: skip
        con.commit()

    def left(**filters: Any) -> set[str]:
        return set(found(s, "orders", **filters))

    assert left() == {"A", "B", "personal:Mine"}
    assert left(kind="design") == left(kind="DESIGN") == {"A"}
    assert left(without_kind="Note") == {"A", "personal:Mine"}
    assert left(tags=["oracle"]) == {"A"} and left(tags=["oracle", "q3"]) == set()
    assert left(level="tenant") == {"A", "B"} and left(level="personal") == {"personal:Mine"}
    assert left(stage="building") == {"A"}
    assert left(unsorted=True) == {"B"} and left(unsorted=False) == {"A", "personal:Mine"}
    assert left(since="1d") == {"A", "personal:Mine"} and left(before="2021-01-01") == {"B"}
    assert left(since="1d", date="created", level="tenant") == {"A", "B"}
    refused(s.dispatch("docs.search", text="orders", kind="nothing"), "KIND_UNKNOWN")
    refused(s.dispatch("docs.search", text="orders", without_kind="nothing"), "KIND_UNKNOWN")
    refused(s.dispatch("docs.search", text="orders", since="soon"), "INVALID_PARAMS")
    refused(s.dispatch("docs.search", text="orders", limit=0), "INVALID_PARAMS")
    e = refused(s.dispatch("docs.search", text=" \t"), "INVALID_PARAMS")
    assert "toft docs search" in str(e.hint)


def test_only_those_of_a_status_are_found_when_one_is_asked_for(s):
    new(s, "In use", "orders")
    away, old, better = (new(s, title, "orders") for title in ("Put away", "Old", "New"))
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))
    ok(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=better))
    assert set(found(s, "orders")) == {"In use", "Put away", "Old", "New"}
    assert set(found(s, "orders", status="active")) == {"In use", "New"}
    assert found(s, "orders", status="archived") == ["Put away"]
    assert found(s, "orders", status="superseded") == ["Old"]
    refused(s.dispatch("docs.search", text="orders", status="trashed"), "INVALID_PARAMS")


TITLES = ("Orders", "Reorder point", "Đơn hàng", "Don hang cu", "Weekly", "orders-2026", "Q3")


@pytest.mark.parametrize(
    "typed",
    ["orders", "order", "ORD", "don hang", "hang đơn", "rder", "orders 2026", "-", "personal:ord"],
)
def test_the_two_lists_of_the_knowledge_home_hold_no_document_twice(s, personal, typed):
    text = "Orders, reorder, 2026: đơn hàng. personal"
    for title in TITLES:
        new(s, title, text)
        new(personal, title, text)
    titled = [one["title"] for one in ok(s.dispatch("docs.list", title=typed))["documents"]]
    both = found(s, typed, part=True)
    beyond = found(s, typed, part=True, beyond_titles=True)
    assert len(both) == len(set(both))
    assert beyond == [title for title in both if title not in titled]


def test_what_is_beyond_the_titles_is_found_behind_many_that_are_called_so(s):
    for i in range(60):
        new(s, f"Orders {i}", "orders " * 5)
    new(s, "Behind", "orders and a lot of other words " * 40)
    assert found(s, "orders", beyond_titles=True, limit=2) == ["Behind"]


def test_what_a_filter_leaves_is_found_behind_many_better_matches(s):
    text = "orders " * 3
    for i in range(130):
        new(s, f"Better {i}", text)
    new(s, "Behind", "orders and a lot of other words " * 40, kind="idea")
    assert found(s, "orders", kind="idea", limit=1) == ["Behind"]
    assert len(found(s, "orders", limit=125)) == 125


# -- in step ----------------------------------------------------------------------------------


def test_a_new_version_is_found_by_its_new_text_and_not_by_its_old(s):
    id_ = new(s, "One", "alpha")
    ok(s.dispatch("docs.save", doc=id_, text="beta"))
    assert found(s, "beta") == ["One"] and found(s, "alpha") == []
    ok(s.dispatch("docs.save", doc=id_, from_version=1))
    assert found(s, "alpha") == ["One"] and found(s, "beta") == []
    ok(s.dispatch("docs.save", doc=id_, text="gamma", aside=True))  # kept before its own text
    assert found(s, "alpha") == ["One"] and found(s, "gamma") == []


def test_a_draft_is_found_once_it_is_a_version(s):
    id_ = new(s, "One", "alpha")
    ok(s.dispatch("docs.draft", id=id_, text="beta", base=1))
    assert found(s, "alpha") == ["One"] and found(s, "beta") == []
    ok(s.dispatch("docs.save", doc=id_))
    assert found(s, "beta") == ["One"] and found(s, "alpha") == []


def test_what_was_brought_in_or_changed_its_kind_is_found(s, tmp_path):
    file = tmp_path / "notes.md"
    file.write_text("alpha words", encoding="utf-8")
    ok(s.dispatch("docs.add", file=str(file)))
    assert found(s, "alpha") == ["notes"]
    id_ = new(s, "Plan", None)
    ok(s.dispatch("docs.set_kind", doc=id_, kind="decision"))
    text = show(s, id_)["text"]
    word = next(w for w in text.split() if w.isalpha() and len(w) > 5)
    assert "Plan" in found(s, word)


def test_one_in_the_trash_is_not_found_and_one_restored_is(s):
    id_ = new(s, "One", "alpha")
    ok(s.dispatch("docs.delete", doc=id_))
    assert found(s, "alpha") == []
    ok(s.dispatch("docs.restore", doc=id_))
    assert found(s, "alpha") == ["One"]
    ok(s.dispatch("docs.archive", doc=id_))
    (one,) = hits(s.dispatch("docs.search", text="alpha"))
    assert one["status"] == "archived"  # as artifacts.search finds one


def test_a_document_deleted_for_good_leaves_no_word_in_the_index(s):
    id_ = new(s, "Going", "zebracrossing one")
    ok(s.dispatch("docs.save", doc=id_, text="giraffeneck two"))
    new(s, "Staying", "one two")
    ok(s.dispatch("docs.delete", doc=id_))
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute("UPDATE documents SET trashed_at = '2020-01-01T00:00:00.000+00:00' "
                    "WHERE trashed_at IS NOT NULL")  # fmt: skip
        con.commit()
    assert ok(s.dispatch("docs.gc"))["deleted"] == 1
    assert found(s, "one") == ["Staying"]
    s.close()
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    held = catalog_file().read_bytes()
    assert b"zebra" not in held and b"giraffe" not in held


# -- levels, and what goes wrong --------------------------------------------------------------


def test_personal_sees_no_tenants_and_a_tenant_reads_personals(s, personal):
    mine = new(personal, "Mine", "orders")
    new(s, "Ours", "orders")
    assert found(personal, "orders") == ["Mine"]
    assert found(s, "orders", level="personal") == ["personal:Mine"]
    (one,) = hits(s.dispatch("docs.search", text="orders", level="personal"))
    assert (one["id"], one["level"]) == (f"personal:{mine}", "personal")
    e = refused(personal.dispatch("docs.search", text="orders", level="tenant"), "INVALID_PARAMS")
    assert "personal" in e.message


def test_an_archived_tenant_is_searched_and_a_level_with_nothing_finds_nothing(s):
    assert found(s, "orders") == []
    new(s, "One", "orders")
    s.close()
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=MODULES) as archived:
        assert found(archived, "orders") == ["One"]


def damage(level: str = "t") -> None:
    """Take a table of the search index away, as a disk that fails does."""
    with closing(sqlite3.connect(catalog_file(level))) as con:
        con.execute("PRAGMA writable_schema = ON")
        con.execute("DELETE FROM sqlite_master WHERE name = 'documents_words_data'")
        con.commit()


def test_a_broken_index_says_so_and_keeps_no_text_from_being_kept(s, personal):
    new(personal, "Mine", "orders")
    id_ = new(s, "One", "orders")
    damage()
    e = refused(s.dispatch("docs.search", text="orders"), "SEARCH_INDEX_STALE")
    assert "toft docs doctor --repair" in str(e.hint)
    said = s.dispatch("docs.save", doc=id_, text="stock")
    assert said.ok and [w.code for w in said.warnings] == ["SEARCH_INDEX_STALE"]
    assert "the text is kept" in said.warnings[0].message
    assert show(s, id_)["text"] == "stock"
    made = s.dispatch("docs.new", title="Two", text="stock")
    assert made.ok and [w.code for w in made.warnings] == ["SEARCH_INDEX_STALE"]
    doctor = s.dispatch("docs.doctor")
    assert [f["code"] for f in doctor.report["findings"]] == ["SEARCH_INDEX_STALE"]
    ok(s.dispatch("docs.doctor", repair=True))
    assert sorted(found(s, "stock")) == ["One", "Two"]
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


@pytest.mark.parametrize("which", ["id > 10", "id = 10"])  # its pages, and the list of its parts
def test_an_overwritten_index_is_no_empty_answer(s, personal, which):
    zero = f"UPDATE documents_words_data SET block = zeroblob(length(block)) WHERE {which}"
    new(personal, "Mine", "stock")
    new(s, "One", "đơn hàng")
    for level in ("t", "personal"):
        with closing(sqlite3.connect(catalog_file(level))) as con, con:
            con.execute(zero)
    for text in ("đơn", "don"):  # with marks it asks two indexes
        e = refused(s.dispatch("docs.search", text=text), "SEARCH_INDEX_STALE")
        assert "toft docs doctor --repair" in str(e.hint)
    ok(s.dispatch("docs.doctor", repair=True))
    said = s.dispatch("docs.search", text="don")
    assert [one["title"] for one in said.report["documents"]] == ["One"]
    (warning,) = said.warnings
    assert "personal's documents are left out" in warning.message
    ok(personal.dispatch("docs.doctor", repair=True))
    assert found(s, "stock") == ["personal:Mine"]


@pytest.mark.parametrize("table", ["documents_words", "documents_marks"])
@pytest.mark.parametrize(
    "how",
    [
        "DROP TABLE {0}",
        "DELETE FROM {0}_data",
        "UPDATE {0}_data SET block = x'00ff00ff' WHERE id = 10",  # which parts the index has
        "UPDATE {0}_config SET v = 99",
    ],
)
def test_a_text_is_kept_whichever_part_of_the_index_is_broken(s, table, how):
    """FTS5 tells some of it only when it writes, which it would do at the commit."""
    id_ = new(s, "One", "orders")
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute(how.format(table))
    for made in (
        s.dispatch("docs.new", title="Two", text="stock"),
        s.dispatch("docs.save", doc=id_, text="stock"),
    ):
        assert made.ok and [w.code for w in made.warnings] == ["SEARCH_INDEX_STALE"]
        assert show(s, made.report["id"])["text"] == "stock"
    ok(s.dispatch("docs.doctor", repair=True))
    assert sorted(found(s, "stock")) == ["One", "Two"]


def test_a_broken_index_of_an_archived_tenant_says_to_bring_it_back_first(s):
    new(s, "One", "orders")
    s.close()
    damage()
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=MODULES) as archived:
        e = refused(archived.dispatch("docs.search", text="orders"), "SEARCH_INDEX_STALE")
        (one,) = archived.dispatch("docs.doctor").report["findings"]
    assert one["code"] == "SEARCH_INDEX_STALE"
    assert "toft tenant unarchive t" in one["fix"] and one["fix"] == e.hint


def test_personals_broken_index_leaves_personal_out_with_a_warning(s, personal):
    new(personal, "Mine", "orders")
    new(s, "One", "orders")
    damage("personal")
    said = s.dispatch("docs.search", text="orders")
    assert [one["title"] for one in said.report["documents"]] == ["One"]
    (warning,) = said.warnings
    assert warning.code == "SEARCH_INDEX_STALE"
    assert "toft --tenant personal docs doctor --repair" in str(warning.hint)


def test_an_index_that_holds_other_words_than_the_documents_is_found_and_made_again(s):
    new(s, "One", "orders")
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute("UPDATE versions SET text = 'stock'")
        con.commit()
    doctor = s.dispatch("docs.doctor")
    assert [f["code"] for f in doctor.report["findings"]] == ["SEARCH_INDEX_STALE"]
    ok(s.dispatch("docs.doctor", repair=True))
    assert found(s, "stock") == ["One"]


# -- what it keeps, and how quick it is --------------------------------------------------------


def test_run_history_has_the_search_and_neither_its_words_nor_what_it_found(s):
    new(s, "One", "zebra crossing")
    ok(s.dispatch("docs.search", text="zebra", tags=[], part=True))
    assert ("docs.search", None) in runs()
    kept = json.dumps(rows("SELECT * FROM runs", module="runs"), default=str)
    assert "zebra" not in kept and "crossing" not in kept


def test_the_command_shows_the_same_matches_as_json(cli):
    code, *_ = cli("docs", "new", "One", "--text", "the orders of a day")
    assert code == 0
    _, out, _ = cli("docs", "search", "orders", "--json")
    (one,) = json.loads(out)["report"]["documents"]
    assert (one["title"], one["snippet"]) == ("One", "the **orders** of a day")
    _, shown, _ = cli("docs", "search", "orders", tty=True)
    assert "One" in shown and "**orders**" in shown


def test_a_terminal_shows_the_word_that_was_found_and_what_is_said_of_it(cli):
    """The reader of a day saw `…er - 14:36 reviewed Bo's change of the…` for `Ito`, three of three
    times, and opened each."""
    said = "14:36 reviewed Bo's change of the backfill - 10:52 Mr Ito (Finance) asked for the churn"
    cli("docs", "new", "2026-12-22", "--text", said)
    _, shown, _ = cli("docs", "search", "Ito", tty=True)
    assert "**Ito** (Finance) ask" in shown.splitlines()[1]


def test_a_search_of_a_large_text_is_quick(s):
    new(s, "Large", "ngày hôm nay có đơn hàng\n" * 40_000 + "zebra")
    began = time.perf_counter()
    (one,) = hits(s.dispatch("docs.search", text="zeb", part=True))
    assert "**zebra**" in one["snippet"]
    assert time.perf_counter() - began < 5  # 0.15 s


@pytest.mark.parametrize("text", ["*", '"', "-", "()"])
def test_a_text_with_no_word_finds_nothing(s, text):
    new(s, "One", "orders")
    assert found(s, text) == []
