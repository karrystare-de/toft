"""A level whose folder is gone, brought back from a backup: the one call that makes it anew, whole
or not at all."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from toft.core import level_backup, level_swap
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Handler
from toft.session import Session
from toft.testing import act_before, folder_link

from .conftest import SECRET, back_up, failed, level, ok, restore, session, tree

# as `toft --tenant t backup restore` opens it: a script's session holds a lock in the level


def command(filled: Session) -> Session:
    return Session("t", specs=filled._specs, configs=filled._configs, record=False)


@pytest.fixture
def name(filled) -> str:
    """A backup of the level, which is closed then."""
    made = back_up(filled)
    filled.close()
    return made


@pytest.fixture
def gone(name, tmp_path) -> Path:
    """Where the level's folder is now."""
    level().rename(tmp_path / "away")
    return tmp_path / "away"


def refuse(*_: object) -> None:
    raise PermissionError(13, "no")


def missing() -> bool:
    return TenantContext.at(toft_home(), "t").missing


def test_the_backups_of_a_level_that_is_gone_are_listed(filled, name, gone):
    with command(filled) as s:
        listed = s.dispatch("backup.list")
    assert [b["name"] for b in listed.report["backups"]] == [name]
    (warning,) = [w for w in listed.warnings if w.code == "RUN_NOT_RECORDED"]
    assert "LEVEL_MISSING" in warning.message and str(level()) in str(warning.hint)
    assert not level().exists()


def test_a_restore_brings_the_level_back(filled, name, gone, secrets):
    files = tree(gone / "files")
    secrets.entries.clear()  # another computer, say
    with command(filled) as s:
        assert ok(s.dispatch("backup.restore", name=name, dry_run=True))["dry_run"]
        assert not level().exists()  # a dry run makes nothing
        done = restore(s, name)
        ok(done)
        assert done.warnings == ()
        assert not missing() and tree(level() / "files") == files
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "VND"
        run = ok(s.dispatch("runs.show", run_id=done.run_id))  # it is in the history it put back
        assert run["status"] == "success" and run["operation"] == "backup.restore"
    assert list(secrets.entries.values()) == [SECRET]
    with session(secrets=secrets) as s:  # a script goes on there as before
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "VND"


def test_what_lay_in_the_trash_is_not_listed_once_it_is_gone(filled, tmp_path):
    """A backup holds no `temp/`, where the trash lies, and it went with the level's folder."""
    ok(filled.dispatch("storage.trash", scope="raw", path="one.txt"))
    name = back_up(filled)
    filled.close()
    level().rename(tmp_path / "away")
    with command(filled) as s:
        ok(restore(s, name))
        assert ok(s.dispatch("storage.trash_list"))["trash"] == []
        assert s.dispatch("storage.doctor").warnings == ()


def test_a_restore_that_is_refused_leaves_no_folder_behind(filled, name, gone):
    """It would be in the way of the one that is put back."""
    with command(filled) as s:
        failed(restore(s, name, passphrase="another"), "EXPORT_NOT_DECRYPTED")
        failed(restore(s, "t-2020-01-01T0000"), "BACKUP_NOT_FOUND")
        assert not level().exists()
        failed(s.dispatch("lookups.list"), "LEVEL_MISSING")


def test_a_restore_that_fails_on_its_way_leaves_no_folder_behind(filled, name, gone, monkeypatch):
    damaged = Path(os.environ["TOFT_BACKUP_DIR"]) / name / "files" / "raw" / "one.txt"
    damaged.write_bytes(b"two")
    with command(filled) as s:
        failed(restore(s, name), "BACKUP_DAMAGED")
        assert not level().exists()
    damaged.write_bytes(b"one")

    # the last step before the level is there
    monkeypatch.setattr("toft.core.level_swap.rename_folder", refuse)
    with command(filled) as s:
        failed(restore(s, name), "LEVEL_IN_USE")
        assert not level().exists()
    monkeypatch.undo()


@pytest.mark.parametrize("linked", ["", "t", "t/catalogs", "t/files"])
def test_a_restore_is_refused_where_a_link_to_a_disk_that_is_not_there_stands(
    filled, name, tmp_path, linked
):
    """What goes there would be made where the link leads, and hidden once the disk is back."""
    at = level().parent / linked
    disk = tmp_path / "mount" / "disk"  # the folder that it is mounted in is there
    disk.parent.mkdir()
    at.rename(tmp_path / "away")
    disk.mkdir()
    folder_link(at, disk)
    disk.rmdir()
    with command(filled) as s:
        for dry_run in (True, False):
            error = failed(restore(s, name, dry_run=dry_run), "TENANT_FOLDER_BLOCKED")
            assert str(at) in str(error.hint)
        assert os.path.lexists(at) and not disk.exists()
        at.rename(tmp_path / "link")
        ok(restore(s, name))
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "VND"


def test_a_restore_that_finds_the_disk_full_at_its_first_step_leaves_no_folder(
    filled, name, gone, monkeypatch
):
    real = level_swap.make_private_folder

    def full(path, *rest, **more):
        if Path(path).name == level_swap.RESTORE:
            raise OSError(errno.ENOSPC, "no space left")
        return real(path, *rest, **more)

    monkeypatch.setattr(level_swap, "make_private_folder", full)
    with command(filled) as s:
        failed(restore(s, name), "DISK_FULL")
        assert not level().exists()


def test_an_empty_folder_of_the_owner_s_stays_when_a_restore_fails(filled, name, gone, monkeypatch):
    """The place where the level's disk is mounted, say."""
    level().mkdir()
    monkeypatch.setattr("toft.core.level_swap.rename_folder", refuse)
    with command(filled) as s:
        failed(restore(s, name), "LEVEL_IN_USE")
    assert level().is_dir() and missing()


def test_a_restore_goes_on_as_another_that_failed_takes_its_folder_away(gone, monkeypatch):
    real, taken = level_swap.make_private_folder, []

    def raced(path, *rest, **more):
        if Path(path).name == level_swap.RESTORE and not taken:
            taken.append(path)
            level().rmdir()  # the other's end, between two steps of this one
        return real(path, *rest, **more)

    monkeypatch.setattr(level_swap, "make_private_folder", raced)
    with level_backup.Restore.begin(level()) as begun:
        assert taken and begun.catalogs.is_dir()
        with pytest.raises(HandlerError, match="RESTORE_RUNNING"):  # it has the level alone
            level_backup.Restore.begin(level())
        assert begun.catalogs.is_dir()
    assert not level().exists()


def test_a_restore_that_is_stopped_after_the_level_is_back_is_in_its_history(
    filled, name, gone, monkeypatch
):
    def stop():
        raise KeyboardInterrupt

    act_before(monkeypatch, level_backup.Level, "seal", stop)
    with command(filled) as s:
        with pytest.raises(KeyboardInterrupt):
            restore(s, name)
        assert not missing()
        runs = ok(s.dispatch("runs.list", operation="backup.restore"))["runs"]
        assert [run["status"] for run in runs] == ["cancelled"]


def test_while_it_runs_the_level_is_as_gone_as_before(filled, name, gone, monkeypatch):
    """What a killed one leaves is no level either: it has no catalogs."""
    seen = []

    def look():
        seen.append((missing(), (level() / "catalogs").exists()))

    act_before(monkeypatch, level_backup.Level, "set_aside", look)
    with command(filled) as s:
        ok(restore(s, name))
    assert seen == [(False, False)]  # its journal is there: a call waits for it


def test_a_restore_that_was_killed_leaves_the_level_missing(filled, name, gone, monkeypatch):
    begun = level_backup.Restore.begin(level())
    begun.close(name)
    begun.keep("t-before", {})
    begun._lock.close()  # as a kill lets go of it
    level_swap._inside.set(None)
    with command(filled) as s:
        failed(s.dispatch("lookups.list"), "LEVEL_MISSING")
        with monkeypatch.context() as patch:
            patch.setattr("toft.core.level_swap.rename_folder", refuse)
            failed(restore(s, name), "LEVEL_IN_USE")
        assert not level().exists()  # nor does what the killed one left stay
        ok(restore(s, name))
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "VND"


def test_a_level_without_its_catalogs_keeps_its_files_aside(filled, name, tmp_path):
    (level() / "catalogs").rename(tmp_path / "away")
    (level() / "files" / "raw" / "new.txt").write_bytes(b"new")
    with command(filled) as s:
        aside = ok(restore(s, name))["replaced_level"]
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "VND"
    assert (level() / "replaced" / aside / "files" / "raw" / "new.txt").read_bytes() == b"new"
    assert not (level() / "files" / "raw" / "new.txt").exists()


def test_the_folder_of_every_tenant_may_be_gone(filled, name, tmp_path):
    (toft_home() / "tenants").rename(tmp_path / "away")
    with command(filled) as s:
        failed(restore(s, name, passphrase="another"), "EXPORT_NOT_DECRYPTED")
        assert not level().parent.exists()
        ok(restore(s, name))
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "VND"


def test_no_other_operation_says_that_it_runs_in_a_missing_level():
    """Each that does must make nothing there, and tell no empty level."""
    from toft.modules import MODULES

    every: list[type[Handler]] = [h for spec in MODULES for h in spec.handlers]
    assert sorted(h.name for h in every if h.level_may_be_gone) == [
        "backup.list", "backup.restore", "storage.temp_held", "vault.restore_secrets",
        "vault.secrets_here",
    ]  # fmt: skip


def test_no_backup_is_made_of_a_level_that_is_gone(filled, name, gone):
    """An empty one would in time take the place of the good ones."""
    with command(filled) as s:
        failed(s.dispatch("backup.create", passphrase="x"), "LEVEL_MISSING")
        assert [b["name"] for b in s.dispatch("backup.list").report["backups"]] == [name]
