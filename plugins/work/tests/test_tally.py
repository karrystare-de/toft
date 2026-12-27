"""What a level's tasks come to in the global view: how many there are, and how each day ended."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import pytest

from toft.core.ages import stamp
from toft.core.ids import first_id
from toft.session import Session
from toft.testing import ok, tally_of
from toft_work.catalog import CLOSED

from .conftest import catalog_file, done, new

DAYS = ("2026-12-18", "2026-12-21")  # Friday to Monday


def at(day: int, hour: int = 12) -> datetime:
    """A moment in December 2026, by this computer's clock."""
    return datetime(2026, 12, day, hour).astimezone()


@pytest.fixture
def add(s):
    """`add(made, status, closed, due)`: a task made at one moment and closed at another."""
    ok(s.dispatch("work.counts"))
    new(s, "makes the catalog")
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("DELETE FROM tasks")
    made = iter(range(100))

    def add_(begun: datetime, status: str = "open", closed: datetime | None = None,
             due: str | None = None, parent: str | None = None) -> str:  # fmt: skip
        id_ = first_id(begun)[:-2] + f"{next(made):02}"
        shut = None if closed is None else closed.astimezone(UTC).isoformat(timespec="seconds")
        with closing(sqlite3.connect(catalog_file())) as con, con:
            con.execute(
                "INSERT INTO tasks (id, status, closed_at, due, parent_id) VALUES (?, ?, ?, ?, ?)",
                (id_, status, shut, due, parent),
            )
        return id_

    return add_


def test_a_level_with_no_tasks_has_none(s):
    assert tally_of(s, "work", *DAYS) == {
        "held": {"tasks": 0, "open_tasks": 0},
        "daily": {"done": [0] * 4, "open": [0] * 4, "late": [0] * 4},
        "first": None,
        "last_active": None,
        "unread": None,
    }


def test_a_day_ends_with_what_was_made_by_then_and_not_closed(s, add):
    add(at(1))
    add(at(19, 23))
    add(at(2), "done", at(10))  # before the days
    add(at(2), "done", at(20, 0))
    add(at(2), "dropped", at(20, 23))
    add(at(20, 8), "done", at(20, 9))  # made and done within a day
    add(at(1), "waiting")
    found = tally_of(s, "work", *DAYS)
    assert found["held"] == {"tasks": 7, "open_tasks": 3} and found["first"] == stamp(at(1))
    assert found["daily"]["open"] == [4, 5, 3, 3]
    assert found["daily"]["done"] == [0, 0, 2, 0]


def test_a_task_is_late_from_the_day_after_it_is_due_until_it_is_closed(s, add):
    add(at(1), due="2026-12-18")
    add(at(1), "done", at(20), due="2026-12-10")
    add(at(20), due="2026-12-01")  # it was late when it was made
    add(at(1), due="2026-12-21")  # due today is not late
    assert tally_of(s, "work", *DAYS)["daily"]["late"] == [1, 2, 2, 2]


def test_a_task_that_waits_for_somebody_is_to_chase_and_never_late(s, add):
    add(at(1), "waiting", due="2026-12-18")
    add(at(1), "in_progress", due="2026-12-20")
    found = tally_of(s, "work", *DAYS)
    assert found["held"]["open_tasks"] == 2 and found["daily"]["open"] == [2] * 4
    assert found["daily"]["late"] == [0, 0, 0, 1]


def test_a_subtask_with_a_day_of_its_own_can_be_late_as_today_has_it(s, add):
    whole = add(at(1))
    add(at(1), parent=whole, due="2026-12-19")
    add(at(1), "done", at(20), parent=whole)
    found = tally_of(s, "work", *DAYS)
    assert found["held"] == {"tasks": 1, "open_tasks": 1} and found["daily"]["done"] == [0] * 4
    assert found["daily"]["open"] == [1] * 4 and found["daily"]["late"] == [0, 0, 1, 1]


def test_a_subtask_and_an_archived_task_are_not_counted(s, add):
    whole = add(at(1))
    add(at(1), parent=whole)
    away = new(s, "to be put away", due="2026-12-01")
    add(at(1), parent=away, due="2026-12-02")  # Today shows no part of it either
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))
    found = tally_of(s, "work", *DAYS)
    assert found["held"] == {"tasks": 1, "open_tasks": 1}
    assert found["daily"]["open"] == [1] * 4 and found["daily"]["late"] == [0] * 4


def test_what_is_told_of_now_is_what_the_tasks_say(s):
    """The number open today and the count of what is open now are one number."""
    today = datetime.now().astimezone().date().isoformat()
    ids = [new(s, title) for title in ("a", "b", "c")]
    done(s, ids[0])
    found = tally_of(s, "work", today, today)
    tasks = ok(s.dispatch("work.list")).report["tasks"]
    assert found["daily"]["open"] == [sum(one["status"] not in CLOSED for one in tasks)] == [2]
    assert found["held"]["open_tasks"] == 2


def test_as_much_is_late_as_is_counted_and_listed(s, add):
    """The clock of `work` stands on Monday 21 December, the last of these days."""
    whole = add(at(1), due="2026-12-18")
    add(at(1), "in_progress", due="2026-12-20", parent=whole)
    add(at(1), "waiting", due="2026-12-18")
    add(at(1), "done", at(20), due="2026-12-18")
    add(at(1), due="2026-12-21")
    late = tally_of(s, "work", *DAYS)["daily"]["late"][-1]
    counted = ok(s.dispatch("work.counts")).report["late"]
    assert late == counted == ok(s.dispatch("work.list", due="late")).report["total"] == 2


def test_the_session_s_level_alone_is_asked(s, personal: Session):
    new(personal, "mine")
    assert tally_of(s, "work", *DAYS)["held"]["tasks"] == 0
    assert tally_of(personal, "work", *DAYS)["held"]["tasks"] == 1
