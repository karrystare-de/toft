"""A document's calls made again, and kept as presets (`toft runs rerun`, `preset_save`): history
keeps no word of a document, so its title and text are asked for each time, and no preset has
them."""

from __future__ import annotations

import io
import sys

from toft.contracts import ExecutionResult
from toft.core.tenant import toft_home

from .conftest import new, ok, refused, show

TITLE, TEXT = "Marker-title-7b1", "marker-text-7b2\ntwo"


def save(s, name: str, operation: str, **params) -> ExecutionResult:
    return s.dispatch("runs.preset_save", name=name, operation=operation, params=params)


def test_a_save_made_again_asks_for_the_document_and_its_text(s):
    id_ = new(s, TITLE)
    first = s.dispatch("docs.save", doc=id_, text=TEXT).run_id
    error = refused(s.dispatch("runs.rerun", run_id=first), "MISSING_PARAMS")
    assert "`doc`" in error.message and "`text`" in error.message
    again = s.dispatch("runs.rerun", run_id=first, params={"doc": "@last", "text": "three\r\n"})
    assert ok(again)["version"] == 3 and show(s, id_)["text"] == "three\r\n"


def test_a_preset_has_no_word_of_the_document(s):
    """The kind it has when none is given is no word of the owner's: nothing asks for it."""
    kept = save(s, "new-note", "docs.new", title=TITLE, text=TEXT, tags=["Marker-tag"])
    assert kept.ok, kept.errors
    assert set(kept.report["asks_for"]) == {"title", "text", "tags"}
    refused(save(s, "marker-tag", "docs.new", title=TITLE, tags=["Marker-tag"]), "SECRET_IN_TEXT")
    files = [p.read_bytes().lower() for p in toft_home().rglob("*.sqlite*")]
    assert files and not any(b"marker-" in data for data in files)
    given = {"title": "Weekly", "kind": "note", "text": "a\n", "tags": None}
    made = ok(s.dispatch("runs.preset_run", name="new-note", params=given))
    assert show(s, made["id"])["text"] == "a\n"


def test_a_text_for_a_call_made_again_may_be_piped_in(cli, monkeypatch):
    cli("docs", "new", TITLE)
    cli("docs", "save", TITLE, "--text", TEXT)
    data = "# Đà Nẵng \U0001f600\r\n\r\nno end".encode()
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="cp1252"))
    code, _, err = cli("runs", "rerun", "@last-run", "@last", "--text", "-")
    assert code == 0, err
    _, out, _ = cli("docs", "show", "@last")
    assert "# Đà Nẵng \U0001f600" in out and "no end" in out


def test_an_edit_made_again_says_that_it_needs_a_terminal(s):
    new(s, TITLE)
    save(s, "write", "docs.edit", doc=TITLE)
    error = refused(s.dispatch("runs.preset_run", name="write", doc=TITLE), "INVALID_PARAMS")
    assert "params" in error.hint
    given = {"doc": TITLE}
    refused(s.dispatch("runs.preset_run", name="write", params=given), "NO_TERMINAL")
