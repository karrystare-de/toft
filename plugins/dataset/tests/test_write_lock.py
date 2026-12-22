"""A checked write against another process: the table's `_toft_write.lock` between two real
processes, one of them killed while it holds the lock, and a drop or a restore made while the
other process writes. Every process a test starts ends with it."""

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

from toft_dataset import manage
from toft_dataset.types.delta import tables as delta_tables

from .conftest import (
    LOCK,
    UNIQUE,
    contract,
    contract_rules,
    error,
    lake_folder,
    ok,
    read,
    shown,
    write,
)

WAIT_S = 120  # for a process's next word: far more than any takes
TABLE = "sales.ids"

# another toft process: opens tenant t, then for each line it reads writes the line's id to
# the table and prints what came of it. Told where to stop ("staged": its rows are read, the
# lock not taken; "locked": the lock is held, nothing committed), it prints "waiting" there
# and goes on at the next line
WRITER = """
import sys
import pyarrow as pa
import toft_dataset
from toft.testing import inline_session
from toft_dataset.types.delta import tables
from toft_dataset.types.duckdb import engine

def say(word):
    print(word, flush=True)

def stop(module, name):
    real = getattr(module, name)
    def waits(*args, **kwargs):
        say("waiting")
        sys.stdin.readline()
        return real(*args, **kwargs)
    setattr(module, name, waits)

if sys.argv[1] == "staged":
    stop(tables, "write_lock")
if sys.argv[1] == "locked":
    stop(engine, "contract")
with inline_session(modules=(toft_dataset.MODULE,)) as s:
    say("ready")
    for line in iter(sys.stdin.readline, ""):
        rows = pa.table({"id": pa.array([int(line)], pa.int64())})
        res = s.dispatch("dataset.write", rows, table="sales.ids")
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


def held(s: Any) -> list[int]:
    """The ids the table holds, in order."""
    return sorted(ok(read(s, TABLE)).value.column("id").to_pylist())


def test_two_processes_that_write_the_same_id_never_both_pass(ids):
    """Without the lock both would check before either commits. Which of the two is refused
    is theirs to settle: one always is."""
    rounds = range(1, 7)
    with writers(2) as (one, other):
        for value in rounds:
            one.tell(str(value))
            other.tell(str(value))
            assert sorted([one.said(), other.said()]) == ["CONTRACT_FAILED", f"version {value}"]
    assert held(ids) == [0, *rounds]
    assert not (lake_folder(ids) / "ids" / LOCK).exists()


def test_a_writer_killed_while_it_holds_the_lock_leaves_the_table_free(ids, monkeypatch):
    monkeypatch.setattr(delta_tables, "LOCK_WAIT_S", 0.2)
    with writers(stop_at="locked") as (other,):
        other.tell("1")
        assert other.said() == "waiting"
        assert error(write(ids, TABLE, rows(1))).code == "TABLE_BUSY"  # it holds the lock
        other.kill()
        monkeypatch.setattr(delta_tables, "LOCK_WAIT_S", 60.0)
        assert ok(write(ids, TABLE, rows(1))).report["version"] == 1  # it wrote nothing
    assert held(ids) == [0, 1]
    assert not (lake_folder(ids) / "ids" / LOCK).exists()  # its file went with this lock


def test_no_drop_or_restore_changes_a_table_under_a_checked_write(ids, monkeypatch):
    monkeypatch.setattr(manage, "DROP_LOCK_WAIT_S", 0.2)
    ok(write(ids, "sales.other", rows(0)))
    with writers(stop_at="locked") as (other,):
        other.tell("1")
        assert other.said() == "waiting"
        assert error(ids.dispatch("dataset.drop", table=TABLE)).code == "TABLE_BUSY"
        ok(ids.dispatch("dataset.drop", table="sales.other"))  # another table is free
        other.tell()
        assert other.said() == "version 1"
    tid = ok(ids.dispatch("dataset.drop", table=TABLE)).report["trash_id"]
    ok(ids.dispatch("dataset.restore", trash_id=tid))
    assert held(ids) == [0, 1] and len(contract_rules(ids, TABLE)) == 1


def test_a_table_dropped_before_the_lock_is_table_gone_and_no_new_one_is_made(ids):
    with writers(stop_at="staged") as (other,):
        other.tell("1")
        assert other.said() == "waiting"
        tid = ok(ids.dispatch("dataset.drop", table=TABLE)).report["trash_id"]
        other.tell()
        assert other.said() == "TABLE_GONE"
        assert not (lake_folder(ids) / "ids").exists()
        ok(ids.dispatch("dataset.restore", trash_id=tid))
        assert (held(ids), shown(ids, TABLE)["version"]) == ([0], 0)


def test_a_table_dropped_and_restored_meanwhile_is_written_under_its_contract(ids):
    with writers(stop_at="staged") as (other,):
        for value, said in (("1", "version 1"), ("1", "CONTRACT_FAILED")):
            other.tell(value)
            assert other.said() == "waiting"
            tid = ok(ids.dispatch("dataset.drop", table=TABLE)).report["trash_id"]
            ok(ids.dispatch("dataset.restore", trash_id=tid))
            other.tell()
            assert other.said() == said
    assert held(ids) == [0, 1]
