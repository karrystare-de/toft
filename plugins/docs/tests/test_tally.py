"""What a level's documents come to in the global view."""

from __future__ import annotations

from datetime import date, datetime, time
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
    none = {"created": [0, 0, 0], "changed": [0, 0, 0]}
    assert told(s) == {"held": {"documents": 0}, "daily": none, "last_active": None, "unread": None}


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
    assert found["daily"] == {"created": [1, 1, 0], "changed": [2, 1, 0]}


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
    assert found["daily"] == {"created": [1, 0, 0], "changed": [0, 0, 0]}
