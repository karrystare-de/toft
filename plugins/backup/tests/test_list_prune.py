"""`backup.list`, `prune` and `delete`: which backups are a level's, and what goes."""

from __future__ import annotations

import json
import os
import shutil
import sys

import pytest

from toft.contracts import Status
from toft_backup.configs import BackupConfig

from .conftest import (
    PASSPHRASE,
    back_up,
    failed,
    held_by_another,
    level,
    ok,
    place,
    restore,
    session,
    tree,
)


@pytest.fixture
def s(secrets):
    with session(secrets=secrets, backup=BackupConfig(keep_last=2)) as opened:
        yield opened


def names(s) -> list[str]:
    return [b["name"] for b in ok(s.dispatch("backup.list"))["backups"]]


def dated(name: str, day: int, **changes) -> str:
    """A copy of backup `name` made on another day; `changes` go in its manifest."""
    other = f"{changes.get('level', 't')}-2026-11-{day:02}T0805"
    shutil.copytree(place() / name, place() / other)
    manifest = place() / other / "backup.json"
    body = json.loads(manifest.read_bytes())
    body |= {"made_at": f"2026-11-{day:02}T08:05:00.000+00:00", **changes}
    manifest.write_text(json.dumps(body), encoding="utf-8")
    return other


def test_the_newest_is_first_with_its_level_time_and_size(s):
    newest = back_up(s)
    older, oldest = dated(newest, 9), dated(newest, 3)
    report = ok(s.dispatch("backup.list"))
    assert [b["name"] for b in report["backups"]] == [newest, older, oldest]
    first = report["backups"][0]
    assert first["level"] == "t" and first["bytes"] > 0 and first["size"].endswith("B")
    assert report["backups"][1]["made_at"].startswith("2026-11-09T08:05")
    assert (report["keep_last"], first["whole"]) == (2, True)


def test_no_backups_is_an_empty_list(s):
    assert ok(s.dispatch("backup.list"))["backups"] == [] and not place().exists()


def test_prune_keeps_the_newest_and_deletes_the_rest(s):
    newest = back_up(s)
    second, third, fourth = (dated(newest, day) for day in (9, 5, 3))
    plan = ok(s.dispatch("backup.prune", dry_run=True))
    assert [b["name"] for b in plan["backups"]] == [third, fourth]
    assert plan["kept"] == [newest, second] and len(names(s)) == 4
    done = ok(s.dispatch("backup.prune"))
    assert (done["deleted"], done["bytes"]) == (2, plan["bytes"]) and done["bytes"] > 0
    assert names(s) == [newest, second]
    assert ok(s.dispatch("backup.prune"))["deleted"] == 0


def test_prune_touches_nothing_else_in_the_folder(s):
    """Another level's, another machine's, one it can't read, and what is no backup at all."""
    newest = back_up(s)
    dated(newest, 9)
    dated(newest, 8)
    dated(newest, 1, level="other")
    elsewhere = dated(newest, 2, origin="0" * 16)
    unread = dated(newest, 3)
    (place() / unread / "backup.json").write_text("{", encoding="utf-8")
    renamed = place() / "t-before the upgrade"
    shutil.copytree(place() / newest, renamed)
    lies = dated(newest, 4)  # a folder with this level's name, of another level's backup
    body = json.loads((place() / lies / "backup.json").read_bytes()) | {"level": "other"}
    (place() / lies / "backup.json").write_text(json.dumps(body), encoding="utf-8")
    (place() / "t-2026-11-05T0805").write_bytes(b"a file")
    before = {p.name for p in place().iterdir()}
    done = ok(s.dispatch("backup.prune"))
    assert [b["name"] for b in done["backups"]] == ["t-2026-11-08T0805"]
    assert {p.name for p in place().iterdir()} == before - {"t-2026-11-08T0805"}
    listed = s.dispatch("backup.list")
    assert [w.code for w in listed.warnings] == ["BACKUP_UNREADABLE"]
    assert [b["name"] for b in listed.report["backups"] if b["elsewhere"]] == [elsewhere]
    assert [w.code for w in s.dispatch("backup.doctor").warnings] == ["BACKUP_UNREADABLE"]


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX locks no file for its readers")
@pytest.mark.parametrize("operation", ["backup.list", "backup.doctor"])
def test_a_backup_a_program_holds_the_manifest_of_is_named_as_in_use(s, operation):
    name = back_up(s)
    with held_by_another(place() / name / "backup.json"):
        (warning,) = s.dispatch(operation).warnings
    assert warning.code == "BACKUP_IN_USE" and name in warning.message
    assert s.dispatch(operation).warnings == ()


def test_the_newest_whole_one_is_kept_when_the_newest_are_not(s):
    whole = back_up(s)
    name = dated(whole, 30, left_out=[{"path": "raw/x", "why": "locked"}], left_out_count=1)
    other = dated(whole, 29, left_out=[{"path": "raw/x", "why": "locked"}], left_out_count=1)
    older, oldest = dated(whole, 28), dated(whole, 27)
    shutil.rmtree(place() / whole)
    plan = ok(s.dispatch("backup.prune"))
    assert plan["kept"] == [name, other, older]
    assert [b["name"] for b in plan["backups"]] == [oldest]


def test_a_level_a_restore_replaced_is_never_pruned(s):
    name = back_up(s)
    aside = [ok(restore(s, name))["replaced_level"] for _ in range(3)]
    dated(name, 3), dated(name, 2)
    done = ok(s.dispatch("backup.prune"))
    assert done["deleted"] == 1 and set(aside) < set(names(s))
    assert ok(s.dispatch("backup.delete", name=aside[0]))["replaced"] is True
    assert aside[0] not in names(s)
    assert not (level() / "replaced" / aside[0]).exists()


def test_delete_takes_the_one_named(s):
    name, other = back_up(s), back_up(s)
    assert ok(s.dispatch("backup.delete", name=name, dry_run=True))["name"] == name
    assert len(names(s)) == 2
    ok(s.dispatch("backup.delete", name=name))
    assert names(s) == [other] and [p.name for p in place().iterdir()] == [other]


@pytest.mark.parametrize("bad", ["", "..", "t-", "../t-2026-11-03T0805", "C:\\x", "t-2026-11-03"])
def test_a_name_that_is_no_backup_s_is_refused(s, bad):
    back_up(s)
    for op in ("backup.delete", "backup.restore"):
        params = {"passphrase": PASSPHRASE} if op == "backup.restore" else {}
        error = failed(s.dispatch(op, name=bad, **params), "BACKUP_NOT_FOUND")
        assert not bad or bad not in error.message


def test_a_close_name_is_named(s):
    name = back_up(s)
    error = failed(s.dispatch("backup.delete", name=dated_like(name)), "BACKUP_NOT_FOUND")
    assert f"Did you mean `{name}`?" in error.hint


def dated_like(name: str) -> str:
    return name[:-1] + ("1" if name[-1] != "1" else "2")


def test_another_level_s_backup_is_neither_restored_nor_deleted(s):
    name = back_up(s)
    with session("other") as other:
        for op, params in (("backup.restore", {"passphrase": PASSPHRASE}), ("backup.delete", {})):
            failed(other.dispatch(op, name=name, **params), "BACKUP_OF_ANOTHER_LEVEL")
        assert names(other) == []
    assert names(s) == [name]


def test_a_newer_toft_s_backup_is_refused_by_itself(s):
    name = back_up(s)
    newer = dated(name, 9, schema_version=2, files="another shape")
    listed = s.dispatch("backup.list")
    assert [w.code for w in listed.warnings] == ["BACKUP_TOO_NEW"]
    failed(restore(s, newer), "BACKUP_TOO_NEW")
    assert name in names(s)


def test_a_field_this_toft_does_not_know_is_ignored(s):
    name = back_up(s)
    assert dated(name, 9, later="a field of the same version") in names(s)


@pytest.mark.parametrize(
    "changes",
    [
        {"files": -1},
        {"files": True},
        {"bytes": "many"},
        {"catalogs": {}},
        {"catalogs": [{"name": "../x", "bytes": 1, "sha256": "", "version": 1}]},
        {"made_at": "yesterday"},
        {"made_at": "2026-11-09T08:05:00"},
        {"skips": {}},
        {"format": "something else"},
        {"with_secret": "erp"},
        {"listing_sha256": "0"},
        {"settings": []},
        {"settings": {"promote_words": "ORA7"}},
        {"settings_sha256": None},
    ],
    ids=str,
)
def test_a_manifest_toft_did_not_write_is_unreadable(s, changes):
    name = dated(back_up(s), 9)
    manifest = place() / name / "backup.json"
    manifest.write_text(json.dumps(json.loads(manifest.read_bytes()) | changes), "utf-8")
    failed(restore(s, name), "BACKUP_UNREADABLE")


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX renames a folder with open files")
def test_one_in_use_stays_whole_and_the_others_go(s):
    newest = back_up(s)
    dated(newest, 9)
    held, gone = dated(newest, 5), dated(newest, 3)
    before = tree(place() / held)
    with open(place() / held / "backup.json", "rb"):
        result = s.dispatch("backup.prune")
    assert result.status is Status.PARTIAL
    assert [e.code for e in result.errors] == ["BACKUP_IN_USE"]
    assert tree(place() / held) == before and not (place() / gone).exists()


# -- the folder that is not there -----------------------------------------------------------------


@pytest.fixture
def nowhere(tmp_path) -> str:
    """A folder on a drive that is not there (a USB disk that was taken out)."""
    if sys.platform != "win32":
        return str(tmp_path / "media/disk/backups")
    drive = next(c for c in "QRSTUVWXYZ" if not os.path.exists(f"{c}:\\"))
    return f"{drive}:\\toft backups"


@pytest.mark.parametrize("chosen", ["by its variable", "in its config"])
def test_a_folder_that_is_not_there_is_told(secrets, monkeypatch, nowhere, chosen):
    config = {}
    if chosen == "in its config":
        config["backup"] = BackupConfig(dir=nowhere)
    else:
        monkeypatch.setenv("TOFT_BACKUP_DIR", nowhere)
    with session(secrets=secrets, **config) as s:
        ops = (
            "backup.list",
            "backup.prune",
            *(["backup.doctor"] if sys.platform == "win32" else []),
        )
        for op in ops:  # only Windows' paths tell that the drive is gone
            result = s.dispatch(op)
            assert result.status is Status.SUCCESS
            (warning,) = result.warnings
            assert warning.code == "BACKUPS_NOT_THERE" and nowhere not in warning.message, op
            assert "TOFT_BACKUP_DIR" in warning.hint and "toft backup create" in warning.hint


def test_the_doctor_misses_the_folder_only_once_a_backup_was_made(s):
    (warning,) = s.dispatch("backup.doctor").warnings
    assert not place().exists() and warning.code == "BACKUP_OLD"
    (told,) = s.dispatch("backup.list").warnings  # it was never there: nobody took a drive away
    assert told.message.endswith("is not there yet") and told.hint.startswith("The first backup")
    back_up(s)
    place().rename(place().with_name("taken out"))
    assert s.dispatch("backup.list").warnings[0].hint.startswith("Connect its drive")
    (warning,) = s.dispatch("backup.doctor").warnings
    assert warning.code == "BACKUPS_NOT_THERE"


def test_the_folder_nobody_chose_is_not_missed(secrets, monkeypatch, tmp_path):
    """A new user has made no backup yet, and is asked for one."""
    monkeypatch.delenv("TOFT_BACKUP_DIR")
    for home in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(home, str(tmp_path / "home of nobody"))
    with session(secrets=secrets) as s:
        assert s.dispatch("backup.list").warnings == ()
        assert [w.code for w in s.dispatch("backup.doctor").warnings] == ["BACKUP_OLD"]


@pytest.mark.parametrize("part", ["catalogs/vault.sqlite", "files.jsonl", "secrets.tftvault"])
def test_one_that_has_not_all_that_was_put_into_it_is_not_whole(s, part):
    ok(s.dispatch("vault.add", name="erp", platform="oracle", secret="not a real one"))
    older = dated(back_up(s), 9)
    (place() / names(s)[0] / part).unlink()
    newest, other = ok(s.dispatch("backup.list"))["backups"]
    assert (newest["whole"], newest["gone"], newest["left_out"]) == (False, part, 0)
    assert (other["name"], other["whole"], other["gone"]) == (older, True, None)


def test_one_of_which_only_its_manifest_is_left_lacks_all_the_rest(s):
    name = back_up(s)
    for path in (place() / name).iterdir():
        if path.name != "backup.json":
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    (only,) = ok(s.dispatch("backup.list"))["backups"]
    assert only["whole"] is False
    assert only["gone"].split(", ")[:2] == ["settings.json", "secrets.tftvault"]
    assert {"files.jsonl", "catalogs"} < set(only["gone"].split(", "))
    (old, *_) = [w for w in s.dispatch("backup.doctor").warnings if w.code == "BACKUP_OLD"]
    assert "t has no whole backup" in old.message and f"is gone from {name}" in old.message


def test_what_a_restore_set_aside_is_whole_too(s):
    ok(restore(s, back_up(s)))
    aside, _ = sorted(ok(s.dispatch("backup.list"))["backups"], key=lambda b: not b["replaced"])
    assert (aside["replaced"], aside["whole"], aside["gone"]) == (True, True, None)


def test_a_prune_keeps_the_newest_whole_one_beside_two_that_lost_a_part(s):
    first = back_up(s)
    whole = dated(first, 9)
    for name in (first, dated(first, 20)):
        (place() / name / "files.jsonl").unlink()
    assert whole in ok(s.dispatch("backup.prune"))["kept"]


def test_one_dated_later_than_now_says_so(s):
    later = dated(back_up(s), 9, made_at="2999-01-01T00:00:00.000+00:00")
    listed = ok(s.dispatch("backup.list"))["backups"]
    assert [(b["name"], b["ahead"]) for b in listed] == [(later, True), (names(s)[1], False)]
