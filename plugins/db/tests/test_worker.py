"""An SQLite profile's file through a real worker process, started as a runtime starts one (no
TOFT_* variable): main binds and checks the file while planning, the ticket carries what main
found, and the worker reads that file only, never one it checked against a home it guessed.

The ticket is made as the executor makes it (`plan_of`, then `Plan.ticket`), so what the
worker gets is what a runtime would."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from toft.contracts import BatchMessage, BatchRequest, RuntimeResult, Status, Ticket
from toft.core.errors import HandlerError
from toft.core.tenant import toft_home
from toft.dispatch.channel import WorkerChannel
from toft.dispatch.values import read_value, ticket_temp
from toft.testing import add_profile, ok, plan_of

TIMEOUT_S = 120  # a hung worker is killed, so the test fails instead of hanging


def _database(path: Path, table: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(f"CREATE TABLE {table} (id INTEGER)")
    conn.commit()
    conn.close()
    return path


@contextlib.contextmanager
def _worker(tmp_path: Path, ticket: Ticket) -> Iterator[tuple[subprocess.Popen, WorkerChannel]]:
    """`python -m toft.worker` with `ticket` sent, as a runtime starts one: no TOFT_*, the
    temp variables at the ticket's temp scope, and a user folder of its own, so a home it
    guessed (`~/.toft`) is nowhere near the real one. It is killed and reaped however the
    block ends: a worker may outlive main, so none is left running."""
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
            yield proc, channel
        finally:
            timer.cancel()
            proc.kill()
            proc.wait()
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    stream.close()


def _run_worker(tmp_path: Path, ticket: Ticket) -> RuntimeResult:
    """`ticket` run by a worker (`_worker`): its result."""
    with _worker(tmp_path, ticket) as (_, channel):
        result = channel.receive()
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


def test_a_real_worker_hands_the_names_to_main_and_opens_no_catalog(s, tmp_path, app_db):
    """Main alone writes the catalog: a runtime may have another version of the plugin."""
    add_profile(s, "local", "sqlite", settings={"path": str(app_db)})
    temp = tmp_path / "temp"
    temp.mkdir()
    plan = plan_of(s, "db.load_names", profile="local")
    (grant,) = plan.deferred  # planned without a temp scope, which the executor makes first
    call = dataclasses.replace(grant.call, params={**grant.call.params, "folder": str(temp)})
    plan = dataclasses.replace(
        plan, temp=str(temp), deferred=(dataclasses.replace(grant, call=call),)
    )
    ticket = plan.ticket(operation="db.load_names", params={"profile": "local"}, configs={})
    result = _run_worker(tmp_path, ticket)
    assert result.outcome.ok, result.outcome.errors
    (effect,) = result.effects
    assert effect.call.operation == "db.keep_names" and effect.value_file is None
    assert "orders" not in str(result)  # what the server said is in the job's own folder alone
    lines = (temp / "names.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [
        [["main", True, "big", "view"], ["main", True, "orders", "table"]],
        {"tables": 2, "more": False, "left_out": 0},
    ]
    assert not list(toft_home().rglob("db.sqlite"))
    assert not (tmp_path / "user" / ".toft").exists()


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


BY_ID = "SELECT id FROM orders WHERE id >= :least ORDER BY id"


def _cursor_ticket(s, tmp_path: Path, **params) -> Ticket:
    temp = tmp_path / "temp"
    temp.mkdir(exist_ok=True)
    plan = dataclasses.replace(plan_of(s, "db.fetch_many", **params), temp=str(temp))
    return plan.ticket(operation="db.fetch_many", params=params, configs={})


def _ids(ticket: Ticket, message: BatchMessage) -> list[int]:
    assert isinstance(message, BatchMessage), message
    assert message.value_file is not None
    table = read_value(ticket_temp(ticket), message.value_file)
    ids = table.column("id").to_pylist()
    del table  # Windows: the memory map holds the file until the table is gone
    return ids


@pytest.fixture
def orders(app_db) -> Path:
    with sqlite3.connect(app_db) as conn:
        conn.executemany("INSERT INTO orders (id) VALUES (?)", [(i,) for i in range(25)])
    conn.close()
    return app_db


def test_a_real_worker_serves_a_cursor_from_one_open_file_until_it_is_closed(s, tmp_path, orders):
    add_profile(s, "local", "sqlite", settings={"path": str(orders)})
    params = {"profile": "local", "sql": BY_ID, "binds": {"least": 3}, "size": 10}
    ticket = _cursor_ticket(s, tmp_path, **params)
    with _worker(tmp_path, ticket) as (proc, channel):
        assert _ids(ticket, channel.receive()) == list(range(3, 13))
        channel.request(BatchRequest(size=5))
        assert _ids(ticket, channel.receive()) == list(range(13, 18))
        channel.request(BatchRequest(close=True))  # answered by the result, no batch
        result = channel.receive()
        assert isinstance(result, RuntimeResult), result
        assert result.outcome.status is Status.SUCCESS, result.outcome.errors
        assert result.outcome.metrics["rows"] == 15
        assert proc.wait(timeout=TIMEOUT_S) == 0


def test_main_says_the_day_of_a_date_word_that_a_real_worker_bound(
    s, tmp_path, orders, monkeypatch
):
    """The day is a bind's value, and those are hidden in what a call tells: but not this one."""

    def send(self, ticket: Ticket, value: object) -> tuple[RuntimeResult, None]:
        return _run_worker(tmp_path, ticket), None

    monkeypatch.setattr("toft.dispatch._inline.InlineExecutor.send", send)
    add_profile(s, "local", "sqlite", settings={"path": str(orders)})
    fetch = {"profile": "local", "sql": "SELECT id FROM orders WHERE note = :day"}
    done = ok(s.dispatch("db.fetch_all", binds={"day": "@last-month"}, today="2026-12-29", **fetch))
    assert done.report["dates"] == [{"name": "day", "word": "@last-month", "day": "2026-11-01"}]


def test_a_real_worker_says_the_day_of_a_date_word_with_its_first_batch(s, tmp_path, orders):
    """And it is no secret there either, though it is a bind's value."""
    add_profile(s, "local", "sqlite", settings={"path": str(orders)})
    sql = "SELECT id FROM orders WHERE id >= 0 AND :day IS NOT NULL ORDER BY id"
    params = {"profile": "local", "sql": sql, "binds": {"day": "@last-month"}, "size": 10}
    ticket = _cursor_ticket(s, tmp_path, **params, today="2026-12-29")
    with _worker(tmp_path, ticket) as (proc, channel):
        first = channel.receive()
        assert _ids(ticket, first) == list(range(10)) and not first.done
        day = {"name": "day", "word": "@last-month", "day": "2026-11-01"}
        assert first.report["dates"] == [day]
        channel.request(BatchRequest(size=5))
        second = channel.receive()
        assert _ids(ticket, second) == list(range(10, 15)) and second.report == {}
        channel.request(BatchRequest(close=True))
        assert channel.receive().outcome.report["dates"] == [day]
        assert proc.wait(timeout=TIMEOUT_S) == 0


def test_a_real_worker_whose_main_goes_away_closes_its_cursor_and_exits(s, tmp_path, orders):
    add_profile(s, "local", "sqlite", settings={"path": str(orders)})
    params = {"profile": "local", "sql": BY_ID, "binds": {"least": 0}, "size": 10}
    ticket = _cursor_ticket(s, tmp_path, **params)
    with _worker(tmp_path, ticket) as (proc, channel):
        assert _ids(ticket, channel.receive()) == list(range(10))
        assert proc.stdin is not None
        proc.stdin.close()  # main's end is gone: the worker closes the cursor and ends
        result = channel.receive()  # sent once the cursor closed, its source with it
        assert isinstance(result, RuntimeResult), result
        assert result.outcome.status is Status.SUCCESS, result.outcome.errors
        assert result.outcome.metrics["rows"] == 10  # the rows served, no more read
        assert proc.wait(timeout=TIMEOUT_S) == 0
