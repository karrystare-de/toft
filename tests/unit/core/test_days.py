"""toft.core.days: a day as a person types one."""

from __future__ import annotations

from datetime import date

import pytest

from toft.core.days import day_text, monday, parse_day
from toft.core.errors import ErrorCategory, HandlerError

MONDAY = date(2026, 12, 21)


@pytest.mark.parametrize(
    ("typed", "day"),
    [
        ("today", MONDAY),
        ("Tomorrow", date(2026, 12, 22)),
        ("next week", date(2026, 12, 28)),  # its Monday
        ("fri", date(2026, 12, 25)),
        ("Friday", date(2026, 12, 25)),
        ("mon", date(2026, 12, 28)),  # today is one: the next
        ("2027-01-08", date(2027, 1, 8)),
        ("24 Dec", date(2026, 12, 24)),
        ("24. december", date(2026, 12, 24)),
        ("  thu,  24   dec ", date(2026, 12, 24)),
        ("24 Dec 2027", date(2027, 12, 24)),
        ("Friday, 24 Dec 2027", date(2027, 12, 24)),
        ("8 jan", date(2027, 1, 8)),  # long past this year: the next one
        ("1 Nov", date(2026, 11, 1)),  # and one that only just went stays
        ("29 feb 2028", date(2028, 2, 29)),
    ],
)
def test_a_day_is_read_as_it_is_typed(typed, day):
    assert parse_day(typed, "due", MONDAY) == day


@pytest.mark.parametrize("on", [date(2026, 12, 21), date(2026, 12, 27), date(2027, 1, 1)])
def test_a_weekday_is_the_next_one_there_is(on):
    found = [parse_day(name, "due", on) for name in ("mon", "tue", "wed", "thu", "fri", "sat")]
    assert all(0 < (day - on).days <= 7 for day in found)
    assert [day.weekday() for day in found] == [0, 1, 2, 3, 4, 5]


@pytest.mark.parametrize(
    "typed",
    ["", " ", "soon", "fr", "24", "2026-13-01", "13/01", "24 de", "0026-12-24", "9999-12-31",
     "24 dec 26", "\u0662\u0664 dec", "2026-12-24T10:00", "x" * 100_000],
)  # fmt: skip
def test_what_is_no_day_is_refused_with_how_to_write_one(typed):
    with pytest.raises(HandlerError) as e:
        parse_day(typed, "due", MONDAY)
    assert (e.value.category, e.value.code) == (ErrorCategory.INVALID_INPUT, "INVALID_PARAMS")
    assert e.value.message == "`due` is no day"
    assert "24 Dec" in e.value.hint and "2026-12-24" in e.value.hint and "tomorrow" in e.value.hint


@pytest.mark.parametrize(
    ("typed", "last"), [("30 feb", "28 Feb 2027"), ("31 apr 2027", "30 Apr 2027")]
)
def test_a_day_its_month_has_not_got_names_the_last_one(typed, last):
    with pytest.raises(HandlerError) as e:
        parse_day(typed, "due", MONDAY)
    assert e.value.code == "INVALID_PARAMS" and "`due`" in e.value.message
    assert last in e.value.hint


@pytest.mark.parametrize(
    ("typed", "it_is"), [("tue 24 dec", "Thu 24 Dec 2026"), ("sun, 8 jan 2027", "Fri 8 Jan 2027")]
)
def test_a_weekday_that_is_not_the_date_s_is_refused(typed, it_is):
    """One of the two is a slip, and toft can't know which."""
    with pytest.raises(HandlerError) as e:
        parse_day(typed, "due", MONDAY)
    assert e.value.code == "INVALID_PARAMS" and "`due`" in e.value.message
    assert it_is in e.value.hint


def test_the_monday_of_a_day_and_how_a_day_is_written():
    assert monday(date(2026, 12, 27)) == MONDAY == monday(MONDAY)
    assert day_text(MONDAY) == "Mon 21 Dec 2026"
