"""toft.core.days: a day as a person types one."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from toft.core.days import (
    DATE_WORDS,
    MONTHS,
    Dated,
    almost_date_word,
    as_own_text,
    begins,
    date_word,
    date_words,
    day_at_end,
    day_given,
    day_of_word,
    day_text,
    monday,
    parse_day,
)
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
        ("1 Oct", date(2027, 10, 1)),  # not the nearest, as at a line's end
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


@pytest.mark.parametrize(
    ("line", "words", "day"),
    [
        ("Ask the DBA fri", "fri", date(2026, 12, 25)),
        ("Ask the DBA friday", "friday", date(2026, 12, 25)),
        ("Ask the DBA mon", "mon", date(2026, 12, 28)),  # today is one: the Monday after
        ("Ask the DBA today", "today", MONDAY),
        ("Ask the DBA tomorrow.", "tomorrow.", date(2026, 12, 22)),
        ("Ask the DBA next week", "next week", date(2026, 12, 28)),
        ("Ask the DBA 24 Dec", "24 Dec", date(2026, 12, 24)),
        ("Ask the DBA 24 DECEMBER  ", "24 DECEMBER", date(2026, 12, 24)),
        ("Ask the DBA thu, 24 Dec", "thu, 24 Dec", date(2026, 12, 24)),
        ("Ask the DBA Fri 24  Dec 2027", "Fri 24  Dec 2027", date(2027, 12, 24)),
        ("Ask the DBA 2027-01-08", "2027-01-08", date(2027, 1, 8)),
        ("Order 66 24 Dec", "24 Dec", date(2026, 12, 24)),
        ("24 Dec", "24 Dec", date(2026, 12, 24)),
        ("Trả lời DBA fri", "fri", date(2026, 12, 25)),
        ("Mua cá thu 24 Dec", "24 Dec", date(2026, 12, 24)),  # thu is a word of the title
        ("Mua cá thursday", "thursday", date(2026, 12, 24)),
        ("Paint the \u201chall\u201d thu", "thu", date(2026, 12, 24)),  # signs are no letters
    ],
)  # fmt: skip
def test_a_day_that_ends_a_line_is_found_with_where_it_begins(line, words, day):
    found = day_at_end(line, MONDAY)
    assert found is not None
    start, is_ = found
    assert (line[start:].rstrip(), is_) == (words, day)


@pytest.mark.parametrize(
    "line",
    [
        "", "   ", "Order 66", "Plan for May", "Buy 24 eggs", "Ask the DBA", "Ask fri about it",
        "Meet Fri", "Watch Wednesday", "Read USA Today", "Ship it Next week",  # may be a name
        "Reply tue 24 Dec",  # it is a Thursday: one of the two is a slip
        "Reply 30 feb", "Reply 24 Dec 14:00", "Reply Dec 24", "Reply +3", "Reply 24/12",
        "Mua cá thu", "Ăn sáng mon", "Phơi áo sun",  # words of another language
        "Reply \u017fun",  # a long s, which folds to one that English has
        "Reply (fri)", "x" * 100_000, "x" * 38 + "fri", "Buy 1" + "0" * 34 + "24 Dec",
    ],
)  # fmt: skip
def test_what_may_be_no_day_is_found_at_no_line_s_end(line):
    assert day_at_end(line, MONDAY) is None


def test_a_day_begins_at_a_word_and_not_where_the_last_forty_characters_do():
    line = "Read xfri" + " " * 27 + "1 Jan 2027"
    assert line[-40:].startswith("fri ")  # which that day is
    assert day_at_end(line, MONDAY) == (line.index("1 Jan"), date(2027, 1, 1))


@pytest.mark.parametrize(
    ("today", "words", "day"),
    [
        (date(2027, 1, 4), "28 Dec", None),  # over: it says what the title is about
        (date(2027, 1, 1), "24 Dec", None),
        (date(2026, 12, 28), "3 Jan", date(2027, 1, 3)),
        (date(2026, 12, 28), "sun 3 Jan", date(2027, 1, 3)),
        (date(2026, 12, 28), "sat 3 Jan", None),  # which it is not
        (date(2027, 1, 4), "28 Dec 2027", date(2027, 12, 28)),  # who says the year means it
        (date(2027, 1, 4), "2027-12-28", date(2027, 12, 28)),
        (date(2026, 12, 21), "22 Jun", None),  # 182 days ago, and in 183
        (date(2026, 12, 21), "21 Jun", date(2027, 6, 21)),
        (date(2028, 7, 1), "31 Dec", date(2028, 12, 31)),  # as far either way: what is to come
        (date(2028, 2, 20), "29 Feb", date(2028, 2, 29)),
        (date(2028, 3, 1), "29 Feb", None),
        (date(2027, 2, 20), "29 Feb", None),  # there is none near
    ],
)
def test_a_day_without_a_year_at_a_line_s_end_is_the_nearest_one(today, words, day):
    found = day_at_end(f"Plan the audit {words}", today)
    if day is None:  # none is near, or it is over: who reads a title leaves both in it
        assert found is None or found[1] < today
    else:
        assert found == (len("Plan the audit "), day)


@pytest.mark.parametrize("turn", [date(2027, 1, 1), date(2028, 2, 29), date(2027, 2, 28),
                                  date(2027, 7, 1), date(2028, 7, 1)])  # fmt: skip
def test_the_nearest_day_is_found_for_each_day_of_the_year(turn):
    """Held against another way to find it: to walk from today to both sides, a day at a time."""
    for off in range(-4, 5):
        today = turn + timedelta(days=off)
        near = {}
        for away in range(184):
            for day in (today + timedelta(days=away), today - timedelta(days=away)):
                near.setdefault((day.day, day.month), day)
        for at in range(366):
            day = date(2028, 1, 1) + timedelta(days=at)
            line = f"Read it {day.day} {MONTHS[day.month - 1]}"
            found, is_ = day_at_end(line, today), near.get((day.day, day.month))
            assert found == (None if is_ is None else (len("Read it "), is_)), (line, today)


# -- dates as words --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "word", "day"),
    [
        ("@today", "@today", date(2026, 12, 21)),
        ("@yesterday", "@yesterday", date(2026, 12, 20)),
        ("@today-7", "@today-7", date(2026, 12, 14)),
        ("@today-0", "@today-0", MONDAY),
        ("@today-355", "@today-355", date(2025, 12, 31)),
        ("@month", "@month", date(2026, 12, 1)),
        ("@last-month", "@last-month", date(2026, 11, 1)),
        ("  @Today ", "@today", MONDAY),
        ("@TODAY - 7", "@today-7", date(2026, 12, 14)),
        ("@today \u2013 07", "@today-7", date(2026, 12, 14)),  # a dash that a text editor made
        ("@Last-Month", "@last-month", date(2026, 11, 1)),
    ],
)
def test_a_date_word_is_a_day_that_counts_from_the_one_given(typed, word, day):
    assert date_word(typed) == word
    assert day_of_word(word, MONDAY) == day


@pytest.mark.parametrize(
    ("today", "yesterday", "last_month"),
    [
        (date(2027, 1, 1), date(2026, 12, 31), date(2026, 12, 1)),
        (date(2028, 3, 1), date(2028, 2, 29), date(2028, 2, 1)),
        (date(2027, 3, 31), date(2027, 3, 30), date(2027, 2, 1)),
    ],
)
def test_date_words_go_past_the_end_of_a_month_and_of_a_year(today, yesterday, last_month):
    assert day_of_word("@yesterday", today) == yesterday
    assert day_of_word("@last-month", today) == last_month


@pytest.mark.parametrize("word", ["@today-60000", "@today-999999"])
def test_a_date_word_that_goes_back_too_far_is_no_day(word):
    assert date_word(word) == word
    assert day_of_word(word, MONDAY) is None


@pytest.mark.parametrize(
    "typed",
    ["today", "@", "@tomorrow", "@today+1", "@today-", "@today-x", "@yesterday-1", "@month-1",
     "@last month", "@last", "@last-run", "@ today", "@today-7 days", "@today-\u0667",
     "@today-1234567", "@t\u043eday", "@today" * 50_000, ""],
)  # fmt: skip
def test_any_other_text_is_no_date_word(typed):
    assert date_word(typed) is None


@pytest.mark.parametrize(
    "typed",
    ["@yesterdy", "@todya", "@Todayy", "@months", "@last month", "@last_month", "@today+1",
     "@today-", "@today - x", "@yesterday-1", "@month-1"],
)  # fmt: skip
def test_what_is_one_slip_from_a_date_word_is_almost_one(typed):
    assert date_word(typed) is None
    assert almost_date_word(typed)


@pytest.mark.parametrize(
    "text", ["@bob", "@home", "@todo", "@last", "@last-run", "@today's menu", "today", "", "@"]
)
def test_another_text_is_not_almost_a_date_word(text):
    assert not almost_date_word(text)


def test_a_date_word_is_not_almost_one():
    assert not any(almost_date_word(word) for word in DATE_WORDS)


@pytest.mark.parametrize(
    ("typed", "first"),
    [("@yesterdy", "@yesterday"), ("@mnth", "@month"), ("@lastmonth", "@last-month"),
     ("@today+1", "@today"), ("", "@today")],
)  # fmt: skip
def test_the_date_words_there_are_are_told_nearest_first(typed, first):
    said = date_words(typed)
    assert said.startswith(f"{first} ") or said.startswith(f"{first},")
    assert all(word in said for word in DATE_WORDS)
    assert "first of this month" in said and "first of last month" in said


def test_a_typed_day_that_is_a_date_word_is_told_where_those_are_for():
    with pytest.raises(HandlerError) as e:
        parse_day("@today", "due", MONDAY)
    assert e.value.code == "WRONG_WORD" and "`due`" in e.value.message
    assert "date word" in e.value.message and "24 Dec" in e.value.hint


def test_a_day_begins_at_midnight_here_as_the_zone_was_then():
    for day in (date(2026, 1, 15), date(2026, 7, 15)):  # with summer time or without
        at = begins(day)
        assert (at.date(), at.hour, at.minute) == (day, 0, 0)
        assert at.utcoffset() == datetime(day.year, day.month, day.day).astimezone().utcoffset()


@pytest.mark.parametrize("year", [1900, 1969, 1970])
def test_a_day_that_windows_knows_no_zone_of_begins_too(year):
    at = begins(date(year, 1, 1))
    assert at.utcoffset() is not None and at.date() == date(year, 1, 1)
    assert at < begins(date(1970, 1, 3))


@pytest.mark.parametrize("value", [None, 7, 1.5, True, "", "2026-12-24", "bob@acme", "EU"])
def test_a_value_that_is_no_word_is_itself_and_needs_no_mark_to_be(value):
    assert day_given("x", value, MONDAY, who="the bind `x`") == (value, None)
    assert as_own_text(value) == value


def test_a_word_given_is_its_day_and_two_ats_are_a_text():
    given = day_given("x", " @Yesterday", MONDAY, who="the bind `x`")
    assert given == ("2026-12-20", Dated("x", "@yesterday", "2026-12-20"))
    assert day_given("x", "@@today", MONDAY, who="the bind `x`") == ("@today", None)


@pytest.mark.parametrize("text", ["@today", "@@today", "@bob", "  @", "@", "@today+1", "@@@"])
def test_a_text_with_an_at_can_be_given_as_itself(text):
    assert day_given("x", as_own_text(text), MONDAY, who="the bind `x`") == (text, None)


def test_a_text_with_an_at_that_is_no_word_is_refused_with_the_nearest_first():
    with pytest.raises(HandlerError) as e:
        day_given("x", "@last-moth", MONDAY, who="the bind `x`")
    assert e.value.code == "INVALID_PARAMS" and "the bind `x` takes a date word" in e.value.message
    assert "moth" not in e.value.message + e.value.hint and "@@name" in e.value.hint
    assert e.value.hint.startswith("The date words are @last-month ")
