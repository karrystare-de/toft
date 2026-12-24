"""A file that goes into the library is whole somewhere at every moment, whatever fails, and
whatever is saved to it meanwhile; and what is said of it is so."""

from __future__ import annotations

import errno
import hashlib
import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from toft.artifacts.owners import Register
from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import OutsidePath
from toft.storage import copying
from toft.storage.writing import WriteFile
from toft.testing import fill_disk
from toft_docs import library_incoming
from toft_docs.catalog import DocsCatalog

from .conftest import catalog_file, ok, refused
from .library import PDF, PNG, add, files, folder, put, stored

NEW = PDF.replace(b"Catalog", b"catalog")  # as long
STEPS: dict[str, tuple[type, str]] = {
    "copy": (copying.CopyIn, "on_handle"),  # into the temp scope; on one disk, the move itself
    "register": (Register, "run"),
    "row": (DocsCatalog, "add_library_file"),
    "place": (WriteFile, "on_handle"),
    "leave": (OutsidePath, "unlink_if"),
}


@pytest.fixture
def pdf(tmp_path) -> Path:
    path = tmp_path / "Downloads" / "Kafka paper.pdf"
    path.parent.mkdir()
    path.write_bytes(PDF)
    return path


@pytest.fixture(params=["one disk", "another disk", "a disk that is mounted twice"])
def disk(request, monkeypatch) -> str:
    """Where the file is: a move is a rename, a copy, or a copy after a rename that failed."""
    if request.param == "another disk":
        monkeypatch.setattr(library_incoming, "same_disk", lambda *_: False)
    if request.param == "a disk that is mounted twice":

        def far(*_):
            raise OSError(errno.EXDEV, "far")

        monkeypatch.setattr(copying, "rename", far)
    return request.param


def at(monkeypatch, step: str, do: Callable[[], None], *, after: bool) -> list[str]:
    """Have `do` run right before a step, or after it, once; the steps it ran at."""
    owner, name = STEPS[step]
    real, ran = getattr(owner, name), []

    def patched(self, *args, **kwargs):
        dry = args and getattr(getattr(args[0], "params", None), "dry_run", False)
        if ran or dry:
            return real(self, *args, **kwargs)
        if after:
            done = real(self, *args, **kwargs)
        ran.append(step)
        do()
        return done if after else real(self, *args, **kwargs)

    monkeypatch.setattr(owner, name, patched)
    return ran


def in_step(s) -> None:
    """Each library file has its file, which holds what its row says; and nothing else is stored."""
    assert sorted(sha for (sha,) in files("sha256")) == sorted(
        hashlib.sha256(data).hexdigest() for data in stored()
    )
    assert [w.code for w in s.dispatch("docs.doctor").warnings] == []


def busy() -> None:
    raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_LOCKED", "busy", "Try again.")


def broken() -> None:
    raise OSError(errno.EIO, "broken")


@pytest.mark.parametrize("fails", [busy, broken])
@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("step", STEPS)
def test_what_fails_leaves_the_file_where_it_was_or_in_the_library(
    s, pdf, monkeypatch, disk, step, after, fails
):
    if step == "register" and after:
        pytest.skip("an artifact with no row: the doctor's, not this call's")
    ran = at(monkeypatch, step, fails, after=after)
    result = s.dispatch("docs.library_add", file=str(pdf), mode="move")
    if result.status is Status.PARTIAL:
        (kept,) = result.errors
        assert kept.code == "ORIGINAL_KEPT" and "could not be deleted" in kept.message
        assert stored() == [PDF] and pdf.read_bytes() == PDF
    elif result.ok:
        assert stored() == [PDF] and not pdf.exists() and result.report["moved"] is True
    else:
        assert ran and pdf.read_bytes() == PDF and stored() == [] == files()
        assert ok(s.dispatch("artifacts.find", type="library_file"))["artifacts"] == []
    in_step(s)


@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("step", STEPS)
def test_what_is_saved_to_it_meanwhile_is_never_lost(s, pdf, monkeypatch, disk, step, after, old):
    """The file is saved again, or another one comes to its place, at each step of its move."""
    if old:
        os.utime(pdf, (time.time() - 3600,) * 2)
    ran = at(monkeypatch, step, lambda: pdf.write_bytes(NEW), after=after)
    result = s.dispatch("docs.library_add", file=str(pdf), mode="move")
    in_step(s)
    if not ran:  # there is no such step on this disk
        assert stored() == [PDF] and not pdf.exists()
        return
    assert NEW in [*stored(), *([pdf.read_bytes()] if pdf.exists() else [])]
    if result.status is Status.PARTIAL:
        (kept,) = result.errors
        assert kept.code == "ORIGINAL_KEPT" and "newer" in kept.message
        assert "library-add" in kept.hint and "elete it" not in kept.hint
        assert stored() == [PDF] and pdf.exists() and result.report["moved"] is False
    elif result.ok:
        assert result.report["moved"] is True and len(stored()) == 1
    else:
        assert result.errors[0].code == "SOURCE_CHANGED" and stored() == [] and pdf.exists()


@pytest.mark.parametrize("step", ["copy", "place", "leave"])
def test_what_is_saved_in_the_moment_it_was_read_is_not_lost_either(
    s, pdf, monkeypatch, disk, step
):
    """Twice in one tick of the disk's clock: its time and its size are as they were."""

    def save() -> None:
        was = pdf.stat().st_mtime_ns
        pdf.write_bytes(NEW)
        os.utime(pdf, ns=(was, was))

    ran = at(monkeypatch, step, save, after=False)
    s.dispatch("docs.library_add", file=str(pdf), mode="move")
    in_step(s)
    if ran:
        assert NEW in [*stored(), *([pdf.read_bytes()] if pdf.exists() else [])]


@pytest.mark.parametrize("mine", [True, False])
def test_a_file_of_another_user_is_copied_as_a_rename_keeps_its_owner(s, pdf, monkeypatch, mine):
    was = pdf.stat().st_ino
    if not mine:
        monkeypatch.setattr(os, "getuid", lambda: 12_345, raising=False)
    made = add(s, pdf, mode="move")
    assert made["moved"] and not pdf.exists() and stored() == [PDF]
    assert (os.stat(made["path"]).st_ino == was) is mine


@pytest.mark.parametrize("step", ["copy", "place"])
@pytest.mark.parametrize("change", ["fails", "is saved again"])
def test_a_missing_file_is_given_back_whole_or_not_at_all(s, pdf, monkeypatch, disk, step, change):
    id_ = put(s, "paper.pdf", PDF)["id"]
    next(folder().rglob("*.pdf")).unlink()
    ran = at(
        monkeypatch,
        step,
        broken if change == "fails" else lambda: pdf.write_bytes(NEW),
        after=False,
    )
    result = s.dispatch("docs.library_put_back", file=id_, path=str(pdf), mode="move")
    if not ran:
        assert result.ok and stored() == [PDF] and not pdf.exists()
    elif change == "fails":
        assert not result.ok and stored() == [] and pdf.read_bytes() == PDF
    elif (
        result.status is Status.PARTIAL
    ):  # a copy of it is the missing one, and what is there is newer
        assert stored() == [PDF] and pdf.read_bytes() == NEW
    else:
        (error,) = result.errors
        assert error.code in ("SOURCE_CHANGED", "LIBRARY_FILE_CHANGED") and error.hint
        if error.code == "LIBRARY_FILE_CHANGED":  # it was renamed: there is no other
            assert stored() == [NEW] and "is in the library" in error.hint
        else:
            assert stored() == [] and pdf.read_bytes() == NEW
    assert files("sha256") == files("sha256") and len(files()) == 1


def test_two_calls_that_add_the_same_file_at_once_store_it_once(s, pdf, monkeypatch, disk):
    """The second finds the first one's row, and no file there yet: it gives it back."""
    from toft.testing import inline_session

    from .conftest import MODULES

    said = []

    def another() -> None:
        with inline_session(modules=MODULES) as other:
            said.append(other.dispatch("docs.library_put", value=PDF, name="again.pdf").report)

    at(monkeypatch, "row", another, after=True)
    made = add(s, pdf, mode="move")
    assert said[0]["id"] == made["id"] and stored() == [PDF] and not pdf.exists()
    in_step(s)


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_library_whose_folder_is_gone_takes_a_file(s, pdf, mode):
    put(s, "photo.png", PNG)
    shutil.rmtree(folder())
    assert ok(s.dispatch("docs.library_add", file=str(pdf), mode=mode))["moved"] is (mode == "move")
    assert stored() == [PDF]


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_full_disk_is_said_and_the_file_stays(s, pdf, monkeypatch, mode):
    monkeypatch.setattr(library_incoming, "same_disk", lambda *_: False)
    fill_disk(monkeypatch)
    e = refused(s.dispatch("docs.library_add", file=str(pdf), mode=mode), "DISK_FULL")
    assert "Free space" in e.hint and "the file is as it was" in e.hint
    assert pdf.read_bytes() == PDF and stored() == [] == files()


@pytest.mark.parametrize("name", ["caf\udce9.pdf", "x\ud800.txt"])
def test_a_name_that_is_no_text_is_refused_before_a_byte_moves(s, tmp_path, name):
    file = tmp_path / name
    try:
        file.write_bytes(PDF)
    except (OSError, UnicodeError):
        pytest.skip("this disk takes no such name")
    for given in ({}, {"title": "Coffee"}, {"mode": "move"}, {"dry_run": True}):
        e = refused(s.dispatch("docs.library_add", file=str(file), **given), "INVALID_NAME")
        assert "another name" in e.hint and file.exists()
    refused(s.dispatch("docs.library_look", path=str(file)), "INVALID_NAME")
    refused(s.dispatch("docs.library_put", value=PDF, name=name), "INVALID_NAME")
    (said,) = ok(s.dispatch("docs.library_plan", files=[{"name": name, "bytes": 9}]))["files"]
    assert said["refused"]["code"] == "INVALID_NAME"
    assert stored() == [] and not catalog_file().exists()


@pytest.mark.parametrize("mode", ["copy", "move"])
def test_a_file_in_a_folder_whose_name_is_no_text_is_added(s, tmp_path, monkeypatch, mode, disk):
    folder_ = tmp_path / "caf\udce9"
    try:
        folder_.mkdir()
    except (OSError, UnicodeError):
        pytest.skip("this disk takes no such name")
    (folder_ / "a.pdf").write_bytes(PDF)
    add(s, folder_ / "a.pdf", mode=mode)
    ((source,),) = files("source")
    assert source.endswith(f"caf\\udce9{os.sep}a.pdf") and stored() == [PDF]
