"""Writes to a table another tool partitioned (toft partitions none). Delta keeps such a
column's values in the log and in the names of the files' folders, not in the files: escaped in
the folder's name, and once more in the log."""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path
from typing import Any

import deltalake
import pyarrow as pa
import pytest

from .conftest import contract, error, lake_folder, ok, read, shown, write

TABLE = "sales.t"
NOT_NULL = {"type": "not_null", "column": "p"}
MODES = [{"mode": "append"}, {"mode": "overwrite"}, {"mode": "merge", "keys": ["id"]}]


def rows(p: list[Any], ids: list[int], note: str, kind: pa.DataType | None = None) -> pa.Table:
    return pa.table({"p": pa.array(p, kind or pa.string()), "id": ids, "note": [note] * len(ids)})


def partitioned(s: Any, first: pa.Table) -> Path:
    folder = lake_folder(s) / "t"
    deltalake.write_deltalake(str(folder), first, partition_by=["p"])
    return folder


def held(s: Any) -> list[tuple[Any, int, str]]:
    found = ok(read(s, TABLE)).value.to_pylist()
    return sorted(((r["p"], r["id"], r["note"]) for r in found), key=lambda row: row[1])


# -- where a file is ---------------------------------------------------------------------------

ODD = ["New York", "Zürich", "a/b", "5%", "a:b", "a+b", "a=b", "%20", "a?b", "日本", " x", "x."]
MOMENTS = [dt.datetime(2026, 1, 1, 2, 3), dt.datetime(2026, 1, 2)]


@pytest.mark.parametrize("ruled", [True, False])
@pytest.mark.parametrize("key", ["p", "id"])
@pytest.mark.parametrize(
    ("values", "kind"),
    [(ODD, pa.string()), (MOMENTS, pa.timestamp("us")), (MOMENTS, pa.timestamp("us", "UTC"))],
    ids=["text", "moment", "instant"],
)
def test_a_merge_finds_the_files_of_every_partition(s, values, kind, key, ruled):
    ids = list(range(len(values)))
    partitioned(s, rows(values, ids, "old", kind))
    if ruled:
        ok(contract(s, TABLE, rules=[NOT_NULL, {"type": "unique", "columns": [key]}]))
    ok(write(s, TABLE, rows(values, ids, "new", kind), mode="merge", keys=[key]))
    assert [(i, note) for _, i, note in held(s)] == [(i, "new") for i in ids]
    ok(s.dispatch("dataset.check", table=TABLE, rules=[NOT_NULL]))
    ok(s.dispatch("dataset.stats", table=TABLE))


def test_a_partition_s_missing_file_is_still_found_out(s):
    folder = partitioned(s, rows(["New York", "b"], [1, 2], "old"))
    shutil.rmtree(folder / "p=New%20York")
    e = error(write(s, TABLE, rows(["b"], [2], "new"), mode="merge", keys=["id"]))
    assert e.code == "TABLE_UNREADABLE" and "1 data file of sales.t" in e.message


def test_a_file_s_own_name_may_hold_a_percent_sign(s):
    """The log escapes it, as it does the folder's."""
    ok(write(s, TABLE, rows(["a"], [1], "old")))
    folder = lake_folder(s) / "t"
    (file,) = folder.glob("*.parquet")
    log = folder / "_delta_log" / f"{0:020}.json"
    text = log.read_text(encoding="utf-8")
    assert file.name in text
    log.write_text(text.replace(file.name, f"5%2520{file.name}"), encoding="utf-8")
    file.rename(folder / f"5%20{file.name}")
    ok(write(s, TABLE, rows(["a"], [1], "new"), mode="merge", keys=["id"]))
    assert held(s) == [("a", 1, "new")]


OUT = ["../outside.parquet", "%2E%2E/outside.parquet", "p=a/../../outside.parquet"]
OUT += ["..%5Coutside.parquet"]  # a backslash, which Windows takes too


@pytest.mark.parametrize("name", OUT)
def test_a_file_outside_the_table_s_folder_is_never_read(s, name):
    """A log changed outside toft may name one. The scope ends where the table's folder does."""
    folder = partitioned(s, rows(["a"], [1], "old"))
    (file,) = folder.glob("p=a/*.parquet")
    log = folder / "_delta_log" / f"{0:020}.json"
    text = log.read_text(encoding="utf-8")
    assert f"p=a/{file.name}" in text
    log.write_text(text.replace(f"p=a/{file.name}", name), encoding="utf-8")
    shutil.copy(file, folder.parent / "outside.parquet")
    e = error(read(s, TABLE))
    assert e.code == "TABLE_UNREADABLE"
    assert "the log of sales.t (version 0) names 1 data file outside" in e.message
    (skipped,) = ok(s.dispatch("dataset.fetch_all", sql="SELECT 1 AS n")).warnings
    assert skipped.code == "TABLE_SKIPPED" and "(TABLE_UNREADABLE)" in skipped.message


# -- what such a column can't keep -------------------------------------------------------------


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("how", MODES, ids=lambda how: how["mode"])
def test_bytes_are_refused_in_a_partition_column(s, how, dry_run):
    """deltalake writes them as text, and reads back others."""
    partitioned(s, rows([b"A"], [1], "old", pa.binary()))
    for kind in (pa.binary(), pa.large_binary(), pa.dictionary(pa.int32(), pa.binary())):
        e = error(write(s, TABLE, rows([b"A"], [1], "new", kind), dry_run=dry_run, **how))
        assert e.code == "BINARY_PARTITION" and "sales.t is partitioned by p" in e.message
    assert shown(s, TABLE)["version"] == 0


def test_an_overwrite_can_give_a_binary_partition_column_text(s):
    partitioned(s, rows([b"A"], [1], "old", pa.binary()))
    ok(write(s, TABLE, rows(["A"], [1], "new"), mode="overwrite"))
    assert held(s) == [("A", 1, "new")]


TEXTS = [pa.string(), pa.large_string(), pa.string_view(), pa.dictionary(pa.int32(), pa.string())]


@pytest.mark.parametrize("kind", TEXTS, ids=str)
@pytest.mark.parametrize("how", MODES, ids=lambda how: how["mode"])
def test_a_contract_sees_an_empty_text_in_a_partition_column_as_the_null_it_becomes(s, how, kind):
    partitioned(s, rows(["x"], [1], "old"))
    ok(contract(s, TABLE, rules=[NOT_NULL]))
    given = rows(["", "y"], [1, 2], "new", kind)
    assert error(write(s, TABLE, given, **how)).code == "CONTRACT_FAILED"
    assert error(write(s, TABLE, given.to_reader(), **how)).code == "CONTRACT_FAILED"
    assert held(s) == [("x", 1, "old")]


def test_a_merge_by_a_partition_column_takes_an_empty_text_as_null(s):
    partitioned(s, rows(["x"], [1], "old"))
    for p, note in (("", "a"), (None, "b"), ("", "c")):  # each in the place of the one before
        ok(write(s, TABLE, rows([p], [9], note), mode="merge", keys=["p"]))
        assert held(s) == [("x", 1, "old"), (None, 9, note)]
    e = error(write(s, TABLE, rows(["", None], [8, 9], "d"), mode="merge", keys=["p"]))
    assert e.code == "MERGE_DUPLICATE_KEYS"


def test_an_empty_text_is_refused_in_a_partition_column_that_is_required(s):
    needed = pa.schema([pa.field("p", pa.string(), nullable=False), ("id", pa.int64())])
    folder = lake_folder(s) / "t"
    first = pa.table({"p": ["x"], "id": [1]}, schema=needed)
    deltalake.write_deltalake(str(folder), first, partition_by=["p"])
    e = error(write(s, TABLE, pa.table({"p": [""], "id": [2]})))
    assert e.code == "NULL_IN_REQUIRED_COLUMN" and "sales.t's p column" in e.message


def test_an_empty_text_stays_one_in_every_other_column(s):
    partitioned(s, rows(["x"], [1], "old"))
    ok(write(s, TABLE, rows(["y"], [2], "")))
    assert held(s) == [("x", 1, "old"), ("y", 2, "")]
