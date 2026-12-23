"""Lake tables that something changes while an operation reads them: each says what became of
the table it had opened, and leaves nothing behind."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from typing import Any

import deltalake
import pyarrow as pa
import pytest

from toft.core.errors import ErrorCategory
from toft.session import Session
from toft.testing import act_before
from toft_dataset.types.delta import commits, tables

from .conftest import contract, drop, error, lake_folder, ok, rows, shown, with_ids, write
from .damage import (
    FILES,
    MISSING,
    READS,
    READS_ALL,
    WINDOWS,
    before,
    ended,
    files,
    held,
    merge,
    nothing_left,
    says,
)

# (a read into a table comes to it twice, and an older version is none of a table that is new)
BEGUN = {name: read for name, read in READS.items() if name not in ("merge", "fetch @N")}


def replaced(s: Session) -> None:
    """sales.t moved away, as a drop moves it, and another table written in its place."""
    folder = lake_folder(s) / "t"
    folder.rename(folder.with_name(".gone"))
    deltalake.write_deltalake(str(folder), rows(1))


def dropped(s: Session) -> None:
    folder = lake_folder(s) / "t"
    folder.rename(folder.with_name(".gone"))


def is_gone(name: str, res: Any) -> None:
    e = error(res)
    assert (e.code, e.category) == ("TABLE_GONE", ErrorCategory.CONFLICT), (name, e)
    assert e.message == "sales.t was dropped or replaced while it was read", name
    assert "toft storage trash-list" in e.hint and "toft dataset restore TRASH_ID" in e.hint
    assert "backup" not in e.hint, name


# before the look at its files, and once a read has begun
MOMENTS = {"opened": "get_add_actions", "begun": "to_pyarrow_dataset"}


@pytest.mark.parametrize("moment", MOMENTS)
@pytest.mark.parametrize("change", [dropped, replaced])
def test_a_table_dropped_as_it_is_read_is_not_said_to_be_changed_outside_toft(
    one_file, monkeypatch, change, moment
):
    folder = lake_folder(one_file) / "t"
    for name, read in (BEGUN | ({"merge": merge} if moment == "opened" else {})).items():
        with monkeypatch.context() as patch:
            before(patch, MOMENTS[moment], lambda: change(one_file))
            is_gone(name, read(one_file))
        shutil.rmtree(folder, ignore_errors=True)
        folder.with_name(".gone").rename(folder)
    assert shown(one_file, "sales.t")["version"] == 0


def once_before(patch: pytest.MonkeyPatch, name: str, act: Callable[[], Any]) -> None:
    """Run `act` right before the first look at the log by this function of `commits`."""
    real, waiting = getattr(commits, name), [act]

    def acting(*args: Any, **kwargs: Any) -> Any:
        if waiting:
            waiting.pop()()
        return real(*args, **kwargs)

    patch.setattr(commits, name, acting)


@pytest.mark.parametrize("verb", ["fetch_one", "show", "stats", "history"])
def test_a_table_dropped_before_its_log_is_looked_at_is_gone_too(one_file, monkeypatch, verb):
    once_before(monkeypatch, "emptied", lambda: dropped(one_file))
    is_gone(verb, one_file.dispatch(f"dataset.{verb}", table="sales.t"))


@pytest.mark.parametrize("gone", ["as it is opened", "once it was opened"])
def test_the_doctor_finds_no_fault_with_a_table_dropped_meanwhile(one_file, monkeypatch, gone):
    if gone == "once it was opened":
        before(monkeypatch, MOMENTS["opened"], lambda: dropped(one_file))
    else:
        real = tables.open_whole

        def late(found: Any) -> Any:
            if found.ref.table == "t":
                dropped(one_file)
            return real(found)

        monkeypatch.setattr(tables, "open_whole", late)
    res = ok(one_file.dispatch("dataset.doctor", deep=True))
    assert not [w for w in res.warnings if w.code == "BAD_TABLE"]


@WINDOWS
def test_a_log_locked_as_a_missing_file_is_told_of_is_no_bug(one_file, monkeypatch):
    """Whether the version is an old one is asked of the log then, which can't be looked at."""
    undo: list[Any] = []
    files(one_file)[0].unlink()
    log = lake_folder(one_file) / "t" / "_delta_log"
    once_before(monkeypatch, "newest", lambda: undo.append(held(log)))
    try:
        res = one_file.dispatch("dataset.fetch_all", table="sales.t")
    finally:
        for let_go in undo:
            let_go()
    assert undo and error(res).message == "1 data file of sales.t (version 0) is missing"


@pytest.mark.parametrize("change", [dropped, replaced])
def test_a_query_of_a_table_that_is_dropped_as_it_runs_says_so(one_file, monkeypatch, change):
    before(monkeypatch, MOMENTS["begun"], lambda: change(one_file))
    is_gone("sql", one_file.dispatch("dataset.fetch_all", sql="SELECT max(note) FROM sales.t"))


def test_a_cursor_whose_table_toft_drops_and_writes_again_says_where_the_files_are(big):
    first = ok(big.dispatch("dataset.fetch_many", size=1_000_000, table="sales.t"))
    drop(big, "sales.t")
    ok(write(big, "sales.t", with_ids(1)))
    is_gone("fetch_many", ended(big, first))
    assert nothing_left(big)


# -- a version whose files a vacuum took -------------------------------------------------------


def test_a_version_that_a_vacuum_emptied_is_told_so(one_file):
    ok(write(one_file, "sales.t", rows(5), mode="overwrite"))
    table = deltalake.DeltaTable(str(lake_folder(one_file) / "t"))
    table.vacuum(retention_hours=0, enforce_retention_duration=False, dry_run=False, full=True)
    for verb in ("fetch_one", "fetch_all", "fetch_many"):
        e = error(one_file.dispatch(f"dataset.{verb}", table="sales.t@0"))
        assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
        assert e.message == "1 data file of sales.t (version 0) is missing"
        assert "vacuum" in e.hint and "toft dataset fetch-all sales.t" in e.hint
        assert "backup" in e.hint and "changed outside toft" not in e.hint.split(".")[0]
    assert ok(one_file.dispatch("dataset.fetch_all", table="sales.t")).value.num_rows == 5


def test_the_newest_version_s_missing_file_is_no_vacuum_s_work(one_file):
    files(one_file)[0].unlink()
    e = error(one_file.dispatch("dataset.fetch_all", table="sales.t"))
    assert "vacuum" not in e.hint and "changed outside toft" in e.hint and "backup" in e.hint


# -- the version that failed is the one that is looked into ------------------------------------


@pytest.mark.parametrize(
    "name", ["stats", "check", "check another table by it", "reconcile", "append"]
)
def test_a_table_overwritten_after_a_failed_read_is_blamed_for_the_version_it_read(
    one_file, monkeypatch, name
):
    """To find what DuckDB could not read, the rows are read once more: of that same version."""
    FILES["zeros"][0](files(one_file)[0])
    look_again = tables.refuse_damaged_files

    def later(*args: Any) -> None:
        deltalake.write_deltalake(str(lake_folder(one_file) / "t"), rows(8), mode="overwrite")
        look_again(*args)

    monkeypatch.setattr(tables, "refuse_damaged_files", later)
    if name == "append":
        ok(contract(one_file, "sales.t", rules=READS_ALL))
        e = error(write(one_file, "sales.t", rows(1)))
    else:
        e = error(READS[name](one_file))
    assert e.code == "TABLE_UNREADABLE" and "sales.t (version 0) can't be read" in e.message


# -- a file that goes --------------------------------------------------------------------------


def test_a_file_that_goes_while_the_cursor_is_open_ends_it(big):
    first = ok(big.dispatch("dataset.fetch_many", size=1_000_000, table="sales.t"))
    for file in files(big):
        file.unlink()
    e = error(ended(big, first))
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert e.message == "6 data files of sales.t (version 5) are missing"
    assert nothing_left(big)
    drop(big, "sales.t")  # nor is a file still held open, which Windows would not move


def test_a_file_that_goes_before_a_query_gets_to_it_ends_its_cursor(big):
    """A scan of one table may have opened every file by its first batch. The second table's
    begins once the query is through with the first."""
    ok(write(big, "sales.last", rows(3)))
    query = "SELECT id FROM sales.t UNION ALL SELECT id FROM sales.last"
    first = ok(big.dispatch("dataset.fetch_many", size=1_000_000, sql=query))
    files(big, "last")[0].unlink()
    e = error(ended(big, first))
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert e.message == "1 data file of sales.last (version 0) is missing"
    assert nothing_left(big)
    drop(big, "sales.last")


def test_a_table_dropped_while_the_cursor_is_open_ends_it(big):
    first = ok(big.dispatch("dataset.fetch_many", size=1_000_000, table="sales.t"))
    drop(big, "sales.t")
    is_gone("fetch_many", ended(big, first))


@pytest.mark.parametrize("read", BEGUN.values(), ids=BEGUN)
def test_a_file_that_goes_once_a_read_has_begun_is_missing_too(one_file, monkeypatch, read):
    s, folder = one_file, lake_folder(one_file)
    (file,) = files(s)

    # (of the calls that read sales.good first, it is gone before sales.t is looked at)
    act_before(monkeypatch, deltalake.DeltaTable, "to_pyarrow_dataset", file.unlink)
    says("a read", read(s), MISSING, folder)
    assert not (folder / "copy").exists() and nothing_left(s)


@pytest.mark.parametrize("ruled", [True, False])
def test_a_file_that_goes_as_a_merge_reads_it_leaves_the_table_as_it_was(
    one_file, monkeypatch, ruled
):
    s, folder = one_file, lake_folder(one_file)
    if ruled:
        ok(contract(s, "sales.t", rules=READS_ALL))
    (file,) = files(s)
    act_before(monkeypatch, deltalake.DeltaTable, "merge", file.unlink)
    says("a merge", merge(s), MISSING, folder)
    assert shown(s, "sales.t")["version"] == 0 and nothing_left(s)


def test_a_file_that_goes_as_a_merge_s_rows_are_read_is_missing_too(one_file):
    """They come from a source of the caller's, which may take its time."""
    s, folder = one_file, lake_folder(one_file)
    new = rows(1, first=3)

    def slowly() -> Iterator[pa.RecordBatch]:
        files(s)[0].unlink()
        yield from new.to_batches()

    source = pa.RecordBatchReader.from_batches(new.schema, slowly())
    says("a merge", write(s, "sales.t", source, mode="merge", keys=["id"]), MISSING, folder)
    assert shown(s, "sales.t")["version"] == 0 and nothing_left(s)


def test_a_fault_that_is_over_says_to_run_it_again(one_file, monkeypatch):
    """No look tells then what it was, so nothing is said to be damaged for good."""
    s = one_file
    (file,) = files(s)
    away = file.with_suffix(".away")

    def go() -> None:
        file.rename(away)
        act_before(monkeypatch, deltalake.DeltaTable, "get_add_actions", lambda: away.rename(file))

    act_before(monkeypatch, deltalake.DeltaTable, "to_pyarrow_dataset", go)
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message.startswith("a data file of sales.t (version 0) can't be read (")
    assert e.hint.startswith("Run it again.")
    ok(s.dispatch("dataset.fetch_all", table="sales.t"))
