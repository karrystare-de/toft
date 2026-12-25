"""A Markdown file from outside toft: copied in as it is, moved only when asked, and refused when
its text can't be read as UTF-8."""

from __future__ import annotations

import codecs
import os
import sys
import tracemalloc

import pytest

import toft_docs
from toft.contracts import Status
from toft.core.scoped_paths import OutsidePath
from toft.testing import folder_link, inline_session

from .conftest import TEXT, new, ok, refused, show, titles


@pytest.fixture
def file(tmp_path):
    """`notes/SOP extract.md`, outside TOFT_HOME, as an editor on Windows wrote it."""
    folder = tmp_path / "notes"
    folder.mkdir()
    path = folder / "SOP extract.md"
    path.write_bytes(b"# SOP\r\n\r\n\xc4\x90\xc3\xa0 N\xe1\xba\xb5ng  \r\nno end")
    return path


def test_a_file_becomes_a_document_and_stays_where_it_is(s, file):
    before = file.read_bytes(), file.stat().st_mtime_ns
    result = s.dispatch("docs.add", file=str(file), kind="runbook", tags=["oracle"])
    made = ok(result)
    assert (made["title"], made["kind"], made["moved"]) == ("SOP extract", "runbook", False)
    assert result.artifacts == (made["id"],)
    shown = show(s, made["id"])
    assert shown["text"].encode() == before[0] and shown["tags"] == ["oracle"]
    assert (file.read_bytes(), file.stat().st_mtime_ns) == before
    refused(s.dispatch("docs.add", file=str(file)), "DOCUMENT_EXISTS")
    assert ok(s.dispatch("docs.add", file=str(file), title="Again"))["title"] == "Again"


def test_a_move_deletes_the_file_once_its_text_is_kept(s, file):
    text = file.read_bytes()
    made = ok(s.dispatch("docs.add", file=str(file), mode="move"))
    assert made["moved"] is True and not file.exists()
    assert show(s, made["id"])["text"].encode() == text


def test_a_move_that_is_refused_leaves_the_file(s, file):
    new(s, "SOP extract")
    refused(s.dispatch("docs.add", file=str(file), mode="move"), "DOCUMENT_EXISTS")
    refused(s.dispatch("docs.add", file=str(file), mode="move", kind="nope"), "KIND_UNKNOWN")
    assert file.exists() and titles(s.dispatch("docs.list")) == ["SOP extract"]


@pytest.mark.parametrize("how", ["changed", "held", "saved again", "changed, saved again"])
def test_a_move_keeps_a_file_that_changed_or_can_not_be_deleted(s, file, monkeypatch, how):
    """What an editor saves in the file while the document is made, or while the file is looked
    at a last time before it is deleted, stays."""
    real, was = OutsidePath.unlink_if, file.read_bytes()

    def unlink_if(self, same):
        if how == "held":
            raise PermissionError
        if how.startswith("changed"):
            file.write_text("changed since", encoding="utf-8")

        def saved_again(opened):
            if how.endswith("saved again"):
                file.write_text("saved again", encoding="utf-8")
            return same(opened)

        return real(self, saved_again)

    monkeypatch.setattr(OutsidePath, "unlink_if", unlink_if)
    result = s.dispatch("docs.add", file=str(file), mode="move")
    assert result.status is Status.PARTIAL
    (left,) = result.errors
    assert left.code == "ORIGINAL_KEPT" and left.hint and "SOP" not in f"{left.message}{left.hint}"
    assert result.report["moved"] is False
    assert show(s, result.report["id"])["text"].startswith("# SOP")
    texts = sorted(path.read_bytes().decode() for path in file.parent.iterdir())
    assert (
        texts
        == {
            "held": [was.decode()],
            "changed": ["changed since"],
            "saved again": ["saved again"],
            "changed, saved again": ["changed since", "saved again"],
        }[how]
    )
    if len(texts) == 2:
        (aside,) = [path.name for path in file.parent.iterdir() if path != file]
        assert left.hint.split("ending in ")[1].startswith(aside[-32:])


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_link_is_read_and_never_moved(s, file, tmp_path, mode):
    link = tmp_path / "link.md"
    try:
        link.symlink_to(file)
    except OSError:
        pytest.skip("no right to make a symlink here")
    result = s.dispatch("docs.add", file=str(link), mode=mode)
    if mode == "copy":
        assert show(s, ok(result)["id"])["text"].startswith("# SOP")
    else:
        refused(result, "MOVE_SOURCE_HAS_LINKS")
    assert link.is_symlink() and file.exists()


def test_a_byte_order_mark_is_left_out(s, tmp_path):
    path = tmp_path / "a.md"
    path.write_bytes(codecs.BOM_UTF8 + b"text\n")
    assert show(s, ok(s.dispatch("docs.add", file=str(path)))["id"])["text"] == "text\n"


@pytest.mark.parametrize(
    "data",
    [
        "Đà Nẵng".encode("utf-16"),
        "plain".encode("utf-16-le"),  # without a mark it is UTF-8 with NULs
        "café".encode("cp1252"),
        b"\x89PNG\r\n\x1a\n\0\0",
    ],
)
def test_a_file_in_another_encoding_is_refused_not_guessed(s, tmp_path, data):
    path = tmp_path / "other.md"
    path.write_bytes(data)
    new(s, "Kept")
    for result in (
        s.dispatch("docs.add", file=str(path)),
        s.dispatch("docs.add", file=str(path), mode="move"),
        s.dispatch("docs.save", doc="Kept", file=str(path)),
    ):
        e = refused(result, "FILE_NOT_UTF8")
        assert "UTF-8" in e.hint
    assert path.read_bytes() == data and titles(s.dispatch("docs.list")) == ["Kept"]
    assert show(s, "Kept")["text"] == TEXT


def test_a_file_that_is_too_large_is_refused_without_reading_it_whole(tmp_path):
    size = 64 * 1024**2  # no more: Windows gives a hole its whole size on the disk
    path = tmp_path / "large.md"
    with path.open("wb") as f:
        f.truncate(size)
    config = toft_docs.DocsConfig(max_text_bytes=1000)
    with inline_session("small", modules=(toft_docs.MODULE,), docs=config) as s:
        tracemalloc.start()
        try:
            refused(s.dispatch("docs.add", file=str(path)), "TEXT_TOO_LARGE")
            _, most = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    assert most < size / 4


def test_what_is_no_file_is_refused(s, tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    missing = [tmp_path / "none.md", folder]
    if sys.platform == "win32":
        missing.append(r"\\.\nul")
    else:
        os.mkfifo(tmp_path / "pipe")
        missing.append(tmp_path / "pipe")
    for path in missing:
        e = refused(s.dispatch("docs.add", file=str(path), title="X"), "FILE_NOT_FOUND")
        assert "none" not in e.message
    assert titles(s.dispatch("docs.list")) == []


def test_another_tenants_file_and_tofts_own_are_refused(s, home_file):
    other, own = home_file
    refused(s.dispatch("docs.add", file=str(other)), "OTHER_TENANT_PATH")
    refused(s.dispatch("docs.add", file=str(own)), "INSIDE_TOFT_HOME")
    door = other.parent.parent / "door"
    folder_link(door, other.parent)
    refused(s.dispatch("docs.add", file=str(door / other.name)), "OTHER_TENANT_PATH")


@pytest.fixture
def home_file(s, tmp_path):
    from toft.core.tenant import toft_home

    with inline_session("other", modules=(toft_docs.MODULE,)):
        pass
    made = []
    for tenant in ("other", "t"):
        path = toft_home() / "tenants" / tenant / "files" / "a.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not yours", encoding="utf-8")
        made.append(path)
    return made


def test_a_files_text_can_be_a_documents_new_version(s, file):
    id_ = new(s)
    saved = ok(s.dispatch("docs.save", doc=id_, file=str(file)))
    assert saved["version"] == 2 and show(s, id_)["text"].encode() == file.read_bytes()
    refused(s.dispatch("docs.save", doc=id_, file=str(file), text="x"), "INVALID_PARAMS")


@pytest.mark.parametrize(
    ("name", "title"),
    [("a.b.md", "a.b"), ("README", "README"), (".md", ".md"), ("Đà Nẵng.markdown", "Đà Nẵng")],
)
def test_the_title_is_the_files_name_without_its_ending(s, tmp_path, name, title):
    path = tmp_path / name
    path.write_text("x", encoding="utf-8")
    assert ok(s.dispatch("docs.add", file=str(path)))["title"] == title
