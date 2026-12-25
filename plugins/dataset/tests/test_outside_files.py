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
from toft.core.scoped_paths import ScopedPath
from toft.session import Session
from toft.testing import act_as_looked_up, folder_link
from toft_dataset.types.delta.damage import _LINKED, _Folder

from .conftest import contract, error, lake_folder, ok, rows, write
from .damage import READS, READS_ALL, files, in_the_lake, merge

WINDOWS = sys.platform == "win32"
SIGNS = [c for c in map(chr, range(32, 127)) if not c.isalnum()]
BEYOND = ["é", "e\u0301", "日", "😀", "\u00a0", "\u2028", "ı"]
NOT_IN_A_NAME = '"*<>?|' if WINDOWS else ""  # deltalake can't make a folder of that name there


def partitioned(s: Session, rows: pa.Table, by: list[str]) -> Path:
    """sales.t with these rows, partitioned as toft makes no table but another tool may."""
    folder = lake_folder(s) / "t"
    deltalake.write_deltalake(str(folder), rows, partition_by=by)
    assert deltalake.DeltaTable(str(folder)).to_pyarrow_table().num_rows == rows.num_rows
    return folder


def reads_whole(s: Session, held: pa.Table) -> None:
    """Every way to read sales.t finds all of its rows."""
    order = [("id", "ascending")]
    whole = ok(s.dispatch("dataset.fetch_all", table="sales.t")).value.combine_chunks()
    assert whole.sort_by(order).select(held.column_names).to_pylist() == held.to_pylist()
    ok(s.dispatch("dataset.fetch_one", table="sales.t"))
    counted = ok(s.dispatch("dataset.fetch_all", sql="SELECT count(note) AS n FROM sales.t"))
    assert counted.value.to_pylist() == [{"n": held.num_rows}] and counted.warnings == ()
    ok(s.dispatch("dataset.stats", table="sales.t"))
    ok(
        s.dispatch(
            "dataset.check",
            table="sales.t",
            rules=[{"type": "sql", "sql": "SELECT * FROM data WHERE length(note) + id < 0"}],
        )
    )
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


@pytest.mark.skipif(not WINDOWS, reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_link_in_the_table_s_folder_stays_one_though_its_folder_goes(
    tmp_path, monkeypatch, after
):
    """What it leads to is dropped as toft looks: the file is missing, not somewhere else."""
    folder = tmp_path / "t"
    (folder / "moved").mkdir(parents=True)
    (folder / "moved/1.parquet").write_bytes(b"")
    folder_link(folder / "p=a", folder / "moved", "junction")
    table = _Folder(ScopedPath(scope="lake", folder=folder, writable=False))
    act_as_looked_up(
        monkeypatch,
        folder / "p=a",
        lambda: (folder / "moved").rename(tmp_path / "gone"),
        after=after,
    )
    assert table.seen("p=a/1.parquet", 0) is not _LINKED
    assert not (folder / "moved").exists()


# -- a log that names one ----------------------------------------------------------------------

OUTSIDE = {
    "..": lambda file: "../outside.parquet",
    "an escaped ..": lambda file: "%2E%2E/outside.parquet",
    "a backslash": lambda file: "..%5Coutside.parquet",
    "both": lambda file: "a/%2E%2E%5C%2E%2E%5Coutside.parquet",
    "a URL": lambda file: file.as_uri(),
    "a whole path": lambda file: file.as_posix(),
    "another computer": lambda file: "//localhost/outside.parquet",
}


@pytest.mark.parametrize("name", OUTSIDE.values(), ids=OUTSIDE)
def test_a_file_outside_the_table_s_folder_is_never_read_or_merged(s, name):
    """A log changed outside toft may name one. deltalake's merge would read some of these."""
    ok(write(s, "sales.good", rows(5)))
    ok(write(s, "sales.t", rows(5)))
    folder, (file,) = lake_folder(s), files(s)
    outside = folder / "outside.parquet"
    shutil.copy(file, outside)
    log = folder / "t" / "_delta_log" / f"{0:020}.json"
    text = log.read_text(encoding="utf-8")
    log.write_text(text.replace(file.name, name(outside)), encoding="utf-8")
    was = in_the_lake(folder), outside.read_bytes()
    for read in (*READS.values(), lambda s: merge(s, dry_run=True)):
        e = error(read(s))
        assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
        assert (
            e.message
            == "the log of sales.t (version 0) names 1 data file outside the table's folder"
        )
    ok(contract(s, "sales.t", rules=READS_ALL))
    assert "outside the table's folder" in error(write(s, "sales.t", rows(1))).message
    assert (in_the_lake(folder), outside.read_bytes()) == was
