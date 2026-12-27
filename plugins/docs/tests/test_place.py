"""`docs.place`: where the cursor of a document was last, so that its page opens there."""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from datetime import timedelta

import pytest

from toft.core import catalog

from .conftest import MONDAY, catalog_file, new, ok, refused, rows, runs, show


def place(s, doc: str, line: int, letter: int = 0):
    return s.dispatch("docs.place", id=doc, line=line, letter=letter)


def test_a_document_says_where_its_cursor_was_last_and_that_is_no_run(s):
    doc = new(s)
    before, had = show(s, doc), runs()
    assert before["place"] is None
    assert ok(place(s, doc, 3, 7)) == {"id": doc, "line": 3, "letter": 7}
    ok(place(s, doc, 2))
    after = show(s, doc)
    assert after["place"] == {"line": 2, "letter": 0}
    assert {**after, "place": None} == before  # neither its text, nor when that was changed
    assert runs() == had
    assert rows("SELECT * FROM places") == [(doc, 2, 0)]


def test_an_older_text_has_no_place(s):
    doc = new(s)
    ok(place(s, doc, 3))
    assert show(s, doc, from_version=1)["place"] is None


@pytest.mark.parametrize(
    ("line", "letter"), [(0, 0), (-1, 0), (1, -1), (2**40, 0), (1, 2**70), ("one", 0), (1, "x")]
)
def test_only_numbers_that_can_be_a_place_are_kept(s, line, letter):
    doc = new(s)
    refused(place(s, doc, line, letter), "INVALID_PARAMS")
    assert show(s, doc)["place"] is None


def test_it_goes_with_its_document(s, on):
    on(MONDAY)
    doc = new(s)
    ok(place(s, doc, 3))
    ok(s.dispatch("docs.delete", doc=doc))
    assert show(s, doc)["place"] == {"line": 3, "letter": 0}
    on(MONDAY + timedelta(days=40))
    assert ok(s.dispatch("docs.gc"))["deleted"] == 1
    assert rows("SELECT count(*) FROM places") == [(0,)]


def test_a_document_that_is_not_there_has_none(s):
    refused(place(s, "01MAENN4PR486KWMXGZ5NGHNR0", 1), "DOCUMENT_NOT_FOUND")


def test_personals_is_kept_by_personal_alone(s, personal):
    doc = new(personal)
    e = refused(place(s, f"personal:{doc}", 2), "PERSONAL_READ_ONLY")
    assert "ersonal" in f"{e.message}{e.hint}"
    assert show(personal, doc)["place"] is None


def test_a_catalog_that_another_process_writes_is_not_waited_for(s):
    """The page only wants to keep a place, and its next calls stand behind this one."""
    doc = new(s)
    with closing(sqlite3.connect(catalog_file(), autocommit=True)) as other:
        other.execute("BEGIN IMMEDIATE")
        began = time.monotonic()
        refused(place(s, doc, 3), "CATALOG_BUSY")
        assert time.monotonic() - began < catalog.BUSY_TIMEOUT_MS / 1000 / 2
    ok(place(s, doc, 4))
    assert show(s, doc)["place"] == {"line": 4, "letter": 0}
