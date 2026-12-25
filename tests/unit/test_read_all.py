"""`toft.testing.read_all`: every file of a folder that others work in."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from toft.testing import read_all


@pytest.mark.parametrize("refusal", [FileNotFoundError, PermissionError])
def test_it_reads_all_again_when_a_file_goes_meanwhile(tmp_path, monkeypatch, refusal):
    """What SQLite does as the last one closes a catalog: its rows go from the `-wal`, which can't
    be read then, to the catalog, which was read already."""
    catalog, wal = tmp_path / "a.sqlite", tmp_path / "a.sqlite-wal"
    catalog.write_bytes(b"old")
    wal.write_bytes(b"new")
    read = Path.read_bytes

    def goes(path: Path) -> bytes:
        if path == wal:
            assert read(catalog) == b"old"  # it was read, or is to be
            catalog.write_bytes(b"old and new")
            wal.unlink()
            raise refusal
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", goes)
    assert read_all(tmp_path) == {catalog: b"old and new"}


def test_one_that_can_t_be_read_is_not_left_out(tmp_path, monkeypatch):
    def refused(_path: Path) -> bytes:
        raise PermissionError

    (tmp_path / "a.txt").write_bytes(b"a")
    monkeypatch.setattr(Path, "read_bytes", refused)
    with pytest.raises(PermissionError):
        read_all(tmp_path, wait_s=0.05)


def test_a_lock_and_what_sqlite_shares_of_a_catalog_in_use_are_left_out(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.lock").touch()
    con = sqlite3.connect(tmp_path / "a.sqlite")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t (x)")
    try:
        assert (tmp_path / "a.sqlite-shm").exists()
        assert {path.name for path in read_all(tmp_path)} == {"a.sqlite", "a.sqlite-wal"}
    finally:
        con.close()
