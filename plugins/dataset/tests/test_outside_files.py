"""Where the files of a lake table are: a log may name one outside the table's folder, which is
neither read nor written, and a name may only look as if it did, which is a table like any
other."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import deltalake
import pyarrow as pa
import pytest

from toft.core.errors import ErrorCategory
from toft.session import Session
from toft.testing import folder_link

from .conftest import error, lake_folder, ok, write

WINDOWS = sys.platform == "win32"
SIGNS = [c for c in map(chr, range(32, 127)) if not c.isalnum()]
BEYOND = ["é", "e\u0301", "日", "😀", "\u00a0", "\u2028", "ı"]
NOT_IN_A_NAME = '"*<>?|' if WINDOWS else ""  # deltalake can't make a folder of that name there
READS_ALL = {"type": "sql", "sql": "SELECT * FROM data WHERE length(note) + id < 0"}


def partitioned(s: Session, rows: pa.Table, by: list[str]) -> Path:
    """sales.t with these rows, partitioned as toft makes no table but another tool may."""
    folder = lake_folder(s) / "t"
    deltalake.write_deltalake(str(folder), rows, partition_by=by)
    assert deltalake.DeltaTable(str(folder)).to_pyarrow_table().num_rows == rows.num_rows
    return folder


def reads_whole(s: Session, rows: pa.Table) -> None:
    """Every way to read sales.t finds all of its rows."""
    order = [("id", "ascending")]
    whole = ok(s.dispatch("dataset.fetch_all", table="sales.t")).value.combine_chunks()
    assert whole.sort_by(order).select(rows.column_names).to_pylist() == rows.to_pylist()
    ok(s.dispatch("dataset.fetch_one", table="sales.t"))
    counted = ok(s.dispatch("dataset.fetch_all", sql="SELECT count(note) AS n FROM sales.t"))
    assert counted.value.to_pylist() == [{"n": rows.num_rows}] and counted.warnings == ()
    ok(s.dispatch("dataset.stats", table="sales.t"))
    ok(s.dispatch("dataset.check", table="sales.t", rules=[READS_ALL]))
    ok(s.dispatch("dataset.reconcile", left="sales.t", right="sales.t", keys=["id"]))


@pytest.mark.parametrize("signs", [SIGNS, BEYOND], ids=["printable", "beyond"])
def test_a_partition_s_value_may_hold_any_character(s, signs):
    values = [f"a{c}b" for c in signs] + [f"{c}b" for c in signs]
    if signs is BEYOND:
        values += ["a\tb", "a\nb", "\x01", "\x7f", "a..b", "../up", "..\\up", "C:\\x", "file:///x"]
    ids = list(range(len(values)))
    rows = pa.table({"p": values, "id": ids, "note": ["old"] * len(ids)})
    partitioned(s, rows, ["p"])
    reads_whole(s, rows)
    new = rows.set_column(2, "note", pa.array(["new"] * len(ids)))
    ok(write(s, "sales.t", new, mode="merge", keys=["id"]))
    reads_whole(s, new)


@pytest.mark.parametrize("signs", [SIGNS, BEYOND], ids=["printable", "beyond"])
def test_a_partition_column_s_name_may_hold_any_character(s, signs):
    """A folder in a folder for each. None but the first can make the whole path look like
    another place, and those are below."""
    names = ["first", *(f"a{c}b" for c in signs if c not in NOT_IN_A_NAME)]
    rows = pa.table({name: ["v", "w"] for name in names} | {"id": [1, 2], "note": ["old"] * 2})
    partitioned(s, rows, names)
    reads_whole(s, rows)
    new = rows.set_column(rows.num_columns - 1, "note", pa.array(["new"] * 2))
    ok(write(s, "sales.t", new, mode="merge", keys=["id"]))
    reads_whole(s, new)


# what a path that begins so could be taken for: a URL, a drive, a root, the folder above
LIKE_A_PLACE = ["order:id", "C:", "file:x", ":b", "\\b", "/b", "..", ". .", ".b", "%3Ab", "a\\..b"]
if not WINDOWS:  # there deltalake itself puts the first one above the table's folder
    LIKE_A_PLACE += ["..\\b", "~b"]


@pytest.mark.parametrize("name", LIKE_A_PLACE)
def test_a_name_that_looks_like_another_place_is_read_whole(s, name):
    rows = pa.table({name: ["v", "w"], "id": [1, 2], "note": ["old", "old"]})
    partitioned(s, rows, [name])
    reads_whole(s, rows)
    ok(write(s, "sales.t", rows))
    ok(write(s, "sales.t", rows, mode="overwrite"))
    reads_whole(s, rows)


@pytest.mark.parametrize("name", LIKE_A_PLACE)
def test_a_merge_goes_through_or_says_that_the_column_s_name_is_why(s, name):
    """deltalake's merge takes a path that begins like a URL for one, and fails."""
    rows = pa.table({name: ["v", "w"], "id": [1, 2], "note": ["old", "old"]})
    partitioned(s, rows, [name])
    new = rows.set_column(2, "note", pa.array(["new", "new"]))
    for dry_run in (True, False):
        res = write(s, "sales.t", new, mode="merge", keys=["id"], dry_run=dry_run)
        if ":" not in name[1:]:
            ok(res)
            continue
        e = error(res)
        assert (e.code, e.category) == ("TABLE_NOT_WRITTEN", ErrorCategory.EXTERNAL)
        assert "a `:` in the name of its partition column" in e.message
        assert "Append" in e.hint and "outside" not in e.message + e.hint
        reads_whole(s, rows)


# -- links -------------------------------------------------------------------------------------


@pytest.mark.parametrize("deep", [False, True])
def test_a_partition_behind_a_link_out_of_the_table_is_neither_read_nor_written(s, tmp_path, deep):
    """No log was changed: the folder was moved to another disk, say, and a link left for it."""
    rows = pa.table({"p": ["a", "b"], "q": ["c", "c"], "id": [1, 2], "note": ["old", "old"]})
    folder = partitioned(s, rows, ["p", "q"])
    moved, away = folder / "p=a" / "q=c" if deep else folder / "p=a", tmp_path / "away"
    shutil.move(moved, away)
    folder_link(moved, away, "junction" if WINDOWS else "symlink")
    was = sorted(away.rglob("*"))
    for res in (
        s.dispatch("dataset.fetch_all", table="sales.t"),
        s.dispatch("dataset.stats", table="sales.t"),
        write(s, "sales.t", rows, mode="merge", keys=["id"], dry_run=True),
        write(s, "sales.t", rows, mode="merge", keys=["id"]),
    ):
        e = error(res)
        assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
        assert "behind a link that leads out of the table's folder" in e.message
        assert "away" not in e.message + e.hint
    assert sorted(away.rglob("*")) == was


def test_a_link_that_stays_in_the_table_s_folder_is_followed(s):
    rows = pa.table({"p": ["a", "b"], "id": [1, 2], "note": ["old", "old"]})
    folder = partitioned(s, rows, ["p"])
    (folder / "p=a").rename(folder / "moved")
    folder_link(folder / "p=a", folder / "moved", "junction" if WINDOWS else "symlink")
    reads_whole(s, rows)
