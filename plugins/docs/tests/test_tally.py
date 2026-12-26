"""What a level's documents come to in the global view."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

import pytest

from toft.core import ids
from toft.testing import ok, tally_of

from .conftest import daily, new

FRIDAY, SATURDAY, SUNDAY = date(2026, 12, 11), date(2026, 12, 12), date(2026, 12, 13)


@pytest.fixture
def day(on, monkeypatch):
    """`day(d, at)`: it is then from now on, for what is saved and for the ids made."""

    def move(day: date, at: time = time(12)) -> None:
        on(day, at)
        moment = datetime.combine(day, at).astimezone()
        monkeypatch.setattr(ids, "_last", int(moment.timestamp() * 1000) << 80)

    monkeypatch.setattr(ids.time, "time_ns", lambda: 0)
    return move


def told(s) -> Any:
    return tally_of(s, "docs", FRIDAY.isoformat(), SUNDAY.isoformat())


def save(s, doc: str, text: str) -> None:
    ok(s.dispatch("docs.save", doc=doc, text=text))


def test_a_level_with_no_documents_has_none(s):
    none = dict.fromkeys(("created", "changed", "changed_by_week", "changed_by_month"), [0, 0, 0])
    assert told(s) == {
        "held": {"documents": 0},
        "daily": none,
        "first": None,
        "last_active": None,
        "unread": None,
    }


def test_a_document_is_created_once_and_changed_once_a_day(s, day):
    day(date(2026, 12, 10))
    old = new(s, "Old")
    day(FRIDAY, time(0, 0))
    first = new(s, "First")
    save(s, first, "one")
    save(s, first, "two")
    save(s, old, "again")
    day(SATURDAY, time(23, 59))
    new(s, "Second")
    save(s, first, "three")
    day(date(2026, 12, 14))
    new(s, "After")
    found = told(s)
    assert found["held"] == {"documents": 4}
    old_at = datetime(2026, 12, 10, 12).astimezone(UTC)
    assert found["first"] == old_at.isoformat(timespec="milliseconds")
    assert found["daily"] == {
        "created": [1, 1, 0], "changed": [2, 1, 0], "changed_by_week": [2, 0, 0],
        "changed_by_month": [2, 0, 0],
    }  # fmt: skip


def test_a_document_that_was_changed_on_many_days_of_a_week_is_one_of_that_week(s, day):
    """It counts on the first of them, so that a week and a month are the sums of their days."""
    day(date(2026, 11, 20))
    one, other = new(s, "One"), new(s, "Other")
    for month, on in ((11, 26), (11, 27), (11, 30), (12, 1), (12, 7), (12, 8)):
        day(date(2026, month, on))
        save(s, one, f"{month} {on}")
        if on in (27, 1):
            save(s, other, f"{month} {on}")
    found = tally_of(s, "docs", "2026-11-26", "2026-12-08")["daily"]
    # Thursday 26 November to Tuesday 8 December: Mondays are the days 4 and 11, the 1st is day 5
    of = {name: {n: many for n, many in enumerate(days) if many} for name, days in found.items()}
    assert of["changed"] == {0: 1, 1: 2, 4: 1, 5: 2, 11: 1, 12: 1}
    assert of["changed_by_week"] == {0: 1, 1: 1, 4: 1, 5: 1, 11: 1}
    assert of["changed_by_month"] == {0: 1, 1: 1, 5: 2}


def test_a_daily_log_counts_and_what_is_in_the_trash_or_archived_does_not(s, day):
    day(FRIDAY)
    daily(s)
    gone, away = new(s, "Gone"), new(s, "Away")
    for doc in (gone, away):
        save(s, doc, "again")
    ok(s.dispatch("docs.delete", doc=gone))
    ok(s.dispatch("docs.archive", doc=away))
    found = told(s)
    assert found["held"] == {"documents": 1}
    assert found["daily"].pop("created") == [1, 0, 0]
    assert all(days == [0, 0, 0] for days in found["daily"].values())
