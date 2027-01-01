"""`backup.create`: what a backup holds, what it skips, and what it refuses."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest

from toft.contracts import Status
from toft.core import catalog, level_backup, level_copy, locks
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import add_profile
from toft_backup import MODULE
from toft_backup.configs import BackupConfig

from .conftest import (
    PASSPHRASE,
    SECRET,
    back_up,
    failed,
    held_by_another,
    level,
    ok,
    place,
    restore,
    session,
    tree,
    write,
)


def scope_folder(name: str, kind: str) -> None:
    """A scope of `kind` by its row alone, as the module that owns it makes one."""
    with closing(sqlite3.connect(level() / "catalogs/storage.sqlite")) as con, con:
        con.execute(
            "INSERT INTO scopes (id, name, kind, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 'open', '2026-12-20T08:05:00.000+00:00', "
            "'2026-12-20T08:05:00.000+00:00')",
            (name, name, kind),
        )


def test_a_backup_holds_the_catalogs_the_files_and_the_secrets_encrypted(filled):
    report = ok(filled.dispatch("backup.create", passphrase=PASSPHRASE))
    assert re.fullmatch(r"t-\d{4}-\d\d-\d\dT\d{4}", report["name"])
    folder = place() / report["name"]
    assert sorted(p.name for p in folder.iterdir()) == [
        "backup.json",
        "catalogs",
        "files",
        "files.jsonl",
        "secrets.tftvault",
        "settings.json",
    ]
    assert tree(folder / "files") == {"raw/one.txt": b"one", "raw/deep/two.txt": b"two"}
    there = {p.name for p in (level() / "catalogs").glob("*.sqlite")}
    assert (
        {p.name for p in (folder / "catalogs").iterdir()}
        == there
        >= {
            "artifacts.sqlite",
            "lookups.sqlite",
            "runs.sqlite",
            "storage.sqlite",
            "vault.sqlite",
        }
    )
    assert (report["catalogs"], report["files"], report["secrets"]) == (len(there), 2, 1)
    assert report["whole"] is True and report["bytes"] > 0
    assert [p.name for p in place().iterdir()] == [report["name"]]  # no lock, no stage


def test_a_dry_run_lists_what_it_would_copy_and_writes_nothing(filled):
    scope_folder("runtimes/default", "runtime")
    write("files/runtimes/default/runtime.toml", b"[runtime]")
    write("files/runtimes/default/.venv/lib.py", b"x" * 5_000_000)
    before = tree(toft_home() / "tenants" / "t" / "files")
    report = ok(filled.dispatch("backup.create", dry_run=True))
    assert not place().exists() and tree(level() / "files") == before
    assert (report["name"], report["dry_run"], report["secrets"]) == (None, True, 1)
    assert report["holds"]["scopes"] == ["raw"] and report["holds"]["secrets"] == ["erp"]
    assert "vault" in report["holds"]["catalogs"]
    assert report["skips"]["runtimes"] == ["runtimes/default"]
    assert report["files"] == 3  # one of them the runtime's definition
    assert 100_000 < report["bytes"] < 5_000_000 and report["size"]  # the catalogs, no .venv


def test_what_is_made_again_is_skipped_and_each_runtime_toml_kept(filled):
    ok(filled.dispatch("storage.create", scope="site", kind="project"))
    for scope, kind in (("runtimes/default", "runtime"), ("runtimes/store", "store")):
        scope_folder(scope, kind)
    write("files/runtimes/default/runtime.toml", b"[runtime]")
    write("files/runtimes/default/.venv/pyvenv.cfg", b"venv")
    write("files/runtimes/store/wheel.whl", b"wheel")
    write("files/site/app.py", b"app")
    for made in (".venv/x.py", "web/node_modules/m.js", "src/__pycache__/a.pyc"):
        write(f"files/site/{made}", b"made")
    write("temp/scopes/tmp-1/scratch.bin", b"scratch")
    folder = place() / back_up(filled)
    held = tree(folder)
    assert held["files/runtimes/default/runtime.toml"] == b"[runtime]"
    assert held["files/site/app.py"] == b"app"
    skipped = (b"venv", b"wheel", b"made", b"scratch")
    assert not [name for name, data in held.items() if data in skipped]


def test_what_a_module_makes_again_is_skipped_and_a_restore_works_without_it(filled):
    """The kits' zips, which toft keeps for seven days, and the toolkit's cache."""
    zip_ = {"name": "sqlite", "size": "slim"}
    made = ok(filled.dispatch("toolkit.zip", **zip_))
    ok(filled.dispatch("toolkit.bundle", names=["sqlite"]))
    write("files/toolkit/cache/uv/uv.exe", b"uv")
    dry = ok(filled.dispatch("backup.create", dry_run=True))
    assert dry["skips"]["rebuilt"] == ["toolkit/cache", "toolkit/zips"]
    name = back_up(filled)
    held = {n for n in tree(place() / name / "files") if n.startswith("toolkit/")}
    assert held == {"toolkit/dist/sqlite-slim.zip", "toolkit/dist/sqlite-slim.zip.sha256"}
    ok(restore(filled, name))
    assert ok(filled.dispatch("toolkit.zips"))["zips"] == []
    again = ok(filled.dispatch("toolkit.zip", **zip_))
    assert again["already"] is False and again["sha256"] == made["sha256"]


def test_a_backup_from_before_modules_said_what_they_make_again_is_restored(filled):
    name = back_up(filled)
    manifest = place() / name / "backup.json"
    body = json.loads(manifest.read_bytes())
    del body["skips"]["made_again"]
    manifest.write_text(json.dumps(body), encoding="utf-8")
    ok(restore(filled, name))


def test_a_catalog_is_copied_while_another_connection_writes_it(filled, monkeypatch):
    """What is in its -wal file only is in the copy; a write that is not committed is not."""
    monkeypatch.setattr(catalog, "BUSY_TIMEOUT_MS", 200)  # its writer never lets go: not 5 s
    with closing(sqlite3.connect(level() / "catalogs/lookups.sqlite")) as con:
        con.execute("UPDATE lookups SET description = 'committed'")
        con.commit()
        con.execute("UPDATE lookups SET description = 'half done'")
        folder = place() / back_up(filled)
        con.rollback()
    with closing(sqlite3.connect(folder / "catalogs/lookups.sqlite")) as con:
        assert con.execute("SELECT description FROM lookups").fetchall() == [("committed",)]
    assert not list((folder / "catalogs").glob("*-wal"))


def every_byte_under(root) -> bytes:
    files = (p for p in root.rglob("*") if p.is_file() and p.suffix != ".lock")
    return b"".join(p.read_bytes() for p in files)


def test_neither_the_passphrase_nor_a_secret_is_written_anywhere(filled, capsys):
    result = filled.dispatch("backup.create", passphrase=PASSPHRASE)
    name = ok(result)["name"]
    ok(filled.dispatch("backup.restore", name=name, passphrase=PASSPHRASE))
    failed(filled.dispatch("backup.restore", name=name, passphrase="WRONG-one"), WRONG)
    with RunCatalog.for_tenant(filled.context) as cat:
        kept = json.dumps(cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs"))
    written = every_byte_under(toft_home()) + every_byte_under(place())
    printed = "".join(capsys.readouterr())
    for marker in (SECRET, PASSPHRASE, "WRONG-one"):
        assert marker not in kept + printed + json.dumps(result.to_dict(), default=str)
        assert marker.encode() not in written
    assert b"TFTVAULT" not in every_byte_under(level() / "catalogs")


WRONG = "EXPORT_NOT_DECRYPTED"


@pytest.mark.parametrize("given", [{}, {"passphrase": ""}])
def test_a_backup_needs_a_passphrase(filled, given):
    assert (
        "--passphrase -"
        in failed(filled.dispatch("backup.create", **given), "PASSPHRASE_REQUIRED").hint
    )
    assert not place().exists()


def test_the_folder_is_no_part_of_a_git_worktree(filled, monkeypatch):
    (place() / "sub").mkdir(parents=True)
    (place() / ".git").mkdir()
    for folder in (place(), place() / "sub", place() / "not there yet"):
        with session(backup=BackupConfig(dir=str(folder))) as s:
            for op, params in (
                ("backup.create", {"passphrase": PASSPHRASE}),
                ("backup.create", {"dry_run": True}),
                ("backup.list", {}),
                ("backup.prune", {}),
            ):
                error = failed(s.dispatch(op, **params), "PATH_IN_SOURCE_TREE")
                assert "TOFT_BACKUP_DIR" in error.hint and str(folder) not in error.message
            found = s.dispatch("backup.doctor")
            assert [w.code for w in found.warnings] == ["PATH_IN_SOURCE_TREE"]


def test_the_folder_is_outside_toft_home(filled):
    with session(backup=BackupConfig(dir=str(toft_home() / "backups"))) as s:
        failed(s.dispatch("backup.create", passphrase=PASSPHRASE), "INSIDE_TOFT_HOME")


def test_a_link_is_named_and_never_followed(filled, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_bytes(b"OUTSIDE-MARKER")
    junction = level() / "files/raw/link"
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", junction, outside], check=True, stdout=subprocess.DEVNULL
        )
    else:
        junction.symlink_to(outside)
    result = filled.dispatch("backup.create", passphrase=PASSPHRASE)
    assert result.status is Status.PARTIAL and result.report["whole"] is False
    (warning,) = result.warnings
    assert warning.code == "BACKUP_LEFT_OUT" and "raw/link" in warning.message and warning.hint
    assert b"OUTSIDE-MARKER" not in every_byte_under(place())
    (listed,) = ok(filled.dispatch("backup.list"))["backups"]
    assert (listed["whole"], listed["left_out"]) == (False, 1)


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX locks no file for its readers")
def test_a_file_another_program_locks_is_named_and_the_rest_is_there(filled):
    """Excel keeps a workbook it has open from everybody else."""
    import _winapi
    import msvcrt

    path = write("files/raw/book.xlsx", b"PK")
    handle = _winapi.CreateFile(str(path), 0x80000000, 0, 0, 3, 0, 0)  # shares nothing
    fd = msvcrt.open_osfhandle(handle, 0)
    try:
        result = filled.dispatch("backup.create", passphrase=PASSPHRASE)
    finally:
        os.close(fd)
    assert result.status is Status.PARTIAL
    assert "raw/book.xlsx: it can't be read (another program holds it open)" in (
        result.warnings[0].message
    )
    assert result.report["files"] == 2


def test_a_damaged_catalog_stops_the_backup(filled):
    write("catalogs/docs.sqlite", b"nonsense" * 1000)
    error = failed(filled.dispatch("backup.create", passphrase=PASSPHRASE), "CATALOG_CORRUPT")
    assert "docs.sqlite" in error.message
    assert list(place().iterdir()) == []


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX locks no file for its readers")
def test_a_catalog_another_program_holds_stops_the_backup_and_is_not_called_damaged(filled):
    with held_by_another(level() / "catalogs/lookups.sqlite"):
        result = filled.dispatch("backup.create", passphrase=PASSPHRASE)
    error = failed(result, "CATALOG_UNAVAILABLE")
    assert "lookups.sqlite" in error.message and "another program holds it open" in error.message
    assert list(place().iterdir()) == []
    back_up(filled)


@pytest.mark.parametrize("when", ["before", "half way"])
def test_a_full_disk_leaves_nothing_of_the_backup(filled, monkeypatch, when):
    if when == "before":
        usage = type("Usage", (), {"free": 100})
        monkeypatch.setattr(level_backup.shutil, "disk_usage", lambda _: usage)
    else:

        def full(*_):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(level_copy, "_stream", full)
    failed(filled.dispatch("backup.create", passphrase=PASSPHRASE), "DISK_FULL")
    assert list(place().iterdir()) == []


def test_two_in_one_minute_have_names_of_their_own(filled, monkeypatch):
    names = [back_up(filled) for _ in range(3)]
    assert len(set(names)) == 3 and all(n.startswith("t-20") for n in names)


def test_what_a_dead_backup_left_is_removed_and_one_being_made_stays(filled):
    name = back_up(filled)
    dead, alive = (place() / f".making-t-2026-12-01T080{n}" for n in (1, 2))
    others = place() / ".making-other-2026-12-01T0801"
    for folder in (dead, alive, others):
        (folder / "files").mkdir(parents=True)
    warning = filled.dispatch("backup.doctor").warnings
    assert [w.code for w in warning] == ["BACKUP_LEFTOVER"]
    lock = level_backup.try_lock(place() / f"{alive.name}.lock")
    try:
        ok(filled.dispatch("backup.prune"))
    finally:
        level_backup.drop(lock, place() / f"{alive.name}.lock")
    assert {p.name for p in place().iterdir()} == {name, alive.name, others.name}


def test_an_empty_level_can_be_backed_up(s):
    report = ok(s.dispatch("backup.create", passphrase=PASSPHRASE))
    assert (report["files"], report["secrets"]) == (0, 0)


def test_a_profile_whose_secret_is_gone_is_told(filled, secrets):
    add_profile(filled, "crm", "echo", secret="another")
    secrets.entries.clear()
    result = filled.dispatch("backup.create", passphrase=PASSPHRASE)
    assert result.status is Status.SUCCESS and result.report["secrets"] == 0
    assert [w.code for w in result.warnings] == ["NEEDS_SECRET"]


def test_an_archived_level_can_be_listed_and_not_changed(filled):
    from toft.session import TenantCommands

    name = back_up(filled)
    filled.close()
    with TenantCommands() as tenants:
        ok(tenants.dispatch("tenant.archive", name="t"))
    with session() as s:
        assert [b["name"] for b in ok(s.dispatch("backup.list"))["backups"]] == [name]
        assert s.dispatch("backup.doctor").warnings == ()
        for op, params in (
            ("backup.create", {"passphrase": PASSPHRASE}),
            ("backup.restore", {"name": name, "passphrase": PASSPHRASE}),
            ("backup.prune", {}),
            ("backup.delete", {"name": name}),
        ):
            failed(s.dispatch(op, **params), "TENANT_ARCHIVED")


def test_everything_runs_in_main():
    assert {h.runs_in for h in MODULE.handlers} == {"main"}


def test_what_is_in_the_trash_is_said_to_be_left_out(filled):
    ok(filled.dispatch("storage.trash", scope="raw", path="one.txt"))
    for params in ({"dry_run": True}, {"passphrase": PASSPHRASE}):
        report = ok(filled.dispatch("backup.create", **params))
        assert report["skips"]["trash"] == 1 and report["whole"] is True


def test_a_lake_s_locks_are_no_part_of_its_backup(filled):
    """toft's own, and held by whoever writes to a table: no reason for a backup not to be
    whole."""
    ok(filled.dispatch("storage.create", scope="lake", kind="lake"))
    held = write("files/lake/toft.locks/orders/write.lock", b"")
    own = write("files/raw/toft.locks/notes.txt", b"a folder of the owner's own")
    lock = locks.try_lock(held)
    assert lock is not None
    try:
        planned = ok(filled.dispatch("backup.create", dry_run=True))
        name = back_up(filled)
    finally:
        locks.unlock(lock)
    assert planned["whole"] is True
    copy = place() / name / "files"
    assert (copy / "lake/lake.toml").is_file() and not (copy / "lake/toft.locks").exists()
    assert (copy / own.relative_to(level() / "files")).is_file()
