"""Where a level and its backups lie: behind a junction or a symbolic link they are as whole as
anywhere. And a backup that lacks a file says so before it is restored, not after."""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.testing import add_profile

from .conftest import PASSPHRASE, SECRET, back_up, failed, level, ok, place, restore, session, write


def link(at: Path, to: Path) -> Path:
    """A folder link: a junction on Windows, where a symbolic link needs a right owners lack."""
    to.mkdir(parents=True, exist_ok=True)
    at.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", at, to], check=True, capture_output=True)
    else:
        at.symlink_to(to, target_is_directory=True)
    return at


def left_out(result) -> str:
    (warning,) = [w for w in result.warnings if w.code == "BACKUP_LEFT_OUT"]
    return warning.message


# -- links above the level and the backups ---------------------------------------------------------


@pytest.mark.parametrize("behind", ["TOFT_HOME", "TOFT_BACKUP_DIR", "both"])
def test_behind_a_link_a_backup_is_whole_and_comes_back(tmp_path, monkeypatch, secrets, behind):
    """The design's own advice for a full disk: move the folder, and leave a junction."""
    for name in ("TOFT_HOME", "TOFT_BACKUP_DIR"):
        at, real = tmp_path / "links" / name, tmp_path / "real" / name
        monkeypatch.setenv(name, str(link(at, real) if behind in (name, "both") else real))
    with session(secrets=secrets) as s:
        ok(s.dispatch("storage.create", scope="raw"))
        write("files/raw/deep/one.txt", b"one")
        add_profile(s, "erp", "echo", secret=SECRET)
        planned = ok(s.dispatch("backup.create", dry_run=True))
        made = ok(s.dispatch("backup.create", passphrase=PASSPHRASE))
        assert (planned["whole"], planned["files"]) == (made["whole"], made["files"]) == (True, 1)
        write("files/raw/deep/one.txt", b"two")
        aside = ok(restore(s, made["name"]))["replaced_level"]
        assert (level() / "files/raw/deep/one.txt").read_bytes() == b"one"
        ok(restore(s, aside))
        assert (level() / "files/raw/deep/one.txt").read_bytes() == b"two"
        assert s.dispatch("backup.doctor").warnings == ()


# -- a dry run and the copy say the same -----------------------------------------------------------


def test_a_dry_run_names_the_files_the_copy_can_t_have(filled, tmp_path):
    (tmp_path / "outside").mkdir()
    link(level() / "files/raw/link", tmp_path / "outside")
    os.link(level() / "files/raw/one.txt", level() / "files/raw/other name.txt")
    planned = filled.dispatch("backup.create", dry_run=True)
    made = filled.dispatch("backup.create", passphrase=PASSPHRASE)
    assert planned.report["whole"] is made.report["whole"] is False
    assert planned.report["files"] == made.report["files"] == 1  # deep/two.txt
    assert left_out(planned) == left_out(made)
    for name in ("raw/link", "raw/one.txt", "raw/other name.txt"):
        assert name in left_out(planned)


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX locks no file for its readers")
def test_a_dry_run_names_a_file_that_another_program_locks(filled):
    import _winapi
    import msvcrt

    path = write("files/raw/book.xlsx", b"PK")
    fd = msvcrt.open_osfhandle(_winapi.CreateFile(str(path), 0x80000000, 0, 0, 3, 0, 0), 0)
    with closing(os.fdopen(fd, "rb")):
        planned = filled.dispatch("backup.create", dry_run=True)
    assert planned.report["whole"] is False and planned.report["files"] == 2
    assert "raw/book.xlsx: it can't be read (another program holds it open)" in left_out(planned)


def test_a_dry_run_refuses_a_damaged_catalog_as_the_copy_does(filled):
    write("catalogs/gone_plugin.sqlite", b"nonsense" * 1000)
    for params in ({"dry_run": True}, {"passphrase": PASSPHRASE}):
        failed(filled.dispatch("backup.create", **params), "CATALOG_CORRUPT")


# -- a backup that is not whole --------------------------------------------------------------------


@pytest.fixture
def lacking(filled, tmp_path) -> str:
    """A backup of a level whose folder `raw` had a link in it."""
    at = link(level() / "files/raw/link", tmp_path / "outside")
    made = filled.dispatch("backup.create", passphrase=PASSPHRASE)
    assert made.status is Status.PARTIAL
    os.rmdir(at) if sys.platform == "win32" else at.unlink()
    write("files/raw/one.txt", b"newer")
    return made.report["name"]


def test_what_is_not_whole_is_restored_only_when_that_is_asked_for(filled, lacking):
    planned = restore(filled, lacking, dry_run=True)
    assert planned.status is Status.SUCCESS and "raw/link" in left_out(planned)
    error = failed(restore(filled, lacking), "BACKUP_NOT_WHOLE")
    assert "raw/link" in error.message
    assert f"toft backup restore {lacking} --incomplete" in error.hint
    assert (level() / "files/raw/one.txt").read_bytes() == b"newer"
    assert not (level() / "replaced").exists()
    result = restore(filled, lacking, incomplete=True)
    assert result.status is Status.PARTIAL and not result.errors
    assert "raw/link" in left_out(result)
    assert (level() / "files/raw/one.txt").read_bytes() == b"one"
    (warning,) = filled.dispatch("backup.doctor").warnings  # it is through all the same
    assert warning.code == "BACKUP_OLD" and f"{lacking} left out raw/link" in warning.message


@pytest.mark.parametrize("read_through", [True, False])
def test_a_replaced_level_that_can_t_all_come_back_says_so_first(
    filled, tmp_path, monkeypatch, read_through
):
    """Whether its restore read it through, or was cut short before."""
    name = back_up(filled)
    link(level() / "files/raw/link", tmp_path / "outside")
    with monkeypatch.context() as mp:
        if not read_through:
            mp.setattr("toft_backup.restoring.Restore.read_through", lambda *_: ())
        aside = ok(restore(filled, name))["replaced_level"]
    write("files/raw/one.txt", b"newer")
    assert "raw/link" in failed(restore(filled, aside), "BACKUP_NOT_WHOLE").message
    assert (level() / "files/raw/one.txt").read_bytes() == b"newer"
    result = restore(filled, aside, incomplete=True)
    assert result.status is Status.PARTIAL and "raw/link" in left_out(result)
    assert os.path.lexists(level() / "replaced" / aside / "files/raw/link")  # it is kept there


def test_a_whole_backup_needs_no_leave(filled):
    ok(restore(filled, back_up(filled), incomplete=True))


def test_a_backup_that_lacks_everything_empties_no_level(filled, monkeypatch):
    """However it came to be: each file of it refused, and a level that has them."""

    def refuse(*_):
        raise PermissionError(13, "it leads somewhere else")

    with monkeypatch.context() as mp:
        mp.setattr("toft.core.level_copy.open_plain", refuse)
        made = filled.dispatch("backup.create", passphrase=PASSPHRASE)
    assert made.status is Status.PARTIAL and made.report["files"] == 0
    assert list(place().glob("t-*"))
    failed(restore(filled, made.report["name"]), "BACKUP_NOT_WHOLE")
    assert (level() / "files/raw/one.txt").read_bytes() == b"one"
