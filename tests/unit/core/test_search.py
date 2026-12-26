"""Search over a catalog: the FTS5 query a person's words make, a snippet cut around its
matches, the limit check, and a search index found out of step and made again."""

from __future__ import annotations

import itertools
import json
import sqlite3
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.search import (
    AROUND_CHARS,
    HIGHLIGHT,
    INDEX_STALE,
    MATCH_CHARS,
    IndexedCatalog,
    SearchIndex,
    Typed,
    check_limit,
    folded,
    folded_words,
    fts_query,
    highlighted,
    holds_words,
    index_text,
    phrase,
    snippet_of,
)


def test_each_word_is_a_quoted_phrase_and_every_word_must_match():
    assert fts_query('ORA-01031 NEAR a* "x', "toft x search y") == (
        '"ORA-01031" AND "NEAR" AND "a*" AND """x"'
    )
    assert fts_query("a\x00b", "e") == '"a" AND "b"'  # a control character splits words
    assert fts_query("Straße", "e", term=lambda w: f"({phrase(w)} OR x)") == '("Strasse" OR x)'


def test_marks_with_no_letter_are_no_word():
    assert fts_query("\u0301 launch", "e") == '"launch"'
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
    """Notes whose second migration makes the search index again, in a larger way."""

    INDEX = replace(
        Notes.INDEX,
        statements=(
            "CREATE VIRTUAL TABLE notes_search USING fts5(body, tokenize = 'trigram')",
            Notes.INDEX.statements[1],
        ),
    )
    MIGRATIONS = (*Notes.MIGRATIONS, "")

    def migrated(self, version: int) -> None:
        if version == 2:
            self.make_index_again()


@pytest.fixture
def many(tmp_path):
    """A catalog of 2,500 notes that has not had `Later`'s second migration."""
    path = tmp_path / "notes.sqlite"
    with Notes(path) as catalog, catalog.transaction():
        for n in range(2500):
            catalog.execute("INSERT INTO notes (body) VALUES (?)", (f"plum number {n}",))
    return path


def _plums(catalog: Notes) -> int:
    found = "SELECT count(*) AS n FROM notes_search WHERE notes_search MATCH 'plum'"
    return catalog.one(found)["n"]


@pytest.mark.parametrize("turn", [0, 1, 2])
def test_a_step_that_stops_halfway_leaves_the_index_there_was(many, monkeypatch, turn):
    turns = iter(range(turn))

    def stop(progress: object, n: int) -> None:
        if next(turns, None) is None:
            raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr("toft.core.search.Progress.add", stop)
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


def test_a_name_is_marked_whole():
    name = "Đối soát\nđơn " + "x" * 300 + " hàng"
    whole = f"**Đối** soát đơn {'x' * 300} **hàng**"
    assert highlighted(name, ["hang", "doi"]) == whole
    assert highlighted("cân đối", ["do"], starts=True) == "cân **đối**"
    assert highlighted("cân đối", ["do"]) is None


def test_a_mark_the_text_has_itself_is_not_taken_for_a_match():
    text = "**All** orders of **one** day"
    assert snippet_of(text, ["orders"]) == "All **orders** of one day"
