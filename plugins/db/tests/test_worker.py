"""An SQLite profile's file through a real worker process, started as a runtime starts one (no
TOFT_* variable): main binds and checks the file while planning, the ticket carries what main
found, and the worker reads that file only, never one it checked against a home it guessed.

The ticket is made as the executor makes it (`plan_of`, then `Plan.ticket`), so what the
worker gets is what a runtime would."""

from __future__ import annotations

import dataclasses
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from toft.contracts import RuntimeResult, Ticket
from toft.core.errors import HandlerError
from toft.core.tenant import toft_home
from toft.dispatch.channel import WorkerChannel
from toft.testing import add_profile, plan_of

TIMEOUT_S = 120  # a hung worker is killed, so the test fails instead of hanging


def _database(path: Path, table: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(f"CREATE TABLE {table} (id INTEGER)")
    conn.commit()
    conn.close()
    return path


def _run_worker(tmp_path: Path, ticket: Ticket) -> RuntimeResult:
    """`ticket` run by `python -m toft.worker`, with a runtime's variables: no TOFT_*, the
    temp variables at the ticket's temp scope, and a user folder of its own, so a home it
    guessed (`~/.toft`) is nowhere near the real one."""
    user = tmp_path / "user"
    user.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("TOFT_")}
    env.pop("PYTHONPATH", None)
    env.update(TEMP=ticket.temp, TMP=ticket.temp, TMPDIR=ticket.temp)
    env.update(USERPROFILE=str(user), HOME=str(user))
    with (tmp_path / "worker.err").open("wb") as err:
        proc = subprocess.Popen(
            [sys.executable, "-m", "toft.worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err,
            env=env,
            cwd=ticket.temp,
        )
        timer = threading.Timer(TIMEOUT_S, proc.kill)
        timer.start()
        try:
            channel = WorkerChannel(proc)
            channel.send_ticket(ticket)
            result = channel.receive()
        finally:
            timer.cancel()
            proc.kill()
            proc.wait()
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    stream.close()
    if not isinstance(result, RuntimeResult):
        raise AssertionError(f"the worker sent {type(result).__name__}, not a result")
    return result


def _ticket(s, tmp_path: Path, profile: str) -> Ticket:
    temp = tmp_path / "temp"
    temp.mkdir(exist_ok=True)
    plan = dataclasses.replace(plan_of(s, "db.list", profile=profile), temp=str(temp))
    return plan.ticket(operation="db.list", params={"profile": profile}, configs={})


def test_planning_refuses_a_file_in_another_tenant_or_in_toft_home(s):
    victim = _database(toft_home() / "tenants" / "other" / "files" / "payroll.db", "payroll")
    add_profile(s, "sneak", "sqlite", settings={"path": str(victim)})
    with pytest.raises(HandlerError) as caught:
        plan_of(s, "db.list", profile="sneak")
    assert caught.value.code == "OTHER_TENANT_PATH"
    assert str(victim) not in caught.value.message + (caught.value.hint or "")
    add_profile(s, "home", "sqlite", settings={"path": str(toft_home() / "tenants.sqlite")})
    with pytest.raises(HandlerError) as caught:
        plan_of(s, "db.list", profile="home")
    assert caught.value.code == "INSIDE_TOFT_HOME"


def test_a_real_worker_reads_the_file_main_checked(s, tmp_path, app_db):
    add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
    outcome = _run_worker(tmp_path, _ticket(s, tmp_path, "local")).outcome
    assert outcome.ok, outcome.errors
    assert {"schema": "main", "name": "orders", "type": "table"} in outcome.report["objects"]
    assert not (tmp_path / "user" / ".toft").exists()  # it guessed no home


def test_a_real_worker_refuses_a_file_swapped_in_after_planning(s, tmp_path, app_db):
    add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
    ticket = _ticket(s, tmp_path, "local")
    other = _database(tmp_path / "elsewhere" / "other.db", "someone_elses")
    os.replace(other, app_db)  # the same name, another file
    outcome = _run_worker(tmp_path, ticket).outcome
    (error,) = outcome.errors
    assert error.code == "PATH_OUTSIDE_GIVEN" and "someone_elses" not in str(outcome.report)


def test_a_real_worker_never_binds_an_outside_path_main_did_not_check(s, tmp_path, app_db):
    """A ticket whose file main did not bind: the worker refuses it, as it has no TOFT_HOME to
    check it against, rather than checking it against a home it guessed."""
    add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
    ticket = dataclasses.replace(_ticket(s, tmp_path, "local"), outside=())
    outcome = _run_worker(tmp_path, ticket).outcome
    (error,) = outcome.errors
    assert error.code == "OUTSIDE_PATH_NOT_PLANNED"
