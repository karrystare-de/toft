"""Run history is opened once for a call and all it calls, and what holds meanwhile: its start is
there for every process at once, nothing is locked, and a call that is killed, stopped or left
running leaves the history as it should be."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core import catalog
from toft.core.catalog import Catalog, close_kept
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.dispatch import RunStart
from toft.runs.catalog import RunCatalog, RunHistory, RunsConfig
from toft.testing import ctrl_c_at

from .conftest import ok, rows, runs, show

WAIT_S = 60.0

# another process: it makes one call in acme, which says when it runs (`up`) and ends on `go`
WAITS = """
import sys, time
from pathlib import Path

from toft import modules
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome
from toft.session import Session

up, go = Path(sys.argv[1]), Path(sys.argv[2])


class Waits(Handler):
    name, module, safety_tier, params_cls = "waits.here", "waits", "S0", Params

    def on_handle(self, request):
        up.touch()
        while not go.exists():
            time.sleep(0.01)
        return Outcome()


specs = (*modules.MANAGING, ModuleSpec("waits", ModuleConfig, (Waits,)))
with Session("acme", specs=specs) as s:
    result = s.dispatch("waits.here")
    assert result.ok and not result.warnings, result
"""


@pytest.fixture
def opened(monkeypatch) -> list[Path]:
    """Every opening of a runs catalog, by its path."""
    found: list[Path] = []
    connect = Catalog._connect

    def counted(self: Catalog) -> Any:
        if isinstance(self, RunCatalog):
            found.append(self.path)
        return connect(self)

    monkeypatch.setattr(Catalog, "_connect", counted)
    return found


@pytest.fixture
def elsewhere(home, tmp_path) -> Iterator[tuple[subprocess.Popen[str], Callable[[], None]]]:
    """A process whose call runs, and what lets it end and waits for that."""
    up, go = tmp_path / "up", tmp_path / "go"
    proc = subprocess.Popen(
        [sys.executable, "-c", WAITS, str(up), str(go)],
        env={**os.environ, "TOFT_HOME": str(home)},
        stderr=subprocess.PIPE,
        text=True,
    )

    def let_end() -> None:
        go.touch()
        _, errors = proc.communicate(timeout=WAIT_S)
        assert proc.returncode == 0, errors

    try:
        until = time.monotonic() + WAIT_S
        while not up.exists():
            assert proc.poll() is None, proc.communicate()[1]
            assert time.monotonic() < until, "the other process made no call"
            time.sleep(0.01)
        yield proc, let_end
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if proc.stderr is not None:
            proc.stderr.close()


def held(home: Path) -> bool:
    """Whether anyone has acme's history open: SQLite takes its -wal file away with the last."""
    return (home / "tenants/acme/catalogs/runs.sqlite-wal").exists()


def the_run(s, operation: str) -> dict[str, Any]:
    (run,) = [r for r in runs(s) if r["operation"] == operation]
    return run


# -- once ---------------------------------------------------------------------------------------


def test_a_call_opens_the_history_once_however_many_calls_it_makes(s, home, opened):
    ok(s.dispatch("probe.ok"))  # the first one makes the history
    for operation, made in (("probe.ok", 1), ("probe.parent", 4)):
        opened.clear()
        before = len(rows(home))
        ok(s.dispatch(operation))
        assert len(opened) == 1, operation
        assert len(rows(home)) == before + made
        assert not held(home)  # nor is it open between two calls


def test_a_call_that_fails_lets_go_of_it_too(s, home, opened):
    for operation in ("probe.fail", "probe.boom"):
        opened.clear()
        assert not s.dispatch(operation).ok
        assert len(opened) == 1 and not held(home)


def test_a_call_from_a_thread_of_an_operation_s_own_has_its_own(s, home, opened):
    """A connection belongs to the thread that opened it."""
    opened.clear()
    top = s.dispatch("probe.threaded")
    assert len(opened) == 2 and not held(home)
    (child,) = show(s, top.run_id)["children"]
    assert (child["operation"], child["status"]) == ("probe.ok", "success")


# -- two processes at once ----------------------------------------------------------------------


def test_a_call_that_runs_is_seen_by_others_and_locks_nothing(s, home, elsewhere, monkeypatch):
    monkeypatch.setattr(catalog, "BUSY_TIMEOUT_MS", 0)  # who is locked out is so at once
    _, let_end = elsewhere
    assert held(home)
    theirs = the_run(s, "waits.here")
    assert theirs["status"] == "running"
    ok(s.dispatch("probe.parent"))  # writes, while their history is open
    with RunCatalog.for_tenant(s.context) as cat:
        with cat.transaction():
            cat.execute("UPDATE runs SET caller = caller")
        # a pruned log leaves the disk: SQLite's own log can be emptied (0: nobody was in the way)
        (emptied,) = cat.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert emptied["busy"] == 0
    let_end()
    assert the_run(s, "waits.here")["status"] == "success"
    assert {r["status"] for r in rows(home)} == {"success"} and not held(home)


def test_a_call_whose_process_is_killed_is_seen_as_left_behind(s, home, elsewhere):
    proc, _ = elsewhere
    run_id = the_run(s, "waits.here")["run_id"]
    (row,) = [r for r in rows(home) if r["id"] == run_id]
    # without warning: nothing of it runs again. The process of the run itself, as a venv's python
    # is only a launcher on Windows: that one, killed, is gone some ms before what it started, which
    # still has the history open. Left alone, it ends after it.
    os.kill(row["pid"], getattr(signal, "SIGKILL", signal.SIGTERM))
    proc.wait()
    assert show(s, run_id)["status"] == "interrupted"
    (row,) = [r for r in rows(home) if r["id"] == run_id]
    assert (row["status"], row["finished_at"], row["params_json"]) == ("running", None, "{}")
    ok(s.dispatch("probe.ok"))  # and what it left open is in nobody's way
    assert the_run(s, "probe.ok")["status"] == "success" and not held(home)


# -- Ctrl-C, and a run that goes on after its call ------------------------------------------------


def test_ctrl_c_pressed_all_the_while_leaves_no_run_running_and_the_history_closed(s, home, opened):
    """At every step from the moment the history is opened until the call is over."""
    ok(s.dispatch("probe.ok"))
    opened.clear()
    with ctrl_c_at(lambda: bool(opened)) as got:
        s.dispatch("probe.parent")
    places = {step.split(":")[0] for step in got.pressed}
    assert got.stopped and "catalog.py" in places, places
    assert [r["status"] for r in rows(home)] == ["success", "cancelled"]
    assert not held(home)
    ok(s.dispatch("probe.parent"))
    assert not held(home)


def test_a_job_that_goes_on_holds_nothing_open(s, home, running_job):
    assert the_run(s, running_job.operation)["status"] == "running"
    assert not held(home)


# -- the store ----------------------------------------------------------------------------------


def a_run() -> RunStart:
    return RunStart(
        run_id=new_id(), operation="probe.ok", module="probe", safety_tier="S0", caller=None,
        parent_run_id=None, tenant="acme", level="tenant", environment=None, session_id="",
        params={},
    )  # fmt: skip


def ended(run: RunStart) -> ExecutionResult:
    return ExecutionResult(run_id=run.run_id, operation=run.operation, status=Status.SUCCESS)


def test_an_event_that_failed_is_tried_again_on_a_new_connection(s, home, opened, monkeypatch):
    """The Dispatcher tries a run's end twice: what failed may be the connection."""
    history, run = RunHistory(s.context, RunsConfig()), a_run()
    opened.clear()
    with history.kept_open():
        history.started(run)
        monkeypatch.setattr(catalog, "BUSY_TIMEOUT_MS", 0)
        with RunCatalog.for_tenant(s.context) as other, other.transaction():
            close_kept()  # so the next one has the short timeout
            with pytest.raises(HandlerError) as busy:
                history.finished(ended(run))
        assert busy.value.code == "CATALOG_BUSY"
        opened.clear()
        history.finished(ended(run))
        assert len(opened) == 1
    (row,) = rows(home)
    assert row["status"] == "success" and not held(home)


def test_who_lets_go_of_it_part_way_has_it_opened_again_in_its_place(s, home, opened):
    """A restore puts another file there while its own run goes on."""
    history, run = RunHistory(s.context, RunsConfig()), a_run()
    opened.clear()
    with history.kept_open():
        history.started(run)
        assert held(home)
        close_kept()
        assert not held(home)
        at = home / "tenants/acme/catalogs"
        at.rename(at.with_name("aside"))  # Windows renames no folder with an open file in it
        (at.with_name("aside")).rename(at)
        history.finished(ended(run))
        assert held(home) and len(opened) == 2
    assert rows(home)[0]["status"] == "success" and not held(home)


def test_nothing_is_opened_for_a_block_that_records_nothing(s, home, opened):
    history = RunHistory(s.context, RunsConfig())
    opened.clear()
    with history.kept_open():
        pass
    assert opened == []
