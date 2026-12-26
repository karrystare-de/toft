"""The days of the global view put together by week, day and month."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from toft.dispatch import Span
from toft.tenants.trends import Life, span_of, trends

SATURDAY = date(2026, 12, 26)


def by_begins(
    by: str, daily: dict[str, Any], span: Span, first: int = 0, last: int = 999
) -> dict[str, dict[str, Any]]:
    lines = trends("acme", daily, (by,), span, Life(first, last))
    assert all((line["level"], line["by"]) == ("acme", by) for line in lines)
    names = {"level", "by", "begins"}
    return {x["begins"]: {k: v for k, v in x.items() if k not in names} for x in lines}


@pytest.mark.parametrize(
    ("by", "first", "how_many"),
    [("week", "2026-10-26", 9), ("day", "2026-12-12", 15), ("month", "2026-11-01", 2)],
)
def test_how_far_back_each_goes(by, first, how_many):
    span = span_of((by,), SATURDAY)
    assert span.since == date.fromisoformat(first) and span.until == SATURDAY
    lines = by_begins(by, {"runs": [1] * len(span)}, span)
    assert len(lines) == how_many and next(iter(lines)) == first
    assert sum(line["runs"] for line in lines.values()) == len(span)  # each day is in one


def test_asked_for_more_than_one_the_days_go_back_as_far_as_each_needs():
    span = span_of(("day", "month", "week"), SATURDAY)
    assert span.since == date(2026, 10, 26)
    lines = trends("acme", {"runs": [1] * len(span)}, ("month", "day"), span, Life(0, 999))
    assert [(x["by"], x["runs"]) for x in lines[:3]] == [("month", 30), ("month", 26), ("day", 1)]


def test_what_was_done_is_added_and_how_it_stood_is_the_last_day_s():
    span = Span(date(2026, 11, 1), SATURDAY)
    days = list(range(len(span)))
    daily = {"done": days, "open": days, "overdue": days, "lake_size": days, "lake_growth": days}
    november = by_begins("month", daily, span)["2026-11-01"]
    assert november == {
        "done": sum(range(30)), "open": 29, "overdue": 29, "lake_size": 29,
        "lake_growth": sum(range(30)),
    }  # fmt: skip


def test_what_a_week_counts_by_itself_is_not_the_sum_of_its_days():
    """A document that was changed on each day of a week is one, and goes by the same name."""
    span = Span(date(2026, 11, 1), SATURDAY)
    daily = {
        "changed": [1] * len(span),
        "changed_by_week": [int(day.weekday() == 0) for day in span.days],
        "changed_by_month": [int(day.day == 1) for day in span.days],
    }
    assert set(map(str, by_begins("month", daily, span).values())) == {"{'changed': 1}"}
    assert by_begins("day", daily, span)["2026-12-16"] == {"changed": 1}
    span = span_of(("week",), SATURDAY)
    daily = {
        name: days[-len(span) :] + [0] * (len(span) - len(days)) for name, days in daily.items()
    }
    daily["changed_by_week"] = [int(day.weekday() == 0) for day in span.days]
    assert all(line == {"changed": 1} for line in by_begins("week", daily, span).values())


def test_no_time_at_all_is_not_known_where_a_job_has_none_that_is_known():
    span = Span(date(2026, 12, 24), SATURDAY)
    daily = {"job_seconds": [0, 0, 60], "jobs_untimed": [0, 2, 1]}
    assert list(by_begins("day", daily, span).values())[-3:] == [
        {"job_seconds": 0, "jobs_untimed": 0}, {"job_seconds": None, "jobs_untimed": 2},
        {"job_seconds": 60, "jobs_untimed": 1},
    ]  # fmt: skip
    daily = {"job_seconds": [0] * 26, "jobs_untimed": [0] * 25 + [1]}
    month = by_begins("month", daily, Span(date(2026, 12, 1), SATURDAY))
    assert month == {"2026-12-01": {"job_seconds": None, "jobs_untimed": 1}}


def test_a_day_that_is_not_known_leaves_what_it_is_part_of_unknown():
    span = Span(date(2026, 11, 1), SATURDAY)
    days: list[int | None] = [1] * len(span)
    days[3] = None
    lines = by_begins("month", {"runs": days, "open": days}, span)
    assert lines == {"2026-11-01": {"runs": None, "open": 1}, "2026-12-01": {"runs": 26, "open": 1}}
    days[29] = None
    assert by_begins("month", {"open": days}, span)["2026-11-01"] == {"open": None}


def test_only_the_days_the_level_was_there_count():
    span = Span(date(2026, 11, 1), SATURDAY)
    days = list(range(len(span)))
    # made on 29 November, archived on 2 December; what the days outside say is not looked at
    lines = by_begins("month", {"runs": [1] * len(span), "open": days}, span, 28, 31)
    assert lines == {"2026-11-01": {"runs": 2, "open": 29}, "2026-12-01": {"runs": 2, "open": 31}}
    assert by_begins("month", {"runs": days}, span, 30).keys() == {"2026-12-01"}
    assert by_begins("month", {"runs": days}, span, -1, -1) == {}  # archived before all of them


def test_the_hours_of_the_month_a_level_was_made_in_are_told_from_its_first_day():
    """Its schedule may know of days before the level, as an imported one does."""
    span = Span(date(2026, 11, 1), SATURDAY)
    daily = {name: [1] * len(span) for name in ("runs", "meeting_seconds", "block_seconds")}
    lines = by_begins("month", daily, span, 28, 31)
    assert lines["2026-11-01"] == {"runs": 2, "meeting_seconds": 30, "block_seconds": 30}
    assert lines["2026-12-01"] == {"runs": 2, "meeting_seconds": 2, "block_seconds": 2}


def test_a_month_begins_on_its_first_day_in_january_too():
    lines = by_begins("month", {"runs": [1] * 32}, Span(date(2026, 12, 1), date(2027, 1, 1)))
    assert lines == {"2026-12-01": {"runs": 31}, "2027-01-01": {"runs": 1}}
