"""`backup.restore`: what it refuses before anything changes, who may have the level open, what
it reports, and a level that is damaged or was made elsewhere."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import threading
from contextlib import closing
from types import SimpleNamespace

import pytest

from toft.contracts import ErrorCategory, Status
from toft.core import level_backup, level_swap
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome
from toft.session import Session
from toft.testing import MemorySecrets, add_profile, inline_session

from .conftest import (
    SECRET,
    back_up,
    failed,
    level,
    ok,
    place,
    restore,
    session,
    tree,
    write,
)


def snapshot() -> dict[str, bytes]:
    """The level's files, and what its catalogs hold but for its runs and sessions."""
    found = tree(level() / "files")
    for path in sorted((level() / "catalogs").glob("*.sqlite")):
        if path.stem in ("runs", "sessions"):
            continue
        with closing(sqlite3.connect(path)) as con:
            found[path.name] = "\n".join(con.iterdump()).encode()
    return found


def unchanged(before: dict[str, bytes]) -> None:
    assert snapshot() == before
    assert not (level() / "restore/journal.json").exists()
    assert not (level() / "restore/new").exists()
    assert not list((level() / "replaced").glob("*"))


@pytest.fixture
def name(filled) -> str:
    """A backup of the level, which changed since."""
    made = back_up(filled)
    ok(filled.dispatch("lookups.set", name="currency", data="USD"))
    write("files/raw/new.txt", b"new")
    return made


# -- a dry run ------------------------------------------------------------------------------------


def test_a_dry_run_says_what_it_would_restore_and_writes_nothing(filled, name, secrets):
    before, kept = snapshot(), dict(secrets.entries)
    report = ok(restore(filled, name, dry_run=True))
    assert (report["name"], report["dry_run"], report["files"]) == (name, True, 2)
    assert report["holds"]["secrets"] == ["erp"] and "vault" in report["holds"]["catalogs"]
    assert "replaced_level" not in report
    unchanged(before)
    assert secrets.entries == kept


def test_a_dry_run_needs_no_passphrase_and_tries_the_one_given(filled, name):
    ok(filled.dispatch("backup.restore", name=name, dry_run=True))
    failed(restore(filled, name, "WRONG", dry_run=True), "EXPORT_NOT_DECRYPTED")
    failed(filled.dispatch("backup.restore", name=name), "PASSPHRASE_REQUIRED")


# -- what it refuses -------------------------------------------------------------------------------


def test_a_wrong_passphrase_restores_nothing(filled, name, secrets):
    before, kept = snapshot(), dict(secrets.entries)
    failed(restore(filled, name, "WRONG"), "EXPORT_NOT_DECRYPTED")
    unchanged(before)
    assert secrets.entries == kept


def damage_a_file(folder):
    (folder / "files/raw/one.txt").write_bytes(b"two")


def damage_a_catalog(folder):
    (folder / "catalogs/lookups.sqlite").write_bytes(b"nonsense" * 100)


def swap_a_catalog(folder):
    """For another good one, which SQLite finds nothing wrong in."""
    with closing(sqlite3.connect(folder / "catalogs/lookups.sqlite")) as con, con:
        con.execute("UPDATE lookups SET value = '\"USD\"'")


def lose_a_file(folder):
    (folder / "files/raw/one.txt").unlink()


def cut_the_list_short(folder):
    path = folder / "files.jsonl"
    path.write_text(path.read_text("ascii").splitlines(True)[0], "ascii")


def change_the_secrets(folder):
    path = folder / "secrets.tftvault"
    *kept, last = path.read_bytes()
    path.write_bytes(bytes([*kept, last ^ 1]))  # it is random: any byte put there may be it


@pytest.mark.parametrize(
    "damage",
    [
        damage_a_file,
        damage_a_catalog,
        swap_a_catalog,
        lose_a_file,
        cut_the_list_short,
        change_the_secrets,
    ],
)
def test_a_damaged_backup_restores_nothing(filled, name, damage):
    before = snapshot()
    damage(place() / name)
    failed(restore(filled, name), "BACKUP_DAMAGED")
    unchanged(before)


def test_no_path_of_its_list_leads_out_of_the_level(filled, name):
    before = snapshot()
    listing = place() / name / "files.jsonl"
    line = json.loads(listing.read_text("ascii").splitlines()[-1])
    evil = json.dumps(line | {"path": "../../../../evil.txt"}) + "\n"
    listing.write_text(listing.read_text("ascii") + evil, "ascii")
    manifest = place() / name / "backup.json"
    body = json.loads(manifest.read_bytes())
    body["listing_sha256"] = level_backup.hashlib.sha256(listing.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(body), "utf-8")
    failed(restore(filled, name), "BACKUP_DAMAGED")
    unchanged(before)
    assert not list(toft_home().parent.rglob("evil.txt"))


def test_a_newer_toft_s_catalog_restores_nothing(filled, name):
    before = snapshot()
    path = place() / name / "catalogs/lookups.sqlite"
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("PRAGMA user_version = 999")
    manifest = place() / name / "backup.json"
    body = json.loads(manifest.read_bytes())
    for catalog in body["catalogs"]:
        if catalog["name"] == "lookups":
            digest = level_backup.hashlib.sha256(path.read_bytes()).hexdigest()
            catalog |= {"version": 999, "sha256": digest}
    manifest.write_text(json.dumps(body), "utf-8")
    failed(restore(filled, name), "CATALOG_TOO_NEW")
    unchanged(before)


def test_a_disk_with_no_room_for_both_restores_nothing(filled, name, monkeypatch):
    before = snapshot()
    usage = type("Usage", (), {"free": 100})
    monkeypatch.setattr(level_backup.shutil, "disk_usage", lambda _: usage)
    failed(restore(filled, name), "DISK_FULL")
    unchanged(before)


def test_a_disk_that_fills_up_half_way_restores_nothing(filled, name, monkeypatch):
    before = snapshot()

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(level_backup, "put_back", full)
    failed(restore(filled, name), "DISK_FULL")
    unchanged(before)


def full_from(monkeypatch, nth: int) -> list[str]:
    """The disk is full at the `nth` thing that a restore writes down, and from then on: the names
    of what it tried to write."""
    tried, real = [], level_swap.write_atomic

    def full(path, data, **how):
        tried.append(path.name)
        if len(tried) >= nth:
            raise OSError(28, "No space left on device", str(path))
        real(path, data, **how)

    monkeypatch.setattr(level_swap, "write_atomic", full)
    return tried


# what is written before the renames: the journal, the replaced level's own files, the journal's
# copy, and the journal with the renames
FIRST = [*["journal.json"] * 2, "backup.json", "settings.json", "secrets.tftvault",
         *["journal.json"] * 2]  # fmt: skip


@pytest.mark.parametrize("nth", range(1, len(FIRST) + 1))
def test_a_disk_with_no_room_for_the_journal_restores_nothing(filled, name, monkeypatch, nth):
    before = snapshot()
    with monkeypatch.context() as patched:
        tried = full_from(patched, nth)
        error = failed(restore(filled, name), "DISK_FULL")
        assert "TOFT_HOME" in error.hint and str(level()) not in str(error)
        assert tried == FIRST[:nth]
        unchanged(before)
    ok(restore(filled, name))


def test_a_disk_that_is_full_once_the_folders_are_renamed_ends_no_restore(
    filled, name, secrets, monkeypatch
):
    """Nothing more needs room, the note that it is not through either: else the level would be
    shut until there is some."""
    with monkeypatch.context() as patched:
        tried = full_from(patched, len(FIRST) + 1)
        ok(restore(filled, name))
        assert tried == [*FIRST, "journal.json"]
        assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
        assert filled.dispatch("backup.list").warnings == ()
        tried.clear()

        def refuse(*_):
            raise HandlerError(ErrorCategory.RESOURCE, "KEYRING_UNAVAILABLE", "locked", "Unlock.")

        patched.setattr(MemorySecrets, "set", refuse)
        secrets.entries.clear()
        result = restore(filled, name)
        assert result.status is Status.PARTIAL and tried[-1] == "unfinished.json"
        assert [w.code for w in filled.dispatch("backup.list").warnings] == ["RESTORE_UNFINISHED"]
        assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
    ok(restore(filled, name))
    assert filled.dispatch("backup.list").warnings == ()


def test_a_keyring_that_keeps_nothing_is_said_before_anything_changes(filled, name, monkeypatch):
    before = snapshot()
    monkeypatch.setattr(MemorySecrets, "unusable", lambda _: "the keyring is locked")
    failed(restore(filled, name), "SECRET_STORE_UNUSABLE")
    unchanged(before)


# -- who has the level open ------------------------------------------------------------------------


def test_another_open_session_is_named_and_nothing_changes(filled, name):
    before = snapshot()
    with session() as other:
        error = failed(restore(filled, name), "LEVEL_IN_USE")
        assert f"session {other.token}" in error.message and "s.close()" in error.hint
        dry = restore(filled, name, dry_run=True)  # it says so too, and shows the rest
        assert [w.code for w in dry.warnings] == ["LEVEL_IN_USE"] and dry.report["files"] == 2
        unchanged(before)
    ok(restore(filled, name))


def test_a_session_that_no_list_has_may_be_the_capture_windows(filled, name):
    """Its owner sees a window, and no session: `toft.capture.work` records none."""
    with Session("t", record=False):
        error = failed(restore(filled, name), "LEVEL_IN_USE")
    assert "If toft's capture window is open, close it (Esc)." in error.hint


@pytest.mark.parametrize(
    ("mine", "fix"), [(True, "on the page that started it"), (False, "own Backups page")]
)
def test_an_open_console_is_told_apart_from_a_program(filled, name, monkeypatch, mine, fix):
    """Its owner sees a browser, and no session to close: one that restores there looks at the
    page whose call runs, one in a terminal at the console."""
    if not mine:
        elsewhere = SimpleNamespace(getpid=lambda: os.getpid() + 1)
        monkeypatch.setattr("toft_backup.holders.os", elsewhere)
    with Session("t", opened_by="console") as console:
        error = failed(restore(filled, name), "LEVEL_IN_USE")
    assert f"the console's session {console.token}" in error.message
    assert fix in error.hint and "s.close()" not in error.hint


def test_a_session_that_comes_in_while_it_stages_stops_it(filled, name, monkeypatch):
    before, opened = snapshot(), []
    stage = level_backup.Level.stage

    def slow(self, *args):
        left = stage(self, *args)
        opened.append(session())
        return left

    monkeypatch.setattr(level_backup.Level, "stage", slow)
    try:
        failed(restore(filled, name), "LEVEL_IN_USE")
    finally:
        opened[0].close()
    unchanged(before)


class Slow(Handler):
    """A call that runs until it is told to end."""

    name, module, safety_tier = "slow.call", "slow", "S1"
    begun, end = threading.Event(), threading.Event()

    def on_handle(self, request):
        self.begun.set()
        assert self.end.wait(60)
        return Outcome()


def test_a_call_of_the_session_s_own_that_still_runs_is_named(secrets):
    from toft.core.config import ModuleConfig
    from toft.vault.configs import VaultConfig

    Slow.begun.clear(), Slow.end.clear()
    slow = ModuleSpec("slow", ModuleConfig, (Slow,))
    with inline_session("t", modules=(slow,), vault=VaultConfig(secret_store=secrets)) as s:
        name = back_up(s)
        running = threading.Thread(target=s.dispatch, args=("slow.call",))
        running.start()
        try:
            assert Slow.begun.wait(60)
            error = failed(restore(s, name), "LEVEL_IN_USE")
        finally:
            Slow.end.set()
            running.join()
        assert "slow.call" in error.message
        ok(restore(s, name))


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX renames a folder with open files")
def test_a_file_open_in_another_program_leaves_the_level_as_it_was(filled, name, monkeypatch):
    from toft.core import level_swap

    monkeypatch.setattr(level_swap, "RENAME_S", 0.2)
    before = snapshot()
    with open(level() / "files/raw/one.txt", "rb"):
        error = failed(restore(filled, name), "LEVEL_IN_USE")
    assert "nothing was changed" in error.message
    unchanged(before)
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "USD"


# -- what else comes back, and what does not -------------------------------------------------------


def test_the_trash_stays_today_s(filled, name):
    """Its files lie in `temp/`, which a restore leaves alone."""
    ok(filled.dispatch("storage.trash", scope="raw", path="new.txt"))
    ok(restore(filled, name))
    (item,) = ok(filled.dispatch("storage.trash_list"))["trash"]
    ok(filled.dispatch("storage.restore", trash_id=item["trash_id"]))
    assert (level() / "files/raw/new.txt").read_bytes() == b"new"


def test_the_package_store_is_moved_over_and_runtimes_lose_their_venv(filled):
    from .test_create import scope_folder

    for scope, kind in (("runtimes/default", "runtime"), ("runtimes/store", "store")):
        scope_folder(scope, kind)
    write("files/runtimes/default/runtime.toml", b"[runtime]")
    write("files/runtimes/default/.venv/pyvenv.cfg", b"venv")
    write("files/runtimes/store/wheel.whl", b"wheel")
    report = ok(restore(filled, back_up(filled)))
    held = tree(level() / "files/runtimes")
    assert held == {"default/runtime.toml": b"[runtime]", "store/wheel.whl": b"wheel"}
    assert report["rebuilt"]["runtimes"] == ["runtimes/default"]


def test_a_secret_with_no_profile_and_a_profile_with_no_secret_are_named(
    filled, secrets, monkeypatch
):
    """A profile renamed or added between the export and the copy of the vault's catalog."""
    add_profile(filled, "crm", "echo", secret="another")
    make = level_backup.Level.make

    def change_between(self, holds, *args):
        ok(filled.dispatch("vault.archive", name="crm"))
        add_profile(filled, "late", "echo", secret="made late")
        return make(self, holds, *args)

    monkeypatch.setattr(level_backup.Level, "make", change_between)
    name = back_up(filled)
    secrets.entries.clear()
    result = restore(filled, name)
    assert result.status is Status.SUCCESS
    assert result.report["no_profile"] == ["crm"] and result.report["without_secret"] == ["late"]
    codes = [w.code for w in result.warnings]
    assert "SECRET_WITHOUT_PROFILE" in codes and "NEEDS_SECRET" in codes
    assert [v for v in secrets.entries.values()] == [SECRET]


def test_a_secret_that_was_lost_before_the_restore_is_not_asked_for(filled, name, secrets):
    """It is the level that goes whose profile lacks one. The restored one has its secret, which
    the command in such a warning would write over."""
    secrets.entries.clear()
    result = restore(filled, name)
    assert ok(result)["secrets"] == 1 and list(secrets.entries.values()) == [SECRET]
    assert "NEEDS_SECRET" not in [w.code for w in result.warnings]
    aside = ok(restore(filled, result.report["replaced_level"], dry_run=True))
    assert aside["holds"]["needs_secret"] == ["erp"]  # it says so of itself


def test_a_profile_archived_in_another_home_has_no_secret_here(
    filled, secrets, monkeypatch, tmp_path
):
    """As the README says: a profile's id is the same in both homes, and so is its entry."""
    name = back_up(filled)
    filled.close()
    with monkeypatch.context() as other:
        other.setenv("TOFT_HOME", str(tmp_path / "second home"))
        with session(secrets=secrets) as there:
            ok(restore(there, name))
            ok(there.dispatch("vault.archive", name="erp"))
    with session(secrets=secrets) as here:
        (issue,) = here.dispatch("vault.doctor").warnings
    assert issue.code == "SECRET_UNAVAILABLE" and "erp" in issue.message


def test_secrets_the_keyring_refuses_leave_the_level_restored_and_say_so(
    filled, name, secrets, monkeypatch
):
    def refuse(*_):
        raise HandlerError(ErrorCategory.RESOURCE, "KEYRING_UNAVAILABLE", "locked", "Unlock it.")

    with monkeypatch.context() as mp:
        mp.setattr(MemorySecrets, "set", refuse)
        result = restore(filled, name)
    assert result.status is Status.PARTIAL
    assert [e.code for e in result.errors] == ["KEYRING_UNAVAILABLE"]
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
    (warning,) = filled.dispatch("backup.doctor").warnings
    assert warning.code == "RESTORE_UNFINISHED" and f"toft backup restore {name}" in warning.hint
    ok(restore(filled, name))
    assert filled.dispatch("backup.doctor").warnings == ()


def test_a_catalog_of_a_plugin_that_is_not_here_goes_back_as_it_is(filled):
    with closing(sqlite3.connect(level() / "catalogs/gone_plugin.sqlite")) as con, con:
        con.execute("CREATE TABLE kept (x)")
        con.execute("INSERT INTO kept VALUES ('as it is')")
    name = back_up(filled)
    (level() / "catalogs/gone_plugin.sqlite").unlink()
    result = restore(filled, name)
    assert "CATALOG_OF_NO_MODULE" in [w.code for w in result.warnings]
    with closing(sqlite3.connect(level() / "catalogs/gone_plugin.sqlite")) as con:
        assert con.execute("SELECT x FROM kept").fetchall() == [("as it is",)]


@pytest.mark.parametrize("damaged", ["lookups", "vault", "storage", "runs", "sessions"])
def test_a_damaged_catalog_is_replaced_by_the_backup_s(filled, secrets, damaged):
    """In a new session, as a new command opens one. No session opens on damaged sessions, so
    that catalog is moved aside first, as CATALOG_CORRUPT's own hint says of each."""
    name = back_up(filled)
    filled.close()
    bad = write(f"catalogs/{damaged}.sqlite", b"nonsense" * 1000)
    for beside in ("-wal", "-shm"):
        bad.with_name(bad.name + beside).unlink(missing_ok=True)
    if damaged == "sessions":
        bad.rename(level() / "moved aside")
    with session(secrets=secrets) as s:
        result = restore(s, name)
        assert result.status is Status.SUCCESS, result.errors
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "VND"
        assert s.dispatch("backup.doctor").warnings == ()
    assert SECRET in secrets.entries.values()


def test_on_another_machine_the_level_comes_back_whole(filled, monkeypatch, tmp_path):
    before, name = tree(level() / "files"), back_up(filled)
    profile = ok(filled.dispatch("vault.show", name="erp"))
    filled.close()
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "another home"))
    keyring = MemorySecrets()
    with session(secrets=keyring) as s:
        (listed,) = ok(s.dispatch("backup.list"))["backups"]
        assert listed["elsewhere"] is True
        ok(restore(s, name))
        assert tree(level() / "files") == before
        assert ok(s.dispatch("vault.show", name="erp")) == profile
    assert list(keyring.entries.values()) == [SECRET]


def test_a_tenant_that_is_gone_is_made_again_first(filled):
    name = back_up(filled)
    filled.close()
    shutil.rmtree(level())
    (toft_home() / "tenants.sqlite").unlink()
    with session() as s:  # `toft tenant create t`, as the README says
        ok(restore(s, name))
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "VND"


def test_only_one_restore_runs_at_a_time(filled, name):
    before = snapshot()
    with level_backup.Restore.begin(level()):
        failed(restore(filled, name), "RESTORE_RUNNING")
    unchanged(before)


def test_personal_is_a_level_like_another(filled):
    with session("personal") as personal:
        ok(personal.dispatch("lookups.set", name="mine", data="1"))
        name = back_up(personal)
        assert name.startswith("personal-20")
        ok(personal.dispatch("lookups.set", name="mine", data="2"))
        ok(restore(personal, name))
        assert ok(personal.dispatch("lookups.get", name="mine"))["value"] == "1"
        assert isinstance(personal.context, TenantContext)


def test_run_history_keeps_where_the_level_as_it_was_went(filled, name):
    result = restore(filled, name)
    aside = ok(result)["replaced_level"]
    run = ok(filled.dispatch("runs.show", run_id=result.run_id))
    assert run["result"]["report"]["replaced_level"] == aside


def test_a_note_of_a_restore_whose_backup_is_gone_says_what_still_helps(
    filled, name, monkeypatch, secrets
):
    """The backup was deleted by hand, in a file manager."""

    def refuse(*_):
        raise HandlerError(ErrorCategory.RESOURCE, "KEYRING_UNAVAILABLE", "locked", "Unlock it.")

    with monkeypatch.context() as mp:
        mp.setattr(MemorySecrets, "set", refuse)
        aside = restore(filled, name).report["replaced_level"]
    shutil.rmtree(place() / name)
    warning, old = filled.dispatch("backup.doctor").warnings
    assert (warning.code, old.code) == ("RESTORE_UNFINISHED", "BACKUP_OLD")
    assert f"toft backup restore {name}" not in warning.hint
    for command in ("toft vault doctor", "toft backup list"):
        assert command in warning.hint
    ok(restore(filled, aside))  # as it says: any restore that ends well
    assert [w.code for w in filled.dispatch("backup.doctor").warnings] == ["BACKUP_OLD"]


def test_a_scope_trashed_since_the_backup_is_taken_out_as_the_hints_say(filled, name):
    """It is the very scope that the restore brought back, as it was later."""
    write("files/raw/one.txt", b"NEWEST")
    trash_id = ok(filled.dispatch("storage.trash", scope="raw"))["trash_id"]
    ok(restore(filled, name))
    for params in ({}, {"as_": "other"}):
        error = failed(
            filled.dispatch("storage.restore", trash_id=trash_id, **params), "RESTORE_CONFLICT"
        )
        assert "--as" not in error.hint
        assert "toft storage trash raw" in error.hint
        assert f"toft storage restore {trash_id}" in error.hint
    ok(filled.dispatch("storage.rename", scope="raw", new="moved"))
    error = failed(filled.dispatch("storage.restore", trash_id=trash_id), "RESTORE_CONFLICT")
    assert "toft storage trash moved" in error.hint
    ok(filled.dispatch("storage.trash", scope="moved"))
    ok(filled.dispatch("storage.restore", trash_id=trash_id))
    assert (level() / "files/raw/one.txt").read_bytes() == b"NEWEST"
