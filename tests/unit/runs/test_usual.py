"""How long a run that runs now usually takes (ticket 118): from the last runs of its operation on
the same thing, and only when they say something of the next one."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from toft.runs import usual

from .conftest import show

BEGAN = datetime(2026, 12, 25, 9, tzinfo=UTC)


@pytest.fixture
def ran(home, s):
    """Make a run of `probe.ok` that took so many seconds; without them, one that runs now."""

    def ran(seconds: float | None = None, status: str = "success", **params) -> str:
        run_id = s.dispatch("probe.ok", **params).run_id
        ended = None if seconds is None else (BEGAN + timedelta(seconds=seconds)).isoformat()
        with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con:
            con.execute(
                "UPDATE runs SET started_at = ?, finished_at = ?, status = ? WHERE id = ?",
                (BEGAN.isoformat(), ended, "running" if ended is None else status, run_id),
            )
            con.commit()
        return run_id

    return ran


def usually(s, run_id: str) -> str | None:
    shown = show(s, run_id)
    assert shown["status"] == "running"
    return shown.get("usually_takes")


def test_it_is_said_from_the_third_time_on(s, ran):
    ran(470)
    ran(480)
    assert usually(s, ran()) is None
    ended = ran(600)
    assert usually(s, ran()) == "8m00s"  # the middle: one slow run moves it little
    assert "usually_takes" not in show(s, ended)


def test_only_runs_on_the_same_thing_that_did_the_work_count(s, ran):
    for _ in range(3):
        ran(60, text="orders")
        ran(5, text="orders", dry_run=True)
        ran(1, status="failed", text="orders")
        ran(60, status="partial", text="regions")
        ran(1, status="cancelled", text="orders")
        ran(9000, text="customers")
    assert usually(s, ran(text="orders")) == "1m00s"
    assert usually(s, ran(text="orders", dry_run=True)) == "5.00s"
    assert usually(s, ran(text="regions")) == "1m00s"  # they did their work too, or most of it
    assert usually(s, ran(text="cities")) is None


def test_what_was_run_after_it_says_nothing_of_it(s, ran):
    first = ran()
    for _ in range(3):
        ran(60)
    assert usually(s, first) is None
    assert usually(s, ran()) == "1m00s"


def test_the_last_ones_count_as_a_thing_may_have_grown(s, ran):
    for seconds in (*[10] * 8, *[100] * 10):  # all of them together would vary too much
        ran(seconds)
    assert usually(s, ran()) == "1m40s"


@pytest.mark.parametrize(
    ("took", "said"),
    [((60, 60, 600), "1m00s"), ((1, 60, 600), None), ((10, 60, 60, 600), None),
     ((40, 60, 60, 110, 600), "1m00s"), ((0.1, 0.2, 0.2), "200ms"),
     ((25, 60, 130), None), ((30, 60, 130), "1m00s"), ((25, 60, 120), "1m00s")],
)  # fmt: skip
def test_nothing_is_said_of_one_that_varies_too_much(s, ran, took, said):
    for seconds in took:
        ran(seconds)
    assert usually(s, ran()) == said


def test_one_that_a_clock_was_put_back_in_does_not_count(s, ran):
    for seconds in (100, 101, -3500, -3500, -3500):
        ran(seconds)
    assert usually(s, ran()) is None  # two are too few
    ran(102)
    assert usually(s, ran()) == "1m41s"


def test_only_so_many_runs_are_read(s, ran, monkeypatch):
    monkeypatch.setattr(usual, "LOOKED_AT", 4)
    for _ in range(3):
        ran(60, text="orders")
    assert usually(s, ran(text="orders")) == "1m00s"
    ran(1, text="x")
    ran(1, text="x")
    assert usually(s, ran(text="orders")) is None
