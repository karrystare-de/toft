"""How old the last backup is, once that is worth a word."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from toft.core.ages import stamp

from .conftest import ok, show


@pytest.fixture
def backups(tmp_path, monkeypatch):
    folder = tmp_path / "backups"
    monkeypatch.setenv("TOFT_BACKUP_DIR", str(folder))
    return folder


def test_none_yet_is_said_with_what_makes_one(s, backups):
    said = show(s, "backup", wide=True)["backup"]
    assert (said["newest"], said["old"]) == (None, True)
    (one,) = said["problems"]
    assert one["code"] == "BACKUP_OLD" and "backup create" in one["hint"]
    line = show(s, "backup")["backup"]
    assert line["problems"] == [{"code": "BACKUP_OLD", "message": one["message"]}]
    assert line["hint"] == one["hint"]


def test_one_of_the_last_seven_days_is_nothing_to_speak_of(s, backups):
    ok(s.dispatch("backup.create", passphrase="a passphrase"))
    said = show(s, "backup", wide=True)["backup"]
    assert said["newest"] and said["old"] is False and said["problems"] == []
    (manifest,) = backups.rglob("backup.json")
    body = json.loads(manifest.read_bytes())
    body["made_at"] = stamp(datetime.now(UTC) - timedelta(days=9))
    manifest.write_text(json.dumps(body), encoding="utf-8")
    said = show(s, "backup", wide=True)["backup"]
    assert said["old"] is True and "9 days old" in said["problems"][0]["message"]


def test_a_folder_that_is_gone_is_said_and_is_not_no_backup(s, backups):
    ok(s.dispatch("backup.create", passphrase="a passphrase"))
    import shutil

    shutil.rmtree(backups)
    said = show(s, "backup", wide=True)["backup"]
    assert said["problems"] and said["problems"][0]["hint"]
