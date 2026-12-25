"""Search over a catalog: the FTS5 query a person's words make, a snippet cut around its
matches, the limit check, and a search index found out of step and made again."""

from __future__ import annotations

import time

import pytest

from toft.core.errors import HandlerError
from toft.core.search import (
    AROUND_CHARS,
    HIGHLIGHT,
    INDEX_STALE,
    MATCH_CHARS,
    IndexedCatalog,
    SearchIndex,
    bounded_snippet,
    check_limit,
    fts_query,
    has_words,
    phrase,
    snippet_of,
    wanted_words,
    without_accents,
)


def test_each_word_is_a_quoted_phrase_and_every_word_must_match():
    assert fts_query('ORA-01031 NEAR a* "x', "toft x search y") == (
        '"ORA-01031" AND "NEAR" AND "a*" AND """x"'
    )
    assert fts_query("a\x00b", "e") == '"a" AND "b"'  # a control character splits words
    assert fts_query("Straße", "e", term=lambda w: f"({phrase(w)} OR x)") == '("Straße" OR x)'


def test_no_word_is_invalid_params_with_the_example():
    with pytest.raises(HandlerError) as raised:
        fts_query(" \t\x01 ", "toft lookups search VND")
    assert raised.value.code == "INVALID_PARAMS"
    assert raised.value.hint == "Pass the words: toft lookups search VND"


def test_a_snippet_keeps_a_few_words_around_each_match():
    assert bounded_snippet("a  **VND**\n b") == "a **VND** b"  # short: on one line, whole
    big = bounded_snippet("x" * 5000 + " **VND** " + "y" * 5000 + " **USD** " + "z" * 5000)
    assert big.count("**VND**") == 1 and big.count("**USD**") == 1
    assert len(big) <= 3 * AROUND_CHARS + 2 * len("**VND**")
    assert big.startswith("…") and big.endswith("…")
    word = bounded_snippet("**" + "z" * 5000 + "**")
    assert word == "**" + "z" * (MATCH_CHARS - 1) + "…**"
    assert len(bounded_snippet("**open " + "w" * 5000)) <= MATCH_CHARS + AROUND_CHARS + 4


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_below_1_is_refused(limit):
    with pytest.raises(HandlerError) as raised:
        check_limit(limit)
    assert (raised.value.code, raised.value.message) == ("INVALID_PARAMS", "`limit` is below 1")
    check_limit(1)


TRIGGERS = ("notes_search_add",)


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
            "INSERT INTO notes_search (rowid, body) SELECT rowid, body FROM notes",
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


@pytest.mark.parametrize(
    "text, folded",
    [("ĐÀ Nẵng", "đa nang"), ("na\u0306\u0303ng", "nang"), ("STRASSE", "strasse"),
     ("straße", "strasse"), ("한국어", "한국어"), ("a_b-1", "a_b-1")],
)  # fmt: skip
def test_a_text_without_accents_is_what_the_search_index_reads(text, folded):
    assert without_accents(text) == folded


@pytest.mark.parametrize(
    "typed, text",
    [("snapshot ora-01555", "ORA-01555: snapshot too old"),  # in any order, in any case
     ("DONG", "Đông đảo"), ("đà", "da nang"), ("nang", "na\u0306\u0303ng"), ("lo.or", "lo.order"),
     ("%  _", "100% a_b"), ("  ", "a text without a word that is looked for holds them all"),
     ("한국", "한국어"), ("größe", "GRÖSSE Größe")],
)  # fmt: skip
def test_a_text_has_the_words_that_were_typed(typed, text):
    assert has_words(text, wanted_words(typed))


@pytest.mark.parametrize(
    "typed, text",
    [("ora 01556", "ORA-01555"), ("two words", "two only"), ("strasse", "straße"), ("a", "")],
)
def test_a_text_that_misses_one_of_the_words_has_not_got_them(typed, text):
    assert not has_words(text, wanted_words(typed))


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
        ("don", None),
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


def test_a_mark_the_text_has_itself_is_not_taken_for_a_match():
    text = "**All** orders of **one** day"
    assert snippet_of(text, ["orders"]) == "All **orders** of one day"
