"""Lake tables whose Delta log was changed outside toft, or that another program keeps."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import deltalake
import pytest

from toft.core.errors import ErrorCategory
from toft.session import Session

from .conftest import (
    MARK,
    as_json,
    contract,
    error,
    lake_folder,
    ok,
    orders,
    rows,
    shown,
    with_ids,
    write,
)
from .damage import (
    LOGS,
    NOT_ROOT,
    OF_NO_FILE,
    OF_THE_LOG,
    READS,
    WINDOWS,
    WRITES,
    Undo,
    cases,
    checkpoint,
    damaged,
    denied,
    entry,
    held,
    in_the_lake,
    says,
)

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
    skipped = six.dispatch("dataset.fetch_all", sql="SHOW TABLES").warnings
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


# -- every kind of damage ----------------------------------------------------------------------


@pytest.mark.parametrize(("damage", "answer"), cases(LOGS))
def test_what_reads_a_damaged_log_says_what_is_wrong(one_file, damage, answer):
    s, folder = one_file, lake_folder(one_file)
    for _ in range(2):
        ok(write(s, "sales.t", rows(1)))
    with damaged(damage, folder / "t"):
        for name, read in OF_THE_LOG.items():
            says(name, read(s), answer, folder)
    assert not list((folder / "t" / "_delta_log").glob(f"{3:020}.json"))


@pytest.mark.parametrize(("damage", "answer"), cases(LOGS))
def test_what_needs_no_damaged_log_goes_on(one_file, damage, answer):
    s, folder = one_file, lake_folder(one_file)
    for _ in range(2):
        ok(write(s, "sales.t", rows(1)))
    with damaged(damage, folder / "t"):
        for name, go_on in OF_NO_FILE.items():
            assert {e.code for e in go_on(s).errors} <= {"TABLE_UNREADABLE"}, name
        assert ok(s.dispatch("dataset.fetch_all", table="sales.good")).value.num_rows == 1000
        good = ok(s.dispatch("dataset.fetch_all", sql="SELECT count(*) AS n FROM sales.good"))
        assert good.value.to_pylist() == [{"n": 1000}] and good.warnings == ()
        (skipped,) = ok(s.dispatch("dataset.fetch_all", sql="SHOW TABLES")).warnings
        assert skipped.code == "TABLE_SKIPPED" and "sales.t cannot be read" in skipped.message


@pytest.mark.parametrize(
    ("damage", "answer"), cases({n: LOGS[n] for n in ("the log locked", "the log not yours")})
)
def test_a_drop_of_a_table_whose_log_cannot_be_listed_says_so(one_file, damage, answer):
    """storage measures what it moves, and can't: no table is moved in part."""
    s, folder = one_file, lake_folder(one_file)
    with damaged(damage, folder / "t"):
        for dry_run in (True, False):
            res = s.dispatch("dataset.drop", table="sales.t", dry_run=dry_run)
            says("drop", res, answer, folder)
    assert ok(s.dispatch("dataset.fetch_all", table="sales.t")).value.num_rows == 1000
    ok(s.dispatch("dataset.drop", table="sales.t", dry_run=True))


@NOT_ROOT
def test_a_failed_write_beside_an_entry_it_may_not_read_says_so(t, monkeypatch):
    """toft looks in the log then for a version the write made in spite of its error."""
    log = lake_folder(t) / "orders" / "_delta_log"
    undo: list[Undo] = []

    def broken(*args: Any, **kwargs: Any) -> None:
        theirs = log / f"{1:020}.json"
        theirs.write_text("{}", encoding="utf-8")
        undo.append(denied(theirs))
        raise deltalake.exceptions.DeltaError(MARK)

    monkeypatch.setattr(deltalake, "write_deltalake", broken)
    try:
        res = write(t, "sales.orders", orders(1))
    finally:
        undo[0]()
    e = error(res)
    assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.PERMISSION)
    assert MARK not in as_json(res)


# -- an older version, and the log's own story --------------------------------------------------


def three_versions(s: Session) -> Path:
    """sales.v at versions 0, 1 and 2, with a checkpoint at 2: its log's folder."""
    for _ in range(3):
        ok(write(s, "sales.v", orders(1)))
    checkpoint(lake_folder(s) / "v")
    return lake_folder(s) / "v" / "_delta_log"


def test_an_older_version_whose_log_entry_is_damaged_is_not_said_to_be_gone(s):
    log = three_versions(s)
    entry(log.parent).write_text(MARK, encoding="utf-8")
    assert ok(s.dispatch("dataset.fetch_all", table="sales.v")).value.num_rows == 3
    assert ok(s.dispatch("dataset.fetch_all", table="sales.v@0")).value.num_rows == 1
    for res in (
        s.dispatch("dataset.fetch_all", table="sales.v@1"),
        s.dispatch("dataset.history", table="sales.v"),
    ):
        e = error(res)
        assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
        assert "the Delta log of sales.v could not be read" in e.message
        assert MARK not in as_json(res)


@pytest.mark.parametrize(
    ("gone", "said"), [(1, "its log entry is gone"), (0, "log entries before it are gone")]
)
def test_an_older_version_whose_log_entries_are_gone_says_which(s, gone, said):
    log = three_versions(s)
    (log / f"{gone:020}.json").unlink()
    e = error(s.dispatch("dataset.fetch_all", table="sales.v@1"))
    assert (e.code, e.category) == ("TABLE_VERSION_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert e.message == f"version 1 of sales.v cannot be read: {said}"


@WINDOWS
def test_an_older_version_whose_log_entry_is_locked_says_to_close_the_program(s):
    log = three_versions(s)
    with damaged(held, entry(log.parent)):
        for res in (
            s.dispatch("dataset.fetch_all", table="sales.v@1"),
            s.dispatch("dataset.history", table="sales.v"),
        ):
            e = error(res)
            assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.RESOURCE)
            assert e.message == "the Delta log of sales.v is held open by another program"


ODD = {
    "none of it": {},
    "no time": {"operation": "WRITE"},
    "no operation": {"timestamp": 0},
    "a time past every year": {"operation": "WRITE", "timestamp": 10**18},
    "rows that are no number": {"operation": "WRITE", "operationMetrics": {"num_added_rows": MARK}},
    "rows past every number": {"operationMetrics": {"num_added_rows": "9" * 5000}},
    "metrics that are a list": {"operation": "WRITE", "operationMetrics": [MARK]},
}


@pytest.mark.parametrize("info", ODD.values(), ids=ODD)
def test_history_goes_on_past_an_entry_that_says_too_little(t, info):
    """Delta asks nothing of what a commit says of itself: another tool may leave all of it out."""
    log = lake_folder(t) / "orders" / "_delta_log" / f"{0:020}.json"
    kept = [
        line for line in log.read_text(encoding="utf-8").splitlines() if "commitInfo" not in line
    ]
    log.write_text("\n".join([json.dumps({"commitInfo": info}), *kept]), encoding="utf-8")
    ok(write(t, "sales.orders", orders(1)))
    res = ok(t.dispatch("dataset.history", table="sales.orders"))
    newest, oldest = res.report["versions"]
    assert (newest["version"], newest["rows"], oldest["version"]) == (1, 1, 0)
    assert oldest["rows"] is None and MARK not in as_json(res)
    assert oldest["at"] == ("1970-01-01T00:00:00+00:00" if info.get("timestamp") == 0 else None)
    assert oldest["operation"] == info.get("operation")


def test_a_table_with_a_feature_toft_cannot_read_says_so(s):
    """Another tool may turn on deletion vectors: rows they take away are still in the files."""
    folder = lake_folder(s) / "t"
    deltalake.write_deltalake(str(folder), orders(2))
    log = folder / "_delta_log" / f"{0:020}.json"
    lines = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        if "protocol" in line:
            both = {"readerFeatures": ["deletionVectors"], "writerFeatures": ["deletionVectors"]}
            line["protocol"] = {"minReaderVersion": 3, "minWriterVersion": 7, **both}
    log.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    for read in ("fetch_one", "stats", "check"):
        e = error(READS[read](s))
        assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL)
        assert "a feature of Delta that toft can't read" in e.message


# -- no log, or none with anything in it -------------------------------------------------------


@pytest.mark.parametrize("log", [True, False])
def test_a_file_in_the_place_of_a_table_is_no_table_and_none_is_made(s, log):
    """At the name of its folder, or of its log's. The drivers' errors for one differ by system."""
    ok(write(s, "sales.good", rows(1)))
    in_the_way = lake_folder(s) / "t"
    if log:
        in_the_way.mkdir()
        in_the_way /= "_delta_log"
    in_the_way.write_text(MARK, encoding="utf-8")
    was = in_the_lake(lake_folder(s))
    for name, read in OF_THE_LOG.items():
        res = read(s)
        e = error(res)
        if name in WRITES:
            assert (e.code, e.category) == ("TABLE_UNREADABLE", ErrorCategory.EXTERNAL), name
            place = "Delta log" if log else "folder"
            assert e.message == f"sales.t can't be opened: a file has the name of its {place}"
            assert "toft storage show work/sales" in e.hint
        else:
            assert (e.code, e.category) == ("TABLE_NOT_FOUND", ErrorCategory.NOT_FOUND), name
        assert MARK not in as_json(res)
    assert in_the_lake(lake_folder(s)) == was
    assert in_the_way.read_text(encoding="utf-8") == MARK


def test_a_log_with_nothing_in_it_is_a_table_of_no_version(s):
    """A first write that was killed leaves one, and the next write makes the table."""
    log = lake_folder(s) / "t" / "_delta_log"
    log.mkdir(parents=True)
    for name, read in OF_THE_LOG.items():
        if name not in WRITES:
            e = error(read(s))
            assert (e.code, e.category) == ("TABLE_NOT_FOUND", ErrorCategory.NOT_FOUND), name
    e = error(s.dispatch("dataset.fetch_all", table="sales.t"))
    assert e.message == "sales.t has no version: its Delta log is empty"
    assert "write" in e.hint and "backup" in e.hint and "Did you mean" not in e.hint
    for name, make in WRITES.items():
        res = ok(make(s))
        assert res.report["version"] == 0, name
        for entry_ in log.iterdir():
            entry_.unlink()


@pytest.mark.parametrize("how", WRITES)
def test_the_next_write_makes_a_table_of_no_version_under_its_contract_too(one_file, how):
    """The contract holds for it: it is tested on the new rows alone, as they are the table."""
    s, log = one_file, lake_folder(one_file) / "t" / "_delta_log"
    ok(contract(s, "sales.t", rules=[REACHING]))
    for path in log.iterdir():
        path.unlink()
    mode = {"overwrite": {"mode": "overwrite"}, "merge": {"mode": "merge", "keys": ["id"]}}.get(how)
    more = (mode or {}) | ({"dry_run": True} if how == "dry run" else {})
    refused = error(write(s, "sales.t", rows(1, first=2 * 10**6), **more))
    assert refused.code == "CONTRACT_FAILED" and not list(log.iterdir())
    assert ok(write(s, "sales.t", rows(3), **more)).report["version"] == 0
    if how != "dry run":
        assert ok(s.dispatch("dataset.fetch_all", table="sales.t")).value.num_rows == 3
        assert error(write(s, "sales.t", rows(1, first=2 * 10**6))).code == "CONTRACT_FAILED"
