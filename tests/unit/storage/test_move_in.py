"""storage.copy_in --mode move: only from outside, never into a temp scope, never a link; a
rename on one disk, and across disks a copy checked by SHA-256, size and change time before
the original goes; an original that can't go makes the call PARTIAL."""

from __future__ import annotations

import errno
import hashlib
import os
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.paths import home_hidden
from toft.storage import copying

from .conftest import as_, err, ok


@pytest.fixture
def work(d, files) -> Path:
    ok(d.dispatch("storage.create", scope="work"))
    return files / "work"


@pytest.fixture
def drop(tmp_path) -> Path:
    """An outside drop folder: `a.csv`, `raw/b.csv`, and an empty `raw/empty`."""
    folder = tmp_path / "outside" / "drop"
    (folder / "raw/empty").mkdir(parents=True)
    (folder / "a.csv").write_bytes(b"a" * 10)
    (folder / "raw/b.csv").write_bytes(b"b" * 20)
    return folder


def move(d, source, scope="work", **args):
    return d.dispatch("storage.copy_in", scope=scope, source=str(source), mode="move", **args)


@pytest.fixture
def across(monkeypatch):
    """Every rename fails as one across disks does."""

    def exdev(source, dest):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(copying, "rename", exdev)


# -- what a move takes -------------------------------------------------------------------------


def test_a_move_takes_only_an_outside_source(d, work, files):
    ok(d.dispatch("storage.create", scope="raw"))
    (files / "raw/x.csv").write_bytes(b"x")
    e = err(move(d, "raw:x.csv"), "MOVE_NEEDS_OUTSIDE_SOURCE")
    assert "toft storage trash" in e.hint
    assert (files / "raw/x.csv").exists() and not (work / "x.csv").exists()


def test_a_move_never_goes_into_a_temp_scope(d, drop):
    name = ok(as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id))["scope"]
    err(as_(d, "notes", "storage.copy_in", scope=name, source=str(drop / "a.csv"), mode="move"),
        "MOVE_INTO_TEMP")  # fmt: skip
    assert (drop / "a.csv").exists()


def test_a_move_never_takes_a_link_or_a_folder_holding_one(
    d, work, drop, tmp_path, link, link_kind
):
    away = tmp_path / "away"
    away.mkdir()
    link(tmp_path / "linked", drop, link_kind)
    err(move(d, tmp_path / "linked"), "MOVE_SOURCE_HAS_LINKS")
    link(drop / "raw/out", away, link_kind)
    e = err(move(d, drop), "MOVE_SOURCE_HAS_LINKS")
    assert "copy-in SCOPE SOURCE" in e.hint
    assert (drop / "a.csv").exists() and os.listdir(work) == []


@pytest.mark.parametrize("mode", ["copy", "move"])
@pytest.mark.parametrize("inside", [False, True], ids=["file", "in-a-folder"])
def test_a_hard_linked_file_is_refused_before_anything_moves(d, work, drop, tmp_path, inside, mode):
    """A file another name shares, on TOFT_HOME's volume (where a rename could take it, and
    the other name could be a scope's), is HARD_LINKED_FILE, alone or in a folder, before
    anything is copied or moved; a dry run says the same."""
    os.link(drop / "a.csv", tmp_path / "other-name.csv")
    source = drop if inside else drop / "a.csv"
    for dry_run in (True, False):
        given = {"source": str(source), "mode": mode, "dry_run": dry_run}
        err(d.dispatch("storage.copy_in", scope="work", **given), "HARD_LINKED_FILE")
    assert (drop / "a.csv").read_bytes() == b"a" * 10 and os.listdir(work) == []


def test_a_folder_moves_only_to_a_free_name(d, work, drop):
    for how in ("overwrite", "skip"):
        err(move(d, drop, if_exists=how), "INVALID_PARAMS")
    assert (drop / "a.csv").exists()


# -- one disk ----------------------------------------------------------------------------------


def test_on_one_disk_a_move_is_a_rename(d, work, drop, monkeypatch):
    def no_copy(*args, **kwargs):
        raise AssertionError("a move on one disk copies nothing")

    monkeypatch.setattr(copying.Copier, "__call__", no_copy)
    report = ok(move(d, drop / "a.csv", path="in/a.csv"))
    assert (report["mode"], report["files"], report["bytes"]) == ("move", 1, 10)
    assert (work / "in/a.csv").read_bytes() == b"a" * 10 and not (drop / "a.csv").exists()
    ok(move(d, drop))
    assert (work / "drop/raw/b.csv").read_bytes() == b"b" * 20
    assert (work / "drop/raw/empty").is_dir() and not drop.exists()


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="only POSIX has file owners to keep")
@pytest.mark.parametrize("source", ["a.csv", ""], ids=["file", "in-a-folder"])
def test_on_one_disk_a_file_another_user_owns_is_copied_not_renamed(
    d, work, drop, monkeypatch, source
):
    """A rename keeps a file's owner, who could change it inside TOFT_HOME later: a file
    another user owns, alone or in a moved folder, is copied in (checked, the cap and the
    prompt apply), then its original goes."""
    theirs = os.path.realpath(drop / "a.csv")

    def owner(path: os.PathLike[str] | str, found: os.stat_result) -> int:
        return os.getuid() + 1 if os.path.realpath(path) == theirs else found.st_uid

    def no_rename(source, dest):
        raise AssertionError("a file another user owns is never renamed in")

    monkeypatch.setattr(copying, "owner", owner)
    monkeypatch.setattr(copying, "rename", no_rename)
    report = ok(move(d, drop / source, dry_run=True))
    assert report["would_prompt"] is False and report["bytes"] == (10 if source else 30)
    report = ok(move(d, drop / source))
    assert (report["files"], report["bytes"]) == ((1, 10) if source else (2, 30))
    copied = work / ("a.csv" if source else "drop/a.csv")
    assert copied.read_bytes() == b"a" * 10 and not (drop / "a.csv").exists()


def test_a_dry_run_moves_nothing(d, work, drop):
    report = ok(move(d, drop, dry_run=True))
    assert (report["files"], report["bytes"], report["would_prompt"]) == (2, 30, False)
    assert (drop / "a.csv").exists() and os.listdir(work) == []


def test_a_file_held_open_is_resource_busy_and_a_refused_rename_move_not_permitted(
    d, work, drop, monkeypatch
):
    def busy(source, dest):
        exc = PermissionError(13, "in use")
        exc.winerror = 32
        raise exc

    monkeypatch.setattr(copying, "rename", busy)
    e = err(move(d, drop / "a.csv"), "RESOURCE_BUSY")
    assert "Close the program" in e.hint

    def refused(source, dest):
        raise PermissionError(13, "read-only folder")

    monkeypatch.setattr(copying, "rename", refused)
    e = err(move(d, drop / "a.csv"), "MOVE_NOT_PERMITTED")
    assert "copy-in SCOPE SOURCE" in e.hint
    assert (drop / "a.csv").exists() and os.listdir(work) == []


# -- across disks ------------------------------------------------------------------------------


def test_across_disks_a_move_copies_checks_then_deletes(d, work, drop, across):
    report = ok(move(d, drop / "a.csv"))
    assert report["sha256"] == hashlib.sha256(b"a" * 10).hexdigest()
    assert (work / "a.csv").read_bytes() == b"a" * 10 and not (drop / "a.csv").exists()
    ok(move(d, drop))
    assert (work / "drop/raw/b.csv").read_bytes() == b"b" * 20
    assert (work / "drop/raw/empty").is_dir() and not drop.exists()


def test_a_copy_that_does_not_match_is_move_verify_failed(d, work, drop, across, monkeypatch):
    monkeypatch.setattr(copying, "sha256_of", lambda path: "0" * 64)
    err(move(d, drop / "a.csv"), "MOVE_VERIFY_FAILED")
    assert (drop / "a.csv").read_bytes() == b"a" * 10 and os.listdir(work) == []


def test_a_source_written_meanwhile_is_source_changed(d, work, drop, across, monkeypatch):
    real = copying.Copier.__call__

    def then_write(self, entry, staged):
        real(self, entry, staged)
        with open(drop / "a.csv", "ab") as fh:  # a file source's one entry is at the root
            fh.write(b"more")

    monkeypatch.setattr(copying.Copier, "__call__", then_write)
    err(move(d, drop / "a.csv"), "SOURCE_CHANGED")
    assert (drop / "a.csv").read_bytes() == b"a" * 10 + b"more" and os.listdir(work) == []


def test_a_folder_that_gains_a_file_meanwhile_is_source_changed(d, work, drop, across, monkeypatch):
    real = copying.stage

    def then_add(*args, **kwargs):
        staged = real(*args, **kwargs)
        (drop / "late.csv").write_bytes(b"late")
        return staged

    monkeypatch.setattr(copying, "stage", then_add)
    e = err(move(d, drop), "SOURCE_CHANGED")
    assert "added or changed a file in the folder" in e.hint
    assert (drop / "a.csv").exists() and os.listdir(work) == []


def test_an_original_that_cannot_go_makes_the_call_partial(d, work, drop, across, monkeypatch):
    def stays(path):
        raise PermissionError(13, "read-only")

    monkeypatch.setattr(copying, "delete_original", stays)
    result = move(d, drop / "a.csv")
    assert result.status is Status.PARTIAL
    (kept,) = result.errors
    assert kept.code == "ORIGINAL_KEPT" and "complete and verified" in kept.hint
    assert result.report["original_kept"] and (work / "a.csv").read_bytes() == b"a" * 10
    assert (drop / "a.csv").exists()
    result = move(d, drop, path="all")
    assert result.status is Status.PARTIAL and "2 of its 2 files" in result.errors[0].message


def test_a_source_that_cannot_be_read_is_named(d, work, drop, across, monkeypatch):
    def unreadable(self, entry, staged):
        with self.reading(entry):
            raise PermissionError(13, "denied")

    monkeypatch.setattr(copying.Copier, "__call__", unreadable)
    e = err(move(d, drop), "SOURCE_NOT_READABLE")
    assert e.message.startswith("a.csv (in ") and "readable" in e.hint
    e = err(d.dispatch("storage.copy_in", scope="work", source=str(drop / "a.csv")),
            "SOURCE_NOT_READABLE")  # fmt: skip
    assert e.message.startswith(home_hidden(str(drop / "a.csv")))  # no user's name
    assert (drop / "a.csv").exists() and os.listdir(work) == []


def test_a_move_across_disks_takes_the_copy_limit(home, work, drop, across):
    from toft.core.tenant import TenantContext
    from toft.dispatch import Dispatcher, NullRunStore
    from toft.storage import MODULE as STORAGE
    from toft.storage.configs import StorageConfig

    config = {"storage": StorageConfig(max_copy_bytes=5)}
    with Dispatcher(TenantContext.at(home, "acme"), config, NullRunStore()) as small:
        small.register(STORAGE)
        e = err(move(small, drop / "a.csv"), "COPY_TOO_LARGE")
    assert "holds 10 B, over the 5 B copy limit" in e.message
    assert (drop / "a.csv").exists() and os.listdir(work) == []
