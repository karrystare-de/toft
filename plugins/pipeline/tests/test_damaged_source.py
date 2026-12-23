"""A run whose source, or the table it merges into, has a data file that was removed or damaged
outside toft: the step says what the dataset plugin says of it, and nothing is written or left."""

from __future__ import annotations

from pathlib import Path

import pytest

from .conftest import refused
from .running import lake_files, run, temp_scopes

LAKE = ("lake", {"table": "sales.orders"})
DAMAGES = {
    "gone": (Path.unlink, "1 data file of sales.orders (version 0) is missing"),
    "cut": (lambda f: f.write_bytes(f.read_bytes()[:99]), "does not have the size its log says"),
    "zeros": (lambda f: f.write_bytes(b"\0" * f.stat().st_size), "can't be read (ArrowInvalid)"),
}


def the_file(lakes, table: str) -> Path:
    (found,) = (p for p in map(Path, lake_files(lakes)) if p.match(f"{table}/*.parquet"))
    return found


@pytest.mark.parametrize(("damage", "said"), DAMAGES.values(), ids=DAMAGES)
def test_a_source_whose_file_is_damaged_fails_its_step(lakes, damage, said):
    damage(the_file(lakes, "orders"))
    was = lake_files(lakes)
    res = run(lakes, LAKE, ("write", {"table": "sales.copy"}))
    error = refused(res, "TABLE_UNREADABLE")
    assert "`s1`" in error.message and said in error.message and "backup" in error.hint
    assert lake_files(lakes) == was and temp_scopes(lakes) == []


@pytest.mark.parametrize(("damage", "said"), DAMAGES.values(), ids=DAMAGES)
def test_a_merge_into_a_table_whose_file_is_damaged_fails_its_step(lakes, damage, said):
    run(lakes, LAKE, ("write", {"table": "sales.copy"})).raise_for_error()
    damage(the_file(lakes, "copy"))
    was = lake_files(lakes)
    res = run(lakes, LAKE, ("write", {"table": "sales.copy", "mode": "merge", "keys": ["id"]}))
    error = refused(res, "TABLE_UNREADABLE")
    assert "`s2`" in error.message and said.replace("orders", "copy") in error.message
    changed = {name for name in lake_files(lakes).items() ^ was.items()}
    assert not [name for name, _ in changed if "toft.locks" not in name]
    assert temp_scopes(lakes) == []
