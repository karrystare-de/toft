"""A table's locks between real processes (`test_table_locks.py` tests the rules in one):
two checked writes or merges at once, a writer killed while it holds them, and a contract, a
drop or a restore while another process writes. Every process a test starts ends with it.

Its tests take 25 to 65 s in all, by how busy the machine is. A run that says minutes more
(`--durations=0` tells) spent them deleting the folders of older runs, which pytest does as a
session ends, and counts."""

from __future__ import annotations

import contextlib
import queue
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pyarrow as pa
import pytest

from toft_dataset import locking

from .conftest import (
    UNIQUE,
    contract,
    contract_rules,
    error,
    lake_folder,
    ok,
    read,
    shown,
    table_locks,
    write,
)

WAIT_S = 60  # for a process's next word: far more than any takes, and a hang ends the test
TABLE = "sales.ids"

# another toft process: opens tenant t, then for each line it reads writes the line's id to
# the table and prints what came of it. Told where to stop ("found": the table is looked at,
# nothing is held; "reading": the contract is read, the rows are not; "testing": they are, and
# the write lock is held, nothing committed; "merging": deltalake has the first of a merge's
# rows and wants the next), it prints "waiting" there and goes on at the next line. A line
# `merge ID` is merged by `id`
WRITER = """
import sys
import deltalake
import pyarrow as pa
import toft_dataset
from toft.core import catalog
from toft.testing import inline_session
from toft_dataset import locking
from toft_dataset.types.duckdb import engine

catalog.SYNCHRONOUS = "OFF"  # as in the test process (the root conftest.py)

def say(word):
    print(word, flush=True)

def wait():
    say("waiting")
    sys.stdin.readline()

def stop(module, name):
    real = getattr(module, name)
    def waits(*args, **kwargs):
        wait()
        return real(*args, **kwargs)
    setattr(module, name, waits)

def batches(rows):
    if sys.argv[1] == "reading":
        wait()
    yield from rows.to_batches()

def slowly(rows):
    for batch in rows:
        yield batch
        wait()

if sys.argv[1] == "merging":
    real_merge = deltalake.DeltaTable.merge
    def merge(self, source, *args, **kwargs):
        source = pa.RecordBatchReader.from_batches(source.schema, slowly(source))
        return real_merge(self, source, *args, **kwargs)
    deltalake.DeltaTable.merge = merge
if sys.argv[1] == "found":
    stop(locking, "writing")
if sys.argv[1] == "testing":
    stop(engine, "contract")
with inline_session(modules=(toft_dataset.MODULE,)) as s:
    say("ready")
    for line in iter(sys.stdin.readline, ""):
        *merge, one = line.split()
        how = {"mode": "merge", "keys": ["id"]} if merge else {}
        rows = pa.table({"id": pa.array([int(one)], pa.int64())})
        reader = pa.RecordBatchReader.from_batches(rows.schema, batches(rows))
        res = s.dispatch("dataset.write", reader, table="sales.ids", **how)
        say(res.errors[0].code if res.errors else f"version {res.report['version']}")
"""


class Writer:
    """A process that runs WRITER: `tell` it a line, `said` is its next word."""

    def __init__(self, stop_at: str) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-c", WRITER, stop_at],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            encoding="utf-8",
        )
        self._words: queue.Queue[str] = queue.Queue()
        self._reader = threading.Thread(target=self._read)
        self._reader.start()

    def _read(self) -> None:
        for line in self.proc.stdout:
            self._words.put(line.strip())
        self._words.put("(ended)")

    def said(self) -> str:
        return self._words.get(timeout=WAIT_S)

    def tell(self, line: str = "") -> None:
        self.proc.stdin.write(f"{line}\n")
        self.proc.stdin.flush()

    def kill(self) -> None:
        """End the process, wherever it is; again does nothing."""
        self.proc.kill()
        self.proc.wait(timeout=WAIT_S)
        self._reader.join(timeout=WAIT_S)
        for pipe in (self.proc.stdin, self.proc.stdout):
            with contextlib.suppress(OSError):  # what it never read stays unread
                pipe.close()


@contextmanager
def writers(count: int = 1, *, stop_at: str = "-") -> Iterator[list[Writer]]:
    """`count` writer processes, each ready to write; ended with the block, on every path."""
    started: list[Writer] = []
    try:
        for _ in range(count):
            started.append(Writer(stop_at))
        assert [w.said() for w in started] == ["ready"] * count
        yield started
    finally:
        for writer in started:
            writer.kill()


@pytest.fixture
def ids(s: Any) -> Any:
    """`s` with sales.ids (id 0), whose contract says no id comes twice."""
    ok(write(s, TABLE, rows(0)))
    ok(contract(s, TABLE, rules=UNIQUE))
    return s


def rows(*values: int) -> pa.Table:
    return pa.table({"id": pa.array(values, pa.int64())})


def merge(s: Any, *values: int) -> Any:
    return write(s, TABLE, rows(*values), mode="merge", keys=["id"])


def held(s: Any) -> list[int]:
    """The ids the table holds, in order."""
    return sorted(ok(read(s, TABLE)).value.column("id").to_pylist())


def test_two_processes_that_write_the_same_id_never_both_pass(ids):
    """Without the write lock both would test before either commits. Which of the two is
    refused is theirs to settle: one always is."""
    rounds = range(1, 4)
    with writers(2) as (one, other):
        for value in rounds:
            one.tell(str(value))
            other.tell(str(value))
            assert sorted([one.said(), other.said()]) == ["CONTRACT_FAILED", f"version {value}"]
    assert held(ids) == [0, *rounds]
    assert not [*table_locks(ids, "ids").glob("*.lock")]  # none is left


def test_a_writer_killed_while_it_writes_leaves_the_table_free(ids, monkeypatch):
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 0.2)
    monkeypatch.setattr(locking, "CHANGE_WAIT_S", 0.2)
    with writers(stop_at="testing") as (other,):
        other.tell("1")
        assert other.said() == "waiting"
        assert error(write(ids, TABLE, rows(1))).code == "TABLE_BUSY"  # the write lock
        assert error(contract(ids, TABLE, clear=True)).code == "TABLE_BUSY"  # its use
        other.kill()
        monkeypatch.setattr(locking, "WRITE_WAIT_S", 60.0)
        monkeypatch.setattr(locking, "CHANGE_WAIT_S", 60.0)
        assert ok(write(ids, TABLE, rows(1))).report["version"] == 1  # it wrote nothing
        ok(contract(ids, TABLE, clear=True))
    assert held(ids) == [0, 1]
    assert not [*table_locks(ids, "ids").glob("*.lock")]  # none is left


def test_two_processes_that_merge_the_same_new_id_add_it_once(ids):
    """With no contract to keep them apart: without the write lock, or with a merge that
    commits after another's, both would find no row to update."""
    ok(contract(ids, TABLE, clear=True))
    rounds = range(1, 5)
    with writers(2) as (one, other):
        for value in rounds:
            one.tell(f"merge {value}")
            other.tell(f"merge {value}")
            said = [f"version {2 * value - 1}", f"version {2 * value}"]
            assert sorted([one.said(), other.said()], key=lambda s: int(s.split()[1])) == said
    assert held(ids) == [0, *rounds]
    assert not [*table_locks(ids, "ids").glob("*.lock")]


def test_a_process_killed_in_the_middle_of_a_merge_leaves_the_table_as_it_was(ids, monkeypatch):
    monkeypatch.setattr(locking, "WRITE_WAIT_S", 0.2)
    ok(contract(ids, TABLE, clear=True))
    with writers(stop_at="merging") as (other,):
        other.tell("merge 1")
        assert other.said() == "waiting"
        assert error(merge(ids, 1)).code == "TABLE_BUSY"
        ok(write(ids, TABLE, rows(1)))  # an append with no contract waits for no merge
        other.kill()
        monkeypatch.setattr(locking, "WRITE_WAIT_S", 60.0)
        assert held(ids) == [0, 1]
        assert ok(merge(ids, 1, 2)).report["version"] == 2
    assert held(ids) == [0, 1, 2]


def test_a_merge_finds_the_row_another_process_adds_while_it_runs(ids):
    ok(contract(ids, TABLE, clear=True))
    with writers(stop_at="merging") as (other,):
        other.tell("merge 1")
        assert other.said() == "waiting"
        ok(write(ids, TABLE, rows(1)))
        other.tell()
        assert other.said() == "waiting"  # it begins again
        other.tell()
        assert other.said() == "version 2"
    assert held(ids) == [0, 1]


@pytest.mark.parametrize("checked", [True, False], ids=["checked", "no contract"])
def test_nothing_changes_a_table_or_its_contract_while_a_process_writes_it(
    ids, monkeypatch, checked
):
    """Not even while it still waits for its first row, however long that takes."""
    monkeypatch.setattr(locking, "CHANGE_WAIT_S", 0.2)
    ok(write(ids, "sales.other", rows(0)))
    if not checked:
        ok(contract(ids, TABLE, clear=True))
    with writers(stop_at="reading") as (other,):
        other.tell("1")
        assert other.said() == "waiting"
        for refused in (
            contract(ids, TABLE, rules=[{"type": "row_count", "max": 1}]),
            contract(ids, TABLE, clear=True),
            ids.dispatch("dataset.drop", table=TABLE),
        ):
            assert error(refused).code == "TABLE_BUSY"
        ok(ids.dispatch("dataset.drop", table="sales.other"))  # another table is free
        other.tell()
        assert other.said() == "version 1"
        ok(contract(ids, TABLE, rules=[{"type": "row_count", "max": 2}]))
        other.tell("2")
        assert other.said() == "waiting"
        other.tell()
        assert other.said() == "CONTRACT_FAILED"  # under the one it found
    assert held(ids) == [0, 1]


def test_a_table_dropped_as_a_process_begins_its_write_is_never_made_again(ids):
    with writers(stop_at="found") as (other,):
        other.tell("1")
        assert other.said() == "waiting"
        tid = ok(ids.dispatch("dataset.drop", table=TABLE)).report["trash_id"]
        other.tell()
        assert other.said() == "TABLE_GONE"
        assert not (lake_folder(ids) / "ids").exists()
        ok(ids.dispatch("dataset.restore", trash_id=tid))
        assert (held(ids), shown(ids, TABLE)["version"]) == ([0], 0)


def test_a_table_dropped_and_restored_as_a_write_begins_keeps_its_contract(ids):
    with writers(stop_at="found") as (other,):
        for value, said in (("1", "version 1"), ("1", "CONTRACT_FAILED")):
            other.tell(value)
            assert other.said() == "waiting"
            tid = ok(ids.dispatch("dataset.drop", table=TABLE)).report["trash_id"]
            ok(ids.dispatch("dataset.restore", trash_id=tid))
            other.tell()
            assert other.said() == said
    assert held(ids) == [0, 1] and len(contract_rules(ids, TABLE)) == 1
