"""What `backup.doctor` says of a level that no whole backup of the last days would bring back, and
of backups that lie on the disk that the level itself is on."""

from __future__ import annotations

import json
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from toft.contracts import Issue
from toft.core import level_backup, paths
from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.core.tenant import TenantCatalog, toft_home
from toft.session import TenantCommands
from toft_backup.configs import BackupConfig

from .conftest import back_up, held_by_another, level, ok, place, restore, session

LACKS = {"left_out": [{"path": "raw/x", "why": "locked"}], "left_out_count": 1}


def found(s) -> list[Issue]:
    return list(s.dispatch("backup.doctor").warnings)


def codes(s) -> list[str]:
    return [w.code for w in found(s)]


def made(name: str, before: timedelta, **changes) -> str:
    """Backup `name` as one that was made so long ago; `changes` go in its manifest."""
    moment = datetime.now(UTC) - before
    manifest = place() / name / "backup.json"
    body = json.loads(manifest.read_bytes()) | {"made_at": stamp(moment), **changes}
    manifest.write_text(json.dumps(body), encoding="utf-8")
    return name


def another(name: str, before: timedelta, **changes) -> str:
    """A copy of backup `name`, made so long ago, whose folder has another day in its name."""
    other = f"t-2020-01-{len(list(place().iterdir())):02}T0805"
    shutil.copytree(place() / name, place() / other)
    return made(other, before, **changes)


# -- an old backup ---------------------------------------------------------------------------------


@pytest.mark.parametrize("tenant", ["t", "personal"])
def test_a_level_with_no_backup_is_named_with_the_command_that_makes_one(s, secrets, tenant):
    with session(tenant, secrets=secrets) as s:
        (warning,) = found(s)
        assert warning.code == "BACKUP_OLD" and warning.message == f"{tenant} has no backup"
        assert f"toft --tenant {tenant} backup create" in warning.hint
        back_up(s)
        assert found(s) == []


def test_a_backup_of_the_last_seven_days_is_enough_and_an_older_one_is_not(s):
    name = back_up(s)
    made(name, timedelta(days=7) - timedelta(minutes=5))
    assert found(s) == []
    made(name, timedelta(days=7, minutes=5))
    (warning,) = found(s)
    assert warning.code == "BACKUP_OLD"
    assert name in warning.message and "7 days" in warning.message


def test_how_many_days_is_a_setting(secrets):
    with session(secrets=secrets, backup=BackupConfig(old_days=30)) as s:
        made(back_up(s), timedelta(days=29))
        assert found(s) == []
    with session(secrets=secrets, backup=BackupConfig(old_days=1)) as s:
        assert codes(s) == ["BACKUP_OLD"]
    with pytest.raises(HandlerError) as refused:
        BackupConfig(old_days=0)
    assert refused.value.code == "INVALID_CONFIG"


def test_the_time_is_the_one_in_the_backup_and_not_in_its_folders_name(s):
    another(back_up(s), timedelta(days=1))
    shutil.rmtree(next(p for p in place().iterdir() if "2020" not in p.name))
    assert found(s) == []


def test_only_a_backup_that_would_bring_this_level_back_counts(s):
    """Not one that lacks a file, that another home or machine made, or of a clock that was wrong;
    and it is one finding, whatever there is."""
    whole = back_up(s)
    lacking = another(whole, timedelta(days=3), **LACKS)
    another(whole, timedelta(days=2), origin="0" * 16)
    another(whole, timedelta(days=-3))
    assert found(s) == []
    made(whole, timedelta(days=20))
    (warning,) = found(s)
    assert warning.message == (
        f"the newest whole backup of t is 20 days old: {whole}; since then 1 was made that "
        f"lacks something: {lacking} left out raw/x (locked)"
    )
    made(whole, timedelta(days=20), **LACKS)
    (warning,) = found(s)
    assert warning.message.startswith("t has no whole backup; 2 were made that lack something: ")
    assert "Set right what it left out" in warning.hint
    assert "toft --tenant t backup create" in warning.hint


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX locks no file for its readers")
def test_a_backup_that_a_program_holds_may_be_the_new_one(s):
    name = back_up(s)
    with held_by_another(place() / name / "backup.json"):
        assert codes(s) == ["BACKUP_IN_USE"]


def test_a_level_that_a_restore_replaced_is_no_backup(filled):
    """It lies in the level's own folder: what loses the level loses it."""
    name = back_up(filled)
    ok(restore(filled, name))
    assert (level() / "replaced").is_dir()
    made(name, timedelta(days=8))
    assert codes(filled) == ["BACKUP_OLD"]


def test_a_folder_that_is_not_there_says_nothing_of_how_old_its_backups_are(s, disks):
    """Nor of the disk they are on: it may be the one that was taken out."""
    disks |= {"": frozenset({"0"})}  # everything that is there is on one disk
    made(back_up(s), timedelta(days=20))
    assert codes(s) == ["BACKUP_OLD", "BACKUP_SAME_DISK"]
    place().rename(place().with_name("taken out"))
    assert codes(s) == ["BACKUPS_NOT_THERE"]


def test_a_backup_that_can_t_be_read_is_named_beside_it(s):
    name = back_up(s)
    (place() / name / "backup.json").write_text("{", encoding="utf-8")
    assert codes(s) == ["BACKUP_UNREADABLE", "BACKUP_OLD"]


# -- an archived tenant ----------------------------------------------------------------------------


def archive(before: timedelta = timedelta()) -> datetime:
    """Archive tenant t, as if that was so long ago; when that was."""
    with TenantCommands() as tenants:
        ok(tenants.dispatch("tenant.archive", name="t"))
    moment = (datetime.now(UTC) - before).isoformat(timespec="seconds")
    with TenantCatalog.at(toft_home()) as catalog, catalog.changing():
        catalog.execute("UPDATE tenants SET archived_at = ? WHERE name = 't'", (moment,))
    return datetime.fromisoformat(moment)


def test_an_archived_tenant_is_asked_for_one_backup_and_never_again(secrets):
    """Nothing changes there any more. toft backs up no archived tenant, so it says what to do."""
    with session(secrets=secrets) as s:
        name = back_up(s)
    made(name, timedelta(days=400, hours=1))
    archive(timedelta(days=365))
    with session(secrets=secrets) as s:
        (warning,) = found(s)
    assert warning.code == "BACKUP_OLD"
    assert warning.message == f"t was archived 35 days after its newest whole backup, {name}"
    steps = ("tenant unarchive t", "--tenant t backup create", "tenant archive t")
    assert [step in warning.hint for step in steps] == [True] * 3
    made(name, timedelta(days=366))  # as those three commands leave it, a year later
    with session(secrets=secrets) as s:
        assert found(s) == []


def test_a_backup_of_seven_days_is_not_old_and_one_of_a_second_more_is(secrets):
    with session(secrets=secrets) as s:
        name = back_up(s)
    week = archive(timedelta(days=30)) - timedelta(days=7)
    made(name, timedelta(), made_at=stamp(week))
    with session(secrets=secrets) as s:
        assert codes(s) == []
        made(name, timedelta(), made_at=stamp(week - timedelta(seconds=1)))
        assert codes(s) == ["BACKUP_OLD"]


def test_an_archived_tenant_without_a_backup_is_named(secrets):
    with session(secrets=secrets) as s:
        assert codes(s) == ["BACKUP_OLD"]
    archive(timedelta(days=30))
    with session(secrets=secrets) as s:
        (warning,) = found(s)
    assert warning.message == "t is archived, and has no backup"


def test_one_that_was_archived_nobody_knows_when_is_judged_by_today(secrets):
    with session(secrets=secrets) as s:
        name = back_up(s)
    archive()
    with TenantCatalog.at(toft_home()) as catalog, catalog.changing():
        catalog.execute("UPDATE tenants SET archived_at = NULL WHERE name = 't'")
    with session(secrets=secrets) as s:
        assert found(s) == []
        made(name, timedelta(days=20))
        (warning,) = found(s)
    assert warning.message == f"the newest whole backup of t is 20 days old: {name}"
    assert "tenant unarchive t" in warning.hint


# -- the same disk ---------------------------------------------------------------------------------


@pytest.fixture
def disks(monkeypatch):
    """Which disks each folder is on, as a test says it: by a part of its path. As the system, it
    can say nothing of a folder that is not there."""
    told: dict[str, frozenset[str] | None] = {}

    def of(path):
        assert Path(path).is_dir(), f"asked of {path}, which is not there"
        return next((on for part, on in told.items() if part in str(path)), None)

    monkeypatch.setattr(level_backup, "disks_of", of)
    return told


def test_backups_on_the_levels_own_disk_are_named_and_on_another_are_not(s, disks):
    back_up(s)
    disks |= {"tenants": frozenset({"0"}), place().name: frozenset({"1"})}
    assert found(s) == []
    disks[place().name] = frozenset({"0", "1"})  # a part of the volume is on the same one
    (warning,) = found(s)
    assert warning.code == "BACKUP_SAME_DISK"
    assert "TOFT_BACKUP_DIR" in warning.hint and str(place()) not in warning.message


@pytest.mark.parametrize("unknown", ["tenants", "backups", "both"])
def test_a_disk_that_can_t_be_told_is_not_spoken_of(s, disks, unknown):
    back_up(s)
    if unknown != "both":
        known = place().name if unknown == "tenants" else "tenants"
        disks[known] = frozenset({"0"})
    assert found(s) == []


def test_what_the_system_itself_says_is_what_is_told(s, monkeypatch):
    """The test's level and its backups lie side by side, before the first backup and after it."""
    monkeypatch.setattr(level_backup, "disks_of", paths.disks_of)
    if paths.disks_of(place().parent) is None:
        assert sys.platform == "linux"
        pytest.skip("a container's file system, or one in memory, names no disk")
    assert codes(s) == ["BACKUP_OLD", "BACKUP_SAME_DISK"]
    back_up(s)
    assert codes(s) == ["BACKUP_SAME_DISK"]


def test_a_folder_that_the_first_backup_makes_is_judged_by_where_it_will_be(s, disks):
    """Before the first one too: that is the best moment to choose another."""
    assert not place().exists()
    disks |= {"tenants": frozenset({"0"}), place().parent.name: frozenset({"0"})}
    assert codes(s) == ["BACKUP_OLD", "BACKUP_SAME_DISK"]
    assert not place().exists()
