"""toft.core.repeats: how a task or an entry repeats, as a subset of iCalendar's RRULE."""

from __future__ import annotations

from datetime import date, timedelta
from itertools import islice

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.repeats import COUNT_MAX, Repeat, parse_repeat

from ..conftest import is_done_in

MONDAY = date(2026, 12, 21)


def rule(text: str, today: date = MONDAY):
    return parse_repeat(text, "repeat", today)


def dates(text: str, first: date, n: int = 5) -> list[str]:
    return [str(day) for day in islice(rule(text).dates(first), n)]


@pytest.mark.parametrize(
    ("text", "first", "then"),
    [
        ("FREQ=DAILY", date(2026, 12, 30), ["2026-12-31", "2027-01-01", "2027-01-02"]),
        ("FREQ=WEEKLY", MONDAY, ["2026-12-28", "2027-01-04", "2027-01-11"]),
        ("FREQ=WEEKLY;BYDAY=MO,TH", MONDAY, ["2026-12-24", "2026-12-28", "2026-12-31"]),
        ("FREQ=WEEKLY;BYDAY=SU", MONDAY, ["2026-12-27", "2027-01-03", "2027-01-10"]),
        ("FREQ=MONTHLY;BYMONTHDAY=15", date(2026, 12, 15), ["2027-01-15", "2027-02-15"]),
        # a month without the day is passed over, as iCalendar does
        ("FREQ=MONTHLY;BYMONTHDAY=31", date(2027, 1, 31), ["2027-03-31", "2027-05-31"]),
        ("FREQ=MONTHLY;BYMONTHDAY=30", date(2027, 1, 30), ["2027-03-30", "2027-04-30"]),
        ("FREQ=MONTHLY;BYMONTHDAY=-1", date(2027, 1, 31), ["2027-02-28", "2027-03-31"]),
        ("FREQ=MONTHLY;BYMONTHDAY=-1", date(2028, 1, 31), ["2028-02-29", "2028-03-31"]),
        ("FREQ=YEARLY", date(2026, 12, 24), ["2027-12-24", "2028-12-24"]),
        # so 29 February falls only on leap years, also over 2100, which is none
        ("FREQ=YEARLY", date(2028, 2, 29), ["2032-02-29", "2036-02-29"]),
        ("FREQ=YEARLY", date(2096, 2, 29), ["2104-02-29"]),
        ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1", date(2027, 2, 28), ["2028-02-29", "2029-02-28"]),
    ],
)
def test_the_dates_of_a_rule_start_with_the_first_one(text, first, then):
    assert dates(text, first, 1 + len(then)) == [str(first), *then]


def test_a_first_date_the_rule_does_not_fall_on_counts_and_the_rule_goes_on_from_it():
    wednesday = date(2026, 12, 23)
    assert dates("FREQ=WEEKLY;BYDAY=MO", wednesday, 3) == ["2026-12-23", "2026-12-28", "2027-01-04"]
    counted = "FREQ=WEEKLY;BYDAY=MO;COUNT=2"
    assert dates(counted, wednesday) == ["2026-12-23", "2026-12-28"]


def test_a_rule_ends_on_its_last_day_or_after_so_many():
    assert dates("FREQ=DAILY;UNTIL=20261223", MONDAY) == ["2026-12-21", "2026-12-22", "2026-12-23"]
    assert dates("FREQ=DAILY;COUNT=2", MONDAY) == ["2026-12-21", "2026-12-22"]
    assert dates("FREQ=DAILY;COUNT=1", MONDAY) == ["2026-12-21"]
    # past its end there is only the first one, which someone gave
    assert dates("FREQ=DAILY;UNTIL=20261201", MONDAY) == ["2026-12-21"]


def test_the_dates_end_where_the_calendar_does():
    assert dates("FREQ=DAILY", date(9999, 12, 30)) == ["9999-12-30", "9999-12-31"]
    assert dates("FREQ=MONTHLY;BYMONTHDAY=-1", date(9999, 12, 31)) == ["9999-12-31"]
    assert dates("FREQ=YEARLY", date(9999, 12, 31)) == ["9999-12-31"]


def test_a_rule_takes_what_it_leaves_open_from_its_first_date():
    """So a date that is moved once moves none after it."""
    assert rule("FREQ=WEEKLY").on(MONDAY).text == "FREQ=WEEKLY;BYDAY=MO"
    assert rule("FREQ=MONTHLY").on(MONDAY).text == "FREQ=MONTHLY;BYMONTHDAY=21"
    yearly = rule("FREQ=YEARLY").on(MONDAY)
    assert yearly.text == "FREQ=YEARLY;BYMONTH=12;BYMONTHDAY=21"
    moved = list(islice(yearly.dates(date(2026, 12, 23)), 2))
    assert moved == [date(2026, 12, 23), date(2027, 12, 21)]
    assert rule("FREQ=WEEKLY;BYDAY=TH").on(MONDAY).text == "FREQ=WEEKLY;BYDAY=TH"
    assert rule("FREQ=DAILY").on(MONDAY).text == "FREQ=DAILY"


@pytest.mark.parametrize(
    ("typed", "text"),
    [
        ("daily", "FREQ=DAILY"),
        (" Weekly ", "FREQ=WEEKLY"),
        ("freq=weekly; byday = th, mo,TH", "FREQ=WEEKLY;BYDAY=MO,TH"),
        ("weekly;byday=mo", "FREQ=WEEKLY;BYDAY=MO"),
        ("FREQ=WEEKLY;UNTIL=2027-03-31", "FREQ=WEEKLY;UNTIL=20270331"),
        ("FREQ=WEEKLY;UNTIL=31 Mar", "FREQ=WEEKLY;UNTIL=20270331"),
        ("COUNT=06;FREQ=DAILY", "FREQ=DAILY;COUNT=6"),
        ("FREQ=YEARLY;BYMONTHDAY=24;BYMONTH=12", "FREQ=YEARLY;BYMONTH=12;BYMONTHDAY=24"),
    ],
)
def test_a_rule_is_kept_in_one_form(typed, text):
    assert rule(typed).text == text
    assert rule(rule(typed).text).text == text


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("FREQ=DAILY", "every day"),
        ("FREQ=WEEKLY;BYDAY=MO", "every Mon"),
        ("FREQ=WEEKLY;BYDAY=MO,TH", "every Mon, Thu"),
        ("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", "every weekday"),
        ("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR,SA,SU", "every day"),
        ("FREQ=WEEKLY", "every week"),
        ("FREQ=MONTHLY", "every month"),
        ("FREQ=MONTHLY;BYMONTHDAY=1", "every month on the 1st"),
        ("FREQ=MONTHLY;BYMONTHDAY=12", "every month on the 12th"),
        ("FREQ=MONTHLY;BYMONTHDAY=22", "every month on the 22nd"),
        ("FREQ=MONTHLY;BYMONTHDAY=23", "every month on the 23rd"),
        ("FREQ=MONTHLY;BYMONTHDAY=-1", "every month on the last day"),
        ("FREQ=YEARLY", "every year"),
        ("FREQ=YEARLY;BYMONTH=12;BYMONTHDAY=24", "every year on 24 Dec"),
        ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1", "every year on the last day of Feb"),
        ("FREQ=DAILY;UNTIL=20270331", "every day until 31 Mar 2027"),
        ("FREQ=DAILY;COUNT=6", "every day, 6 times"),
        ("FREQ=DAILY;COUNT=1", "every day, 1 time"),
    ],
)
def test_a_rule_in_words(text, words):
    assert rule(text).words == words


@pytest.mark.parametrize(
    ("typed", "says"),
    [
        ("", "FREQ=DAILY"),
        ("every monday", "FREQ=WEEKLY;BYDAY=MO"),
        ("FREQ=WEEKLI", "Did you mean `WEEKLY`?"),
        ("FREQ=HOURLY", "DAILY, WEEKLY, MONTHLY or YEARLY"),
        ("BYDAY=MO", "FREQ="),
        ("FREQ=DAILY;FREQ=WEEKLY", "once"),
        ("FREQ=WEEKLY;INTERVAL=2", "every second"),
        ("FREQ=WEEKLY;BYDAZ=MO", "Did you mean `BYDAY`?"),
        ("FREQ=WEEKLY;BYDAY=XX", "MO, TU, WE, TH, FR, SA, SU"),
        ("FREQ=WEEKLY;BYDAY=", "MO, TU, WE, TH, FR, SA, SU"),
        ("FREQ=MONTHLY;BYDAY=1MO", "day of the month"),
        ("FREQ=DAILY;BYDAY=MO", "FREQ=WEEKLY"),
        ("FREQ=WEEKLY;BYMONTHDAY=3", "FREQ=MONTHLY"),
        ("FREQ=MONTHLY;BYMONTHDAY=0", "1 to 31, or -1"),
        ("FREQ=MONTHLY;BYMONTHDAY=32", "1 to 31, or -1"),
        ("FREQ=MONTHLY;BYMONTHDAY=1,15", "1 to 31, or -1"),
        ("FREQ=MONTHLY;BYMONTHDAY=-2", "1 to 31, or -1"),
        ("FREQ=YEARLY;BYMONTH=12", "BYMONTHDAY"),
        ("FREQ=YEARLY;BYMONTHDAY=12", "BYMONTH"),
        ("FREQ=YEARLY;BYMONTH=13;BYMONTHDAY=1", "1 to 12"),
        ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30", "Feb"),
        ("FREQ=MONTHLY;BYMONTH=2", "FREQ=YEARLY"),
        ("FREQ=DAILY;UNTIL=soon", "UNTIL=20270331"),
        ("FREQ=DAILY;UNTIL=20270230", "28 Feb 2027"),
        ("FREQ=DAILY;COUNT=0", "COUNT=6"),
        ("FREQ=DAILY;COUNT=-1", "COUNT=6"),
        ("FREQ=DAILY;COUNT=six", "COUNT=6"),
        ("FREQ=DAILY;COUNT=\u0666", "COUNT=6"),
        (f"FREQ=DAILY;COUNT={COUNT_MAX + 1}", f"{COUNT_MAX:,}"),
        ("FREQ=DAILY;COUNT=" + "9" * 5000, "COUNT=6"),
        ("FREQ=DAILY;COUNT=3;UNTIL=20270331", "one of them"),
        ("FREQ=DAILY;" * 50_000, "FREQ="),
    ],
)
def test_a_rule_toft_has_not_got_is_refused_with_what_to_write(typed, says):
    with pytest.raises(HandlerError) as e:
        rule(typed)
    assert (e.value.category, e.value.code) == (ErrorCategory.INVALID_INPUT, "INVALID_PARAMS")
    assert "`repeat`" in e.value.message
    assert says in e.value.hint
    assert len(e.value.message) + len(e.value.hint) < 600


def test_the_refusal_never_echoes_what_was_given():
    with pytest.raises(HandlerError) as e:
        rule("FREQ=S3cretWord;PASS=hunter2")
    assert "S3cretWord" not in e.value.message + e.value.hint
    assert "hunter2" not in e.value.message + e.value.hint


def test_what_is_left_of_a_counted_rule():
    counted = rule("FREQ=DAILY;COUNT=6")
    assert counted.left(2).text == "FREQ=DAILY;COUNT=4"
    assert rule("FREQ=DAILY;UNTIL=20270331").left(2).text == "FREQ=DAILY;UNTIL=20270331"
    # the dates from the third one on are those the rest of the rule gives from there
    every = list(counted.dates(MONDAY))
    assert list(counted.left(2).dates(MONDAY + timedelta(days=2))) == every[2:]


@pytest.mark.parametrize(
    ("text", "first", "from_", "to", "its"),
    [
        ("FREQ=DAILY", date(2016, 1, 4), MONDAY, date(2026, 12, 23), "21 22 23"),
        ("FREQ=WEEKLY;BYDAY=MO,TH", date(2016, 1, 4), MONDAY, date(2026, 12, 27), "21 24"),
        ("FREQ=MONTHLY;BYMONTHDAY=31", date(2016, 1, 31), date(2027, 2, 1), date(2027, 4, 30),
         "31"),
        ("FREQ=MONTHLY;BYMONTHDAY=-1", date(2016, 1, 31), date(2027, 2, 1), date(2027, 3, 1), "28"),
        ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=29", date(2016, 2, 29), date(2027, 1, 1),
         date(2028, 12, 31), "29"),
        ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=29", date(2016, 2, 29), date(2027, 1, 1),
         date(2027, 12, 31), ""),
        # the first date counts, whatever the rule says, and nothing before it does
        ("FREQ=WEEKLY;BYDAY=TU", MONDAY, date(2026, 12, 1), date(2026, 12, 29), "21 22 29"),
        # its end counts, a counted one's too
        ("FREQ=DAILY;UNTIL=20261222", date(2016, 1, 4), MONDAY, date(2026, 12, 27), "21 22"),
        ("FREQ=DAILY;COUNT=3", date(2026, 12, 20), MONDAY, date(2026, 12, 27), "21 22"),
        ("FREQ=DAILY;COUNT=1", MONDAY, MONDAY, date(2026, 12, 27), "21"),
        ("FREQ=DAILY;UNTIL=20261201", MONDAY, MONDAY, date(2026, 12, 27), "21"),
        ("FREQ=DAILY", MONDAY, date(2026, 12, 27), MONDAY, ""),
    ],
)  # fmt: skip
def test_the_dates_of_a_rule_between_two_days(text, first, from_, to, its):
    found = rule(text).between(first, from_, to)
    assert " ".join(str(day.day) for day in found) == its
    assert found == [d for d in islice(rule(text).dates(first), 4200) if from_ <= d <= to]


def test_no_date_between_two_days_is_counted_from_the_first():
    # a daily rule from the year 1900 to 2999 has 400,000 dates: a week of them takes no walk
    long_ago, week = date(1900, 1, 1), (date(2998, 12, 22), date(2998, 12, 28))
    steps = []
    walked = Repeat(frequency="DAILY")
    object.__setattr__(walked, "_after", lambda day: steps.append(day))
    assert len(walked.between(long_ago, *week)) == 7
    assert steps == []


@pytest.mark.parametrize(
    ("text", "first", "last"),
    [
        ("FREQ=DAILY", MONDAY, None),
        ("FREQ=DAILY;COUNT=3", MONDAY, date(2026, 12, 23)),
        ("FREQ=MONTHLY;BYMONTHDAY=31;COUNT=3", date(2026, 12, 31), date(2027, 3, 31)),
        ("FREQ=WEEKLY;BYDAY=MO;UNTIL=20270331", MONDAY, date(2027, 3, 29)),
        ("FREQ=MONTHLY;BYMONTHDAY=15;UNTIL=20270314", MONDAY, date(2027, 2, 15)),
        ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=29;UNTIL=21030101", date(2028, 2, 29),
         date(2096, 2, 29)),
        ("FREQ=WEEKLY;BYDAY=MO;UNTIL=20261222", MONDAY, MONDAY),
        ("FREQ=DAILY;UNTIL=20261201", MONDAY, MONDAY),  # the first date counts all the same
    ],
)  # fmt: skip
def test_the_last_date_of_a_rule(text, first, last):
    assert rule(text).last(first) == last


@pytest.mark.parametrize(
    "text",
    ["DAILY", "WEEKLY", "WEEKLY;BYDAY=MO", "WEEKLY;BYDAY=TU,FR,SU", "WEEKLY;BYDAY=MO,TU,WE,TH,FR",
     "MONTHLY", "MONTHLY;BYMONTHDAY=1", "MONTHLY;BYMONTHDAY=29", "MONTHLY;BYMONTHDAY=30",
     "MONTHLY;BYMONTHDAY=31", "MONTHLY;BYMONTHDAY=-1", "YEARLY", "YEARLY;BYMONTH=2;BYMONTHDAY=29",
     "YEARLY;BYMONTH=2;BYMONTHDAY=-1", "YEARLY;BYMONTH=12;BYMONTHDAY=31"],
)  # fmt: skip
@pytest.mark.parametrize(
    "first",
    [MONDAY, date(2027, 1, 31), date(2028, 2, 29), date(2026, 12, 31), date(1900, 3, 1),
     date(9969, 2, 28), date(9985, 6, 6), date(9997, 5, 30), date(9999, 12, 25), date.max],
)  # fmt: skip
def test_the_last_date_of_a_counted_rule_is_the_one_its_dates_end_with(text, first):
    every = list(islice(rule(f"FREQ={text}").dates(first), 1600))
    for count in (1, 2, 3, 6, 7, 8, 12, 13, 48, 100, 1599):
        there = every[min(count, len(every)) - 1]
        assert rule(f"FREQ={text};COUNT={count}").last(first) == there, count


def test_the_last_date_of_a_rule_that_counts_far_is_not_counted_out():
    """A calendar file may have a thousand of them: 7 ms each, with every other change waiting."""
    texts = [f"FREQ={each};COUNT={COUNT_MAX}" for each in
             ("DAILY", "WEEKLY;BYDAY=MO,TH", "MONTHLY;BYMONTHDAY=31", "YEARLY")]  # fmt: skip
    rules = [rule(text) for text in texts]
    days = [MONDAY + timedelta(days=n) for n in range(100)]
    assert is_done_in(lambda: [each.last(day) for each in rules for day in days], 0.7)
