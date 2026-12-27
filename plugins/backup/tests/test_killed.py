"""A restore whose process is killed at a step, and what the next command finds: the level as it
was or as the backup has it, never a mix, and nothing lost. (Each single rename and write of
the swap is killed in `tests/unit/core/test_level_swap.py`.) And a writer killed in the middle
of a write, whose -wal file SQLite would read into a catalog put in its place."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from toft.session import TenantCommands
from toft.testing import add_profile

from . import kill_at
from .conftest import PASSPHRASE, SECRET, back_up, failed, level, ok, restore, tree, write
from .test_settings import set_words, words

THEN, NOW = {"raw/one.txt": b"then"}, {"raw/one.txt": b"now", "raw/new.txt": b"new"}


@pytest.fixture
def store(tmp_path) -> Path:
    return tmp_path / "keyring.json"


@pytest.fixture
def name(store) -> str:
    """A backup of a level whose file, lookup and secret changed since."""
    with TenantCommands() as tenants:
        ok(tenants.dispatch("tenant.create", name="t"))
    with kill_at.open_session(store) as s:
        ok(s.dispatch("storage.create", scope="raw"))
        write("files/raw/one.txt", b"then")
        ok(s.dispatch("lookups.set", name="currency", data="VND"))
        add_profile(s, "erp", "http", secret=SECRET)
        set_words(s, "ORA7")
        made = back_up(s)
        write("files/raw/one.txt", b"now")
        write("files/raw/new.txt", b"new")
        ok(s.dispatch("lookups.set", name="currency", data="USD"))
        ok(s.dispatch("vault.edit", name="erp", secret="a newer secret"))
        set_words(s, "ORA7", "NEWER-HOST")
    return made


def killed(step: str, name: str, store: Path, passphrase: str = PASSPHRASE) -> None:
    done = subprocess.run(
        [sys.executable, kill_at.__file__, step, name, str(store)],
        env=os.environ | {"TEST_PASSPHRASE": passphrase},
        capture_output=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == kill_at.DIED, done.stderr.decode("utf-8", "replace")


BEFORE = ("staged", "closed", "set aside", "carried over")  # the level is as it was after these
AFTER = ("read through", "logins told")  # and all of the restore is done after these


@pytest.mark.parametrize("step", [s for s in kill_at.STEPS if s not in AFTER])
def test_the_level_is_whole_after_a_kill_and_restores_then(name, store, step):
    killed(step, name, store)
    old = step in BEFORE
    with kill_at.open_session(store) as s:
        value = ok(s.dispatch("lookups.get", name="currency"))["value"]
        assert value == ("USD" if old else "VND")
        assert tree(level() / "files") == (NOW if old else THEN)
        warnings = [w.code for w in s.dispatch("backup.doctor").warnings]
        assert warnings == ([] if old else ["RESTORE_UNFINISHED"])
        listed = ok(s.dispatch("backup.list"))["backups"]
        assert [b["replaced"] for b in listed] == ([False] if old else [True, False])
        assert words(s) == (["ORA7", "NEWER-HOST"] if old or step == "swapped" else ["ORA7"])
        assert restore(s, name).ok  # what the doctor says, or the same command again
        assert words(s) == ["ORA7"]
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "VND"
        assert tree(level() / "files") == THEN
        assert s.dispatch("backup.doctor").warnings == ()
        # and what the first one replaced is there, its secret with it
        first = ok(s.dispatch("backup.list"))["backups"][-2 if not old else 0]["name"]
        ok(restore(s, first))
        assert words(s) == ["ORA7", "NEWER-HOST"]
        assert ok(s.dispatch("lookups.get", name="currency"))["value"] == "USD"
        assert tree(level() / "files") == NOW
    assert list(kill_at.FileSecrets(store).entries.values()) == ["a newer secret"]


@pytest.mark.parametrize("step", kill_at.STEPS)
def test_a_killed_restore_without_secrets_waits_for_none(name, store, step):
    """Only its settings may be missing, and no call asks for the passphrase that is lost."""
    kept = kill_at.FileSecrets(store).entries
    killed(step, name, store, passphrase="")
    old, done = step in BEFORE, step in AFTER
    with kill_at.open_session(store) as s:
        assert kill_at.FileSecrets(store).entries == kept
        value = ok(s.dispatch("lookups.get", name="currency"))["value"]
        assert value == ("USD" if old else "VND")
        assert tree(level() / "files") == (NOW if old else THEN)
        listed = ok(s.dispatch("backup.list"))["backups"]
        assert [b["replaced"] for b in listed] == ([False] if old else [True, False])
        found = s.dispatch("backup.doctor").warnings
        assert [w.code for w in found] == ([] if old or done else ["RESTORE_UNFINISHED"])
        for issue in found:
            assert "settings" in issue.message and "secrets" not in issue.message
            assert f"toft backup restore {name} --without-secrets" in issue.hint
            error = failed(s.dispatch("backup.delete", name=name), "BACKUP_NEEDED")
            assert "--without-secrets" in error.hint and "secret" not in error.message
        again = s.dispatch("backup.restore", name=name, without_secrets=True)
        assert ok(again)["secrets_here"] == ["erp"] and words(s) == ["ORA7"]
        assert s.dispatch("backup.doctor").warnings == ()
        # and the level as it was is there, its login with it
        first = ok(s.dispatch("backup.list"))["backups"][-2 if not old else 0]["name"]
        assert ok(s.dispatch("backup.restore", name=first))["secrets_here"] == ["erp"]
        assert words(s) == ["ORA7", "NEWER-HOST"]
        assert tree(level() / "files") == NOW
    assert kill_at.FileSecrets(store).entries == kept


WRITER = """
import os, sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute("PRAGMA wal_autocheckpoint = 0")
con.execute("UPDATE lookups SET description = 'committed'")
con.commit()
con.execute("PRAGMA cache_size = 1")
con.execute("UPDATE lookups SET description = 'half done' || hex(zeroblob(200000))")
print("writing", flush=True)
sys.stdin.read()
"""


def test_a_writer_killed_half_way_spoils_neither_a_backup_nor_a_restore(filled):
    first = back_up(filled)
    catalog = level() / "catalogs/lookups.sqlite"
    writer = subprocess.Popen(
        [sys.executable, "-c", WRITER, str(catalog)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    assert writer.stdout.readline().strip() == b"writing"
    writer.kill()
    writer.wait(timeout=60)
    writer.stdin.close(), writer.stdout.close()
    assert catalog.with_name("lookups.sqlite-wal").stat().st_size > 0
    second = back_up(filled)  # what was committed is in it, from the -wal file
    ok(restore(filled, first))
    assert description() is None
    ok(restore(filled, second))
    assert description() == "committed"


def description() -> str | None:
    with closing(sqlite3.connect(level() / "catalogs/lookups.sqlite")) as con:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        return con.execute("SELECT description FROM lookups").fetchone()[0]
