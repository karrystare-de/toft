"""`query.doctor`, which `toft doctor` runs: what is out of step in a level's saved queries, each
with its fix, which `--repair` does where it can. And what a broken search index may not stop:
a save, a list, a show and a run."""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.tenant import TenantContext, toft_home
from toft.testing import damage_page, inline_session, tenant_command
from toft_query.catalog import WITHOUT_MARKS, QueryCatalog

from .conftest import MODULES, files, folder, index_before, names, ok, refused, save

REPAIR = "toft query doctor --repair"
STALE = "SEARCH_INDEX_STALE"
# a search index gone or damaged, each way FTS5 tells differently
BREAKS = {
    "table": "DROP TABLE query_words",
    "blocks": "DELETE FROM query_words_data",
    "a-block": "UPDATE query_words_data SET block = x'00ff00ff' WHERE id > 10",
    "segments": "DROP TABLE query_words_idx",
    "sizes": "DROP TABLE query_words_docsize",
    "texts": "DROP TABLE query_words_content",
    "settings": "DROP TABLE query_words_config",
    "other-version": "UPDATE query_words_config SET v = 99",
    "a-block-zero": "UPDATE query_words_data SET block = zeroblob(length(block)) WHERE id > 10",
    "segments-zero": "UPDATE query_words_data SET block = zeroblob(length(block)) WHERE id = 10",
}


def damage(sql: str, tenant: str = "t", before: str = "") -> None:
    path = TenantContext.at(toft_home(), tenant).catalog_path("query")
    con = sqlite3.connect(path, autocommit=True)
    try:
        con.execute(before)
        con.execute(sql)
    finally:
        con.close()


def found(result: ExecutionResult) -> list[str]:
    """The codes a doctor's run found: it warns of each with its fix."""
    assert result.status is Status.SUCCESS, result.errors
    codes = [f["code"] for f in result.report["findings"]]
    assert [w.code for w in result.warnings] == codes and result.report["found"] == len(codes)
    return codes


def repair(s) -> list[tuple[str, str]]:
    """What `--repair` did: each finding's code and outcome."""
    result = s.dispatch("query.doctor", repair=True)
    return [(r["code"], r["outcome"]) for r in result.report["repaired"]]


@pytest.fixture
def two(s):
    """Two queries, one with an earlier revision."""
    save(s, "orders", "SELECT id FROM orders")
    save(s, "orders", "SELECT id, amount FROM orders")
    save(s, "customers", "SELECT name FROM customers")
    return s


def test_a_sound_level_and_one_with_no_query_have_no_finding(s):
    assert found(s.dispatch("query.doctor")) == []
    save(s)
    assert found(s.dispatch("query.doctor")) == []
    assert ok(s.dispatch("query.doctor", repair=True))["repaired"] == []


def test_a_draft_no_page_shows_is_noted_and_never_thrown_away(two):
    made = ok(two.dispatch("query.show", name="orders"))["id"]
    ok(two.dispatch("query.draft", of=made, sql="SELECT 1"))
    ok(two.dispatch("query.draft", of="new", sql="SELECT 1"))
    ok(two.dispatch("query.draft", of="scratch", sql="SELECT 1"))
    assert "notes" not in ok(two.dispatch("query.doctor"))
    ok(two.dispatch("artifacts.set_status", id=made, status="archived"))
    for repair in (False, True):  # nothing is out of step
        (note,) = ok(two.dispatch("query.doctor", repair=repair))["notes"]
        assert note["code"] == "DRAFT_LEFT"
    assert "`orders`" in note["message"] and "archived" in note["message"]
    for command in (f"query typed {made}", f"set_status {made} active", "--discard --base 1"):
        assert command in note["hint"]
    assert ok(two.dispatch("query.typed", of=made))["sql"] == "SELECT 1"
    ok(two.dispatch("query.draft", of=made, discard=True, base=1))
    assert "notes" not in ok(two.dispatch("query.doctor"))


@pytest.mark.parametrize("how", BREAKS)
def test_a_broken_search_index_stops_no_save_and_repair_makes_it_again(two, how):
    damage(BREAKS[how])
    res = two.dispatch("query.save", name="orders", sql="SELECT total FROM sales", engine="sqlite")
    assert res.ok, res.errors
    assert (res.report["rev"], res.report["new"]) == (3, True)
    fresh = two.dispatch("query.save", name="fresh", sql="SELECT 7 AS seven", engine="sqlite")
    assert fresh.ok, fresh.errors
    for saved in (res, fresh):
        if how in ("a-block", "a-block-zero"):  # a save reads no old block, so it meets none
            assert saved.warnings == ()
            continue
        (w,) = saved.warnings
        assert w.code == STALE and "is saved" in w.message and REPAIR in w.hint
    # everything but a search goes on
    assert ok(two.dispatch("query.show", name="orders"))["sql"] == "SELECT total FROM sales"
    assert names(two.dispatch("query.list")) == ["customers", "fresh", "orders"]
    assert len(ok(two.dispatch("artifacts.find", type="query", status="all"))["artifacts"]) == 3

    assert found(two.dispatch("query.doctor")) == [STALE]
    assert repair(two) == [(STALE, "fixed")]
    assert found(two.dispatch("query.doctor")) == []
    for text, name in (("sales", "orders"), ("seven", "fresh"), ("customers", "customers")):
        assert names(two.dispatch("query.search", text=text)) == [name]
    save(two, "fresh", "SELECT 8 AS eight")  # and saves reach it again
    assert names(two.dispatch("query.search", text="eight")) == ["fresh"]


def from_before(level: str = "t") -> sqlite3.Connection:
    """The level's catalog, open, as it was before its index found a word without its marks."""
    con = sqlite3.connect(TenantContext.at(toft_home(), level).catalog_path("query"))
    with con:
        index_before(con)
        con.execute(f"PRAGMA user_version = {WITHOUT_MARKS - 1}")
    return con


def test_a_catalog_from_before_finds_a_word_without_its_marks(two, monkeypatch):
    save(two, "written", "SELECT 1 -- Đơn hàng")
    with closing(from_before()) as con:
        matching = "SELECT count(*) FROM query_search WHERE query_search MATCH ?"

        def stopped(progress: object, n: int) -> None:
            raise KeyboardInterrupt

        with monkeypatch.context() as patched:
            patched.setattr("toft.core.sizes.Progress.add", stopped)
            with pytest.raises(KeyboardInterrupt):
                two.dispatch("query.search", text="don")
        assert con.execute("PRAGMA user_version").fetchone() == (WITHOUT_MARKS - 1,)
        assert con.execute(matching, ("đơn",)).fetchone() == (1,)
        assert con.execute(matching, ("don",)).fetchone() == (0,)
        assert names(two.dispatch("query.search", text="don")) == ["written"]
        assert found(two.dispatch("query.doctor")) == []
        new = matching.replace("query_search", "query_words")
        assert con.execute(new, ("đơn",)).fetchone() == (0,)  # the SQL beside is not indexed
        # a toft that opened it before the step puts no text into the new index
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            con.execute("INSERT INTO query_search (rowid, sql) VALUES (9, 'SELECT đ')")


@pytest.mark.parametrize("how", BREAKS)
def test_a_broken_index_from_before_leaves_none_rather_than_half_of_one(two, how):
    """Its texts are in no row, so the step has them from the index alone."""
    from_before().close()
    damage(BREAKS[how].replace("query_words", "query_search"))
    whole = two.dispatch("query.search", text="amount")
    if whole.ok:  # what is broken is no part of the texts
        assert names(whole) == ["orders"] and found(two.dispatch("query.doctor")) == []
        return
    e = refused(whole, STALE)
    assert "is missing; the saved queries are whole" in e.message and REPAIR in e.hint
    assert names(two.dispatch("query.list")) == ["customers", "orders"]
    assert repair(two) == [(STALE, "fixed")]
    assert names(two.dispatch("query.search", text="amount")) == ["orders"]


@pytest.mark.parametrize("part", ["data", "idx", "content", "docsize", "config"])
def test_a_damaged_page_in_the_index_from_before_stops_no_step(two, part):
    from_before().close()
    damage_page(TenantContext.at(toft_home(), "t").catalog_path("query"), f"query_search_{part}")
    assert names(two.dispatch("query.list")) == ["customers", "orders"]
    if part == "content":  # where its texts are
        assert REPAIR in refused(two.dispatch("query.search", text="amount"), STALE).hint
        assert repair(two) == [(STALE, "fixed")]
    assert names(two.dispatch("query.search", text="amount")) == ["orders"]
    save(two, "third", "SELECT 3 AS third")
    assert found(two.dispatch("query.doctor")) == []


def test_a_disk_that_fails_for_a_moment_stops_the_step_and_costs_no_text(two, monkeypatch):
    """Only a text that is damaged is given up: what may be read the next time is."""
    from_before().close()
    query = QueryCatalog.query

    def failing(cat: QueryCatalog, sql: str, args: Sequence[object] = ()) -> list[dict[str, Any]]:
        if "query_search_content" in sql:
            raise cat._unavailable(sqlite3.SQLITE_IOERR, "SQLITE_IOERR")
        return query(cat, sql, args)

    with monkeypatch.context() as patched:
        patched.setattr(QueryCatalog, "query", failing)
        refused(two.dispatch("query.search", text="amount"), "CATALOG_UNAVAILABLE")
    assert names(two.dispatch("query.search", text="amount")) == ["orders"]


@pytest.mark.parametrize(
    "how",
    ["table", "blocks", "segments", "texts", "settings", "a-block-zero", "segments-zero"],
)
def test_a_search_of_a_broken_index_says_the_queries_are_whole_and_how_to_mend_it(two, how):
    damage(BREAKS[how])
    e = refused(two.dispatch("query.search", text="amount"), STALE)
    assert "are whole" in e.message and REPAIR in e.hint
    assert "backup" not in e.hint and "bug" not in e.hint


@pytest.mark.parametrize("how", ["table", "a-block-zero"])
def test_personals_broken_index_leaves_personal_out_of_a_search_with_a_warning(two, personal, how):
    save(personal, "mine", "SELECT amount FROM budget")
    damage(BREAKS[how], "personal")
    for text, found_here in (("amount", ["orders"]), ("budget", [])):
        res = two.dispatch("query.search", text=text)
        assert res.ok and [q["name"] for q in res.report["queries"]] == found_here
        (w,) = res.warnings
        assert w.code == STALE and "personal's queries are left out" in w.message
        assert "toft --tenant personal query doctor --repair" in w.hint


def test_an_index_that_holds_other_text_is_a_finding(two):
    damage("DELETE FROM query_words WHERE rowid = 1")
    assert found(two.dispatch("query.doctor")) == [STALE]
    assert repair(two) == [(STALE, "fixed")]
    damage("UPDATE query_words SET words = 'SELECT other'")
    assert found(two.dispatch("query.doctor")) == [STALE]
    damage("UPDATE query_words SET text = 'SELECT other', words = 'SELECT other'")
    (w,) = two.dispatch("query.doctor").warnings
    assert "other text" in w.message and w.hint == REPAIR


def test_repair_leaves_a_text_whose_file_is_damaged_out_of_the_index(two):
    path = folder() / next(p for p in files() if p.endswith("/2.sql"))
    path.write_bytes(b"SELECT 'planted'")
    damage(BREAKS["table"])
    assert STALE in found(two.dispatch("query.doctor"))
    assert (STALE, "fixed") in repair(two)
    assert names(two.dispatch("query.search", text="planted")) == []
    assert STALE not in found(two.dispatch("query.doctor"))  # nothing is left to make again


def test_a_revision_whose_file_is_gone_or_changed_is_a_finding_repair_can_not_fix(two):
    path = folder() / next(p for p in files() if p.endswith("/2.sql"))
    text = path.read_bytes()
    path.unlink()
    res = two.dispatch("query.doctor")
    assert found(res) == ["QUERY_CORRUPT"]
    (w,) = res.warnings
    assert "`orders`" in w.message and "revision 2" in w.message
    assert "toft query save orders --file FILE --engine sqlite" in w.hint
    assert repair(two) == [("QUERY_CORRUPT", "failed")]
    save(two, "orders", text.decode())  # what the hint says
    assert found(two.dispatch("query.doctor")) == []


def test_every_file_gone_with_their_folder_is_a_finding_for_each_query(two):
    shutil.rmtree(folder())
    res = two.dispatch("query.doctor")
    assert found(res) == ["QUERY_CORRUPT"] * 2
    assert {w.message for w in res.warnings} == {
        "the query `orders`: the files of revisions 1-2 are gone or changed",
        "the query `customers`: the file of revision 1 is gone or changed",
    }


def test_a_latest_revision_with_no_row_is_a_finding_and_its_file_is_read_in(two):
    damage("DELETE FROM revisions WHERE rev = 2")
    refused(two.dispatch("query.show", name="orders"), "QUERY_CORRUPT")
    assert found(two.dispatch("query.doctor")) == ["REVISION_NOT_LISTED", STALE]
    assert repair(two) == [("REVISION_NOT_LISTED", "fixed"), (STALE, "fixed")]
    assert ok(two.dispatch("query.show", name="orders"))["rev"] == 2
    damage("DELETE FROM revisions WHERE rev = 2")
    next(p for p in folder().rglob("2.sql")).unlink()  # and now its file too
    (w, stale) = two.dispatch("query.doctor").warnings
    assert w.code == "QUERY_CORRUPT" and "its latest revision, 2, is gone" in w.message
    assert stale.code == STALE


@pytest.mark.parametrize("rev", [None, 1, 7])
def test_a_query_that_lost_every_revision_says_so_and_how_to_go_on(two, rev):
    damage("DELETE FROM revisions")
    given = {} if rev is None else {"rev": rev}
    e = refused(two.dispatch("query.show", name="orders", **given), "QUERY_CORRUPT")
    assert e.message == "the query `orders`: its latest revision, 2, is gone"
    assert e.hint.endswith(
        ". Restore the level from a backup (toft backup restore NAME)."
    )  # NAME as it is written everywhere else
    assert "revision by its number" not in e.hint  # there is none


def test_a_latest_file_put_back_with_the_search_index_broken_too_says_both(two):
    path = next(p for p in folder().rglob("2.sql"))
    text = path.read_text(encoding="utf-8")
    path.unlink()
    damage(BREAKS["table"])
    res = two.dispatch("query.save", name="orders", sql=text, engine="sqlite")
    assert res.report["restored"] and [w.code for w in res.warnings] == [STALE]


def lose_catalog(s) -> str:
    """The query's catalog is gone and its files are not; the query's id."""
    for text in ("SELECT 1", "SELECT 2", "SELECT 3"):
        made = save(s, "years", text, engine="oracle")
    for path in (toft_home() / "tenants" / "t" / "catalogs").glob("query.sqlite*"):
        path.unlink()
    return made["id"]


def test_files_with_no_row_are_never_written_over_and_repair_reads_them_in(s):
    id_ = lose_catalog(s)
    before = files()
    res = s.dispatch("query.doctor")
    assert found(res) == ["REVISION_NOT_LISTED"]
    (w,) = res.warnings
    assert "1-3" in w.message and "toft query save years --file FILE --engine ENGINE" in w.hint
    assert repair(s) == [("REVISION_NOT_LISTED", "failed")]  # no one but the owner has the engine

    res = s.dispatch("query.save", name="years", sql="SELECT 4", engine="oracle")
    assert (res.report["id"], res.report["rev"], res.report["latest"]) == (id_, 4, 4)
    (w,) = res.warnings
    assert w.code == "REVISION_NOT_LISTED" and "1-3" in w.message and REPAIR in w.hint
    assert files() == {**before, f"{id_}/4.sql": b"SELECT 4"}

    assert repair(s) == [("REVISION_NOT_LISTED", "fixed")]
    assert found(s.dispatch("query.doctor")) == []
    shown = ok(s.dispatch("query.show", name="years"))
    assert (shown["rev"], shown["sql"]) == (4, "SELECT 4")
    assert [r["rev"] for r in shown["revisions"]] == [4, 3, 2, 1]
    assert ok(s.dispatch("query.show", name="years", rev=2))["sql"] == "SELECT 2"
    assert names(s.dispatch("query.search", text="4")) == ["years"]


def test_a_save_of_a_text_that_a_file_with_no_row_holds_takes_that_file(s):
    id_ = lose_catalog(s)
    res = s.dispatch("query.save", name="years", sql="SELECT 2", engine="oracle")
    assert (res.report["rev"], res.report["new"]) == (2, True)
    assert "1, 3" in res.warnings[0].message
    assert sorted(files()) == [f"{id_}/{n}.sql" for n in (1, 2, 3)]


@pytest.mark.parametrize(
    "data, code",
    [
        (b"SELECT '\xff'", "INVALID_PARAMS"),
        (b"", "INVALID_PARAMS"),
        (b"SELECT 1 /* ", "SQL_UNREADABLE"),
        (b"SELECT 'postgresql://app:hunter2-72@db/shop'", "SECRET_IN_TEXT"),
        (b"x" * 1_000_001, "QUERY_TOO_LARGE"),
    ],
)
def test_a_file_no_save_would_take_is_left_and_keeps_no_other_out(s, data, code):
    made = save(s, "years", "SELECT 1")
    (folder() / made["id"] / "2.sql").write_bytes(data)
    (folder() / made["id"] / "3.sql").write_bytes(b"SELECT 3")
    (folder() / made["id"] / "notes.sql").write_bytes(b"not one of ours")
    assert found(s.dispatch("query.doctor")) == ["REVISION_NOT_LISTED"]
    res = s.dispatch("query.doctor", repair=True)
    (e,) = res.errors
    assert e.code == code and f"{made['id']}/2.sql" in e.hint
    assert "hunter2-72" not in str(res)
    assert ok(s.dispatch("query.show", name="years", rev=3))["sql"] == "SELECT 3"
    assert ok(s.dispatch("query.show", name="years"))["rev"] == 1  # the latest stays
    assert (folder() / made["id"] / "2.sql").read_bytes() == data


def test_repair_is_refused_where_nothing_may_change(s):
    with inline_session("old", modules=MODULES) as old:
        save(old)
    tenant_command("tenant.archive", name="old")
    with inline_session("old", modules=MODULES) as old:
        refused(old.dispatch("query.doctor", repair=True), "TENANT_ARCHIVED")
        assert found(old.dispatch("query.doctor")) == []  # a plain run reads, archived too
    refused(s.personal.dispatch("query.doctor", repair=True), "PERSONAL_READ_ONLY")


def test_personal_is_looked_at_from_a_tenant_without_a_write(s, personal):
    save(personal)
    assert found(s.personal.dispatch("query.doctor")) == []
    damage("DROP TABLE query_words", "personal")
    (w,) = s.personal.dispatch("query.doctor").warnings
    assert w.code == STALE and w.hint == "toft --tenant personal query doctor --repair"
    assert found(s.dispatch("query.doctor")) == []  # a tenant's doctor looks at its own


def test_a_number_is_never_given_again_when_its_latest_revision_was_lost(s, two):
    """Revision 2 was told to people and is in the runs: another text is revision 3."""
    damage("DELETE FROM revisions WHERE rev = 2")
    (lost,) = folder().glob("*/2.sql")
    lost.unlink()
    assert save(s, "orders", "SELECT 'another'")["rev"] == 3


def test_a_save_mends_a_query_whose_latest_a_hand_put_below_1(s):
    save(s)
    off = "PRAGMA ignore_check_constraints = ON"
    damage("DELETE FROM revisions")
    damage("UPDATE queries SET latest = -4", before=off)
    (lost,) = folder().glob("*/1.sql")
    lost.unlink()
    given = {"name": "orders", "sql": "SELECT 2", "engine": "sqlite"}
    assert ok(s.dispatch("query.save", dry_run=True, **given))["rev"] == 1
    assert ok(s.dispatch("query.save", **given))["rev"] == 1
    assert ok(s.dispatch("query.show", name="orders"))["rev"] == 1
