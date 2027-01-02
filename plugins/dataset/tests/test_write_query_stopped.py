"""`dataset.write_query` ended half way: by Ctrl-C at any moment, and by a process that is killed.
The table is at its old version then, or the call says that it is not, and nothing half done is
left."""

from __future__ import annotations

import itertools
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.dispatch import ended_run
from toft.testing import ctrl_c, ctrl_c_at

from .conftest import error, lake_folder, lake_table_artifacts, ok, orders, read, shown, write
from .test_stopping import FOREVER, as_deltalake_commits, at_work, in_a_query

EMPTY = "NULL::DECIMAL(18, 2) AS amt, NULL::TIMESTAMPTZ AS ts, 'n' AS note"
ROWS = f"SELECT range AS id, {EMPTY} FROM range(30000)"


def into(s: Any, table: str, mode: str, sql: str = ROWS) -> Any:
    return s.dispatch("dataset.write_query", sql=sql, table=table, mode=mode)


def files(s: Any, table: str) -> set[str]:
    folder = lake_folder(s) / table
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def temps() -> list[Path]:
    """What is left of a query's own files. A folder that a press leaves empty, as storage makes
    it, goes with the session."""
    held = (p for folder in toft_home().glob("tenants/*/temp") for p in folder.rglob("*"))
    return [p for p in held if p.is_file() and p.suffix != ".lock"]  # the session's own


def count(s: Any, table: str) -> int:
    return ok(read(s, table)).value.num_rows


def last_run(s: Any) -> tuple[str, str]:
    (run, *_) = ok(s.dispatch("runs.list", operation="dataset.write_query", limit=1)).report["runs"]
    return run["run_id"], run["status"]


@pytest.mark.parametrize("mode", ["replace", "append"])
def test_ctrl_c_as_the_query_works_leaves_the_table(t, mode):
    before = files(t, "orders")
    with ctrl_c(in_a_query) as stopped:
        into(t, "sales.orders", mode, f"SELECT n AS id, {EMPTY} FROM ({FOREVER})")
    assert stopped.after < 15 and not at_work()  # seconds, on a loaded machine
    assert last_run(t)[1] == "cancelled"
    assert files(t, "orders") == before and temps() == []


@pytest.mark.parametrize(("table", "mode"), [("orders", "replace"), ("fresh", "new")])
def test_ctrl_c_at_any_moment_leaves_the_old_version_or_says_the_new_one(t, table, mode):
    """At some of the moments that a call has, evenly from its first to its last."""
    name, there = f"sales.{table}", mode == "replace"
    steps = itertools.count()
    with ctrl_c_at(lambda: next(steps) < 0):  # never: it counts them
        ok(into(t, "sales.counted", "new"))
    last = next(steps)
    ended = set()
    for moment in range(0, last, last // 24):
        at, before = shown(t, name)["version"] if there else -1, files(t, table)
        earlier, nth, done, held = last_run(t), itertools.count(), None, temps()
        with ctrl_c_at(lambda nth=nth, moment=moment: next(nth) == moment) as got:
            done = into(t, name, mode)
        run, where = last_run(t), (moment, got.pressed)
        assert temps() == held, where  # what the tables dropped here left in the trash
        if run == earlier or run[1] == "cancelled":
            assert got.stopped, where
            assert files(t, table) == before, where
            assert (shown(t, name)["version"] if there else -1) == at, where
            ended.add("old")
            continue
        assert run[1] == "success", where  # it came too late: the run and the table have it all
        assert done is None or ok(done).run_id == run[0], where
        assert (shown(t, name)["version"], count(t, name)) == (at + 1, 30_000), where
        ended.add("new")
        if not there:
            ok(t.dispatch("dataset.drop", table=name))
    assert ended == {"old", "new"}


@pytest.mark.parametrize(("table", "mode"), [("orders", "replace"), ("fresh", "new")])
def test_one_that_comes_after_the_commit_says_which_version_stands(t, monkeypatch, table, mode):
    with monkeypatch.context() as patch:
        as_deltalake_commits(patch, KeyboardInterrupt, done=True)
        with pytest.raises(KeyboardInterrupt) as stop:
            into(t, f"sales.{table}", mode)
    version = 1 if mode == "replace" else 0
    assert (shown(t, f"sales.{table}")["version"], count(t, f"sales.{table}")) == (version, 30_000)
    done = ended_run(stop.value, "dataset.write_query")
    assert ok(done).report["version"] == version and last_run(t) == (done.run_id, "success")


# -- a process that is killed ------------------------------------------------------------------

# another toft process on the same home: it writes a query's rows to `sales.TABLE`, and prints
# "here" and waits for good at the moment it is told
PROCESS = """
import sys, time
import deltalake
import toft_dataset
from toft.core import catalog
from toft.testing import inline_session
from toft_dataset.types.duckdb import engine

catalog.SYNCHRONOUS = "OFF"  # as in the test process (the root conftest.py)
table, mode, sql, moment = sys.argv[1:]

def waits():
    print("here", flush=True)
    time.sleep(600)

real_batches, real_write = engine.Query.batches, deltalake.write_deltalake

def batches(self):
    for n, batch in enumerate(real_batches(self)):
        if (moment, n) in (("making the first rows", 0), ("half of the rows in", 2)):
            waits()
        yield batch

def write(target, data, *args, **kwargs):
    done = real_write(target, data, *args, **kwargs)
    if moment == "the version made" and "probe-" not in str(target):
        waits()
    return done

engine.Query.batches, deltalake.write_deltalake = batches, write
if __name__ == "__main__":
    with inline_session(modules=(toft_dataset.MODULE,)) as s:
        s.dispatch("dataset.write_query", sql=sql, table=table, mode=mode)
"""


@contextmanager
def killed_at(tmp_path: Path, moment: str, table: str, mode: str) -> Iterator[None]:
    """A process that writes ROWS and is killed at `moment`; the block runs after it."""
    script = tmp_path / "write_a_query.py"
    script.write_text(PROCESS, encoding="utf-8")
    command = [sys.executable, "-P", str(script), table, mode, ROWS, moment]
    with subprocess.Popen(command, stdout=subprocess.PIPE, encoding="utf-8") as process:
        try:
            assert process.stdout is not None
            assert process.stdout.readline().strip() == "here"  # "" when it ended
        finally:
            process.kill()
            process.wait(60)
    yield


@pytest.mark.parametrize("moment", ["making the first rows", "half of the rows in"])
def test_a_process_that_is_killed_leaves_the_table_as_it_was(t, tmp_path, moment):
    with killed_at(tmp_path, moment, "sales.orders", "replace"):
        assert shown(t)["version"] == 0
        assert ok(read(t, "sales.orders")).value.sort_by("id") == orders(2)
        ok(into(t, "sales.orders", "replace"))  # nothing of it is in the way
        assert (shown(t)["version"], count(t, "sales.orders")) == (1, 30_000)


def test_a_new_table_of_a_process_that_is_killed_is_none(t, tmp_path):
    with killed_at(tmp_path, "half of the rows in", "sales.fresh", "new"):
        assert error(read(t, "sales.fresh")).code == "TABLE_NOT_FOUND"
        assert lake_table_artifacts(t) == ["sales.orders"]
        ok(into(t, "sales.fresh", "new"))
        assert (shown(t, "sales.fresh")["version"], count(t, "sales.fresh")) == (0, 30_000)


def test_what_a_process_committed_before_it_was_killed_is_whole(t, tmp_path):
    with killed_at(tmp_path, "the version made", "sales.orders", "replace"):
        assert (shown(t)["version"], count(t, "sales.orders")) == (1, 30_000)
        assert ok(read(t, "sales.orders@0")).value.sort_by("id") == orders(2)
        ok(write(t, "sales.orders", orders(1)))
