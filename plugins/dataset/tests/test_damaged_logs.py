"""Lake tables whose Delta log was changed outside toft, or that another program keeps."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import deltalake
import pytest

from toft.core.errors import ErrorCategory
from toft.session import Session

from .conftest import contract, error, lake_folder, ok, shown, with_ids, write

REACHING = {"type": "range", "column": "id", "min": 0, "max": 10**6}


def log_entry(s: Session, version: int) -> Path:
    return lake_folder(s) / "t" / "_delta_log" / f"{version:020}.json"


@pytest.fixture
def six(s: Session) -> Session:
    """`s` with sales.t at version 5: ids 0 to 5, one a version."""
    for id_ in range(6):
        ok(write(s, "sales.t", with_ids(id_)))
    return s


def fetched(s: Session, table: str = "sales.t") -> list[int]:
    return sorted(ok(s.dispatch("dataset.fetch_all", table=table)).value["id"].to_pylist())


def lacks(res: Any, version: int) -> None:
    e = error(res)
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert e.message == (
        f"the Delta log of sales.t has an entry of no bytes ({version:020}.json): what version "
        f"{version} wrote is lost with it"
    )
    assert "backup" in e.hint


@pytest.mark.parametrize("version", [2, 5])
@pytest.mark.parametrize("ruled", [True, False])
def test_an_entry_of_no_bytes_is_not_passed_over(six, version, ruled):
    """deltalake reads one as a version that changed nothing: the rows of that one are gone."""
    if ruled:
        ok(contract(six, "sales.t", rules=[REACHING]))
    log_entry(six, version).write_bytes(b"")
    for verb in ("fetch_one", "fetch_all", "fetch_many", "stats", "show", "history"):
        lacks(six.dispatch(f"dataset.{verb}", table="sales.t"), version)
    lacks(six.dispatch("dataset.check", table="sales.t", rules=[REACHING]), version)
    for mode in ({"mode": "append"}, {"mode": "overwrite"}, {"mode": "merge", "keys": ["id"]}):
        for dry_run in (True, False):
            lacks(write(six, "sales.t", with_ids(version), dry_run=dry_run, **mode), version)
    skipped = six.dispatch("dataset.fetch_all", sql="SELECT 1 AS n").warnings
    assert [w.code for w in skipped] == ["TABLE_SKIPPED"]
    assert not log_entry(six, 6).exists()
    # the versions before it are whole, and the hint says so
    assert f"below {version}" in error(six.dispatch("dataset.show", table="sales.t")).hint
    assert fetched(six, f"sales.t@{version - 1}") == list(range(version))


def test_a_first_entry_of_no_bytes_leaves_no_version_to_read(six):
    log_entry(six, 0).write_bytes(b"")
    e = error(six.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.code == "TABLE_UNREADABLE" and "below" not in e.hint


def test_an_entry_of_no_bytes_that_a_checkpoint_took_in_keeps_no_read_from_going_on(six):
    table = deltalake.DeltaTable(str(lake_folder(six) / "t"), version=3)
    table.create_checkpoint()
    log_entry(six, 2).write_bytes(b"")
    assert fetched(six) == fetched(six, "sales.t@3") + [4, 5] == [0, 1, 2, 3, 4, 5]
    ok(write(six, "sales.t", with_ids(2), mode="merge", keys=["id"]))
    lacks(six.dispatch("dataset.fetch_all", table="sales.t@2"), 2)
    assert fetched(six, "sales.t@1") == [0, 1]
    # it counts the versions back from the newest, and would pass over that one
    listed = ok(six.dispatch("dataset.history", table="sales.t", limit=4)).report["versions"]
    assert [v["version"] for v in listed] == [6, 5, 4, 3]
    lacks(six.dispatch("dataset.history", table="sales.t", limit=5), 2)


def test_a_table_dropped_and_restored_is_whole(six):
    """Its files are moved, not written again: no look at their sizes may be out of date."""
    trash_id = ok(six.dispatch("dataset.drop", table="sales.t")).report["trash_id"]
    ok(six.dispatch("dataset.restore", trash_id=trash_id))
    assert fetched(six) == [0, 1, 2, 3, 4, 5] and shown(six, "sales.t")["version"] == 5
