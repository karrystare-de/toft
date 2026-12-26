"""What the runs of a level come to in the global view: on which day each counts, and what a job's
time is."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from typing import Any

import pytest

from toft.session import Session
from toft.testing import tally_of


def at(day: int, hour: int = 12, minute: int = 0) -> str:
    """A moment by this computer's clock, in January 2026, as the catalog has it."""
    moment = datetime(2026, 1, day, hour, minute).astimezone(UTC)
    return moment.isoformat(timespec="milliseconds")


def add(s: Session, run: str, begun: str, ended: str | None = None, **given: Any) -> None:
    row = {
        "id": run, "session_id": "s1", "operation": "query.run", "module": "query",
        "safety_tier": "S1", "level": "tenant", "status": "success", "started_at": begun,
        "finished_at": ended, "params_json": "{}", **given,
    }  # fmt: skip
    sql = f"INSERT INTO runs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})"
    change(s, sql, *row.values())


def change(s: Session, sql: str, *values: Any) -> None:
    with closing(sqlite3.connect(s.context.catalog_path("runs"))) as con, con:
        con.execute(sql, values)


@pytest.fixture
def acme(s) -> Session:
    """`s`, whose run history is there and empty."""
    s.dispatch("probe.ok").raise_for_error()
    change(s, "DELETE FROM runs")
    return s


def told(s: Session) -> Any:
    return tally_of(s, "runs", "2026-01-10", "2026-01-12")


def test_a_run_counts_on_the_day_it_began_and_not_for_what_it_called(acme):
    add(acme, "before", at(9, 23, 59), at(10, 0, 5))
    add(acme, "first", at(10, 0), at(10, 1))
    add(acme, "late", at(10, 23, 59), at(11, 0, 1), status="failed")
    add(acme, "called", at(10, 1), at(10, 1), parent_run_id="first", status="failed")
    add(acme, "going", at(12, 9), status="running")
    add(acme, "after", at(13, 0), at(13, 1))
    found = told(acme)
    assert found["held"] == {} and found["first"] == at(9, 23, 59)
    assert found["daily"]["runs"] == [2, 0, 1]
    assert found["daily"]["failed"] == [1, 0, 0]


def test_a_job_s_time_is_told_on_the_days_it_worked(acme):
    in_runtime = {"runtime": "auto-1"}
    add(acme, "main", at(10, 1), at(10, 5))  # no runtime: no job
    add(acme, "night", at(10, 23), at(11, 0, 30), **in_runtime)
    add(acme, "before", at(9, 23), at(10, 0, 10), **in_runtime, status="failed")
    add(acme, "killed", at(11, 1), at(11, 9), **in_runtime, status="running")
    add(acme, "going", at(12, 1), **in_runtime, status="running")
    assert told(acme)["daily"]["job_seconds"] == [3600 + 600, 1800, 0]


def test_a_job_whose_time_nobody_can_say_is_told_beside_the_time_of_the_others(acme):
    in_runtime = {"runtime": "auto-1"}
    add(acme, "main", at(10, 1), status="running")  # no job
    add(acme, "timed", at(10, 1), at(10, 2), **in_runtime)
    add(acme, "called", at(10, 1), at(10, 2), **in_runtime, status="running", parent_run_id="main")
    add(acme, "killed", at(11, 1), at(12, 9), **in_runtime, status="running")  # and found later
    add(acme, "going", at(11, 23), **in_runtime, status="running")
    add(acme, "before", at(9, 23), **in_runtime, status="running")
    daily = told(acme)["daily"]
    assert daily["jobs_untimed"] == [1, 2, 0] and daily["job_seconds"] == [3600, 0, 0]


def test_it_was_last_active_when_the_last_run_there_ended_but_for_a_tenant_command(acme):
    assert told(acme)["last_active"] is None
    add(acme, "long", at(9), at(11, 7))
    add(acme, "short", at(10), at(10, 13))
    assert told(acme)["last_active"] == at(11, 7)
    add(acme, "archived", at(12), at(12), operation="tenant.archive", module="tenant")
    assert told(acme)["last_active"] == at(11, 7)
    add(acme, "going", at(11, 8), status="running")
    assert told(acme)["last_active"] == at(11, 8)


def test_a_run_that_was_found_dead_was_last_active_when_it_began(acme):
    """Its end is when somebody opened the level and found it: nothing was done there then."""
    add(acme, "killed", at(10), at(12, 9), status="running")
    assert told(acme)["last_active"] == at(10)
    add(acme, "before", at(9), at(10, 13), status="cancelled")
    assert told(acme)["last_active"] == at(10, 13)
