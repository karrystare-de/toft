"""Adding a file to the library: its title, where it is stored, a copy or a move, the same file
again, and what is refused before anything is copied."""

from __future__ import annotations

import hashlib
import os
from datetime import timedelta
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.scoped_paths import OutsidePath
from toft.storage import copying
from toft.storage.configs import StorageConfig
from toft.testing import inline_session, scope_not_registered
from toft_docs import clock, library_incoming

from .conftest import MODULES, new, ok, refused, rows, runs
from .library import PDF, PNG, SLIDES, add, files, folder, stored


@pytest.fixture
def pdf(tmp_path) -> Path:
    """`Downloads/Kafka paper.pdf`, outside TOFT_HOME."""
    path = tmp_path / "Downloads" / "Kafka paper.pdf"
    path.parent.mkdir()
    path.write_bytes(PDF)
    return path


def artifact(s, id_):
    return ok(s.dispatch("artifacts.get", id=id_))


def test_the_first_file_tells_that_the_librarys_scope_has_no_artifact(s, pdf, monkeypatch):
    told = scope_not_registered(monkeypatch)
    done = s.dispatch("docs.library_add", file=str(pdf))
    assert done.ok and stored() == [PDF]
    told(done, "library")
    pdf.write_bytes(SLIDES)
    add(s, pdf, title="slides")  # which tells nothing: its folder is there by now


def test_a_file_becomes_a_library_file_and_stays_where_it_is(s, pdf):
    before = pdf.read_bytes(), pdf.stat().st_mtime_ns
    result = s.dispatch(
        "docs.library_add", file=str(pdf), source="https://kafka.apache.org/paper", tags=["kafka"],
        description="The first paper",
    )  # fmt: skip
    made = ok(result)
    assert (made["title"], made["type"], made["kind"]) == ("Kafka paper.pdf", "PDF", "pdf")
    assert (made["bytes"], made["added"], made["moved"]) == (len(PDF), True, False)
    assert made["embed"] == "![[Kafka paper.pdf]]" and result.artifacts == (made["id"],)
    about = artifact(s, made["id"])
    assert (about["type"], about["name"], about["kind"]) == (
        "library_file", "Kafka paper.pdf", "pdf",
    )  # fmt: skip
    assert (about["tags"], about["description"]) == (["kafka"], "The first paper")
    assert (pdf.read_bytes(), pdf.stat().st_mtime_ns) == before
    path = Path(made["path"])
    assert path.read_bytes() == PDF and folder() in path.parents and path.name == pdf.name
    ((source, sha256),) = files("source, sha256")
    assert (source, sha256) == ("https://kafka.apache.org/paper", hashlib.sha256(PDF).hexdigest())
    scope = ok(s.dispatch("storage.show", scope="library"))
    assert scope["owner"] == "docs"


def test_a_file_with_no_source_given_keeps_where_it_was(s, pdf):
    add(s, pdf)
    ((source,),) = files("source")
    assert source.endswith(f"Downloads{os.sep}Kafka paper.pdf") and str(Path.home()) not in source


def test_a_move_takes_the_file_into_the_library(s, pdf):
    made = add(s, pdf, mode="move")
    assert made["moved"] is True and not pdf.exists() and stored() == [PDF]


@pytest.mark.parametrize("mode", ["copy", "move"])
@pytest.mark.parametrize("first", [True, False])
def test_a_dry_run_says_what_it_would_add_and_adds_nothing(s, pdf, mode, first):
    if not first:
        add(s, _beside(pdf, "a.png", PNG))
    there = files(), ok(s.dispatch("storage.list"))["scopes"]
    said = ok(s.dispatch("docs.library_add", file=str(pdf), mode=mode, dry_run=True))
    assert (said["title"], said["bytes"], said["id"]) == ("Kafka paper.pdf", len(PDF), None)
    assert (said["dry_run"], said["would_prompt"]) == (True, False)
    assert pdf.exists() and stored() == ([] if first else [PNG])
    assert (files(), ok(s.dispatch("storage.list"))["scopes"]) == there


@pytest.fixture
def small(monkeypatch):
    """A session whose copies ask above 10 bytes and never go over 200."""
    config = StorageConfig(copy_warn_bytes=10, max_copy_bytes=200)
    with inline_session(modules=MODULES, storage=config) as session:
        yield session


def answer(monkeypatch, said):
    asked = []
    monkeypatch.setattr(copying, "interactive", lambda: True)
    monkeypatch.setattr(library_incoming, "ask", lambda text: asked.append(text) or said)
    return asked


@pytest.mark.parametrize("why", ["it lost its file", "its 30 days are over"])
def test_one_in_the_trash_that_can_not_come_back_is_no_file_that_is_there(s, pdf, monkeypatch, why):
    old = add(s, pdf)
    ok(s.dispatch("docs.library_delete", file=old["id"]))
    if why == "it lost its file":
        Path(old["path"]).unlink()
    else:
        now = clock.now()
        monkeypatch.setattr(clock, "now", lambda: now + timedelta(days=31))
    new_one = add(s, pdf)
    assert new_one["added"] and new_one["id"] != old["id"]
    assert Path(new_one["path"]).read_bytes() == pdf.read_bytes()


@pytest.mark.parametrize("mode", ["copy", "move"])
@pytest.mark.parametrize("operation", ["library_add", "library_put_back"])
def test_a_file_that_changes_while_its_owner_is_asked_is_not_put_back(
    small, pdf, monkeypatch, mode, operation
):
    """It is read before the question, and copied after it."""
    made = add(small, pdf)
    Path(made["path"]).unlink()

    def ask(_: str) -> str:
        pdf.write_bytes(PDF.swapcase())
        return "y"

    monkeypatch.setattr(library_incoming, "same_disk", lambda *_: False)
    monkeypatch.setattr(copying, "interactive", lambda: True)
    monkeypatch.setattr(library_incoming, "ask", ask)
    more = (
        {"file": str(pdf)} if operation == "library_add" else {"file": made["id"], "path": str(pdf)}
    )
    refused(small.dispatch(f"docs.{operation}", mode=mode, **more), "SOURCE_CHANGED")
    assert stored() == [] and pdf.read_bytes() == PDF.swapcase()


@pytest.mark.parametrize("mine", [True, False])
def test_a_move_of_another_users_file_is_a_copy_so_it_asks_too(small, pdf, monkeypatch, mine):
    """A rename keeps its owner, who could change it later."""
    was = pdf.stat().st_ino
    answer(monkeypatch, "y")
    if not mine:
        monkeypatch.setattr(os, "getuid", lambda: 12_345, raising=False)
    planned = small.dispatch("docs.library_add", file=str(pdf), mode="move", dry_run=True)
    assert ok(planned)["would_prompt"] is not mine
    made = add(small, pdf, mode="move", confirm=True)
    assert made["moved"] and not pdf.exists() and stored() == [PDF]
    assert (os.stat(made["path"]).st_ino == was) is mine


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_large_copy_asks_first_and_no_adds_nothing(small, pdf, monkeypatch, mode):
    monkeypatch.setattr(library_incoming, "same_disk", lambda *_: False)
    asked = answer(monkeypatch, "n")
    add(small, _beside(pdf, "tiny.txt", b"tiny"))  # not asked for
    assert asked == []
    assert ok(small.dispatch("docs.library_add", file=str(pdf), mode=mode, dry_run=True))[
        "would_prompt"
    ]
    e = refused(small.dispatch("docs.library_add", file=str(pdf), mode=mode), "COPY_NOT_CONFIRMED")
    assert "--confirm" in e.hint and "--dry-run" in e.hint and "copy-in" not in e.hint
    assert len(asked) == 1 and pdf.exists() and len(files()) == 1 and stored() == [b"tiny"]
    verb = "Move" if mode == "move" else "Copy"
    assert asked[0].startswith(f"{verb} {len(PDF)} B from ") and "into the library?" in asked[0]
    assert not list(folder().glob("*/Kafka*"))
    add(small, pdf, mode=mode, confirm=True)
    assert len(asked) == 1 and len(files()) == 2


def _beside(path, name, data):
    other = path.with_name(name)
    other.write_bytes(data)
    return other


def test_a_dry_run_in_a_level_with_no_library_says_whether_it_would_ask(small, pdf, monkeypatch):
    answer(monkeypatch, "n")
    said = ok(small.dispatch("docs.library_add", file=str(pdf), dry_run=True))
    assert said["would_prompt"] is True
    said = ok(small.dispatch("docs.library_add", file=str(pdf), dry_run=True, confirm=True))
    assert said["would_prompt"] is False


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_copy_over_the_limit_is_refused_and_a_move_on_one_disk_is_not(small, pdf, dry_run):
    pdf.write_bytes(PDF * 9)
    e = refused(
        small.dispatch("docs.library_add", file=str(pdf), confirm=True, dry_run=dry_run),
        "COPY_TOO_LARGE",
    )
    assert "max_copy_bytes" in e.hint
    moved = ok(small.dispatch("docs.library_add", file=str(pdf), mode="move", dry_run=dry_run))
    assert moved["bytes"] == len(PDF) * 9


# -- titles ----------------------------------------------------------------------------------


def test_a_title_another_one_has_is_refused_and_a_name_gets_a_number(s, pdf, tmp_path):
    first = add(s, pdf)["id"]
    other = _beside(pdf, "Notes.txt", b"notes")
    for title in ("Kafka paper.pdf", "KAFKA PAPER.pdf"):
        e = refused(
            s.dispatch("docs.library_add", file=str(other), title=title), "LIBRARY_FILE_EXISTS"
        )
        assert first in e.hint and "--title" in e.hint
    assert len(files()) == 1 and stored() == [PDF]
    titles = []
    for n in range(3):
        again = tmp_path / str(n) / pdf.name
        again.parent.mkdir()
        again.write_bytes(PDF + str(n).encode())
        titles.append(add(s, again)["title"])
    assert titles == ["Kafka paper (2).pdf", "Kafka paper (3).pdf", "Kafka paper (4).pdf"]


def test_a_document_may_have_the_title_which_is_a_warning(s, pdf):
    note = new(s, "Kafka paper.pdf")
    doc = new(s, "Plan", text="![[Kafka paper.pdf]] of [[Kafka paper.pdf]]")
    for dry_run in (True, False):
        done = s.dispatch("docs.library_add", file=str(pdf), dry_run=dry_run)
        assert done.ok and done.report["title"] == "Kafka paper.pdf"
        assert [w.code for w in done.warnings] == ["TITLE_SHARED"] and done.warnings[0].hint
    assert done.report["embed"] == "![[Kafka paper.pdf]]"
    found = ok(s.dispatch("artifacts.related", id=doc, direction="out"))["links"]
    assert {one["id"] for one in found} == {note, done.report["id"]}


def test_an_embed_of_a_name_with_brackets_still_names_it(s, pdf):
    made = add(s, _beside(pdf, "a [draft].pdf", PDF))
    assert made["embed"] == r"![[a \[draft\].pdf]]"
    doc = new(s, "Plan", text=made["embed"])
    (link,) = ok(s.dispatch("artifacts.related", id=doc, direction="out"))["links"]
    assert link["id"] == made["id"]


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("@home.pdf", "home.pdf"),
        ("personal\u00a0plan.pdf", "personal plan.pdf"),
        ("caf\u0065\u0301.pdf", "caf\u00e9.pdf"),
        ("a" * 230 + ".pdf", "a" * 196 + ".pdf"),
        (".gitignore", ".gitignore"),
        ("no ending", "no ending"),
    ],
)
def test_a_name_that_no_title_can_be_makes_one_all_the_same(s, pdf, name, title):
    made = ok(s.dispatch("docs.library_put", value=PDF, name=name))
    assert made["title"] == title
    assert files("name") == [(name,)]


@pytest.mark.parametrize(
    "name", ["CON.pdf", "nul", "a:b?.pdf", "x" * 300 + ".pdf", "ends in a dot.", "a/../b.pdf", ""]
)
def test_a_name_no_disk_takes_is_stored_under_one_that_is(s, name):
    made = ok(s.dispatch("docs.library_put", value=PDF, name=name))
    path = Path(made["path"])
    assert path.read_bytes() == PDF and len(path.name.encode()) <= 120
    assert path.parent.parent == folder()


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"title": "personal:Paper"}, "PERSONAL_READ_ONLY"),
        ({"title": ""}, "INVALID_PARAMS"),
        ({"title": "two\nlines"}, "INVALID_PARAMS"),
        ({"title": "password=hunter2secret"}, "SECRET_IN_TEXT"),
        ({"source": "two\nlines"}, "INVALID_PARAMS"),
        ({"source": "postgresql://me:hunter2secret@db/x"}, "SECRET_IN_TEXT"),
        ({"tags": ["a//b"]}, "INVALID_PARAMS"),
        ({"description": "token=ghp_abcdefghijklmnopqrstuvwxyz0123456789"}, "SECRET_IN_TEXT"),
    ],
)
def test_what_can_not_be_kept_is_refused_before_anything_is_copied(s, pdf, params, code):
    e = refused(s.dispatch("docs.library_add", file=str(pdf), mode="move", **params), code)
    assert "hunter2" not in f"{e.message}{e.hint}"
    assert pdf.exists() and not folder().exists()


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_folder_and_a_file_that_is_not_there_are_refused(s, tmp_path, mode):
    inner = tmp_path / "folder"
    inner.mkdir()
    e = refused(s.dispatch("docs.library_add", file=str(inner), mode=mode), "NOT_A_FILE")
    assert "toft storage copy-in" in e.hint
    refused(s.dispatch("docs.library_add", file=str(tmp_path / "no.pdf"), mode=mode),
            "FILE_NOT_FOUND")  # fmt: skip
    assert not folder().exists()


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_link_is_copied_as_its_file_and_never_moved(s, pdf, tmp_path, dry_run):
    link = tmp_path / "link.pdf"
    try:
        link.symlink_to(pdf)
    except OSError:
        pytest.skip("no right to make a symlink here")
    e = refused(
        s.dispatch("docs.library_add", file=str(link), mode="move", dry_run=dry_run),
        "MOVE_SOURCE_HAS_LINKS",
    )
    assert "copy-in" not in e.hint and link.is_symlink() and pdf.exists()
    assert add(s, link, dry_run=dry_run)["bytes"] == len(PDF)


def test_a_scope_of_the_owners_that_has_the_librarys_name_is_said(s, pdf):
    import sqlite3
    from contextlib import closing

    from .conftest import catalog_file

    ok(s.dispatch("storage.create", scope="mine"))
    with closing(sqlite3.connect(catalog_file(module="storage"))) as con:
        con.execute("UPDATE scopes SET name = 'library' WHERE name = 'mine'")
        con.commit()
    for dry_run in (True, False):
        e = refused(
            s.dispatch("docs.library_add", file=str(pdf), mode="move", dry_run=dry_run),
            "SCOPE_EXISTS",
        )
        assert "toft storage rename library" in e.hint and pdf.exists()


# -- the same file ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_the_same_file_is_stored_once(s, pdf, mode):
    first = add(s, pdf)
    other = _beside(pdf, "download (1).pdf", PDF)
    result = s.dispatch("docs.library_add", file=str(other), mode=mode, title="Mine", tags=["x"])
    assert result.status is Status.SUCCESS
    (warning,) = result.warnings
    assert warning.code == "LIBRARY_FILE_THERE" and first["id"] in warning.hint
    assert "title, tags" in warning.message
    assert (result.report["id"], result.report["added"]) == (first["id"], False)
    assert result.report["embed"] == first["embed"] and result.report["path"] == first["path"]
    assert other.exists() and result.report["moved"] is False
    assert len(files()) == 1 and stored() == [PDF]


def test_files_of_one_size_are_two_files(s, pdf):
    add(s, pdf)
    assert add(s, _beside(pdf, "b.pdf", PDF[:-1] + b" "))["added"] is True


def test_the_file_of_one_whose_stored_file_is_gone_puts_it_back(s, pdf):
    made = add(s, pdf)
    Path(made["path"]).unlink()
    dry = s.dispatch("docs.library_add", file=str(pdf), dry_run=True)
    assert "would be back" in dry.warnings[0].message and stored() == []
    result = s.dispatch("docs.library_add", file=str(pdf))
    assert [w.code for w in result.warnings] == ["LIBRARY_FILE_THERE"]
    assert "back" in result.warnings[0].message
    assert result.report["id"] == made["id"] and stored() == [PDF] and len(files()) == 1


def test_one_that_was_edited_in_its_folder_is_no_longer_the_same_file(s, pdf):
    made = add(s, pdf)
    Path(made["path"]).write_bytes(PDF + b"annotated")
    again = add(s, pdf)
    assert again["added"] is True and again["id"] != made["id"]
    assert stored() == sorted([PDF, PDF + b"annotated"])


# -- what goes wrong halfway -----------------------------------------------------------------


@pytest.mark.parametrize("at", ["artifacts.register", "row"])
@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_file_that_can_not_be_listed_stays_where_it_is(s, pdf, monkeypatch, at, mode):
    from toft.artifacts.owners import Register
    from toft.core.errors import ErrorCategory, HandlerError
    from toft_docs.catalog import DocsCatalog

    def fails(*_, **__):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_LOCKED", "busy", "Try again.")

    if at == "row":
        monkeypatch.setattr(DocsCatalog, "add_library_file", fails)
    else:
        monkeypatch.setattr(Register, "run", fails)
    e = refused(s.dispatch("docs.library_add", file=str(pdf), mode=mode), "CATALOG_LOCKED")
    assert ok(s.dispatch("artifacts.find", type="library_file"))["artifacts"] == []
    assert pdf.exists() and stored() == [] and "Try again" in e.hint


def test_a_file_that_changes_while_it_is_copied_is_not_kept(s, pdf, monkeypatch):
    real = copying.CopyIn.copied

    def copied(self, *args):
        done = real(self, *args)
        pdf.write_bytes(PDF * 2)
        return done

    monkeypatch.setattr(copying.CopyIn, "copied", copied)
    refused(s.dispatch("docs.library_add", file=str(pdf)), "SOURCE_CHANGED")
    assert stored() == [] and pdf.read_bytes() == PDF * 2


def test_a_move_whose_original_stays_says_so(s, pdf, monkeypatch):
    monkeypatch.setattr(library_incoming, "same_disk", lambda *_: False)

    def held(self, same):
        raise PermissionError

    monkeypatch.setattr(OutsidePath, "unlink_if", held)
    result = s.dispatch("docs.library_add", file=str(pdf), mode="move")
    assert result.status is Status.PARTIAL, result.errors
    (left,) = result.errors
    assert left.code == "ORIGINAL_KEPT" and left.hint and "Kafka" not in left.message
    assert result.report["moved"] is False and result.report["id"]
    assert pdf.exists() and stored() == [PDF]


# -- bytes from a program --------------------------------------------------------------------


def test_the_bytes_of_a_paste_are_a_library_file_too(s):
    made = ok(s.dispatch("docs.library_put", value=PNG, name="Pasted image.png"))
    assert (made["title"], made["type"], made["added"]) == ("Pasted image.png", "PNG image", True)
    assert stored() == [PNG] and files("source") == [(None,)]
    again = s.dispatch("docs.library_put", value=bytearray(PNG), name="Pasted image.png")
    assert again.report["id"] == made["id"] and len(files()) == 1


@pytest.mark.parametrize("value", ["text", 3])
def test_a_value_that_is_no_bytes_is_refused(s, value):
    refused(s.dispatch("docs.library_put", value=value, name="a.png"), "INVALID_PARAMS")
    refused(s.dispatch("docs.library_put", name="a.png"), "VALUE_REQUIRED")


def test_the_type_is_what_the_bytes_say(s, pdf):
    assert add(s, _beside(pdf, "photo.png", b"MZ\0\1"))["type"] == "not the PNG image its name says"
    assert add(s, _beside(pdf, "Q3.pptx", SLIDES))["type"] == "PPTX file"


# -- what history keeps ----------------------------------------------------------------------


def test_run_history_has_no_name_no_title_and_no_place_of_a_file(s, tmp_path):
    path = tmp_path / "zanzibar-folder" / "quokka report.pdf"
    path.parent.mkdir()
    path.write_bytes(PDF)
    add(s, path, title="Wombat numbers", source="platypus library", tags=["narwhal"])
    add(s, _beside(path, "kakapo.png", PNG), mode="move")
    ok(s.dispatch("docs.library_put", value=SLIDES, name="axolotl.pptx"))
    s.dispatch("docs.library_add", file=str(tmp_path / "zanzibar-folder" / "echidna.pdf"))
    kept = "\n".join(map(str, rows("SELECT * FROM runs", module="runs")))
    for word in ("zanzibar", "quokka", "Wombat", "platypus", "narwhal", "kakapo", "axolotl",
                 "echidna"):  # fmt: skip
        assert word not in kept, word
    assert "docs.library_add" in str(runs())
