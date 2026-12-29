"""storage.copy_in --mode move: only from outside, never into a temp scope, never a link; a
rename on one disk, and across disks a copy checked by SHA-256, size and change time before
the original goes; an original that can't go makes the call PARTIAL."""

from __future__ import annotations

import errno
import hashlib
import os
import time
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core import ids
from toft.core.paths import home_hidden
from toft.storage import copying

from .conftest import as_, err, ok, on_windows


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


@on_windows
def test_a_folder_with_an_open_file_in_it_is_told_of_as_one(d, work, drop, no_time):
    """Windows says "access denied" of it, as where a right is missing: which of the two it is,
    toft can't tell."""
    with (drop / "raw/b.csv").open("rb"):
        e = err(move(d, drop), "MOVE_NOT_PERMITTED")
    assert "a program has a file in it open, or" in e.message and "no permission" in e.message
    assert e.hint.startswith("Close any program that has a file in it open")
    assert (drop / "raw/b.csv").exists() and os.listdir(work) == [] and no_time.waited > 1.9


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


def save_at_once(path: Path, data: bytes, how: str) -> None:
    """Save as many bytes within the tick of the disk's clock in which `path` was saved last: its
    time stays the same."""
    then = path.stat()
    assert len(data) == then.st_size
    if how == "replaced":
        path.with_name("saving.tmp").write_bytes(data)
        os.replace(path.with_name("saving.tmp"), path)
    else:
        path.write_bytes(data)
    os.utime(path, ns=(then.st_atime_ns, then.st_mtime_ns))


@pytest.mark.parametrize("how", ["in place", "replaced"])
@pytest.mark.parametrize("source", ["a.csv", ""], ids=["file", "in-a-folder"])
def test_an_original_saved_again_within_a_tick_of_the_clock_is_never_deleted(
    d, work, drop, across, monkeypatch, source, how
):
    """Once its copy is checked, and before it goes."""
    real = copying.verify

    def then_save(*args):
        real(*args)
        save_at_once(drop / "a.csv", b"new" + b"a" * 7, how)

    monkeypatch.setattr(copying, "verify", then_save)
    result = move(d, drop / source)
    assert result.status is Status.PARTIAL
    (kept,) = result.errors
    assert kept.code == "ORIGINAL_KEPT" and "changed after it was copied" in kept.message
    assert (drop / "a.csv").read_bytes() == b"new" + b"a" * 7
    assert (work / ("a.csv" if source else "drop/a.csv")).read_bytes() == b"a" * 10
    assert not (drop / "raw/b.csv").exists() or source


@pytest.mark.parametrize("change", ["saved", "deleted"])
def test_an_original_that_changes_as_it_is_read_again_is_not_deleted(
    d, work, drop, across, monkeypatch, change
):
    real, path = copying.sha256_of, drop / "a.csv"

    def then_change(read):
        digest = real(read)
        if read.name == "a.csv" and (work / "a.csv").exists():  # the original, as its copy is in
            path.unlink() if change == "deleted" else path.write_bytes(b"longer than before")
        return digest

    monkeypatch.setattr(copying, "sha256_of", then_change)
    result = move(d, path)
    if change == "deleted":
        assert result.status is Status.SUCCESS and not path.exists()
    else:
        assert result.errors[0].code == "ORIGINAL_KEPT"
        assert path.read_bytes() == b"longer than before"


@pytest.mark.parametrize(("age_s", "again"), [(3600, 0), (300, 1), (0, 1), (-3600, 1)])
def test_an_original_is_read_again_only_when_its_time_can_t_tell(
    d, work, drop, across, monkeypatch, age_s, again
):
    """A server's clock may be some minutes behind this one: what was just saved there looks as
    old. One at rest is read once."""
    real, clock, read = copying.sha256_of, time.time_ns, []
    if os.name != "nt":  # there, when a file changed last can't be set: so the clock is
        monkeypatch.setattr(ids, "_last", ids._last)  # the next test's ids are of the real time
        monkeypatch.setattr(time, "time_ns", lambda: clock() + age_s * 1_000_000_000)
    else:
        then = clock() - age_s * 1_000_000_000
        os.utime(drop / "a.csv", ns=(then, then))
    monkeypatch.setattr(copying, "sha256_of", lambda path: read.append(path) or real(path))
    ok(move(d, drop / "a.csv"))
    assert len(read) == 1 + again and not (drop / "a.csv").exists()  # one is the copy's own test


def test_an_original_whose_copy_was_not_put_in_place_stays(d, work, drop, across, monkeypatch):
    """`skip` keeps a file that came to the target meanwhile."""
    real = copying.verify

    def then_come(*args):
        real(*args)
        (work / "a.csv").write_bytes(b"another")

    monkeypatch.setattr(copying, "verify", then_come)
    report = ok(move(d, drop / "a.csv", if_exists="skip"))
    assert (report["files"], report["skipped"]) == (0, ["a.csv"])
    assert (work / "a.csv").read_bytes() == b"another"
    assert (drop / "a.csv").read_bytes() == b"a" * 10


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
