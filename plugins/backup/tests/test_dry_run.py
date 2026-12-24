"""A dry run writes nothing, whatever the level has, and says what the call itself then says."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from .conftest import PASSPHRASE, back_up, level, ok, place, restore, session, write
from .test_list_prune import dated

OF_THE_CALL = ("runs.sqlite", "sessions.sqlite")  # every call is in history, and every session


def everything() -> dict[str, tuple[int, int]]:
    """Every file and folder of the level and of its backups, with its size and its time."""
    found = {}
    for root in (level(), place()):
        for path in root.rglob("*"):
            if not path.name.startswith(OF_THE_CALL) and "temp" not in path.parts:
                there = path.stat()
                of = (0, 0) if path.is_dir() else (there.st_size, there.st_mtime_ns)
                found[path.as_posix()] = of
    return found


def test_a_dry_run_makes_no_catalog_in_a_level_that_has_none(s):
    """Nor does it make the folder that backups go to."""
    before = everything()
    assert not [path for path in before if path.endswith("vault.sqlite")]
    assert ok(s.dispatch("backup.create", dry_run=True))["secrets"] == 0
    for op in ("backup.list", "backup.doctor"):
        ok(s.dispatch(op))
    ok(s.dispatch("backup.prune", dry_run=True))
    assert everything() == before and not place().exists()


@pytest.mark.parametrize("passphrase", [None, PASSPHRASE])
def test_no_dry_run_changes_a_thing(filled, passphrase):
    name = back_up(filled)
    other = dated(name, 9)
    ok(filled.dispatch("lookups.set", name="currency", data="USD"))
    aside = ok(restore(filled, name))["replaced_level"]
    before = everything()
    for op, params in (
        ("backup.create", {}),
        ("backup.restore", {"name": name, "passphrase": passphrase}),
        ("backup.restore", {"name": aside, "passphrase": passphrase}),
        ("backup.prune", {}),
        ("backup.delete", {"name": other}),
    ):
        ok(filled.dispatch(op, **params, dry_run=True))
        assert everything() == before, op


def test_the_size_counts_what_is_still_in_a_wal_file(s):
    """A catalog that is open keeps its last writes beside it: the disk needs room for them."""
    ok(s.dispatch("lookups.set", name="currency", data="VND"))
    small = ok(s.dispatch("backup.create", dry_run=True))["bytes"]
    with closing(sqlite3.connect(level() / "catalogs/lookups.sqlite")) as con:
        con.execute("PRAGMA wal_autocheckpoint = 0")
        con.execute("CREATE TABLE big (x)")
        con.execute("INSERT INTO big VALUES (zeroblob(3000000))")
        con.commit()
        assert Path(level() / "catalogs/lookups.sqlite-wal").stat().st_size > 3_000_000
        assert ok(s.dispatch("backup.create", dry_run=True))["bytes"] > small + 3_000_000


def test_a_dry_run_reads_a_level_that_another_session_has_open(filled, secrets):
    write("files/raw/three.txt", b"three")
    with session(secrets=secrets) as other:
        planned = ok(other.dispatch("backup.create", dry_run=True))
        made = ok(other.dispatch("backup.create", passphrase=PASSPHRASE))
    for of in ("files", "secrets", "whole", "holds"):
        assert planned[of] == made[of] or of == "holds"
    assert planned["holds"]["scopes"] == made["holds"]["scopes"]
