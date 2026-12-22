"""A write and what changes the contract it was tested by, or the table under it: no write
commits under other rules than the ones it tested, in main or in a job, and none makes a
dropped table again. `test_write_lock.py` tests the same between real processes."""

from __future__ import annotations

import os
import shutil
import stat
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import toft_dataset
from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig, HandlerContext, ModuleSpec
from toft.testing import folder_link, inline_session
from toft_dataset import locking
from toft_dataset.catalog import DatasetCatalog
from toft_dataset.types.delta import tables as delta_tables

from . import test_jobs
from .conftest import (
    LINK_KINDS,
    NOT_NULL,
    UNIQUE,
    contract,
    contract_rules,
    drop,
    error,
    lake_folder,
    ok,
    orders,
    shown,
    table_locks,
    with_ids,
    write,
)

SET = [{"type": "row_count", "max": 100}]


@pytest.fixture
def t(s: Any, monkeypatch: Any) -> Any:
    """A table of two orders with no contract, whose changes wait only a moment."""
    monkeypatch.setattr(locking, "CHANGE_WAIT_S", 0.2)
    ok(write(s, "sales.orders", orders()))
    return s


CHANGES: dict[str, Callable[[Any], Any]] = {
    "set": lambda s: contract(s, rules=UNIQUE),
    "cleared": lambda s: contract(s, clear=True),
    "dropped": lambda s: s.dispatch("dataset.drop", table="sales.orders"),
}


def streamed(meanwhile: Callable[[], Any], *, start: int = 10) -> pa.RecordBatchReader:
    """Two batches of one order each, `meanwhile()` run between them: what another call does
    while a write reads its rows."""
    rows = [with_ids(start), with_ids(start + 1)]

    def batches() -> Iterator[pa.RecordBatch]:
        yield from rows[0].to_batches()
        meanwhile()
        yield from rows[1].to_batches()

    return pa.RecordBatchReader.from_batches(rows[0].schema, batches())


def kinds(s: Any) -> list[str]:
    """The rules the live contract holds, by their kind."""
    return [r["type"] for r in contract_rules(s)]


# -- a change waits for the writes under way -----------------------------------------------


@pytest.mark.parametrize("before", [None, SET])
@pytest.mark.parametrize("change", CHANGES)
def test_no_change_comes_between_a_write_s_rules_and_its_commit(t, before, change):
    """Whatever the table had, the rules a write read are live until it has committed."""
    if before is not None:
        ok(contract(t, rules=before))
    refused: list[Any] = []
    res = ok(write(t, "sales.orders", streamed(lambda: refused.append(CHANGES[change](t)))))
    e = error(refused[0])
    assert (e.code, e.category) == ("TABLE_BUSY", ErrorCategory.CONFLICT)
    assert e.message == (
        f"sales.orders is being written by run {res.run_id}, under the contract it has now"
    )
    assert f"toft runs cancel {res.run_id}" in e.hint
    assert (shown(t)["version"], kinds(t)) == (1, [r["type"] for r in before or []])
    assert ("verdicts" in res.report) is (before is not None)
    ok(CHANGES[change](t))  # the write is over


def test_a_change_names_the_run_a_user_started(t, monkeypatch):
    """A fetch's write is a step of the fetch: that is the run to look up, or to cancel."""
    ok(write(t, "sales.raw", with_ids(7)))
    refused: list[Any] = []
    real = delta_tables.read_batches

    def slow(*args: Any) -> Any:
        version, batches = real(*args)

        def read() -> Iterator[pa.RecordBatch]:
            yield from batches  # the fetch reads the first one itself, for its columns
            refused.append(contract(t, rules=UNIQUE))

        return version, read()

    monkeypatch.setattr(delta_tables, "read_batches", slow)
    res = ok(t.dispatch("dataset.fetch_all", table="sales.raw", to="sales.orders"))
    assert f"written by run {res.run_id}," in error(refused[0]).message


def test_writes_with_no_contract_wait_for_no_write(t):
    done: list[Any] = []

    def another() -> None:  # on its own thread: deltalake nests no write in another's rows
        writer = threading.Thread(target=lambda: done.append(write(t, "sales.orders", with_ids(5))))
        writer.start()
        writer.join()

    res = ok(write(t, "sales.orders", streamed(another)))
    assert (ok(done[0]).report["version"], res.report["version"]) == (1, 2)


def test_a_lock_left_by_a_process_that_died_blocks_no_change(t):
    left = table_locks(t) / "use-01abc-01def.lock"
    left.write_bytes(b"")
    ok(contract(t, rules=UNIQUE))
    assert not left.exists()


def test_a_name_that_is_no_table_gets_no_locks(t):
    for refused in (
        t.dispatch("dataset.drop", table="sales.order"),
        contract(t, "sales.order", rules=UNIQUE),
    ):
        assert error(refused).code == "TABLE_NOT_FOUND"
    assert not table_locks(t, "order").exists()


# -- a write waits for a change ------------------------------------------------------------


def test_a_write_waits_for_a_change_then_is_table_busy(t, monkeypatch):
    assert locking.WRITE_WAIT_S == 60  # up to a minute
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 0.2)
    held = locks.try_lock(table_locks(t) / "change.lock")  # another call's change
    try:
        e = error(write(t, "sales.orders", with_ids(5)))
        assert (e.code, e.category) == ("TABLE_BUSY", ErrorCategory.CONFLICT)
        assert "sales.orders is being changed by another call" in e.message
        for refused in (
            contract(t, rules=UNIQUE),
            t.dispatch("dataset.drop", table="sales.orders"),
        ):
            assert error(refused).code == "TABLE_BUSY"
        ok(write(t, "sales.orders", with_ids(5), dry_run=True))  # it commits nothing
        ok(t.dispatch("dataset.drop", table="sales.orders", dry_run=True))
    finally:
        locks.unlock(held)
    held = locks.try_lock(table_locks(t) / "change.lock")
    waited = threading.Event()
    real = locks.wait_for
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 60.0)
    monkeypatch.setattr(
        locks, "wait_for", lambda take, **kw: real(take, **{**kw, "waiting": waited.set})
    )
    other = threading.Thread(target=lambda: (waited.wait(30), locks.unlock(held)))
    other.start()
    try:
        assert ok(write(t, "sales.orders", with_ids(5))).report["version"] == 1
    finally:
        other.join()
    assert waited.is_set()


def before_the_hold(monkeypatch: Any, change: Callable[[], Any]) -> None:
    """Make `change()` once, after a write found its table and before it holds it."""
    real = locking.writing

    def changed(*args: Any) -> Any:
        monkeypatch.setattr(locking, "writing", real)
        change()
        return real(*args)

    monkeypatch.setattr(locking, "writing", changed)


@pytest.mark.parametrize("rules", [None, UNIQUE])
def test_a_table_dropped_as_a_write_begins_is_not_made_again(t, monkeypatch, rules):
    if rules is not None:
        ok(contract(t, rules=rules))
    before_the_hold(monkeypatch, lambda: drop(t))
    e = error(write(t, "sales.orders", with_ids(5)))
    assert (e.code, e.category) == ("TABLE_GONE", ErrorCategory.CONFLICT)
    assert "nothing was written" in e.message and "toft dataset restore" in e.hint
    assert not (lake_folder(t) / "orders").exists()
    assert ok(write(t, "sales.orders", with_ids(5))).report["created"]  # one that begins after


def test_a_contract_set_as_a_write_begins_is_the_one_it_keeps(t, monkeypatch):
    before_the_hold(monkeypatch, lambda: ok(contract(t, rules=UNIQUE)))
    assert error(write(t, "sales.orders", with_ids(1))).code == "CONTRACT_FAILED"


def test_a_drop_never_hides_the_contract_of_a_new_table_of_the_name(t, monkeypatch):
    """Between the folder's move to the trash and the end of the drop, nobody makes a table of
    the name, so what the drop hides is always the dropped table's."""
    ok(contract(t, rules=UNIQUE))
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 0.2)
    refused: list[Any] = []
    real = HandlerContext.dispatch

    def dispatch(self: Any, operation: str, /, *args: Any, **params: Any) -> Any:
        res = real(self, operation, *args, **params)
        if operation == "storage.trash" and not refused:
            refused.append(write(t, "sales.orders", with_ids(5)))
        return res

    with monkeypatch.context() as patched:
        patched.setattr(HandlerContext, "dispatch", dispatch)
        drop(t)
    assert error(refused[0]).code == "TABLE_BUSY"
    ok(write(t, "sales.orders", with_ids(5)))
    ok(contract(t, rules=[NOT_NULL]))
    assert kinds(t) == ["not_null"]


def stamps(s: Any) -> list[str]:
    return sorted(p.name for p in table_locks(s).glob("*.stamp"))


def test_an_old_stamp_that_stays_makes_no_two_contracts_look_the_same(t):
    """Windows removes no file another program has open."""
    ok(contract(t, rules=SET))
    (first,) = stamps(t)
    with (table_locks(t) / first).open("rb"):
        ok(contract(t, rules=UNIQUE))
        assert stamps(t) != [first]
    ok(contract(t, clear=True))
    assert len(stamps(t)) == 1 and first not in stamps(t)


# -- in a job ------------------------------------------------------------------------------


@pytest.fixture
def j(monkeypatch: Any) -> Iterator[Any]:
    monkeypatch.setattr(locking, "CHANGE_WAIT_S", 0.2)
    feeder = ModuleSpec("feeder", FetchConfig, (test_jobs.Feed,))
    with inline_session(modules=(toft_dataset.MODULE, feeder)) as session:
        ok(session.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(write(session, "sales.orders", orders()))
        yield session


def feed(s: Any) -> Any:
    """Six orders into sales.orders from a runtime, ids 0 to 5: 0 and 1 are there already."""
    return s.dispatch("feeder.feed", table="sales.orders")


def recontracted(s: Any) -> None:
    """Drop the table and make another of its name, under a contract of its own."""
    drop(s)
    ok(write(s, "sales.orders", orders()))
    ok(contract(s, rules=UNIQUE))


@pytest.mark.parametrize(
    ("before", "change", "code"),
    [
        (None, CHANGES["set"], "CONTRACT_CHANGED"),
        (SET, CHANGES["set"], "CONTRACT_CHANGED"),
        (SET, CHANGES["cleared"], "CONTRACT_CHANGED"),
        (None, recontracted, "CONTRACT_CHANGED"),
        (None, CHANGES["dropped"], "TABLE_GONE"),
        (SET, CHANGES["dropped"], "TABLE_GONE"),
    ],
)
def test_a_job_planned_under_another_contract_writes_nothing(j, monkeypatch, before, change, code):
    """The plan read the rules in main, and the write begins later, maybe much later."""
    if before is not None:
        ok(contract(j, rules=before))
    with monkeypatch.context() as patched:
        patched.setattr(test_jobs, "BEFORE_WRITE", [lambda: change(j)])
        e = error(feed(j))
    assert (e.code, e.category) == (code, ErrorCategory.CONFLICT)
    assert "nothing was written" in e.message
    if code == "TABLE_GONE":
        assert not (lake_folder(j) / "orders").exists()
        return
    assert shown(j)["version"] == 0 and "Run it again" in e.hint
    kept = kinds(j) == ["unique"]
    again = feed(j)  # planned with the contract as it is now
    assert (error(again).code == "CONTRACT_FAILED") if kept else ok(again)


def test_no_change_comes_between_a_job_s_rules_and_its_commit(j, monkeypatch):
    refused: list[Any] = []
    monkeypatch.setattr(test_jobs, "MID_WRITE", [lambda: refused.append(contract(j, rules=UNIQUE))])
    res = ok(feed(j))
    e = error(refused[0])
    assert e.code == "TABLE_BUSY" and f"written by run {res.run_id}," in e.message  # the job's
    assert (shown(j)["version"], contract_rules(j)) == (1, [])


def test_a_change_cut_short_refuses_the_jobs_planned_before_it_only(j, monkeypatch):
    """The stamp changes before the contract, so a change that stops half way leaves no job
    unchecked."""

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "in use", "Retry.")

    def cut_short() -> None:
        with monkeypatch.context() as patched:
            patched.setattr(DatasetCatalog, "set_rules", broken)
            assert error(contract(j, rules=UNIQUE)).code == "CATALOG_BUSY"

    with monkeypatch.context() as patched:
        patched.setattr(test_jobs, "BEFORE_WRITE", [cut_short])
        assert error(feed(j)).code == "CONTRACT_CHANGED"
    assert ok(feed(j)).report["version"] == 1


def test_a_name_toft_did_not_write_there_is_no_stamp(j):
    ok(contract(j, rules=SET))
    (table_locks(j) / "contract-s3cret.stamp").write_bytes(b"")
    assert ok(feed(j)).report["version"] == 1
    ran = ok(j.dispatch("runs.list", operation="dataset.contract_rules", all=True)).report
    assert ran["runs"] and "s3cret" not in str(ran)


def test_a_dry_run_and_an_explain_of_a_job_make_no_locks(j):
    locks_of_fed = table_locks(j, "fed")
    ok(j.dispatch("feeder.feed", table="sales.fed", dry_run=True))
    ok(j.dispatch("runtimes.explain", operation="feeder.feed", params={"table": "sales.fed"}))
    assert not locks_of_fed.exists()


# -- what is in the locks' way -------------------------------------------------------------


def folder_at_change_lock(place: Path) -> str:
    (place / "change.lock").mkdir()
    return "toft.locks/orders/change.lock"


def read_only_write_lock(place: Path) -> str:
    odd = place / "write.lock"
    odd.write_bytes(b"")
    odd.chmod(stat.S_IREAD)
    return "toft.locks/orders/write.lock"


def file_for_the_folder(place: Path) -> str:
    shutil.rmtree(place)
    place.write_bytes(b"")
    return "toft.locks/orders"


def file_for_all_folders(place: Path) -> str:
    shutil.rmtree(place.parent)
    place.parent.write_bytes(b"")
    return "toft.locks"


@pytest.mark.parametrize(
    "put", [folder_at_change_lock, read_only_write_lock, file_for_the_folder, file_for_all_folders]
)
def test_what_is_in_the_locks_way_is_named_by_the_write_and_the_doctor(t, put):
    if put is read_only_write_lock and getattr(os, "geteuid", lambda: 1)() == 0:
        pytest.skip("nothing is read-only to root")
    ok(contract(t, rules=UNIQUE))
    assert ok(t.dispatch("dataset.doctor")).warnings == ()
    what = put(table_locks(t))
    e = error(write(t, "sales.orders", with_ids(5)))
    assert (e.code, e.category) == ("TABLE_LOCK_FAILED", ErrorCategory.RESOURCE)
    assert e.message.startswith("the locks of sales.orders could not be taken (")
    assert "toft.locks/orders" in e.hint and "toft storage show work/sales" in e.hint
    assert "toft dataset doctor" in e.hint
    assert str(lake_folder(t)) not in e.message + e.hint
    for repair in (False, True):  # it is no file of toft's: never repaired
        (w,) = ok(t.dispatch("dataset.doctor", repair=repair)).warnings
        assert (w.code, f"'work/sales/{what}'" in w.message) == ("LOCKS_BLOCKED", True)
        assert "delete it" in w.hint and "toft storage show work/sales" in w.hint
    locks_folder = lake_folder(t) / "toft.locks"  # what the hints say to do
    if locks_folder.is_dir():
        for one in locks_folder.rglob("*"):
            if one.is_file():
                one.chmod(stat.S_IREAD | stat.S_IWRITE)
        shutil.rmtree(locks_folder)
    else:
        locks_folder.unlink()
    assert ok(write(t, "sales.orders", with_ids(5))).report["version"] == 1
    assert ok(t.dispatch("dataset.doctor")).warnings == ()


def test_the_doctor_counts_the_tables_whose_locks_are_blocked(t):
    for name in ("a", "b", "c"):
        ok(write(t, f"sales.{name}", with_ids(1)))
        (table_locks(t, name) / "change.lock").mkdir()
    (lake_folder(t) / "toft.locks" / ".DS_Store").write_bytes(b"")
    (w,) = ok(t.dispatch("dataset.doctor")).warnings
    assert "'work/sales/toft.locks/a/change.lock' and 2 more" in w.message


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_link_where_the_locks_go_makes_nothing_outside_the_lake(t, tmp_path, kind):
    outside = tmp_path / "outside"
    outside.mkdir()
    folder_link(lake_folder(t) / "toft.locks" / "other", outside, kind)
    e = error(write(t, "sales.other", with_ids(5)))
    assert e.code == "PATH_OUTSIDE_SCOPE" and list(outside.iterdir()) == []
    (w,) = ok(t.dispatch("dataset.doctor")).warnings
    assert w.code == "LOCKS_BLOCKED" and "'work/sales/toft.locks/other'" in w.message
