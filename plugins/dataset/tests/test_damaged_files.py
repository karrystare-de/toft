"""Lake tables whose data files were changed outside toft, or that another program keeps: each
operation that reads one says what is wrong, for its own cause, and nothing of the file."""

from __future__ import annotations

import traceback
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import toft_dataset
from toft.core.errors import ErrorCategory, HandlerError
from toft.session import Session
from toft.testing import inline_session, ok, tenant_cli
from toft_dataset.types.delta import tables
from toft_dataset.types.duckdb import engine

from .conftest import (
    MARK,
    as_json,
    contract,
    error,
    lake_folder,
    orders,
    rows,
    shown,
    with_ids,
    write,
)
from .damage import (
    DAMAGED,
    FETCHES,
    FILES,
    IN_T,
    MISSING,
    NOT_ROOT,
    OF_NO_FILE,
    READS,
    READS_ALL,
    RESIZED,
    before,
    cases,
    damaged,
    entry,
    files,
    merge,
    says,
    unwritable,
)


@pytest.fixture
def lost(s: Session) -> Session:
    """`s` with sales.t of two versions, the only file of the first one deleted."""
    ok(write(s, "sales.t", orders(2)))
    ok(write(s, "sales.t", orders(3)))
    files(s)[0].unlink()
    return s


@pytest.mark.parametrize("verb", FETCHES)
@pytest.mark.parametrize(("table", "version"), [("sales.t", 1), ("sales.t@1", 1), ("sales.t@0", 0)])
def test_a_fetch_of_a_table_whose_file_is_gone_says_so(lost, verb, table, version):
    e = error(lost.dispatch(f"dataset.{verb}", table=table))
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
    assert e.message == f"1 data file of sales.t (version {version}) is missing"
    assert "backup" in e.hint and "toft dataset history sales.t" in e.hint


@pytest.mark.parametrize("verb", ["fetch-one", "fetch-all", "fetch-many"])
def test_the_cli_says_so_too(capsys, monkeypatch, verb):
    cli = tenant_cli(capsys, monkeypatch, toft_dataset.MODULE)
    assert cli("storage", "create", "work/sales", "--kind", "lake")[0] == 0
    with inline_session("acme", modules=(toft_dataset.MODULE,)) as s:
        ok(write(s, "sales.t", orders(2)))
        ok(write(s, "sales.t", orders(3)))
        files(s)[0].unlink()
    for table, version in (("sales.t", 1), ("sales.t@0", 0)):
        code, out, err = cli("dataset", verb, table)
        assert code == 1 and f"1 data file of sales.t (version {version}) is missing" in out + err
        assert "TABLE_UNREADABLE" in out + err and "UNEXPECTED_ERROR" not in out + err


@pytest.mark.parametrize(("damage", "answer"), cases(FILES))
def test_what_reads_a_damaged_file_says_what_is_wrong(one_file, damage, answer):
    s, folder = one_file, lake_folder(one_file)
    (file,) = files(s)
    with damaged(damage, file):
        for name, read in READS.items():
            says(name, read(s), answer, folder)
    assert shown(s, "sales.t")["version"] == 0


@pytest.mark.parametrize(("damage", "answer"), cases(FILES))
def test_what_reads_no_damaged_file_goes_on(one_file, damage, answer):
    """And a contract makes a write one that reads the table's files, but for an overwrite."""
    s, folder = one_file, lake_folder(one_file)
    (file,) = files(s)
    with damaged(damage, file):
        ok(contract(s, "sales.t", rules=READS_ALL))
        says("an append's contract", write(s, "sales.t", rows(1)), answer, folder)
        says("a merge's contract", merge(s), answer, folder)
        for go_on in OF_NO_FILE.values():
            ok(go_on(s))
        assert shown(s, "sales.t")["version"] == 0  # nothing above made a version
        assert ok(write(s, "sales.t", rows(3), mode="overwrite")).report["version"] == 1
        assert ok(s.dispatch("dataset.fetch_all", table="sales.t")).value.num_rows == 3
        ok(contract(s, "sales.t", clear=True))
        assert ok(write(s, "sales.t", rows(1))).report["version"] == 2


@pytest.mark.parametrize(("damage", "answer"), cases(FILES))
def test_an_append_beside_a_damaged_file_goes_on(one_file, damage, answer):
    s = one_file
    (file,) = files(s)
    with damaged(damage, file):
        assert ok(write(s, "sales.t", rows(1))).report["version"] == 1
        res = s.dispatch("dataset.fetch_all", table="sales.t")
        says("the next read", res, answer, lake_folder(s))


@pytest.mark.parametrize(("damage", "answer"), cases(FILES))
def test_a_query_skips_the_table_or_says_what_is_wrong_with_it(one_file, damage, answer):
    """What a look at a file's name and size tells is known before the query runs."""
    s, folder = one_file, lake_folder(one_file)
    (file,) = files(s)
    with damaged(damage, file):
        good = ok(s.dispatch("dataset.fetch_all", sql="SELECT count(*) AS n FROM sales.good"))
        every = ok(s.dispatch("dataset.fetch_all", sql="SHOW TABLES"))
        res = s.dispatch("dataset.fetch_all", sql="SELECT note, u FROM sales.good JOIN sales.t t "
                         "USING (note, u)")  # fmt: skip
        assert good.warnings == ()  # it does not name the other
        if answer in (MISSING, RESIZED):
            (skipped,) = every.warnings
            assert skipped.code == "TABLE_SKIPPED" and "(TABLE_UNREADABLE)" in skipped.message
            says(
                "what the hint names",
                s.dispatch("dataset.fetch_one", table="sales.t"),
                answer,
                folder,
            )
            assert "toft dataset fetch-one sales.t" in skipped.hint
            assert error(res).code == "NO_SUCH_TABLE" and res.warnings == every.warnings
        else:
            assert every.warnings == ()
            says("sql", res, answer, folder)
    assert good.value.to_pylist() == [{"n": 1000}]


def test_a_query_that_is_at_fault_itself_blames_no_table(one_file):
    """DuckDB has one exception type for a failed scan and for a text that is no date."""
    e = error(
        one_file.dispatch("dataset.fetch_all", sql="SELECT strptime(note, '%Y') FROM sales.t")
    )
    assert e.code == "SQL_ERROR" and "InvalidInputException" in e.message
    rule = {"type": "sql", "sql": "SELECT * FROM data WHERE strptime(note, '%Y') IS NULL"}
    e = error(one_file.dispatch("dataset.check", table="sales.t", rules=[rule]))
    assert e.code == "SQL_ERROR" and "InvalidInputException" in e.message


@pytest.mark.parametrize("level", ["error", "warn"])
def test_a_contract_that_needs_another_table_names_that_one(one_file, level):
    s = one_file
    ok(contract(s, "sales.good", rules=[IN_T[0] | {"level": level}]))
    FILES["zeros"][0](files(s)[0])
    res = write(s, "sales.good", rows(1))
    if level == "warn":  # it never stops a write
        assert [w.code for w in ok(res).warnings] == ["CONTRACT_WARNING"], res.warnings
    else:
        says("a contract", res, DAMAGED, lake_folder(s))


# -- how many, and which -----------------------------------------------------------------------


def test_the_count_is_of_the_version_s_own_files(s):
    for day in range(4):  # a version and a file each
        ok(write(s, "sales.t", with_ids(day)))
    first, second, third, _ = files(s)
    first.unlink()
    second.unlink()
    third.write_bytes(b"")
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message == "2 data files of sales.t (version 3) are missing"  # the worst first
    e = error(s.dispatch("dataset.fetch_all", table="sales.t@0"))
    assert e.message == "1 data file of sales.t (version 0) is missing"
    ok(write(s, "sales.t", with_ids(9), mode="overwrite"))
    # only older versions have a damaged file now, and none of them is looked for
    assert ok(s.dispatch("dataset.fetch_all", table="sales.t")).value.num_rows == 1
    assert ok(merge_ids(s, 9)).report["version"] == 5


def merge_ids(s: Session, *ids: int) -> Any:
    return write(s, "sales.t", with_ids(*ids), mode="merge", keys=["id"])


def test_many_damaged_files_are_counted(s):
    for day in range(3):
        ok(write(s, "sales.t", with_ids(day)))
    for file in files(s)[:2]:
        file.write_bytes(b"\0" * file.stat().st_size)
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message.startswith("2 data files of sales.t (version 2) can't be read (")
    for file in files(s)[:2]:
        file.write_bytes(b"")
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message == "2 data files of sales.t (version 2) do not have the size their log says"


def test_a_damaged_file_that_a_filter_leaves_out_is_not_read(s):
    """The log's word for each file's values leaves it out. A missing one is found all the same."""
    ok(write(s, "sales.t", rows(1)))
    ok(write(s, "sales.t", rows(1, first=1000)))
    old, _ = files(s)
    old.write_bytes(b"\0" * old.stat().st_size)
    new = ok(s.dispatch("dataset.fetch_all", sql="SELECT id FROM sales.t WHERE id > 500"))
    assert new.value.to_pylist() == [{"id": 1000}]
    e = error(s.dispatch("dataset.fetch_all", sql="SELECT id FROM sales.t"))
    assert e.code == "TABLE_UNREADABLE" and "sales.t (version 1)" in e.message


def test_what_is_not_seen(one_file):
    """The README says so: a file changed in place where nothing reads it, one that lacks a
    column, and a log whose newest entry is gone."""
    s = one_file
    (file,) = files(s)
    whole = file.read_bytes()
    file.write_bytes(b"\0" * len(whole))
    not_null = [{"type": "not_null", "column": "id"}]
    ok(s.dispatch("dataset.check", table="sales.t", rules=not_null))
    file.write_bytes(whole)

    ok(write(s, "sales.t", rows(1)))
    newest = files(s)[1]
    was = newest.stat().st_size
    pq.write_table(pa.table({"id": pa.array([7], pa.int64())}), newest)
    log = entry(lake_folder(s) / "t")
    text = log.read_text(encoding="utf-8")
    log.write_text(text.replace(f'"size":{was},', f'"size":{newest.stat().st_size},'), "utf-8")
    lacking = ok(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert None in lacking.value.column("note").to_pylist()

    log.unlink()
    assert shown(s, "sales.t")["version"] == 0


def test_the_commands_a_hint_names_do_what_it_says(capsys, monkeypatch):
    cli = tenant_cli(capsys, monkeypatch, toft_dataset.MODULE)
    assert cli("storage", "create", "work/sales", "--kind", "lake")[0] == 0
    with inline_session("acme", modules=(toft_dataset.MODULE,)) as s:
        ok(write(s, "sales.t", orders(2)))
        ok(write(s, "sales.t", orders(3)))
        lake, newest = lake_folder(s), files(s)[1]
    newest.write_bytes(b"")
    code, out, err = cli("dataset", "fetch-all", "sales.t")
    assert code == 1
    assert "toft --tenant acme dataset history sales.t" in err
    assert "a fetch of sales.t@N reads" in err
    code, out, err = cli("dataset", "history", "sales.t")
    assert code == 0 and "WRITE" in out
    code, out, err = cli("dataset", "fetch-all", "sales.t@0")  # the older version is whole
    assert code == 0, err
    code, out, err = cli("storage", "show", "work/sales")
    assert code == 0 and lake.name in out + err


@pytest.mark.parametrize("how", [{"table": "sales.t"}, {"sql": "SELECT note, u FROM sales.t"}])
@pytest.mark.parametrize("damage", ["gone", "zeros"])
def test_a_traceback_of_the_error_shows_nothing_of_the_file(one_file, monkeypatch, damage, how):
    """The read's own error has the file's path, and in that a value of its partition."""
    of, reading = (engine.Query, "batches") if "sql" in how else (tables, "_told")
    real, raised = getattr(of, reading), []

    def watched(*args: Any) -> Any:
        try:
            yield from real(*args)
        except HandlerError as exc:
            raised.append("".join(traceback.format_exception(exc)))
            raise

    monkeypatch.setattr(of, reading, watched)
    (file,) = files(one_file)
    before(monkeypatch, "to_pyarrow_dataset", lambda: FILES[damage][0](file))
    e = error(one_file.dispatch("dataset.fetch_all", **how))
    assert e.code == "TABLE_UNREADABLE" and raised
    assert not [text for text in raised if MARK in text or ".parquet" in text]


def test_a_read_that_runs_out_of_memory_says_so(one_file, monkeypatch):
    """Arrow's error for it is no damage, unless there is memory enough: the hint tells both."""

    def none_left(*_: Any) -> Any:
        raise pa.ArrowMemoryError(f"malloc of size 99 for {MARK} failed")
        yield

    monkeypatch.setattr(tables, "_batches", none_left)
    res = one_file.dispatch("dataset.fetch_all", table="sales.t")
    e = error(res)
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.RESOURCE)
    assert e.message == "there was no memory to read sales.t (version 0) (ArrowMemoryError)"
    assert "toft dataset fetch-many sales.t" in e.hint and MARK not in as_json(res)


# -- a folder that takes no file ---------------------------------------------------------------


def a_file_for_a_partition(folder: Path) -> None:
    (folder / "p=new").write_text(MARK, encoding="utf-8")


REFUSALS = {
    "the table's": unwritable,
    "the log's": lambda folder: unwritable(folder / "_delta_log"),
    "a partition's": a_file_for_a_partition,
}


@pytest.mark.parametrize("mode", ["append", "overwrite", "merge"])
@pytest.mark.parametrize(
    "refusal",
    [pytest.param(r, id=n, marks=() if "part" in n else NOT_ROOT) for n, r in REFUSALS.items()],
)
def test_a_write_that_the_lake_s_folder_refuses_does_not_blame_the_rows(one_file, mode, refusal):
    s, folder = one_file, lake_folder(one_file) / "t"
    new = rows(1).set_column(3, "p", pa.array(["new"]))
    keys = {"keys": ["id"]} if mode == "merge" else {}
    with damaged(refusal, folder):
        res = write(s, "sales.t", new, mode=mode, **keys)
    refused(res)
    assert shown(s, "sales.t")["version"] == 0


@NOT_ROOT
def test_a_first_write_that_the_lake_s_folder_refuses_does_not_blame_the_rows(s):
    ok(write(s, "sales.good", rows(1)))  # or the write stops at its lock, which says so too
    with damaged(unwritable, lake_folder(s)):
        refused(write(s, "sales.t", rows(1)))


def refused(res: Any) -> None:
    e = error(res)
    assert (e.code, e.category) == ("TABLE_NOT_WRITTEN", ErrorCategory.EXTERNAL)
    assert e.message == "sales.t was not written: the lake's folder did not take its files"
    assert "a folder you may not write in" in e.hint and "a file with the name of" in e.hint
    assert "toft storage show work/sales" in e.hint and "column's type" not in e.hint
    assert MARK not in as_json(res)
