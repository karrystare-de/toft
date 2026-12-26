"""toft_schedule.times and occurring: when an entry is, by its own clock and by this computer's."""

from __future__ import annotations

from datetime import date, timedelta
from zoneinfo import ZoneInfo

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft_schedule.catalog import DayRow, EntryRow
from toft_schedule.occurring import occurrences
from toft_schedule.telling import when_said
from toft_schedule.times import Time, length_text, parse_at, parse_length

OSLO, NEW_YORK, SAIGON = (
    ZoneInfo(name) for name in ("Europe/Oslo", "America/New_York", "Asia/Ho_Chi_Minh")
)
SPRING, AUTUMN = date(2027, 3, 28), date(2026, 10, 25)  # the clocks change in Oslo


@pytest.mark.parametrize(
    ("typed", "at"),
    [("14:30", "14:30"), ("9:05", "09:05"), (" 00:00 ", "00:00"), ("9", "09:00"),
     ("23.59", "23:59"), ("0930", "09:30"), ("930", "09:30")],
)  # fmt: skip
def test_a_time_of_day_as_it_is_typed(typed, at):
    assert parse_at(typed, "at") == at


@pytest.mark.parametrize("typed", ["", "24:00", "14:60", "2pm", "noon", "14:3", "14:30:20", "٩:٠٠"])
def test_no_time_of_day_is_refused_with_how_to_write_one(typed):
    with pytest.raises(HandlerError) as e:
        parse_at(typed, "at")
    assert (e.value.category, e.value.code) == (ErrorCategory.INVALID_INPUT, "INVALID_PARAMS")
    assert "14:30" in e.value.hint and "`at`" in e.value.message


@pytest.mark.parametrize(
    ("typed", "minutes"),
    [("45", 45), ("45m", 45), ("45 min", 45), ("1h", 60), ("1 h 30", 90), ("1h30m", 90),
     ("1:30", 90), ("2 hours", 120), ("1 hour 5 minutes", 65), ("1.5 h", 90), ("36 h", 2160)],
)  # fmt: skip
def test_a_length_as_it_is_typed(typed, minutes):
    assert parse_length(typed, "length", all_day=False) == minutes


@pytest.mark.parametrize(("typed", "days"), [("1", 1), ("3 days", 3), ("1 day", 1), ("8d", 8)])
def test_a_length_of_whole_days(typed, days):
    assert parse_length(typed, "length", all_day=True) == days


@pytest.mark.parametrize(
    ("typed", "all_day", "says"),
    [("", False, "45 min"), ("soon", False, "45 min"), ("3", False, "3 h"),
     ("0", False, "deadline"), ("2 days", False, "--all-day"), ("9000 h", False, "366 days"),
     ("1 h 90", False, "45 min"),
     ("1 h", True, "2 days"), ("0", True, "2 days"), ("400 days", True, "366 days")],
)  # fmt: skip
def test_no_length_is_refused_with_how_to_write_one(typed, all_day, says):
    with pytest.raises(HandlerError) as e:
        parse_length(typed, "length", all_day=all_day)
    assert (e.value.category, e.value.code) == (ErrorCategory.INVALID_INPUT, "INVALID_PARAMS")
    assert says in e.value.message + e.value.hint


@pytest.mark.parametrize(
    ("length", "all_day", "text"),
    [(45, False, "45 min"), (60, False, "1 h"), (90, False, "1 h 30"), (65, False, "1 h 05"),
     (1440, False, "24 h"), (0, False, "0 min"), (1, True, "1 day"), (3, True, "3 days")],
)  # fmt: skip
def test_a_length_in_words(length, all_day, text):
    assert length_text(length, all_day=all_day) == text
    if length:
        assert parse_length(text, "length", all_day=all_day) == length


# -- one time, by two clocks -------------------------------------------------------------------


def at(start: str, length: int = 60, zone: str | None = "Europe/Oslo", fold: int = 0) -> Time:
    return Time(start=start, length=length, zone=zone, fold=fold)


def test_a_time_by_this_computers_clock():
    here = at("2026-12-24T14:30", 45).span(OSLO)
    assert (str(here.start), str(here.end)) == (
        "2026-12-24 14:30:00+01:00", "2026-12-24 15:15:00+01:00",
    )  # fmt: skip
    assert (here.first, here.last) == (date(2026, 12, 24), date(2026, 12, 24))
    assert not (here.moved or here.twice or here.turn)


def test_a_time_of_another_zone_is_shown_by_this_computers_clock():
    early = at("2026-12-24T23:30", 60, "America/New_York").span(OSLO)
    assert (early.first, early.start.strftime("%H:%M")) == (date(2026, 12, 25), "05:30")
    # and the summer time of each country is its own: for two weeks they are an hour nearer
    march = at("2027-03-17T10:00", 60, "America/New_York")
    assert march.span(OSLO).start.strftime("%H:%M") == "15:00"
    assert at("2027-03-31T10:00", 60, "America/New_York").span(OSLO).start.hour == 16


def test_whole_days_are_the_same_days_everywhere():
    away = at("2026-12-24", 3, None)
    for here in (OSLO, SAIGON):
        span = away.span(here)
        assert (span.first, span.last) == (date(2026, 12, 24), date(2026, 12, 26))


def test_what_ends_at_midnight_is_not_on_the_next_day():
    assert at("2026-12-24T22:00", 120).span(OSLO).last == date(2026, 12, 24)
    assert at("2026-12-24T22:00", 121).span(OSLO).last == date(2026, 12, 25)
    assert at("2026-12-24T00:00", 0).span(OSLO).last == date(2026, 12, 24)


def test_a_length_is_real_hours_over_a_change_of_the_clocks():
    night = at("2027-03-27T22:00", 480).span(OSLO)
    assert (str(night.end), night.turn) == ("2027-03-28 07:00:00+02:00", "forward")
    night = at("2026-10-24T22:00", 480).span(OSLO)
    assert (str(night.end), night.turn) == ("2026-10-25 05:00:00+01:00", "back")


def test_an_hour_the_night_has_not_got_is_shown_an_hour_later_and_says_so():
    gone = at("2027-03-28T02:30").span(OSLO)
    assert (str(gone.start), gone.moved) == ("2027-03-28 03:30:00+02:00", True)
    # seen from another zone it is the same moment, and still says so
    assert at("2027-03-28T02:30").span(SAIGON).moved


def test_an_hour_that_comes_twice_is_the_first_and_says_so():
    first = at("2026-10-25T02:30").span(OSLO)
    assert (str(first.start), first.twice) == ("2026-10-25 02:30:00+02:00", True)
    second = at("2026-10-25T02:30", fold=1).span(OSLO)
    assert (str(second.start), second.twice) == ("2026-10-25 02:30:00+01:00", True)


# -- an entry's days ----------------------------------------------------------------------------


def entry(start: str, length: int = 60, repeat: str | None = None, **more) -> EntryRow:
    zone = None if len(start) == 10 else "Europe/Oslo"
    return EntryRow(id="E", edit="R", start=start, length=length,
                    **{"zone": zone, "repeat": repeat, **more})  # fmt: skip


def shown(row: EntryRow, start: str, end: str, *days: DayRow, here: ZoneInfo = OSLO) -> list[str]:
    found = occurrences(row, days, date.fromisoformat(start), date.fromisoformat(end), here)
    return [f"{o.span.first} {o.span.start:%H:%M}" for o in found]


def test_an_entry_that_does_not_repeat_is_on_its_days_alone():
    row = entry("2026-12-24T22:00", 180)
    assert shown(row, "2026-12-24", "2026-12-24") == ["2026-12-24 22:00"]
    assert shown(row, "2026-12-25", "2026-12-25") == ["2026-12-24 22:00"]  # until one at night
    assert shown(row, "2026-12-26", "2026-12-31") == shown(row, "2026-12-01", "2026-12-23") == []


def test_a_series_keeps_its_time_of_day_over_a_change_of_the_clocks():
    row = entry("2027-03-01T09:00", repeat="FREQ=WEEKLY;BYDAY=MO")
    assert shown(row, "2027-03-20", "2027-04-10") == [
        "2027-03-22 09:00", "2027-03-29 09:00", "2027-04-05 09:00",
    ]  # fmt: skip


def test_a_series_of_another_zone_goes_by_that_zones_clock():
    row = entry("2027-03-01T10:00", repeat="FREQ=WEEKLY;BYDAY=MO", zone="America/New_York")
    assert shown(row, "2027-03-08", "2027-04-05") == [
        "2027-03-08 16:00", "2027-03-15 15:00", "2027-03-22 15:00", "2027-03-29 16:00",
        "2027-04-05 16:00",
    ]  # fmt: skip
    late = entry("2026-12-21T20:00", repeat="FREQ=WEEKLY;BYDAY=MO", zone="America/New_York")
    # Monday evening there is Tuesday here: the rule's days are those of its own zone
    assert shown(late, "2026-12-28", "2026-12-28") == []
    assert shown(late, "2026-12-29", "2026-12-29") == ["2026-12-29 02:00"]


def test_a_day_of_a_series_whose_hour_is_missing_is_there_an_hour_later():
    row = entry("2027-03-26T02:30", repeat="FREQ=DAILY")
    assert shown(row, "2027-03-27", "2027-03-29") == [
        "2027-03-27 02:30", "2027-03-28 03:30", "2027-03-29 02:30",
    ]  # fmt: skip
    found = occurrences(row, (), SPRING, SPRING, OSLO)
    assert [o.span.moved for o in found] == [True]


def test_the_second_of_an_hour_that_comes_twice_is_the_first_days_alone():
    row = entry("2026-10-25T02:30", repeat="FREQ=DAILY", fold=1)
    found = occurrences(row, (), AUTUMN, date(2027, 10, 31), OSLO)
    assert str(found[0].span.start) == "2026-10-25 02:30:00+01:00"
    # next autumn's night is another one, and in spring an hour that is missing stays the later one
    by_day = {o.key: str(o.span.start) for o in found}
    assert by_day[date(2027, 10, 31)] == "2027-10-31 02:30:00+02:00"
    assert by_day[SPRING] == "2027-03-28 03:30:00+02:00"


def test_a_series_has_an_end_also_a_counted_one():
    row = entry("2026-12-21T09:00", repeat="FREQ=DAILY;COUNT=3", last="2026-12-23")
    assert len(shown(row, "2026-12-01", "2027-12-31")) == 3
    row = entry("2026-12-21T09:00", repeat="FREQ=DAILY;UNTIL=20261222", last="2026-12-22")
    assert len(shown(row, "2026-12-01", "2027-12-31")) == 2


def test_a_long_entry_that_repeats_overlaps_itself():
    row = entry("2026-12-21", 3, "FREQ=DAILY")
    found = occurrences(row, (), date(2026, 12, 24), date(2026, 12, 24), OSLO)
    assert [str(o.key) for o in found] == ["2026-12-22", "2026-12-23", "2026-12-24"]


def test_a_day_that_was_taken_out_is_not_there():
    row = entry("2026-12-21T09:00", repeat="FREQ=DAILY")
    gone = DayRow(entry="E", day="2026-12-22", gone=1)
    assert shown(row, "2026-12-21", "2026-12-23", gone) == ["2026-12-21 09:00", "2026-12-23 09:00"]


def test_a_changed_day_is_where_it_was_put_and_not_where_the_rule_has_it():
    row = entry("2026-12-21T09:00", repeat="FREQ=DAILY")
    moved = DayRow(entry="E", day="2026-12-22", start="2027-02-01T11:00", zone="Europe/Oslo",
                   length=30)  # fmt: skip
    assert shown(row, "2026-12-22", "2026-12-22", moved) == []
    assert shown(row, "2027-02-01", "2027-02-01", moved) == ["2027-02-01 09:00", "2027-02-01 11:00"]
    found = occurrences(row, (moved,), date(2027, 2, 1), date(2027, 2, 1), OSLO)
    assert [(str(o.key), o.time.length) for o in found] == [("2027-02-01", 60), ("2026-12-22", 30)]


def test_a_changed_day_keeps_the_series_time_when_only_its_words_are_its_own():
    row = entry("2026-12-21T09:00", repeat="FREQ=DAILY")
    told = DayRow(entry="E", day="2026-12-22", title="With the auditor")
    assert shown(row, "2026-12-22", "2026-12-22", told) == ["2026-12-22 09:00"]


def test_a_changed_day_stays_when_the_rule_falls_on_it_no_more():
    row = entry("2026-12-21T09:00", repeat="FREQ=WEEKLY;BYDAY=MO")
    was = DayRow(entry="E", day="2026-12-23", title="Now by itself")
    assert shown(row, "2026-12-22", "2026-12-24", was) == ["2026-12-23 09:00"]


def test_a_week_of_a_long_series_takes_no_walk_through_the_years():
    row = entry("1990-01-01T09:00", repeat="FREQ=DAILY;COUNT=9999", last="2017-05-17")
    assert shown(row, "2017-05-16", "2017-05-30") == ["2017-05-16 09:00", "2017-05-17 09:00"]


def test_the_ends_of_the_calendar_break_nothing():
    row = entry("2999-12-31T23:00", 2880)
    assert shown(row, "2999-12-31", "2999-12-31") == ["2999-12-31 23:00"]
    assert timedelta(0) < row.time.span(SAIGON).end - row.time.span(SAIGON).start


@pytest.mark.parametrize(
    ("start", "length", "says"),
    [
        ("2026-12-24T14:30", 45, "Thu 24 Dec 14:30-15:15"),
        ("2026-12-24T22:00", 120, "Thu 24 Dec 22:00-00:00"),
        ("2026-12-24T22:00", 180, "Thu 24 Dec 22:00 to Fri 25 Dec 01:00"),
        ("2026-12-24T14:30", 0, "Thu 24 Dec 14:30"),
        # an hour that comes twice: an hour later it is the same time by the clock
        ("2026-10-25T02:30", 60, "Sun 25 Oct 02:30-02:30"),
    ],
)
def test_how_a_time_is_said(start, length, says):
    time = Time(start=start, length=length, zone="Europe/Oslo")
    assert when_said(time.span(ZoneInfo("Europe/Oslo")), date(2026, 12, 21)) == says
