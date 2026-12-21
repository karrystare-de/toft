"""Search over a catalog: the FTS5 query a person's words make, a snippet cut around its
matches, the limit check, and a search index found out of step and made again."""

from __future__ import annotations

import pytest

from toft.core.errors import HandlerError
from toft.core.search import (
    AROUND_CHARS,
    INDEX_STALE,
    MATCH_CHARS,
    IndexedCatalog,
    SearchIndex,
    bounded_snippet,
    check_limit,
    fts_query,
    phrase,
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
