"""A job that writes to a lake and is stopped as its rows are committed: run history, who stopped
it and who waited for it say what is in the table. Its rows are there, and the same append again
would add them a second time.

deltalake answers no stop until its commit is done. The worker here is toft's own, with a deltalake
that waits, its commit done, until the job was told to stop."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult
from toft.core import interrupts
from toft.dispatch.jobs import ask_to_stop
from toft.runtimes.process import Worker
from toft.sessions.catalog import JobRecord
from toft.testing import add_profile, ctrl_c, ctrl_c_at, ok

from .executor_helpers import WAIT_S
from .kernels import Kernel, session
from .test_collected_files import NOTHING, jobs, left_in_temp, until

_WORKER = """
import pathlib, runpy, sys, time
import deltalake
real = deltalake.write_deltalake
def write(*args, **kwargs):
    pathlib.Path("writes").touch()
{before}
    done = real(*args, **kwargs)
    pathlib.Path("committed").touch()
{after}
    return done
def until_told():
    late = time.monotonic() + 60
    while not pathlib.Path("stop").exists() and time.monotonic() < late:
        time.sleep(0.02)
    for _ in range(50):  # the press comes in one of these
        time.sleep(0.02)
deltalake.write_deltalake = write
sys.argv[1:] = []
runpy.run_module("toft.worker", run_name="__main__")
"""
COMMITTED = _WORKER.format(before="", after="    until_told()")
BEFORE = _WORKER.format(before="    until_told()", after="")
# it never hears that it is told to stop, as code in C may not, and is ended with its commit done
DEAF = _WORKER.format(
    before="", after="    import signal\n    signal.signal(2, 1)\n    time.sleep(60)"
)
CRASHES = _WORKER.format(before="", after="    import os; os._exit(3)")
LOAD: dict[str, Any] = {
    "profile": "shop",
    "sql": "SELECT id FROM t",
    "to": "sales.orders",
    "mode": "append",
}


@pytest.fixture
def shop(create: Callable[..., Path], tmp_path: Path) -> Path:
    """Tenant acme with the lake `sales` and a database of three rows."""
    create("acme")
    db = tmp_path / "shop.db"
    con = sqlite3.connect(db)
    with con:
        con.execute("CREATE TABLE t (id INTEGER)")
        con.executemany("INSERT INTO t VALUES (?)", [(1,), (2,), (3,)])
    con.close()
    with session() as s:
        ok(s.dispatch("storage.create", scope="sales", kind="lake"))
        add_profile(s, "shop", "sqlite", settings={"path": str(db)})
    return db


def rows(s: Any, table: str = "sales.orders") -> int:
    if not ok(s.dispatch("dataset.tables")).report["tables"]:
        return 0
    return ok(s.dispatch("dataset.fetch_all", sql=f"SELECT * FROM {table}")).value.num_rows


def at(said: str) -> JobRecord:
    """The running job, once its worker `said` so with a file in its temp scope."""
    there = [job for job in jobs() if (Path(job.temp_folder) / said).exists()]
    return there[0] if there else None


def cancelled_from_elsewhere(
    worker: str, said: str
) -> tuple[ExecutionResult, ExecutionResult, dict[str, Any]]:
    """What a load says that another session cancels once its worker `said` so, what the cancel
    says, and the load's run."""
    box: list[ExecutionResult] = []
    with session(worker=worker) as s, session() as other:
        call = threading.Thread(target=lambda: box.append(s.dispatch("db.fetch_all", **LOAD)))
        call.start()
        job = until(lambda: at(said), "the job never got there")
        cancel = other.dispatch("runs.cancel", run_id=job.run_id)
        call.join(WAIT_S)
        run = dict(ok(other.dispatch("runs.show", run_id=job.run_id)).report)
    return box[0], cancel, run


def test_a_load_cancelled_once_its_rows_are_committed_ended_well(shop):
    load, cancel, run = cancelled_from_elsewhere(COMMITTED, "committed")
    assert load.status.value == "success" and load.report["written"]["rows"] == 3
    assert run["status"] == "success"
    said = ok(cancel)
    assert (said.report["status"], said.report["stopped"]) == ("success", False)
    (late,) = said.warnings
    assert late.code == "CANCEL_TOO_LATE" and "version 0 of sales.orders" in late.message
    with session() as s:
        assert rows(s) == 3
        shown = ok(s.dispatch("dataset.show", table="sales.orders")).report
        assert shown["table_id"]  # it is registered as any other new table
    assert left_in_temp() == NOTHING


def test_a_load_cancelled_before_its_commit_wrote_nothing_and_says_so(shop):
    load, cancel, run = cancelled_from_elsewhere(BEFORE, "writes")
    assert [e.code for e in load.errors] == ["JOB_CANCELLED"]
    assert run["status"] == "cancelled"
    said = ok(cancel)
    assert (said.report["status"], said.report["stopped"], said.warnings) == ("cancelled", True, ())
    with session() as s:
        assert rows(s) == 0


def test_a_load_whose_kernel_is_gone_ends_well_too_when_the_cancel_came_after_its_commit(
    shop, process_watch
):
    kernel = Kernel(process_watch, "db.fetch_all", worker=COMMITTED, **LOAD)
    job = until(lambda: at("committed"), "the job never got there")
    process_watch(job.pid)
    kernel.kill()
    with session() as s:
        said = ok(s.dispatch("runs.cancel", run_id=job.run_id))
        assert [w.code for w in said.warnings] == ["CANCEL_TOO_LATE"]
        assert ok(s.dispatch("runs.show", run_id=job.run_id)).report["status"] == "success"
        assert rows(s) == 3


def test_ctrl_c_once_the_rows_are_committed_leaves_the_run_as_it_ended(shop, capfd):
    with session(worker=COMMITTED) as s:
        with ctrl_c(lambda: at("committed")):
            s.dispatch("db.fetch_all", **LOAD)
        (run, *_) = ok(s.dispatch("runs.list", operation="db.fetch_all")).report["runs"]
        assert run["status"] == "success"
        assert rows(s) == 3
    assert "version 0 of sales.orders" in capfd.readouterr().err


def test_ctrl_c_long_after_the_job_s_answer_says_what_is_in_the_table(shop, capfd, monkeypatch):
    """The rest of a call takes long when what it reads back is big: nobody is held for that."""
    came, run = [], Worker.run
    monkeypatch.setattr(Worker, "run", lambda *given: (run(*given), came.append(True))[0])
    monkeypatch.setattr(interrupts, "CLEAN_UP_S", 0.0)
    with session() as s:
        with ctrl_c_at(lambda: bool(came) and came.pop()) as got:
            s.dispatch("db.fetch_all", **LOAD)
        assert got.stopped
        (run, *_) = ok(s.dispatch("runs.list", operation="db.fetch_all")).report["runs"]
        shown = ok(s.dispatch("runs.show", run_id=run["run_id"])).report
        assert shown["status"] == "cancelled" and rows(s) == 3
        (left,) = shown["result"]["warnings"]
        assert left["code"] == "COMMITTED_BEFORE_STOP"
        assert "version 0 of sales.orders" in left["message"]
    assert left["message"] in capfd.readouterr().err


def test_a_load_that_must_be_ended_says_that_its_rows_may_be_in_the_table(shop):
    load, cancel, run = cancelled_from_elsewhere(DEAF, "committed")
    assert [e.code for e in load.errors] == ["JOB_CANCELLED"] and run["status"] == "cancelled"
    (may,) = ok(cancel).warnings
    assert may.code == "MAY_BE_COMMITTED"
    assert "sales.orders" in may.message and "toft dataset history sales.orders" in may.hint
    assert [w["code"] for w in run["result"]["warnings"]] == ["MAY_BE_COMMITTED"]
    with session() as s:
        assert rows(s) == 3


def test_a_worker_that_dies_with_its_rows_committed_leaves_word_of_them(shop, process_watch):
    """Whether main is there to tell of it, or a session that finds the job later."""
    with session(worker=CRASHES) as s:
        lost = s.dispatch("db.fetch_all", **LOAD)
        assert [e.code for e in lost.errors] == ["RUNTIME_CRASHED"]
        assert [w.code for w in lost.warnings] == ["MAY_BE_COMMITTED"]
    kernel = Kernel(process_watch, "db.fetch_all", worker=COMMITTED, **LOAD)
    job = until(lambda: at("committed"), "the job never got there")
    worker = process_watch(job.pid)
    kernel.kill()
    worker.end()
    with session() as s:
        run = ok(s.dispatch("runs.show", run_id=job.run_id)).report
        assert run["status"] == "failed"
        (may,) = run["result"]["warnings"]
        assert may["code"] == "MAY_BE_COMMITTED"
        assert may["message"] in ok(s.dispatch("runs.log", run_id=job.run_id)).report["log"]
        assert rows(s) == 6


def test_a_stopped_job_whose_canceller_alone_is_gone_is_a_cancelled_run(shop):
    """Its kernel takes the job's end, and nobody else tells history of it."""
    box: list[ExecutionResult] = []
    with session(worker=BEFORE) as s:
        call = threading.Thread(target=lambda: box.append(s.dispatch("db.fetch_all", **LOAD)))
        call.start()
        job = until(lambda: at("writes"), "the job never got there")
        assert ask_to_stop(job.temp_folder)
        call.join(WAIT_S)
        assert [e.code for e in box[0].errors] == ["JOB_CANCELLED"]
        run = ok(s.dispatch("runs.show", run_id=job.run_id)).report
        assert run["status"] == "cancelled" and run["result"]["report"]["runtime"] == "default"
        assert "told to stop" in ok(s.dispatch("runs.log", run_id=job.run_id)).report["log"]


def test_a_job_that_its_canceller_ended_is_cancelled_though_nobody_told_so_yet(shop, process_watch):
    """Its worker gave no answer, as one that crashed: that it was told to stop is why."""
    box: list[ExecutionResult] = []
    with session(worker=DEAF) as s:
        call = threading.Thread(target=lambda: box.append(s.dispatch("db.fetch_all", **LOAD)))
        call.start()
        job = until(lambda: at("committed"), "the job never got there")
        assert ask_to_stop(job.temp_folder)
        process_watch(job.pid).end()
        call.join(WAIT_S)
        assert [e.code for e in box[0].errors] == ["JOB_CANCELLED"]
        assert [w.code for w in box[0].warnings] == ["MAY_BE_COMMITTED"]
        run = ok(s.dispatch("runs.show", run_id=job.run_id)).report
        assert run["status"] == "cancelled"


def test_a_stopped_job_whose_canceller_and_kernel_are_gone_is_told_as_cancelled(
    shop, process_watch
):
    """Its own answer says that it stopped."""
    kernel = Kernel(process_watch, "db.fetch_all", worker=BEFORE, **LOAD)
    job = until(lambda: at("writes"), "the job never got there")
    worker = process_watch(job.pid)
    kernel.kill()
    assert ask_to_stop(job.temp_folder)
    assert worker.gone_within(WAIT_S)
    with session() as s:
        run = ok(s.dispatch("runs.show", run_id=job.run_id)).report
        assert run["status"] == "cancelled" and "warnings" not in run["result"]
        assert rows(s) == 0
    assert left_in_temp() == NOTHING
