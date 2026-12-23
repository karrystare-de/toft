"""`BackupConfig`, and the guard that keeps every test off the owner's own backups."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from toft.core.errors import HandlerError
from toft.core.scoped_paths import Outside, OutsidePath
from toft_backup.configs import BackupConfig

FOLDER = Outside(folder=True, write=True)


def test_backups_go_to_the_users_folder_and_ten_are_kept(monkeypatch):
    monkeypatch.delenv("TOFT_BACKUP_DIR")
    config = BackupConfig()
    assert (config.dir.given, config.keep_last) == ("~/.toft-backups", 10)


def test_the_variable_chooses_the_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("TOFT_BACKUP_DIR", str(tmp_path / "elsewhere"))
    assert BackupConfig().dir.given == str(tmp_path / "elsewhere")
    assert BackupConfig(dir=str(tmp_path / "named")).dir.given == str(tmp_path / "named")


def test_prune_keeps_one_at_least():
    with pytest.raises(HandlerError) as refused:
        BackupConfig(keep_last=0)
    assert refused.value.code == "INVALID_CONFIG"


def test_every_test_gets_a_backup_folder_of_its_own(tmp_path):
    assert Path(os.environ["TOFT_BACKUP_DIR"]).is_relative_to(tmp_path)
    assert Path(BackupConfig().dir.given).is_relative_to(tmp_path)


@pytest.mark.parametrize("given", ["~/.toft-backups", "~/.toft-backups/personal-x", "~/.toft"])
def test_a_test_that_reaches_for_the_owners_own_folder_fails(given, tmp_path):
    with pytest.raises(pytest.fail.Exception, match="the owner's own"):
        OutsidePath(given).bound(tmp_path, "t", "dir", FOLDER)
