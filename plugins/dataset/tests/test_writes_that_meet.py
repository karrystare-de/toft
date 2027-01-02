"""Writes that meet: another commits to the table while one's rows are still being read. A
table with no contract makes no append and no overwrite wait, and deltalake refuses an append
beside anything but other appends. `test_merge.py` has what a merge does then,
`test_checked_writes.py` a write under a contract, `test_write_lock.py` real processes."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import deltalake
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.core.errors import ErrorCategory
from toft_dataset.types.delta import commits, tables

from .conftest import error, lake_folder, ok, own, read, shown, with_ids, write

TABLE = "sales.orders"


def folder(s: Any) -> Path:
    return lake_folder(s) / "orders"


def streamed(first: pa.Table, act: Callable[[], Any], rest: pa.Table) -> pa.RecordBatchReader:
    """Rows that come once, and `act` before the last of them: on its own thread, as deltalake
    nests no write in another's rows. They are many enough that none is still held by then."""

    def batches() -> Iterator[pa.RecordBatch]:
        yield from first.to_batches()
        done: list[Any] = []
        other = threading.Thread(target=lambda: done.append(act()))
        other.start()
        other.join()
        assert done
        yield from rest.to_batches()

    return pa.RecordBatchReader.from_batches(first.schema, batches())


@pytest.fixture(autouse=True)
def small_pieces(monkeypatch: pytest.MonkeyPatch) -> None:
    """Of one row: deltalake has the first ones before the last is read."""
    monkeypatch.setattr(tables, "PIECE_BYTES", 1)
    monkeypatch.setattr(tables, "FEW_ROWS", 1)
    monkeypatch.setattr(tables, "DRAIN_S", 0.0)  # it holds more than three of those for good


def notes(s: Any) -> list[tuple[Any, str]]:
    rows = ok(read(s, TABLE)).value.to_pylist()
    return sorted((r["id"], r["note"]) for r in rows)


def data_files(s: Any) -> set[str]:
    found = folder(s).rglob("*.parquet")
    return {p.relative_to(folder(s)).as_posix() for p in found if "_delta_log" not in p.parts}


def named(s: Any) -> set[str]:
    """The data files that some version has."""
    table, files = deltalake.DeltaTable(str(folder(s))), set()
    for version in range(table.version() + 1):
        table.load_as_version(version)
        files |= set(table.get_add_actions(flatten=True).column("path").to_pylist())
    return files


def merged(s: Any) -> Any:
    return ok(write(s, TABLE, with_ids(0, 7, note="merged"), mode="merge", keys=["id"]))


def replaced(s: Any) -> Any:
    return ok(write(s, TABLE, with_ids(7, note="replaced"), mode="overwrite"))


def added(s: Any) -> Any:
    return ok(write(s, TABLE, with_ids(7, note="added")))


def deleted(s: Any) -> Any:
    return deltalake.DeltaTable(str(folder(s))).delete("id = 0") or True


def replaced_with_other_columns(s: Any) -> Any:
    return ok(write(s, TABLE, pa.table({"id": [7], "w": [1.5]}), mode="overwrite"))


def with_a_rule_of_its_own(s: Any) -> Any:
    table = deltalake.DeltaTable(str(folder(s)))
    return table.alter.add_constraint({"small": "id < 1000"}) or True


# -- an append ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("other", "beside"),
    [
        (merged, [(0, "merged"), (1, "x"), (7, "merged")]),
        (replaced, [(7, "replaced")]),
        (deleted, [(1, "x")]),
        (added, [(0, "x"), (1, "x"), (7, "added")]),
    ],
    ids=["merge", "overwrite", "delete", "append"],
)
def test_an_append_goes_through_what_commits_meanwhile(t, other, beside):
    rows = streamed(with_ids(10, 11), lambda: other(t), with_ids(12))
    res = ok(write(t, TABLE, rows))
    assert own(res.report) == {
        "table": TABLE,
        "version": 2,
        "rows": 3,
        "mode": "append",
        "created": False,
        "dry_run": False,
        "rows_before": len(beside),  # those of the write that came first too
        "rows_after": len(beside) + 3,
    }
    assert notes(t) == sorted([*beside, (10, "x"), (11, "x"), (12, "x")])  # none of them twice
    newest = ok(t.dispatch("dataset.history", table=TABLE, limit=1)).report["versions"][0]
    assert (newest["version"], newest["rows"]) == (2, 3)
    assert newest["run_id"] == res.run_id
    assert data_files(t) == named(t)


def test_an_append_goes_through_however_often_the_table_changes(t, monkeypatch):
    """Also while its files are committed again."""
    real, left = deltalake.DeltaTable.create_write_transaction, [3]

    def beaten(self: Any, *args: Any, **kwargs: Any) -> Any:
        if left[0]:
            left[0] -= 1
            merged(t)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(deltalake.DeltaTable, "create_write_transaction", beaten)
    res = ok(write(t, TABLE, streamed(with_ids(10), lambda: merged(t), with_ids(11))))
    assert res.report["version"] == 5 and left == [0]
    assert notes(t) == [(0, "merged"), (1, "x"), (7, "merged"), (10, "x"), (11, "x")]


@pytest.mark.parametrize("other", [replaced_with_other_columns, with_a_rule_of_its_own])
def test_an_append_to_a_table_that_is_another_now_is_refused(t, other):
    e = error(write(t, TABLE, streamed(with_ids(10, 11), lambda: other(t), with_ids(12))))
    assert (e.code, e.category) == ("TABLE_CHANGED", ErrorCategory.CONFLICT)
    assert e.message.startswith("sales.orders was changed by another write while this one ran")
    assert "Run it again" in e.hint and "toft dataset history sales.orders" in e.hint
    assert "overwrite" not in e.hint
    assert shown(t)["version"] == 1 and data_files(t) == named(t)  # its files are gone again


def test_an_append_that_was_committed_after_all_is_not_committed_twice(t, monkeypatch):
    """deltalake lost the answer, not the commit."""
    real = deltalake.write_deltalake

    def unsure(*args: Any, **kwargs: Any) -> None:
        real(*args, **kwargs)
        raise deltalake.exceptions.CommitFailedError("no answer")

    monkeypatch.setattr(deltalake, "write_deltalake", unsure)
    assert ok(write(t, TABLE, with_ids(10))).report["version"] == 1
    assert ok(write(t, TABLE, with_ids(11), mode="overwrite")).report["version"] == 2
    assert notes(t) == [(11, "x")]


@pytest.mark.parametrize("unreadable", [1, 99], ids=["at first", "each time"])
def test_a_failed_append_s_files_stay_if_a_version_may_have_them(t, monkeypatch, unreadable):
    """deltalake lost the answer, and the log can't be read as the write looks for its commit."""
    write_, made_by, left = deltalake.write_deltalake, commits.made_by, [unreadable]

    def unsure(*args: Any, **kwargs: Any) -> None:
        write_(*args, **kwargs)
        raise deltalake.exceptions.CommitFailedError("no answer")

    def looked(*args: Any, **kwargs: Any) -> int | None:
        if left[0]:
            left[0] -= 1
            raise PermissionError("another program has it open")
        return made_by(*args, **kwargs)

    monkeypatch.setattr(deltalake, "write_deltalake", unsure)
    monkeypatch.setattr(commits, "made_by", looked)
    error(write(t, TABLE, with_ids(10)))
    assert notes(t) == [(0, "x"), (1, "x"), (10, "x")] and data_files(t) == named(t)


def test_only_an_append_s_own_files_are_committed_again(t):
    """Not another write's, which has them in the folder before it has a version."""
    (theirs,) = folder(t).glob("*.parquet")
    (folder(t) / "part-of-another.parquet").write_bytes(theirs.read_bytes())
    ok(write(t, TABLE, streamed(with_ids(10), lambda: merged(t), with_ids(11))))
    assert [i for i, _ in notes(t)] == [0, 1, 7, 10, 11]
    assert data_files(t) - named(t) == {"part-of-another.parquet"}


def test_an_append_that_lacks_a_file_of_its_own_is_refused(t, monkeypatch):
    real = commits.Append._files
    monkeypatch.setattr(commits.Append, "_files", lambda self: real(self)[1:])
    e = error(write(t, TABLE, streamed(with_ids(10), lambda: merged(t), with_ids(11))))
    assert e.code == "TABLE_CHANGED" and [i for i, _ in notes(t)] == [0, 1, 7]


def test_what_marks_an_append_s_files_is_no_part_of_the_table(t):
    ok(write(t, TABLE, with_ids(10)))
    schemas = [pq.read_schema(folder(t) / name) for name in data_files(t)]
    marks = [field.metadata for schema in schemas for field in schema if field.metadata]
    assert len(marks) == 1  # the append's one file, not the first write's
    assert "toft.write" not in deltalake.DeltaTable(str(folder(t))).schema().to_json()
    assert all(field.metadata is None for field in ok(read(t, TABLE)).value.schema)


ODD = ["New York", "Zürich", "a/b", "5%", "a:b", "a=b", "%20", "a?b", "日本", " x", "x.", "", None]


@pytest.mark.parametrize("texts", [ODD, ["A", "b"], ["a", "x"]], ids=["odd", "case", "both"])
def test_an_append_to_a_partitioned_table_keeps_its_partitions(s, texts):
    """The folders name them, but not each as it is: Windows and macOS take `A` for `a`, and
    Windows drops the dot of `x.`."""

    def rows(texts: list[Any], first: int) -> pa.Table:
        n = pa.array([2.5, None] * len(texts), pa.float64())[: len(texts)]
        ids = pa.array(range(first, first + len(texts)), pa.int64())
        return pa.table({"p": pa.array(texts, pa.string()), "n": n, "id": ids, "note": n})

    old = rows(["a", "b", "x"], 0)
    deltalake.write_deltalake(str(folder(s)), old, partition_by=["p", "n"])

    def act() -> Any:
        return ok(write(s, TABLE, rows(["a"], 0), mode="merge", keys=["id"]))

    new = [rows(texts, 100), rows(texts, 200)]
    ok(write(s, TABLE, streamed(new[0], act, new[1])))
    want = [{**row, "p": row["p"] or None} for part in (old, *new) for row in part.to_pylist()]
    got = ok(read(s, TABLE)).value.to_pylist()
    assert sorted(got, key=lambda row: row["id"]) == want
    rule = {"type": "not_null", "column": "id"}
    ok(s.dispatch("dataset.check", table=TABLE, rules=[rule]))  # its files are where it says


def test_partitions_no_folder_tells_apart_are_not_guessed(s):
    """`a` and `A` in one append: on Windows and macOS their files are in one folder."""
    rows = pa.table({"p": ["a", "A"], "id": [1, 2]})
    deltalake.write_deltalake(str(folder(s)), rows, partition_by=["p"])

    def act() -> Any:
        changes = pa.table({"p": ["a"], "id": [1]})
        return ok(write(s, TABLE, changes, mode="merge", keys=["id"]))

    assert error(write(s, TABLE, streamed(rows, act, rows))).code == "TABLE_CHANGED"
    got = ok(read(s, TABLE)).value.to_pylist()
    assert sorted((row["id"], row["p"]) for row in got) == [(1, "a"), (2, "A")]


def test_a_failed_append_leaves_no_file(t):
    def fails() -> Any:
        raise RuntimeError("the source is gone")

    def source() -> Iterator[pa.RecordBatch]:
        yield from with_ids(10, 11).to_batches()
        fails()

    reader = pa.RecordBatchReader.from_batches(with_ids(1).schema, source())
    assert error(write(t, TABLE, reader)).code == "VALUE_STREAM_FAILED"
    with_a_rule_of_its_own(t)
    assert error(write(t, TABLE, with_ids(5000))).code == "TABLE_NOT_WRITTEN"
    assert data_files(t) == named(t)


# -- an overwrite --------------------------------------------------------------------------------


@pytest.mark.parametrize("other", [merged, replaced, deleted, replaced_with_other_columns])
def test_an_overwrite_of_a_table_that_changed_is_refused(t, other):
    rows = streamed(with_ids(10), lambda: other(t), with_ids(11))
    e = error(write(t, TABLE, rows, mode="overwrite"))
    assert (e.code, e.category) == ("TABLE_CHANGED", ErrorCategory.CONFLICT)
    assert "Run it again" in e.hint and "files no version names" in e.hint
    assert shown(t)["version"] == 1


def test_rows_added_while_an_overwrite_runs_stay(t):
    rows = streamed(with_ids(10), lambda: added(t), with_ids(11))
    assert ok(write(t, TABLE, rows, mode="overwrite")).report["version"] == 2
    assert notes(t) == [(7, "added"), (10, "x"), (11, "x")]


def test_rows_added_while_an_overwrite_changes_the_columns_are_not_half_kept(t):
    new = pa.table({"id": [10], "w": [1.5]})
    rows = streamed(new, lambda: added(t), new)
    e = error(write(t, TABLE, rows, mode="overwrite"))
    assert e.code == "TABLE_CHANGED" and notes(t) == [(0, "x"), (1, "x"), (7, "added")]


# -- a table's first write -----------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["append", "overwrite"])
def test_a_first_write_whose_rows_are_gone_leaves_the_table_another_made(s, mode):
    rows = streamed(with_ids(10), lambda: added(s), with_ids(11))
    e = error(write(s, TABLE, rows, mode=mode))
    assert e.code == "TABLE_CHANGED" and "files no version names" in e.hint
    assert notes(s) == [(7, "added")] and shown(s)["version"] == 0


def as_it_first_writes(monkeypatch: Any, act: Callable[[], Any]) -> None:
    """`act` once deltalake has read a first write's rows."""
    real, todo = deltalake.write_deltalake, [act]

    def writing(target: Any, rows: Any, **kwargs: Any) -> None:
        held = rows.read_all()
        if todo:
            todo.pop()()
        real(target, held.to_reader(), **kwargs)

    monkeypatch.setattr(deltalake, "write_deltalake", writing)


@pytest.mark.parametrize("as_reader", [True, False])
def test_a_first_append_whose_rows_are_still_there_is_an_append(s, monkeypatch, as_reader):
    monkeypatch.setattr(tables, "PIECE_BYTES", 2**20)  # as many as these rows have
    as_it_first_writes(monkeypatch, lambda: added(s))
    rows = with_ids(10, 11)
    res = ok(write(s, TABLE, rows.to_reader() if as_reader else rows))
    assert (res.report["version"], res.report["rows"]) == (1, 2)
    assert notes(s) == [(7, "added"), (10, "x"), (11, "x")]


def test_a_first_append_never_replaces_the_columns_another_write_made(s, monkeypatch):
    monkeypatch.setattr(tables, "PIECE_BYTES", 2**20)
    other = pa.table({"id": [7], "w": [1.5]})
    as_it_first_writes(monkeypatch, lambda: ok(write(s, TABLE, other)))
    assert error(write(s, TABLE, with_ids(10))).code == "SCHEMA_MISMATCH"
    assert ok(read(s, TABLE)).value.to_pylist() == other.to_pylist()


# -- a table read as another is written ---------------------------------------------------------


@pytest.mark.parametrize("version", ["", "@3"])
def test_a_table_of_many_files_is_copied_to_another_one(t, monkeypatch, version):
    """Its later files are opened while deltalake writes, on one of its threads: on Windows, where
    it is deltalake that opens them, it can't do that there."""
    for n in range(4):
        ok(write(t, TABLE, with_ids(10 + n)))
    monkeypatch.setattr(tables, "PART_BYTES", 1)  # a scan for each file
    for to in ("sales.copy", TABLE):  # also over itself: how an older version is brought back
        res = t.dispatch("dataset.fetch_all", table=f"{TABLE}{version}", to=to, mode="overwrite")
        ok(res)
        had = [0, 1, 10, 11, 12, 13] if version == "" else [0, 1, 10, 11, 12]
        assert sorted(ok(read(t, to)).value["id"].to_pylist()) == had
