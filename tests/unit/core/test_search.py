"""Search over a catalog: the FTS5 query a person's words make, a snippet cut around its
matches, the limit check, and a search index found out of step and made again."""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import random
import shutil
import sqlite3
import sys
import time
import unicodedata
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.search import (
    AROUND_CHARS,
    CUT,
    HIGHLIGHT,
    INDEX_STALE,
    MATCH_CHARS,
    IndexedCatalog,
    SearchIndex,
    Typed,
    bare,
    check_limit,
    folded,
    folded_words,
    fts_query,
    highlighted,
    holds_words,
    index_text,
    narrowed,
    phrase,
    search_words,
    snippet_of,
    snippets,
)
from toft.core.search import pages as index_pages
from toft.testing import damage_page


def test_each_word_is_a_quoted_phrase_and_every_word_must_match():
    assert fts_query('ORA-01031 NEAR a* "x', "toft x search y") == (
        '"ORA-01031" AND "NEAR" AND "a*" AND """x"'
    )
    assert fts_query("a\x00b", "e") == '"a" AND "b"'  # a control character splits words
    assert fts_query("Straße", "e", term=lambda w: f"({phrase(w)} OR x)") == '("Strasse" OR x)'


def test_a_word_without_a_letter_or_a_digit_asks_for_nothing():
    assert fts_query("\u0301 launch", "e") == '"launch"'
    assert fts_query("Kế hoạch – tháng 12 (*)", "e") == '"Kế" AND "hoạch" AND "tháng" AND "12"'
    assert fts_query("🚀 C++ ₫ 5€", "e") == '"C++" AND "5€"'
    assert fts_query("– *", "e") == '"–" AND "*"'  # nothing else was typed: it finds nothing
    with pytest.raises(HandlerError):
        fts_query("\u0301", "e")


def test_no_word_is_invalid_params_with_the_example():
    with pytest.raises(HandlerError) as raised:
        fts_query(" \t\x01 ", "toft lookups search VND")
    assert raised.value.code == "INVALID_PARAMS"
    assert raised.value.hint == "Pass the words: toft lookups search VND"


def test_a_snippet_keeps_a_few_words_around_each_match():
    words = ["VND", "USD"]
    assert snippet_of("a  VND\n b", words) == "a **VND** b"  # short: on one line, whole
    far = "x" * 5000 + " VND " + "y" * 100 + " USD " + "z" * 5000
    big = snippet_of(far, words)
    assert big.count("**VND**") == 1 and big.count("**USD**") == 1
    assert len(big) <= 3 * AROUND_CHARS + 2 * len("**VND**")
    assert big.startswith("…") and big.endswith("…")
    word = snippet_of("z" * 5000, ["z"], starts=True)
    assert word == "**" + "z" * (MATCH_CHARS - 1) + "…**"


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_below_1_is_refused(limit):
    with pytest.raises(HandlerError) as raised:
        check_limit(limit)
    assert (raised.value.code, raised.value.message) == ("INVALID_PARAMS", "`limit` is below 1")
    check_limit(1)


TRIGGERS = ("notes_search_add",)
KEEPS_MARKS = "detail=none, columnsize=0, tokenize='unicode61 remove_diacritics 0'"


def _values(row: str) -> str:
    return f"{row}.body"


class Notes(IndexedCatalog):
    NAME = "notes"
    INDEX = SearchIndex(
        name="notes_search",
        rows="notes",
        what="the notes",
        columns=("body",),
        values=_values,
        triggers=TRIGGERS,
        statements=(
            "CREATE VIRTUAL TABLE notes_search USING fts5(body)",
            "CREATE TRIGGER notes_search_add AFTER INSERT ON notes BEGIN"
            " INSERT INTO notes_search (rowid, body) VALUES (new.rowid, new.body); END",
        ),
        repair="toft notes doctor --repair",
        personal_repair="toft --tenant personal notes doctor --repair",
    )
    MIGRATIONS = (";\n".join(("CREATE TABLE notes (body TEXT)", *INDEX.statements)),)


@pytest.fixture
def notes(tmp_path):
    with Notes(tmp_path / "notes.sqlite") as catalog:
        catalog.execute("INSERT INTO notes (body) VALUES ('plum')")
        yield catalog


def test_a_sound_index_has_no_problem(notes):
    assert notes.index_problem() is None


class Marked(Notes):
    """The same, with a second index that keeps the marks."""

    INDEX = replace(
        Notes.INDEX,
        marks="notes_marks",
        statements=(
            "CREATE VIRTUAL TABLE notes_search USING fts5(body)",
            f"CREATE VIRTUAL TABLE notes_marks USING fts5(body, content='notes', {KEEPS_MARKS})",
            "CREATE TRIGGER notes_search_add AFTER INSERT ON notes BEGIN"
            " INSERT INTO notes_search (rowid, body) VALUES (new.rowid, new.body);"
            " INSERT INTO notes_marks (rowid, body) VALUES (new.rowid, new.body); END",
        ),
    )
    MIGRATIONS = (";\n".join(("CREATE TABLE notes (body TEXT)", *INDEX.statements)),)

    def fill_index(self):
        super().fill_index()
        self.execute("INSERT INTO notes_marks (rowid, body) SELECT rowid, body FROM notes")


@pytest.mark.parametrize(
    "broken, problem",
    [
        ("DROP TABLE notes_marks", "is missing"),
        *((f"DROP TABLE notes_marks_{part}", "is damaged") for part in ("data", "idx", "config")),
        ("UPDATE notes_marks_data SET block = x'00' WHERE id > 10", "is damaged"),
    ],
)
def test_an_index_that_keeps_the_marks_is_looked_after_with_the_other(tmp_path, broken, problem):
    with Marked(tmp_path / "notes.sqlite") as cat:
        assert cat.INDEX.tables == {
            r["name"] for r in cat.query("SELECT name FROM sqlite_master WHERE type = 'table'")
        } - {"notes"}
        cat.execute("INSERT INTO notes (body) VALUES ('đơn')")
        assert cat.index_problem() is None
        cat.execute(broken)
    with Marked(tmp_path / "notes.sqlite") as cat:
        assert problem in (cat.index_problem() or "")
        with pytest.raises(HandlerError) as raised:
            for _ in range(2):  # a damaged block is met by what reads it
                cat.query("SELECT rowid FROM notes_marks WHERE notes_marks MATCH 'đơn'")
                cat.execute("INSERT INTO notes (body) VALUES ('đơn')")
        assert raised.value.code == INDEX_STALE
        cat.rebuild_index()
        assert cat.index_problem() is None
        assert cat.query("SELECT rowid FROM notes_marks WHERE notes_marks MATCH 'đơn'")
        assert not cat.query("SELECT rowid FROM notes_marks WHERE notes_marks MATCH 'don'")


def test_a_long_making_of_the_index_says_how_far_it_is(notes, monkeypatch, capsys):
    notes.execute(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 2499)"
        " INSERT INTO notes (body) SELECT 'pear ' || i FROM n"
    )
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    notes.rebuild_index()
    assert capsys.readouterr().err == ""  # done before there was a thing to say
    now = itertools.count()
    monkeypatch.setattr("toft.core.sizes.monotonic", lambda: next(now))
    notes.rebuild_index()
    what = "the search index of notes.sqlite again:"
    assert capsys.readouterr().err.splitlines() == [
        f"making {what} 1,000 of 2,500 (40%)",
        f"making {what} 2,000 of 2,500 (80%)",
        f"making {what} 2,500 of 2,500 (100%)",
        f"made {what} 2,500",
    ]
    assert notes.index_problem() is None


class Later(Notes):
    """Notes whose second migration makes the search index in a larger way."""

    INDEX = replace(
        Notes.INDEX,
        name="notes_parts",
        before="notes_search",
        since=2,
        statements=(
            "CREATE VIRTUAL TABLE notes_parts USING fts5(body, tokenize = 'trigram')",
            Notes.INDEX.statements[1].replace("INTO notes_search", "INTO notes_parts"),
        ),
    )
    MIGRATIONS = (*Notes.MIGRATIONS, "")


@pytest.fixture
def many(tmp_path):
    """A catalog of 2,500 notes that has not had `Later`'s second migration."""
    path = tmp_path / "notes.sqlite"
    with Notes(path) as catalog, catalog.transaction():
        for n in range(2500):
            catalog.execute("INSERT INTO notes (body) VALUES (?)", (f"plum number {n}",))
    return path


def _plums(catalog: Notes) -> int:
    name = catalog.INDEX.name
    return catalog.one(f"SELECT count(*) AS n FROM {name} WHERE {name} MATCH 'plum'")["n"]


@pytest.mark.parametrize("part", [None, "data", "idx", "content", "docsize", "config"])
def test_an_index_with_a_damaged_page_stays_where_it_is_and_stops_no_step(many, part):
    """SQLite could not drop it: that reads each of its pages."""
    if part is not None:
        damage_page(many, f"notes_search_{part}")
    with Later(many) as after:
        assert _plums(after) == 2500 and after.index_problem() is None
        after.execute("INSERT INTO notes (body) VALUES ('a plum')")
        assert _plums(after) == 2501
        after.rebuild_index()
        left = after.query("SELECT 1 FROM sqlite_master WHERE name = 'notes_search'")
        assert len(left) == (0 if part is None else 1)
        after.execute("ALTER TABLE notes ADD COLUMN more TEXT")  # what a later step may do
    with Later(many) as again:
        assert _plums(again) == 2501


def test_rows_with_a_damaged_page_leave_no_index_and_a_catalog_that_opens(many):
    damage_page(many, "notes")
    with Later(many) as after:
        with pytest.raises(HandlerError) as raised:
            _plums(after)
        assert raised.value.code == INDEX_STALE and "is missing" in raised.value.message
        with pytest.raises(HandlerError) as raised:
            after.rebuild_index()
        assert raised.value.code == "CATALOG_CORRUPT" and "backup restore" in raised.value.hint


def test_a_row_whose_number_is_no_count_goes_into_the_index_too(notes):
    """Another program may give a row any: SQLite numbers one from the last."""
    for number in (-(2**62), -1, 0):
        notes.execute("INSERT INTO notes (rowid, body) VALUES (?, 'plum')", (number,))
    notes.rebuild_index()
    assert _plums(notes) == 4 and notes.index_problem() is None


def test_a_file_that_takes_no_new_page_is_said_to_be_damaged_and_not_its_index(many):
    """A repair could not make the index either, so the refusal does not name it."""
    with Notes(many) as before:
        before.execute("CREATE TABLE gone (body TEXT)")
        before.execute("INSERT INTO gone SELECT hex(zeroblob(4000)) FROM notes LIMIT 100")
        before.execute("DROP TABLE gone")
    damage_page(many, None)
    with pytest.raises(HandlerError) as raised:
        Later(many).open()
    assert raised.value.code == "CATALOG_CORRUPT" and "backup restore" in raised.value.hint
    with Notes(many) as before:
        assert _plums(before) == 2500  # as before: what needs no new page goes on
        with pytest.raises(HandlerError) as raised:
            before.rebuild_index()
        assert raised.value.code == "CATALOG_CORRUPT"


@pytest.mark.parametrize("turn", [0, 1, 2])
def test_a_step_that_stops_halfway_leaves_the_index_there_was(many, monkeypatch, turn):
    turns = iter(range(turn))

    def stop(progress: object, n: int) -> None:
        if next(turns, None) is None:
            raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr("toft.core.sizes.Progress.add", stop)
        with pytest.raises(KeyboardInterrupt):
            Later(many).open()
    with Notes(many) as before:  # one of the second version it would refuse
        assert _plums(before) == 2500 and before.index_problem() is None
    with Later(many) as after:
        assert _plums(after) == 2500 and after.index_problem() is None
        assert after.one("SELECT count(*) AS n FROM notes") == {"n": 2500}


@pytest.mark.parametrize("room", [0, 1, 2, 5, 9])
def test_a_disk_that_fills_up_in_a_step_leaves_the_index_there_was(many, monkeypatch, room):
    def filled(self: Later, con: sqlite3.Connection, synchronous: str | None) -> None:
        super(Later, self)._set_up(con, synchronous)
        pages = con.execute("PRAGMA page_count").fetchone()[0]
        con.execute(f"PRAGMA max_page_count = {pages + room}")

    with monkeypatch.context() as patched:
        patched.setattr(Later, "_set_up", filled)
        with pytest.raises(HandlerError) as raised:
            Later(many).open()
        assert raised.value.code == "CATALOG_UNAVAILABLE"
    with Notes(many) as before:
        assert _plums(before) == 2500 and before.index_problem() is None
    with Later(many) as after:
        assert _plums(after) == 2500 and after.index_problem() is None


class Twice(Later):
    """And has a second table then."""

    INDEX = replace(
        Later.INDEX,
        marks="notes_marks",
        statements=(
            *Later.INDEX.statements,
            "CREATE VIRTUAL TABLE notes_marks USING fts5(body, detail = none, columnsize = 0)",
        ),
    )


def test_a_disk_that_is_full_at_a_drop_leaves_no_table_behind(many, monkeypatch):
    """SQLite takes the whole transaction back then, so whatever is written next stays."""

    def tables() -> list[str]:
        with Notes(many) as catalog:
            return [r["sql"] for r in catalog.query("SELECT sql FROM sqlite_master")]

    drop_index = Twice.execute

    def execute(catalog: Twice, sql: str, *args: object) -> object:
        if sql.startswith("DROP TABLE") and "notes_marks" in sql:
            catalog._con.execute("ROLLBACK")
            raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_UNAVAILABLE", "the disk is full")
        return drop_index(catalog, sql, *args)

    before = tables()
    with monkeypatch.context() as patched:
        patched.setattr(Twice, "execute", execute)
        with pytest.raises(HandlerError) as raised:
            Twice(many).open()
        assert raised.value.code == "CATALOG_UNAVAILABLE"
    assert tables() == before


@pytest.mark.parametrize(
    "sql, problem",
    [
        ("DROP TABLE notes_search", "the search index is missing"),
        ("DROP TRIGGER notes_search_add", "a trigger is missing"),
        ("DELETE FROM notes_search", "the search index holds other text than the notes"),
    ],
)
def test_an_index_out_of_step_is_named_and_rebuilt_from_the_rows(notes, sql, problem):
    notes.execute(sql)
    assert problem in (notes.index_problem() or "")
    notes.rebuild_index()
    assert notes.index_problem() is None
    notes.execute("INSERT INTO notes (body) VALUES ('pear')")
    assert notes.query("SELECT rowid FROM notes_search WHERE notes_search MATCH 'pear'")


def test_a_write_the_missing_index_fails_says_how_to_make_it_again(notes):
    notes.execute("DROP TABLE notes_search")
    with pytest.raises(HandlerError) as raised:
        notes.execute("INSERT INTO notes (body) VALUES ('pear')")
    assert raised.value.code == INDEX_STALE
    assert raised.value.message.endswith("is missing; the notes are whole")
    assert raised.value.hint == "Make it again from the notes: toft notes doctor --repair"


@pytest.mark.parametrize("part", ["data", "idx", "content", "docsize", "config"])
def test_an_index_with_a_part_gone_is_told_from_a_damaged_catalog_and_rebuilt(notes, part):
    """SQLite says of most of these that the file is damaged, or that the statement is wrong."""
    notes.execute(f"DROP TABLE notes_search_{part}")
    notes.close()  # an open one may still have what it read of the part
    with pytest.raises(HandlerError) as raised:
        notes.execute("INSERT INTO notes (body) VALUES ('pear')")
    assert raised.value.code == INDEX_STALE
    assert notes.index_problem() == "the search index is damaged"
    notes.rebuild_index()
    assert notes.index_problem() is None
    notes.execute("INSERT INTO notes (body) VALUES ('pear')")
    assert notes.query("SELECT rowid FROM notes_search WHERE notes_search MATCH 'pear'")


def test_a_read_only_catalog_checks_its_index_without_writing(tmp_path):
    """FTS5's integrity check is an INSERT, which a read-only catalog (personal's, read from
    a tenant) refuses: it is left out there, and the rest of the check still runs."""
    path = tmp_path / "notes.sqlite"
    with Notes(path) as catalog:
        catalog.execute("INSERT INTO notes (body) VALUES ('plum')")
    with Notes(path, read_only=True) as catalog:
        assert catalog.index_problem() is None
    with Notes(path) as catalog:
        catalog.execute("DELETE FROM notes_search")
    with Notes(path, read_only=True) as catalog:
        assert "holds other text than the notes" in (catalog.index_problem() or "")


# -- an index whose data was overwritten -------------------------------------------------------


def _other_word(number: int) -> str:
    """A word that no other number has, of letters alone."""
    return "".join(chr(ord("a") + int(digit)) for digit in f"{number * 7919 % 100_000:05}")


@pytest.fixture(scope="module")
def of_many_pages(tmp_path_factory):
    """A catalog whose index has some twenty pages in several parts, which each test copies."""
    path = tmp_path_factory.mktemp("pages") / "notes.sqlite"
    with Notes(path) as catalog:
        for start in range(0, 4000, 500):  # each transaction leaves a part of its own
            with catalog.transaction():
                for n in range(start, start + 500):
                    text = " ".join(_other_word(n * 5 + i) for i in range(5))
                    catalog.execute("INSERT INTO notes (body) VALUES (?)", (f"plum {text}",))
        catalog.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path


@pytest.fixture
def pages(of_many_pages, tmp_path):
    return Path(shutil.copyfile(of_many_pages, tmp_path / "notes.sqlite"))


DATA = "notes_search_data"
A_PART = "id > 1 << 37 AND length(block) > 2000"  # its leaves; 10 names the parts, 1 counts
OVERWRITTEN = {
    "every page zero": f"UPDATE {DATA} SET block = zeroblob(length(block)) WHERE id > 10",
    "a sector of each page zero": f"UPDATE {DATA} SET block = CAST(substr(block, 1, 1024) || "
    f"zeroblob(512) || substr(block, 1537) AS BLOB) WHERE {A_PART}",
    "pages in each other's place": f"UPDATE {DATA} SET block = (SELECT d.block FROM {DATA} d "
    f"WHERE d.id > {DATA}.id AND {A_PART.replace('id', 'd.id').replace('(block', '(d.block')} "
    f"ORDER BY d.id LIMIT 1) WHERE {A_PART} AND id < (SELECT max(id) FROM {DATA} WHERE {A_PART})",
    "letters of each page": f"UPDATE {DATA} SET block = CAST(substr(block, 1, 600) || "
    f"'{'j' * 16}' || substr(block, 617) AS BLOB) WHERE {A_PART}",
    "pages of text": f"UPDATE {DATA} SET block = 'overwritten' WHERE id > 10",
    "the list of its parts zero": f"UPDATE {DATA} SET block = zeroblob(length(block)) "
    "WHERE id = 10",
    "the list of its parts empty": f"UPDATE {DATA} SET block = x'00000000000000' WHERE id = 10",
    "where each word is gone": "DELETE FROM notes_search_idx",
    "where some words are gone": "DELETE FROM notes_search_idx WHERE pgno % 4 = 0",
}


def _found(catalog: Notes, text: str) -> int:
    """How many notes a search finds, as each module's catalog asks."""
    query = "SELECT rowid FROM notes_search WHERE notes_search MATCH ?"
    return len(catalog.sure(catalog.query(query, (fts_query(text, "example"),)), Typed([text])))


@pytest.mark.parametrize("how", OVERWRITTEN)
def test_a_search_of_overwritten_pages_never_says_that_there_is_nothing(pages, how):
    """FTS5 says nothing of these: it takes such a page for one without the word."""
    with contextlib.closing(sqlite3.connect(pages)) as con, con:
        con.execute(OVERWRITTEN[how])
    told = 0
    with Notes(pages) as catalog:
        for n in range(0, 20_000, 400):
            try:
                assert _found(catalog, _other_word(n)) == 1
            except HandlerError as exc:
                assert exc.code == INDEX_STALE and "is damaged; the notes are whole" in exc.message
                assert exc.hint == "Make it again from the notes: toft notes doctor --repair"
                told += 1
        assert told
        assert catalog.index_problem() == "the search index is damaged"
        catalog.rebuild_index()
        assert catalog.index_problem() is None
        assert all(_found(catalog, _other_word(n)) == 1 for n in range(0, 20_000, 400))
        assert catalog.one("SELECT count(*) AS n FROM notes") == {"n": 4000}


def test_the_starts_of_words_that_an_index_keeps_are_looked_up_too(tmp_path):
    """An index that is asked as a word is typed has the short ones in pages of their own."""

    class Quick(Notes):
        INDEX = replace(
            Notes.INDEX,
            statements=(
                "CREATE VIRTUAL TABLE notes_search USING fts5(body, prefix = '1 2 3')",
                *Notes.INDEX.statements[1:],
            ),
        )
        MIGRATIONS = (";\n".join(("CREATE TABLE notes (body TEXT)", *INDEX.statements)),)

    def found(catalog: Quick, start: str) -> list:
        rows = catalog.query(
            "SELECT rowid FROM notes_search WHERE notes_search MATCH ?", (f'"{start}"*',)
        )
        return catalog.sure(rows, Typed([start], starts=True))

    path = tmp_path / "notes.sqlite"
    with Quick(path) as catalog:
        with catalog.transaction():
            for n in range(1000):
                text = " ".join(_other_word(n * 5 + i) for i in range(5))
                catalog.execute("INSERT INTO notes (body) VALUES (?)", (text,))
        catalog.execute("INSERT INTO notes_search (notes_search) VALUES ('optimize')")
        assert all(found(catalog, start) for start in ("e", "ee", "eee"))
        assert not any(found(catalog, start) for start in ("z", "zz", "zzz", "abz"))
    with contextlib.closing(sqlite3.connect(path)) as con, con:
        con.execute(
            f"UPDATE {DATA} SET block = zeroblob(length(block)) WHERE id IN (SELECT (segid << 37)"
            " + (pgno >> 1) FROM notes_search_idx WHERE term >= x'31')"
        )
    with Quick(path) as catalog:
        assert _found(catalog, _other_word(3)) == 1  # the pages of whole words are as they were
        for start in ("e", "ee", "eee"):
            with pytest.raises(HandlerError, match="is damaged"):
                found(catalog, start)


def test_a_search_that_finds_something_reads_no_page_itself(pages, monkeypatch):
    """What most searches do costs what it did."""
    monkeypatch.setattr(index_pages, "misleads", lambda *_: pytest.fail("it read the pages"))
    with Notes(pages) as catalog:
        assert _found(catalog, _other_word(3)) == 1


def test_a_search_between_two_steps_of_a_merge_believes_the_index(tmp_path):
    """Until a merge is over the parts it takes from are still listed, each without the pages that
    were merged, or with none."""
    with Notes(tmp_path / "notes.sqlite") as catalog:
        for letter, numbers in (("a", range(300)), ("k", range(300, 1200))):
            with catalog.transaction():
                for n in numbers:
                    text = " ".join(letter + _other_word(n * 5 + i) for i in range(5))
                    catalog.execute("INSERT INTO notes (body) VALUES (?)", (text,))
        merge = "INSERT INTO notes_search (notes_search, rank) VALUES ('merge', ?)"
        for pages_at_a_time in (-1, *[1] * 8):
            catalog.execute(merge, (pages_at_a_time,))
            for word in ("0", "aa", "ab", "al", "k", "kc", "kz", "zz"):
                assert _found(catalog, word) == 0


def test_a_sound_index_is_believed_that_there_is_nothing(pages):
    with Notes(pages) as catalog:
        for word in ("plumb", "a", "zzz", "0", "\u4e00", _other_word(3) + "x"):
            assert _found(catalog, word) == 0
    with Notes(pages, read_only=True) as catalog:
        assert _found(catalog, "plumb") == 0


def test_an_empty_index_is_believed_too(tmp_path):
    with Notes(tmp_path / "notes.sqlite") as catalog:
        assert _found(catalog, "plum") == 0
        catalog.execute("INSERT INTO notes (body) VALUES ('plum')")
        catalog.execute("DELETE FROM notes_search")
        catalog.execute("INSERT INTO notes_search (notes_search) VALUES ('optimize')")
        assert _found(catalog, "plum") == 0


def test_a_read_only_catalog_says_so_too_and_how_its_owner_mends_it(pages):
    with contextlib.closing(sqlite3.connect(pages)) as con, con:
        con.execute(OVERWRITTEN["every page zero"])
    with Notes(pages, read_only=True) as catalog, pytest.raises(HandlerError) as raised:
        _found(catalog, "plum")
    assert raised.value.code == INDEX_STALE
    assert "toft --tenant personal notes doctor --repair" in (raised.value.hint or "")


def test_a_search_while_another_merges_the_index_believes_it(pages):
    """The pages are read at one moment: a merge replaces those that were named a moment before."""
    read = Notes.one

    def merged_meanwhile(self, sql, args=(), **kind):
        found = read(self, sql, args, **kind)
        if "id = 10" in sql:
            with Notes(pages) as other:
                other.execute("INSERT INTO notes_search (notes_search) VALUES ('optimize')")
        return found

    with Notes(pages) as catalog, pytest.MonkeyPatch.context() as patched:
        patched.setattr(Notes, "one", merged_meanwhile)
        assert _found(catalog, "plumb") == 0


@pytest.mark.parametrize("how", ["the list of its parts zero", "the list of its parts empty"])
def test_a_write_that_overwritten_data_refuses_names_the_index_and_its_repair(pages, how):
    """FTS5 gives a new part the number of one that is there, and SQLite says only that a rule of
    some table was broken."""
    with contextlib.closing(sqlite3.connect(pages)) as con, con:
        con.execute(OVERWRITTEN[how])
    with Notes(pages) as catalog:
        for write in (catalog.transaction, contextlib.nullcontext):
            with pytest.raises(HandlerError) as raised, write():
                catalog.execute("INSERT INTO notes (body) VALUES ('pear')")
            assert raised.value.code == INDEX_STALE
            assert raised.value.hint == "Make it again from the notes: toft notes doctor --repair"
        assert catalog.one("SELECT count(*) AS n FROM notes") == {"n": 4000}
        catalog.rebuild_index()
        catalog.execute("INSERT INTO notes (body) VALUES ('pear')")
        assert _found(catalog, "pear") == 1


def test_a_rule_of_the_rows_that_a_write_breaks_is_not_the_index(tmp_path):
    class Checked(Notes):
        MIGRATIONS = (*Notes.MIGRATIONS, "CREATE TABLE more (n INTEGER CHECK (n > 0) UNIQUE)")

    with Checked(tmp_path / "notes.sqlite") as catalog:
        for number, code in ((0, "CATALOG_CONSTRAINT"), (1, None), (1, "CATALOG_DUPLICATE")):
            try:
                catalog.execute("INSERT INTO more VALUES (?)", (number,))
            except HandlerError as exc:
                assert exc.code == code
            else:
                assert code is None


# -- one rule for finding words ----------------------------------------------------------------

# the cases the console's own (`console/src/marks.ts`) is held to as well
WORDS = json.loads(
    (Path(__file__).parents[3] / "console" / "tests" / "words.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("text, plain", WORDS["folded"])
def test_a_text_is_folded_to_letters_without_marks(text, plain):
    assert folded(text) == plain
    assert folded(plain) == plain  # what is folded once stays as it is


@pytest.mark.parametrize("text, typed, found", WORDS["found"])
def test_words_are_found_with_or_without_their_marks_in_any_order(text, typed, found):
    assert holds_words(text, folded_words(typed)) is found


@pytest.mark.parametrize("text, typed, found", WORDS["signs"])
def test_a_filter_looks_for_signs_when_nothing_else_was_typed(text, typed, found):
    assert holds_words(text, folded_words(typed)) is found


@pytest.mark.parametrize("word, plain", WORDS["bare"])
def test_a_word_that_was_copied_is_bare_of_the_signs_around_it(word, plain):
    assert bare(word) == plain


@pytest.mark.parametrize("text, typed, found", WORDS["found"])
def test_a_search_index_finds_what_a_filter_finds(text, typed, found):
    """FTS5's tokenizer strips the marks; `index_text` gives it the letters it leaves."""
    if not folded_words(typed) or folded(typed) in ("d", "\u0438"):
        return  # a filter finds a part of a word too
    con = sqlite3.connect(":memory:")
    con.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='unicode61 remove_diacritics 2')")
    con.execute(f"INSERT INTO t SELECT {index_text('?1')}", (text,))
    query = fts_query(typed, "example")
    assert bool(con.execute("SELECT 1 FROM t WHERE t MATCH ?", (query,)).fetchone()) is found


@pytest.mark.parametrize(
    "text, typed, same",
    [
        ("Đối soát", "đối", True),
        ("Đo\u0302\u0301i soát", "đối", True),  # written with loose marks
        ("Đối soát", "đo\u0302\u0301i", True),
        ("doi soat", "đối", False),
        ("đồi núi", "đối", False),
        ("Đối soát", "doi", True),  # typed without a mark: nothing to compare
        ("doi soat", "doi", True),
        ("Đối soat", "đối soát", False),  # each word that has one
        ("hoà bình", "hòa", True),  # the tone in its old place or its new one
        ("Hòa bình", "HOÀ", True),
        ("thủy", "thuỷ", True),
        ("hoá", "hòa", False),
        ("d", "đ", False),
        ("đơn_hàng_2026", "đơn_hàng", True),
        ("Straße", "Straße", True),
        ("Strasse", "Straße", False),
        ("cân đối", "đố", False),  # the start of a word is not the word
    ],
)
def test_a_text_that_has_the_marks_as_typed_is_told_from_one_that_has_not(text, typed, same):
    assert Typed(typed.split()).in_text(text) is same


@pytest.mark.parametrize("text", ["Đối soát hoà", "Đo\u0302\u0301i soa\u0301t ho\u0300a"])
def test_an_index_that_keeps_the_marks_tells_the_same(text):
    con = sqlite3.connect(":memory:")
    keeps = "detail=none, tokenize='unicode61 remove_diacritics 0'"
    con.execute(f"CREATE VIRTUAL TABLE t USING fts5(x, {keeps})")
    con.execute("INSERT INTO t VALUES (?)", (text,))
    for typed, starts, same in [
        ("đối hòa", False, True), ("ĐỐI", False, True), ("đồi", False, False),
        ("đố", False, False), ("đố", True, True), ("soá", True, True), ("đối soạt", False, False),
    ]:  # fmt: skip
        words = Typed(typed.split(), starts=starts)
        found = con.execute("SELECT 1 FROM t WHERE t MATCH ?", (words.query,)).fetchone()
        assert (bool(found), words.in_text(text)) == (same, same)


@pytest.mark.parametrize(
    "script",
    ["ガイド", "がい", "한국", "שָׁלוֹם", "مُحَمَّد", "أحمد", "ด้วย", "น้ำ", "हिन्दी", "क़लम",
     "👩\u200d💻", "Йод", "ἀρχή", "x\u0305y", "①②", "𝒜b"],
)  # fmt: skip
@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_a_word_of_any_script_beside_marks_makes_a_query_the_index_reads(script, form):
    """This index has no order of words, so a word that FTS5 reads as two is no phrase of it."""
    con = sqlite3.connect(":memory:")
    keeps = "detail=none, tokenize='unicode61 remove_diacritics 0'"
    con.execute(f"CREATE VIRTUAL TABLE t USING fts5(x, {keeps})")
    for typed in (f"Café{script}", f"{script}é", f"é {script}"):
        con.execute("INSERT INTO t VALUES (?)", (unicodedata.normalize(form, typed),))
        for starts in (False, True):
            words = Typed(search_words(typed, "e"), starts=starts)
            assert words
            query = "SELECT max(rowid) FROM t WHERE t MATCH ?"
            last = con.execute("SELECT max(rowid) FROM t").fetchone()
            assert con.execute(query, (words.query,)).fetchone() == last, typed
            assert words.in_text(unicodedata.normalize(form, typed)), typed


def test_the_start_of_a_word_is_told_by_its_marks_too():
    typed = Typed(["đố"], starts=True)
    assert typed.in_text("cân đối") and not typed.in_text("doi") and not typed.in_text("xđối")
    assert bool(typed) and not Typed(["doi", "2026"], starts=True)


# -- snippet_of --------------------------------------------------------------------------------


def test_a_snippet_marks_the_words_a_text_holds_where_most_of_them_are_near():
    sql = (
        "SELECT id, region -- all\nFROM orders\n" + "-- filler\n" * 50 + "WHERE region = :r AND day"
    )
    assert snippet_of("one two three", ["two"]) == "one **two** three"
    found = snippet_of(sql, ["region", "day", "WHERE"])
    assert found is not None
    assert "**WHERE** **region** = :r AND **day**" in found and "SELECT" not in found
    assert snippet_of(sql, ["nothing"]) is None and snippet_of("", ["x"]) is None


def test_a_snippet_is_of_the_place_where_the_most_of_the_words_stand_the_closest():
    before = "The load is due at the end of the month, as the owners of them said. "
    line = "Today the partition of the orders table is locked. "
    typed = ["the", "partition", "of", "the", "orders", "table"]
    found = snippet_of(before + line + before, typed, starts=True)
    assert found is not None
    assert found.split(HIGHLIGHT)[1] == "partition"  # and no small word long before it
    assert "**partition** **of** **the** **orders** **table** is locked" in found
    # as many of the words in both: where they are closer, and not the first
    far, near = "Orders are put, day by day, in a partition. ", "A partition of orders. "
    found = snippet_of(far + "Nothing of note. " * 9 + near, ["orders", "partition"])
    assert found is not None and found.endswith("A **partition** of **orders**. ")
    # of two such places, and of all that hold one word alone, the first, however long the word is
    assert snippet_of("Orders_daily, ord", ["ord"], starts=True) == "**Orders**_daily, **ord**"
    twice = snippet_of("One a b. " + "x " * 90 + "Two a b.", ["a", "b"])
    assert twice is not None and twice.startswith("One **a** **b**.")


def test_the_place_of_a_snippet_is_the_one_that_a_look_at_every_two_of_them_finds():
    rng = random.Random(138)
    for _ in range(400):
        said = rng.choices(["a", "bb", "ccc", "x", "xx", "x" * 30, "x" * 130], k=rng.randint(1, 60))
        found = [
            (sum(len(one) + 1 for one in said[:at]), word)
            for at, word in enumerate(said)
            if word in ("a", "bb", "ccc")
        ]
        places = [
            (-len({word for _, word in found[i : j + 1]}), found[j][0] - found[i][0], found[i][0])
            for i in range(len(found))
            for j in range(i, len(found))
            if i == j or found[j][0] + len(found[j][1]) <= found[i][0] + 120
        ]
        shown = snippet_of(" ".join(said), ["a", "bb", "ccc"])
        if not places:
            assert shown is None
            continue
        most, closest, start = min(places)
        assert shown is not None
        first = next(word for at, word in found if at == start)
        assert shown.split(HIGHLIGHT)[1] == first, (said, most, closest)
        before = " ".join(said)[:start]
        assert shown.split(HIGHLIGHT)[0] == (before if len(before) <= 60 else "…" + before[-59:])


@pytest.mark.parametrize(
    "word, marked",
    [
        ("ORDERS_daily", "**orders_daily**"),  # one word typed, two the tokenizer reads
        ("order", None),  # a whole word only
        ("don", "**Đơn**"),
        ("đơn", "**Đơn**"),
        ("hang", "**hàng**"),  # as the index: any case, any accent
        ("HÀNG", "**hàng**"),
        ("count(*)", "**COUNT**"),
        ("*", None),
        ('"', None),
        ("a.b", "**a . b**"),
    ],
)
def test_a_snippet_finds_a_word_as_the_index_reads_it(word, marked):
    text = "SELECT COUNT(*), a . b FROM orders_daily -- Đơn hàng"
    found = snippet_of(text, [word])
    assert found is None if marked is None else marked in found
    if found is not None:
        assert found.replace(HIGHLIGHT, "") == text


def test_a_snippet_of_a_text_full_of_the_word_is_short_and_quick():
    start = time.perf_counter()
    for text in ("a " * 500_000, "x" * 1_000_000, "a" + " " * 999_998 + "b", "é" * 1_000_000):
        found = snippet_of(text, ["a", "a b", "é"])
        assert found is None or len(found) < 600
    assert time.perf_counter() - start < 10  # FTS5's own snippet: minutes


LONG = "w" * 60
HITS = [
    ("the words before it say where it is, and **Ito** (Finance) asked for the churn", "**Ito**"),
    ("**Ito** (Finance) asked for the churn of 2025, and for that of each month before", "**Ito**"),
    (
        "what they said of it was long, and it ended as it began: with the name of **Ito**",
        "**Ito**",
    ),
    (f"before **{LONG}** after", "**w"),
    ("one **two** three **four** five **six** seven **eight** nine **ten** eleven", "**two**"),
    ("**" + "**, **".join(map(str, range(10, 40))) + "**", "**10**"),
]


@pytest.mark.parametrize(("snippet", "hit"), HITS)
def test_a_snippet_cut_to_any_width_shows_its_first_hit_whole_and_closes_every_mark(snippet, hit):
    for width in range(12, len(snippet) + 2):
        cut = narrowed(snippet, width)
        assert len(cut) <= width and hit in cut and cut.count(HIGHLIGHT) % 2 == 0, (width, cut)
        # what is left of it is its own text, and a cut is told at the end where it was made
        kept = cut.replace(CUT, "").replace(HIGHLIGHT, "")
        assert kept in snippet.replace(HIGHLIGHT, ""), cut
        plain = snippet.replace(HIGHLIGHT, "")
        assert cut.startswith(CUT) == (not plain.startswith(kept)), cut
        assert (CUT in cut[1:]) == (not plain.endswith(kept)), cut
    assert narrowed(snippet, len(snippet)) == snippet


def test_a_snippet_that_is_cut_uses_the_room_and_keeps_more_of_what_follows():
    text = "a " * 40 + "**Ito** " + "b " * 40
    cut = narrowed(text, 40)
    before, _, after = cut.partition("**Ito**")
    assert len(cut) == 40 and len(after) > 2 * len(before) > 8
    short = narrowed("a " * 40 + "**Ito** asked", 40)
    assert short.endswith("**Ito** asked") and len(short) == 40  # what follows needs no more
    assert narrowed(f"**{LONG}** after", 30) == f"**{'w' * 24}{CUT}**"  # one cut says it


def test_a_snippet_marks_the_start_of_a_word_while_it_is_typed():
    assert snippet_of("the reload of Orders_daily", ["ord"], starts=True) == (
        "the reload of **Orders**_daily"
    )
    assert snippet_of("reorder", ["ord"], starts=True) is None  # not the middle of one
    assert snippet_of("orders ord", ["ord"]) == "orders **ord**"


@pytest.mark.parametrize(
    "text, words, marked",
    [
        ("Đo\u0302\u0301i soa\u0301t", ["doi"], "**Đối** soát"),  # shown with its marks joined
        ("Đo\u0302\u0301i soa\u0301t", ["soat"], "Đối **soát**"),
        ("Straße\u0323 đ\u0323i số", ["di"], "Straß\u1eb9 **đ\u0323i** số"),
        ("İzmir Straße số 1", ["so", "strasse"], "İzmir **Straße** **số** 1"),
        ("\u1112\u1161\u11ab글 số", ["\ud55c글", "so"], "**\ud55c글** **số**"),
        ("한국 하나", ["\ud558나"], "한국 **하나**"),  # a syllable is not its first letter
        ("🚀 đơn 🚀", ["don"], "🚀 **đơn** 🚀"),
    ],
)
def test_what_is_marked_is_the_words_of_the_text_marks_and_all(text, words, marked):
    assert snippet_of(text, words) == marked


# What a hit shows is found again by the console in the text that opens, letter for letter
# (`console/src/found.ts`), so both are held to one table.
FOUND = json.loads(
    (Path(__file__).parents[3] / "console" / "tests" / "found.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case", FOUND, ids=lambda case: case["what"])
def test_a_snippet_is_what_the_console_finds_the_place_by(case):
    parts = [case["text"]] if isinstance(case["text"], str) else case["text"]
    text = "".join(part if isinstance(part, str) else part[0] * part[1] for part in parts)
    assert snippet_of(text, search_words(case["typed"], ""), starts=True) == case["snippet"]


# Words and signs that a reader of letters may part otherwise than another one: marks that stand by
# themselves, letters that fold to two, digits and figures of other scripts, the signs of a match.
ODD_WORDS = (
    "orders Orders_daily ORA-01555 customer_id 2026 1.5 a x İstanbul ısı straße STRASSE ẞ ﬁle Đối "
    "đơn hàng soát Đo\u0302\u0301i ho\u00e0 ho\u0300a 한국어 \u1112\u1161\u11ab ガラス "
    "カ\u3099ラス 👩‍💻 🇳🇴 שָׁלוֹם مَرْحَبًا ١٢٣ १२ Ⅷ ½ ² ΣΊΣΥΦΟΣ ς \u212b K e\u0301 \u0301 \u20dd "
    "q\u0323\u0307 नमस्ते ภาษาไทย 中文 ǆ ŉ ΐ ﬃ Ⓐ 𝒜 𐐀 и\u0306 ł æ \u0e33 \u0675 a\u0344 "
    "ὈΔΥΣΣΕΎΣ \u3164"
)
ODD_SIGNS = (
    *(" ", " ", " ", "\n", "\r\n", "\r", "\t", "  ", ", ", ". ", "-", "_", "", "*", "**", "***"),
    *(" *", "* ", "\ufe0f\u20e3 ", "\u094d", "\u00a0", "\u2028", "\u200b", "\u200d", "\u3000", "|"),
    *("\x1c", "\x85", "…", "\u00ad", "# ", "`"),
)
PAIRS = Path(__file__).parents[3] / "console" / "tests" / "foundpairs.json"


def random_pairs(chance: random.Random) -> Iterator[list[Any]]:
    """Texts and what is typed, each with the line that a hit shows of it, how many letters stand
    before that match, and how many matches there are."""

    all_words = ODD_WORDS.split()

    def word() -> str:
        one = "".join(chance.choices(all_words, k=2 if chance.random() < 0.15 else 1))
        if chance.random() < 0.2:
            return unicodedata.normalize(chance.choice(["NFD", "NFC"]), one)
        return chance.choice([one.upper(), one.lower(), one, one])

    while True:
        pool = [word() for _ in range(chance.randint(1, 8))]
        text = "".join(
            chance.choice(pool if chance.random() < 0.6 else [word()]) + chance.choice(ODD_SIGNS)
            for _ in range(chance.choice([3, 10, 40]))
        )
        some = [chance.choice(pool) for _ in range(chance.randint(1, 3))]
        typed = " ".join(one if chance.random() < 0.5 else one[:2] for one in some)
        with contextlib.suppress(HandlerError):  # there may be no letter in it
            words = search_words(typed, "")
            found = snippets._matches(unicodedata.normalize("NFC", text), words, True)
            at = snippets._best(found)[0][0] if found else None
            yield [text, typed, snippet_of(text, words, starts=True), at, len(found)]


def test_the_console_finds_the_same_place_in_random_texts():
    """`console/tests/found.test.ts` finds each again. Write them again, once one is another, with
    TOFT_WRITE_ANSWERS=1."""
    said = list(itertools.islice(random_pairs(random.Random(138)), 200))
    if os.environ.get("TOFT_WRITE_ANSWERS"):
        whole = "[\n" + ",\n".join(json.dumps(row) for row in said) + "\n]\n"
        PAIRS.write_text(whole, encoding="utf-8", newline="\n")
    assert json.loads(PAIRS.read_text(encoding="utf-8")) == said
    assert sum(snippet is not None for _, _, snippet, _, _ in said) > 130


def test_a_name_is_marked_whole():
    name = "Đối soát\nđơn " + "x" * 300 + " hàng"
    whole = f"**Đối** soát đơn {'x' * 300} **hàng**"
    assert highlighted(name, ["hang", "doi"]) == whole
    assert highlighted("cân đối", ["do"], starts=True) == "cân **đối**"
    assert highlighted("cân đối", ["do"]) is None


def test_a_mark_the_text_has_itself_is_not_taken_for_a_match():
    text = "**All** orders of **one** day"
    assert snippet_of(text, ["orders"]) == "All **orders** of one day"
