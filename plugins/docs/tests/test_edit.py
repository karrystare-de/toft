"""`docs.edit`: a document in the person's own editor. What they save there is kept as the draft
while they write, and as a version when the editor ends; nothing they saved is lost when the
editor, toft or the text can't go on: what no document can take stays in a file."""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

import toft.core.editor
import toft_docs
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import toft_home
from toft.testing import inline_session, scope_not_registered

from .conftest import (
    FRIDAY,
    MODULES,
    MONDAY,
    TEXT,
    catalog_file,
    daily,
    new,
    ok,
    refused,
    rows,
    runs,
    show,
)  # fmt: skip

# What an editor does to the file it is given, by name. Each is a program of its own; a
# line in `log` says it ran.
EDITORS = {
    "types": "f.write_bytes(f.read_bytes() + 'Đà Nẵng 😀\\r\\nno end'.encode())",
    "looks": "pass",
    "looks for a while": "time.sleep(1)",
    "saves utf-16": "f.write_bytes('typed'.encode('utf-16')) if first else f.write_bytes(b'typed')",
    "fails": "f.write_bytes(b'typed'); wait_kept(); sys.exit(3)",
    "fails at once": "f.write_bytes(b'typed'); sys.exit(3)",
    "fails, nothing typed": "sys.exit(3)",
    "fails with utf-16": "f.write_bytes('typed'.encode('utf-16')); sys.exit(3)",
    "fails halfway": "f.write_bytes(b''); sys.exit(3)",
    "saves, then fails halfway": "f.write_bytes(b'typed'); wait_kept(); f.write_bytes(b'')\n"
    "sys.exit(3)",
    "empties": "f.write_bytes(b''); time.sleep(0.5)",
    "saves too much": "f.write_bytes(b'typed' * 9)",
    "removes it": "f.unlink()",
    "saves, then removes it": "f.write_bytes(b'typed'); wait_kept(); f.unlink()",
    "adds a word": "f.write_bytes(f.read_bytes() + b'typed')",
    "links": "f.write_bytes(b'see [[Orders]]')",
    "links, then fails": "f.write_bytes(b'see [[Orders]]'); wait_kept(); sys.exit(3)",
    "links, and fails at once": "f.write_bytes(b'see [[Orders]]'); sys.exit(3)",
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
    with log.open("a", encoding="utf-8") as out:
        out.write("NO DRAFT WAS KEPT\\n")  # the `editor` fixture fails the test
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
    yield set_
    log = tmp_path / "log"
    assert not log.exists() or "NO DRAFT WAS KEPT" not in log.read_text(encoding="utf-8")


@pytest.fixture
def terminal(monkeypatch):
    """stdin and stdout are a terminal. `terminal(line)`: what the person types next."""
    typed: list[str] = []
    monkeypatch.setattr("toft_docs.editing.at_terminal", lambda: True)
    monkeypatch.setattr("toft_docs.editing.answer", lambda question: typed.pop(0))
    return typed.append


@pytest.fixture
def meanwhile(monkeypatch):
    """`meanwhile(do)`: `do()` runs just before the editor does, as another process would."""

    def set_(do) -> None:
        real = subprocess.Popen

        def start(*args, **kwargs):
            do()
            return real(*args, **kwargs)

        monkeypatch.setattr(toft.core.editor.subprocess, "Popen", start)

    return set_


def left_in(said: str) -> bytes:
    """What the file holds that toft said it left a text in: a later session's sweep of what
    calls leave behind did not take it."""
    with inline_session(modules=MODULES) as later:
        ok(later.dispatch("docs.list"))
    (path,) = re.findall(r"in the file (.+?\.md)", said)
    assert Path(path).is_relative_to(toft_home() / "tenants" / "t" / "files")
    return Path(path).read_bytes()


def test_what_is_saved_in_the_editor_is_a_version_exactly(s, editor):
    id_ = new(s)
    log = editor("types")
    report = ok(s.dispatch("docs.edit", doc="extract by scn"))
    assert (report["id"], report["version"], report["new"]) == (id_, 2, True)
    assert show(s, id_)["text"] == TEXT + "Đà Nẵng 😀\r\nno end"
    assert show(s, id_)["draft"] is False
    assert log.read_text(encoding="utf-8") == "document.md\n"  # no title, no path
    assert ("docs.edit", None) in runs()
    assert not list(toft_home().rglob("document.md"))  # its copy is gone


def test_it_opens_from_a_preset_too(s, editor):
    id_ = new(s)
    kept = {"name": "write", "operation": "docs.edit", "params": {"doc": id_}}
    assert s.dispatch("runs.preset_save", **kept).ok
    editor("types")
    report = ok(s.dispatch("runs.preset_run", name="write", params={"doc": id_}))
    assert (report["version"], report["ran"]) == (2, "docs.edit")
    assert show(s, id_)["text"] == TEXT + "Đà Nẵng 😀\r\nno end"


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


def test_a_save_within_a_step_of_the_disk_s_clock_is_kept_as_the_draft_too(
    s, editor, monkeypatch, coarse_disk
):
    """The file has the size and the time it had, on a disk that keeps times in whole seconds."""
    drafts = []

    def saves_twice(command, file, folder, meanwhile):
        for text in (b"one", b"two"):
            coarse_disk.save(Path(folder) / file, text)
            meanwhile()
            drafts.extend(rows("SELECT text FROM drafts"))
        return 0

    monkeypatch.setattr("toft_docs.editing.run_editor", saves_twice)
    editor("looks")
    ok(s.dispatch("docs.edit", doc=new(s)))
    assert drafts == [("one",), ("two",)]


def test_a_text_that_can_not_be_kept_opens_again_with_what_was_typed(s, editor, terminal, capsys):
    id_ = new(s)
    log = editor("saves utf-16")
    terminal("\n")
    ok(s.dispatch("docs.edit", doc=id_))
    assert show(s, id_)["text"] == "typed"
    assert log.read_text(encoding="utf-8").count("\n") == 2


def test_leaving_a_text_that_can_not_be_kept_says_why_and_leaves_it_in_a_file(s, editor, terminal):
    id_ = new(s)
    editor("saves utf-16")
    terminal("")  # end of input
    e = refused(s.dispatch("docs.edit", doc=id_), "FILE_NOT_UTF8")
    assert left_in(e.hint) == "typed".encode("utf-16")
    assert show(s, id_)["text"] == TEXT


def test_a_file_that_the_editor_has_emptied_to_write_it_is_no_draft(
    s, editor, terminal, monkeypatch
):
    """Most editors empty the file first. What they write then may be no text that can be kept."""

    def caught_halfway(command, file, folder, meanwhile):
        for written in (b"", "typed".encode("utf-16")):
            (Path(folder) / file).write_bytes(written)
            meanwhile()
        return 0

    monkeypatch.setattr("toft_docs.editing.run_editor", caught_halfway)
    id_ = new(s)
    editor("looks")
    terminal("")  # end of input
    e = refused(s.dispatch("docs.edit", doc=id_), "FILE_NOT_UTF8")
    assert left_in(e.hint) == "typed".encode("utf-16")
    assert show(s, id_)["text"] == TEXT


def test_an_editor_that_ends_halfway_through_a_save_takes_nothing_that_was_saved_before(s, editor):
    id_ = new(s)
    editor("saves, then fails halfway")
    e = refused(s.dispatch("docs.edit", doc=id_), "EDITOR_FAILED")
    assert "left an empty file" in e.hint and "is the draft" in e.hint
    assert show(s, id_)["text"] == "typed"


def test_an_editor_that_ends_halfway_through_its_first_save_leaves_the_document_as_it_was(
    s, editor
):
    id_ = new(s)
    editor("fails halfway")
    e = refused(s.dispatch("docs.edit", doc=id_), "EDITOR_FAILED")
    assert "left an empty file" in e.hint and "draft" not in e.hint
    assert show(s, id_)["text"] == TEXT


def test_a_text_that_was_emptied_in_the_editor_is_a_version_when_it_ends(s, editor):
    id_ = new(s)
    editor("empties")
    ok(s.dispatch("docs.edit", doc=id_))
    assert (show(s, id_)["text"], show(s, id_)["versions"]) == ("", 2)


def test_a_text_whose_file_can_not_be_moved_is_copied(s, editor, monkeypatch):
    new(s)
    editor("fails with utf-16")

    def held(self, source):
        raise PermissionError(13, "a program holds it open")

    monkeypatch.setattr(ScopedPath, "replace_from", held)
    e = refused(s.dispatch("docs.edit", doc="Extract by SCN"), "EDITOR_FAILED")
    assert left_in(e.hint) == "typed".encode("utf-16")


@pytest.mark.parametrize("does", ["adds a word", "fails with utf-16"])
def test_the_first_edit_tells_that_the_librarys_scope_has_no_artifact(s, editor, monkeypatch, does):
    """What can't be kept is put there, so it is made before anything is typed."""
    id_ = new(s)
    editor(does)
    told = scope_not_registered(monkeypatch)
    done = s.dispatch("docs.edit", doc=id_)
    assert done.ok is (does != "fails with utf-16")
    told(done, "library")


def test_the_doctor_shows_a_text_left_in_a_file_until_it_is_deleted(s, editor):
    new(s)
    editor("fails with utf-16")
    said = refused(s.dispatch("docs.edit", doc="Extract by SCN"), "EDITOR_FAILED").hint
    (path,) = re.findall(r"in the file (.+?\.md)", said)
    (warning,) = s.dispatch("docs.doctor").warnings
    assert warning.code == "DOCUMENT_TEXT_UNSAVED" and path in warning.hint
    Path(path).unlink()
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


def test_a_text_too_long_is_left_in_a_file(editor, terminal):
    with inline_session(modules=MODULES, docs=toft_docs.DocsConfig(max_text_bytes=44)) as s:
        id_ = new(s, text="short")
        editor("saves too much")
        terminal("")
        e = refused(s.dispatch("docs.edit", doc=id_), "TEXT_TOO_LARGE")
    assert left_in(e.hint) == b"typed" * 9


def test_the_text_of_a_document_deleted_meanwhile_is_left_in_a_file(s, editor, terminal, meanwhile):
    id_ = new(s)
    editor("types")
    terminal("")
    meanwhile(lambda: ok(s.dispatch("docs.delete", doc=id_)))
    e = refused(s.dispatch("docs.edit", doc=id_), "DOCUMENT_TRASHED")
    assert left_in(e.hint) == (TEXT + "Đà Nẵng 😀\r\nno end").encode()


def test_a_text_refused_before_its_editor_can_not_start_again_is_left_in_a_file(
    s, editor, terminal, monkeypatch
):
    id_ = new(s)
    editor("saves utf-16")
    terminal("\n")
    real, started = subprocess.Popen, []

    def once(*args, **kwargs):
        if started:
            raise PermissionError(13, "not now")
        started.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(toft.core.editor.subprocess, "Popen", once)
    e = refused(s.dispatch("docs.edit", doc=id_), "EDITOR_FAILED")
    assert left_in(e.hint) == "typed".encode("utf-16")


def test_an_editor_may_move_the_file_away_while_toft_reads_it(s, editor, terminal, monkeypatch):
    """As some editors save: the old file aside, a new one in its place. On Windows a file read
    as Python opens it would refuse that, and the editor would say it could not save."""
    real, saves = ScopedPath.open, []

    def open_(self, mode="r", **kwargs):
        opened = real(self, mode, **kwargs)
        if mode == "rb" and self.name == "document.md" and not saves:
            path = Path(self.os_path_to_write())
            path.rename(path.with_name("document.md~"))
            path.write_bytes(b"typed")
            saves.append(self.name)
        return opened

    id_ = new(s)
    editor("looks")
    terminal("")
    monkeypatch.setattr(ScopedPath, "open", open_)
    ok(s.dispatch("docs.edit", doc=id_))
    assert saves and show(s, id_)["text"] == "typed"


def test_a_file_that_goes_while_toft_looks_at_it_ends_nothing(s, editor, terminal, monkeypatch):
    """As an editor saves: the old file is deleted just when toft looks whether it was saved. On
    Windows its path then leads to NTFS's own folder of deleted files, so out of the scope."""
    real, looks = ScopedPath.stat, []

    def stat(self):
        if self.name == "document.md" and log.exists() and not looks:  # the editor has started
            looks.append(self.name)
            raise HandlerError(ErrorCategory.PERMISSION, "PATH_OUTSIDE_SCOPE", "out", "in")
        return real(self)

    monkeypatch.setattr(ScopedPath, "stat", stat)
    id_ = new(s)
    log = editor("saves twice")
    ok(s.dispatch("docs.edit", doc=id_))
    assert looks and show(s, id_)["text"] == "two"


def test_a_file_that_was_not_saved_is_not_read_again_and_again(s, editor, terminal, monkeypatch):
    """On Windows no program can put a file over one that is being read, so toft reads it only
    after a save, and once at the end."""
    real, reads = ScopedPath.open, []

    def open_(self, mode="r", **kwargs):
        if mode == "rb" and self.name == "document.md":
            reads.append(mode)
        return real(self, mode, **kwargs)

    monkeypatch.setattr(ScopedPath, "open", open_)
    id_ = new(s)
    editor("looks for a while")
    terminal("")
    ok(s.dispatch("docs.edit", doc=id_))
    assert len(reads) <= 2 and show(s, id_)["text"] == TEXT


def test_an_editor_that_removes_the_file_changes_nothing_and_leaves_none(s, editor, terminal):
    id_ = new(s)
    editor("removes it")
    terminal("")
    e = refused(s.dispatch("docs.edit", doc=id_), "FILE_NOT_FOUND")
    assert ".md" not in e.hint
    assert (show(s, id_)["text"], show(s, id_)["versions"]) == (TEXT, 1)


def test_an_editor_that_saves_then_removes_the_file_leaves_the_draft(s, editor, terminal):
    id_ = new(s)
    editor("saves, then removes it")
    terminal("")
    e = refused(s.dispatch("docs.edit", doc=id_), "FILE_NOT_FOUND")
    assert f"is the draft: toft docs show {id_}" in e.hint
    assert (show(s, id_)["text"], show(s, id_)["draft"]) == ("typed", True)


def test_an_editor_that_fails_leaves_the_draft(s, editor):
    id_ = new(s)
    editor("fails")
    e = refused(s.dispatch("docs.edit", doc=id_), "EDITOR_FAILED")
    assert "3" in e.message and f"is the draft: toft docs show {id_}" in e.hint
    shown = show(s, id_)
    assert (shown["text"], shown["draft"], shown["versions"]) == ("typed", True, 1)


def test_an_editor_that_fails_with_nothing_typed_says_that_nothing_changed(s, editor):
    id_ = new(s)
    editor("fails, nothing typed")
    e = refused(s.dispatch("docs.edit", doc=id_), "EDITOR_FAILED")
    assert "draft" not in e.hint and "Nothing was changed" in e.hint
    assert (show(s, id_)["text"], show(s, id_)["draft"]) == (TEXT, False)


def test_an_editor_that_fails_on_a_document_changed_meanwhile_keeps_both_texts(
    s, editor, meanwhile
):
    id_ = new(s)
    editor("fails at once")
    meanwhile(lambda: ok(s.dispatch("docs.save", doc=id_, text="another writer's")))
    e = refused(s.dispatch("docs.edit", doc=id_), "EDITOR_FAILED")
    assert "is the draft" not in e.hint and f"toft docs diff {id_} 2 3" in e.hint
    texts = [show(s, id_, from_version=n)["text"] for n in (1, 2, 3)]
    assert texts == [TEXT, "another writer's", "typed"]


def test_what_an_editor_that_fails_saved_in_another_encoding_is_left_in_a_file(s, editor):
    id_ = new(s)
    editor("fails with utf-16")
    e = refused(s.dispatch("docs.edit", doc=id_), "EDITOR_FAILED")
    assert "is the draft" not in e.hint and "UTF-8" in e.hint
    assert left_in(e.hint) == "typed".encode("utf-16")


@pytest.mark.parametrize("theirs", [False, True])
def test_ctrl_c_in_the_editor_keeps_what_was_saved_and_says_where(
    s, editor, meanwhile, monkeypatch, capsys, theirs
):
    id_ = new(s)
    editor("fails at once")
    process, real = subprocess.Popen, subprocess.Popen.wait
    if theirs:
        meanwhile(lambda: ok(s.dispatch("docs.save", doc=id_, text="another writer's")))

    def pressed(self, timeout=None):
        real(self, timeout=60)
        raise KeyboardInterrupt

    monkeypatch.setattr(process, "wait", pressed)
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("docs.edit", doc=id_)
    shown, said = show(s, id_), capsys.readouterr().err
    assert (shown["text"], shown["draft"]) == ("typed", not theirs)
    assert ("docs diff" if theirs else "is the draft") in said


def test_ctrl_c_at_the_question_leaves_the_text_in_a_file(s, editor, terminal, monkeypatch, capsys):
    id_ = new(s)
    editor("saves utf-16")

    def pressed(question):
        raise KeyboardInterrupt

    monkeypatch.setattr("toft_docs.editing.answer", pressed)
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("docs.edit", doc=id_)
    assert left_in(capsys.readouterr().err) == "typed".encode("utf-16")


def test_a_level_with_no_place_to_leave_a_text_is_refused_before_the_editor_opens(s, editor):
    new(s)
    ok(s.dispatch("storage.create", scope="mine"))  # as one named before docs kept the name
    with closing(sqlite3.connect(catalog_file(module="storage"))) as con:
        con.execute("UPDATE scopes SET name = 'library' WHERE name = 'mine'")
        con.commit()
    log = editor("types")
    e = refused(s.dispatch("docs.edit", doc="Extract by SCN"), "SCOPE_EXISTS")
    assert "toft storage rename library" in e.hint
    assert not log.exists()


@pytest.mark.parametrize("text", ["a \0 b\n", "\ufeffa mark in front\n", "\ufeff\ufefftwo"])
def test_a_nul_or_a_mark_the_document_has_itself_is_no_change_and_stays(s, editor, terminal, text):
    id_ = new(s, text=text)
    editor("looks")
    terminal("\n")
    assert ok(s.dispatch("docs.edit", doc=id_))["new"] is False
    editor("adds a word")
    assert ok(s.dispatch("docs.edit", doc=id_))["version"] == 2
    assert show(s, id_)["text"] == text + "typed"


def test_a_document_changed_meanwhile_keeps_both_texts_and_says_so(s, editor, meanwhile):
    id_ = new(s)
    editor("types")
    meanwhile(lambda: ok(s.dispatch("docs.save", doc=id_, text="another writer's")))
    result = s.dispatch("docs.edit", doc=id_)
    (warning,) = result.warnings
    assert result.ok and warning.code == "CHANGED_MEANWHILE" and "docs diff" in warning.hint
    texts = [show(s, id_, from_version=n)["text"] for n in (1, 2, 3)]
    assert texts == [TEXT, "another writer's", TEXT + "Đà Nẵng 😀\r\nno end"]


@pytest.mark.parametrize(
    ("what", "changed_meanwhile"),
    # no draft is kept when another writer saved meanwhile: nothing to wait for before it fails
    [
        ("links", False),
        ("links", True),
        ("links, then fails", False),
        ("links, and fails at once", True),
    ],
)
def test_what_was_written_in_the_editor_is_linked(s, editor, meanwhile, what, changed_meanwhile):
    orders, stock = new(s, "Orders"), new(s, "Stock")
    id_ = new(s, "A", "text")
    editor(what)
    if changed_meanwhile:
        meanwhile(lambda: ok(s.dispatch("docs.save", doc=id_, text="see [[Stock]]")))
    s.dispatch("docs.edit", doc=id_)
    found = ok(s.dispatch("artifacts.related", id=id_, direction="out"))["links"]
    last = show(s, id_, from_version=show(s, id_)["latest"])["text"]
    named = {name for name in ("Orders", "Stock") if f"[[{name}]]" in last}
    assert {row["id"] for row in found} == {{"Orders": orders, "Stock": stock}[n] for n in named}
    assert bool(named) == (what == "links" or changed_meanwhile)
    assert ok(s.dispatch("docs.doctor"))["found"] == 0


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


def test_a_page_that_asks_again_gets_the_text_only_when_it_was_edited(s):
    id_ = new(s)
    first = show(s, id_)
    assert show(s, id_, unless_edit=first["edit"]) == {**first, "text": None}
    s.dispatch("docs.rename", doc=id_, to="Another title").raise_for_error()
    again = show(s, id_, unless_edit=first["edit"])  # what else changed is told all the same
    assert (again["title"], again["text"]) == ("Another title", None)
    drafted = ok(s.dispatch("docs.draft", id=id_, text="b", base=first["edit"]))
    assert show(s, id_, unless_edit=first["edit"])["text"] == "b"
    ok(s.dispatch("docs.save", doc=id_))
    after = show(s, id_, unless_edit=drafted["edit"])
    assert after["draft"] is False and after["latest"] == 2
    refused(s.dispatch("docs.show", doc=id_, unless_edit=1, from_version=1), "INVALID_PARAMS")


@pytest.mark.parametrize("undone", [False, True])
def test_lines_carried_over_while_the_editor_is_open_are_in_its_text_too(
    s, on, editor, meanwhile, undone
):
    on(FRIDAY)
    ok(s.dispatch("docs.save", doc=daily(s)["id"], text="- [ ] Ask Ana\n"))
    on(MONDAY)
    id_ = daily(s)["id"]
    editor("types")

    def carry() -> None:
        done = ok(s.dispatch("docs.daily_carry"))
        if undone:
            ok(s.dispatch("docs.undo", run_id=done["undo"]))

    meanwhile(carry)
    done = ok(s.dispatch("docs.edit", doc=id_))
    text = show(s, id_)["text"]
    assert text.endswith("Đà Nẵng 😀\r\nno end") and done["version"] == show(s, id_)["latest"]
    assert ("- [ ] Ask Ana" in text) is not undone
