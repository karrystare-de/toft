"""`docs.edit`: a document in the person's own editor. What they save there is kept as the draft
while they write, and as a version when the editor ends; nothing they saved is lost when the
editor, toft or the text can't go on."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import toft.core.editor
from toft.core.tenant import toft_home

from .conftest import TEXT, new, ok, refused, runs, show

# What an editor does to the file it is given, by name. Each is a program of its own; a
# line in `log` says it ran.
EDITORS = {
    "types": "f.write_bytes(f.read_bytes() + 'Đà Nẵng 😀\\r\\nno end'.encode())",
    "looks": "pass",
    "saves utf-16": "f.write_bytes('typed'.encode('utf-16')) if first else f.write_bytes(b'typed')",
    "fails": "f.write_bytes(b'typed'); wait_kept(); sys.exit(3)",
    "saves twice": "f.write_bytes(b'one'); wait_kept(); f.write_bytes(b'two')",
}
PROGRAM = """
import sqlite3, sys, time
from pathlib import Path

f, log, catalog = Path(sys.argv[-1]), Path(sys.argv[1]), sys.argv[2]
first = not log.exists()
with log.open("a", encoding="utf-8") as out:
    out.write(f"{f.name}\\n")


def wait_kept():
    '''Until toft kept what was just saved as the draft.'''
    end = time.monotonic() + 60
    while time.monotonic() < end:
        db = sqlite3.connect(catalog)
        kept = [t for (t,) in db.execute("SELECT text FROM drafts")]
        db.close()
        if f.read_bytes().decode() in kept:
            return
        time.sleep(0.05)
    sys.exit("no draft was kept")


"""


@pytest.fixture
def editor(monkeypatch, tmp_path, terminal):
    """`editor(what)`: $EDITOR is a program that does `EDITORS[what]`; the path of its log."""

    def set_(what: str) -> Path:
        program, log = tmp_path / "an editor.py", tmp_path / "log"
        program.write_text(PROGRAM + EDITORS[what] + "\n", encoding="utf-8")
        catalog = toft_home() / "tenants" / "t" / "catalogs" / "docs.sqlite"
        monkeypatch.setenv("EDITOR", f'"{sys.executable}" "{program}" "{log}" "{catalog}"')
        return log

    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setattr(toft.core.editor, "EVERY_S", 0.05)
    return set_


@pytest.fixture
def terminal(monkeypatch):
    """stdin and stdout are a terminal. `terminal(line)`: what the person types next."""
    typed: list[str] = []
    monkeypatch.setattr("toft_docs.editing.at_terminal", lambda: True)
    monkeypatch.setattr("toft_docs.editing.answer", lambda question: typed.pop(0))
    return typed.append


def test_what_is_saved_in_the_editor_is_a_version_exactly(s, editor):
    id_ = new(s)
    log = editor("types")
    report = ok(s.dispatch("docs.edit", doc="extract by scn"))
    assert (report["id"], report["version"], report["new"]) == (id_, 2, True)
    assert show(s, id_)["text"] == TEXT + "Đà Nẵng 😀\r\nno end"
    assert show(s, id_)["draft"] is False
    assert log.read_text(encoding="utf-8") == "document.md\n"  # no title, no path
    assert runs()[-1][0] == "docs.edit" or ("docs.edit", None) in runs()
    assert not list(toft_home().rglob("document.md"))  # its copy is gone


def test_an_editor_that_changes_nothing_makes_no_version(s, editor, terminal):
    new(s)
    editor("looks")
    terminal("\n")  # it came back at once: is its window still open?
    result = s.dispatch("docs.edit", doc="Extract by SCN")
    assert ok(result)["new"] is False and show(s, "Extract by SCN")["versions"] == 1


def test_a_draft_is_what_the_editor_opens_and_its_end_is_one_version(s, editor):
    id_ = new(s)
    ok(s.dispatch("docs.draft", id=id_, text="a draft\n", base=1))
    editor("types")
    ok(s.dispatch("docs.edit", doc=id_))
    shown = show(s, id_)
    assert shown["text"] == "a draft\nĐà Nẵng 😀\r\nno end" and shown["versions"] == 2


def test_each_save_in_the_editor_is_kept_as_the_draft_and_the_last_as_one_version(s, editor):
    id_ = new(s)
    editor("saves twice")  # it waits until its first save is the draft
    ok(s.dispatch("docs.edit", doc=id_))
    assert (show(s, id_)["text"], show(s, id_)["versions"]) == ("two", 2)


def test_a_text_that_can_not_be_kept_opens_again_with_what_was_typed(s, editor, terminal, capsys):
    id_ = new(s)
    log = editor("saves utf-16")
    terminal("\n")
    ok(s.dispatch("docs.edit", doc=id_))
    assert show(s, id_)["text"] == "typed"
    assert log.read_text(encoding="utf-8").count("\n") == 2


def test_leaving_a_text_that_can_not_be_kept_says_why(s, editor, terminal):
    id_ = new(s)
    editor("saves utf-16")
    terminal("")  # end of input
    refused(s.dispatch("docs.edit", doc=id_), "FILE_NOT_UTF8")
    assert show(s, id_)["text"] == TEXT


def test_an_editor_that_fails_leaves_the_draft(s, editor):
    id_ = new(s)
    editor("fails")
    e = refused(s.dispatch("docs.edit", doc=id_), "EDITOR_FAILED")
    assert "3" in e.message and id_ in e.hint
    shown = show(s, id_)
    assert (shown["text"], shown["draft"], shown["versions"]) == ("typed", True, 1)


def test_a_document_changed_meanwhile_keeps_both_texts_and_says_so(s, editor, monkeypatch):
    id_ = new(s)
    editor("types")
    real = subprocess.Popen

    def elsewhere(*args, **kwargs):
        ok(s.dispatch("docs.save", doc=id_, text="another writer's"))
        return real(*args, **kwargs)

    monkeypatch.setattr(toft.core.editor.subprocess, "Popen", elsewhere)
    result = s.dispatch("docs.edit", doc=id_)
    (warning,) = result.warnings
    assert result.ok and warning.code == "CHANGED_MEANWHILE" and "docs diff" in warning.hint
    texts = [show(s, id_, from_version=n)["text"] for n in (1, 2, 3)]
    assert texts == [TEXT, "another writer's", TEXT + "Đà Nẵng 😀\r\nno end"]


def test_what_can_not_be_edited_is_refused_before_an_editor_opens(s, personal, editor, monkeypatch):
    new(personal, "Theirs")
    id_ = new(s, "Gone")
    ok(s.dispatch("docs.delete", doc=id_))
    log = editor("types")
    refused(s.dispatch("docs.edit", doc="personal:Theirs"), "PERSONAL_READ_ONLY")
    refused(s.dispatch("docs.edit", doc="Gone"), "DOCUMENT_TRASHED")
    refused(s.dispatch("docs.edit", doc="Nobody"), "DOCUMENT_NOT_FOUND")
    monkeypatch.setattr("toft_docs.editing.at_terminal", lambda: False)
    e = refused(s.dispatch("docs.edit", doc="Gone"), "NO_TERMINAL")
    assert "--text -" in e.hint
    assert not log.exists()


@pytest.mark.parametrize("value", [None, "", "no-such-editor-here --wait", '"unended'])
def test_no_editor_is_refused_with_how_to_set_one(s, terminal, monkeypatch, value):
    new(s)
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    if value is not None:
        monkeypatch.setenv("EDITOR", value)
    e = refused(s.dispatch("docs.edit", doc="Extract by SCN"), "NO_EDITOR")
    assert "EDITOR" in e.hint
    assert os.environ.get("EDITOR") == value
