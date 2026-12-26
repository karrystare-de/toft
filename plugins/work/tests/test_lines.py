"""The words at a line's end that are read, and those that stay in the title."""

from __future__ import annotations

import pytest

from .conftest import ok, refused

FRI, HIGH, ORACLE = "2026-12-25", "high", ["oracle"]


def read(s, line, **given):
    """What is read of `line`: its title, day, priority and tags."""
    said = ok(s.read("work.read_line", line=line, **given))
    return said["title"], said["due"], said["priority"], said["tags"]


@pytest.mark.parametrize(
    ("line", "title", "due", "priority", "tags"),
    [
        ("Ask the DBA fri !high #oracle", "Ask the DBA", FRI, HIGH, ORACLE),
        ("Ask the DBA #oracle fri !high", "Ask the DBA", FRI, HIGH, ORACLE),
        ("Ask the DBA !HIGH #oracle fri", "Ask the DBA", FRI, HIGH, ORACLE),
        ("Ask the DBA", "Ask the DBA", None, None, []),
        ("Ask the DBA fri", "Ask the DBA", FRI, None, []),
        ("Ask the DBA, fri", "Ask the DBA", FRI, None, []),
        ("Ask the DBA; fri", "Ask the DBA", FRI, None, []),
        # letters that were typed as two characters are kept as one, as in any title
        ("Ho\u0309i DBA fri #vie\u0323\u0302c", "H\u1ecfi DBA", FRI, None, ["vi\u1ec7c"]),
        ("Ask the DBA mon", "Ask the DBA", "2026-12-28", None, []),  # today is one: a week on
        ("Ask the DBA next week !low", "Ask the DBA", "2026-12-28", "low", []),
        ("Ask the DBA thu 24 Dec !normal", "Ask the DBA", "2026-12-24", "normal", []),
        ("Ask the DBA 24 Dec 2027", "Ask the DBA", "2027-12-24", None, []),
        ("Ask the DBA 2027-01-08", "Ask the DBA", "2027-01-08", None, []),
        ("Ask the DBA today", "Ask the DBA", "2026-12-21", None, []),
        ("Tune it #oracle/performance #q3", "Tune it", None, None, ["oracle/performance", "q3"]),
        ("Tune it #oracle, #DBA, #Oracle", "Tune it", None, None, ["oracle", "DBA"]),
        ("Sửa báo cáo #tiếng-việt fri", "Sửa báo cáo", FRI, None, ["tiếng-việt"]),
        ("Learn C# fri", "Learn C#", FRI, None, []),
        ("Fix #1234 fri #oracle", "Fix #1234", FRI, None, ORACLE),
        ("Order  66 fri", "Order  66", FRI, None, []),  # what is left stays as it was typed
        ("Ask the DBA fri\nabout 48 h !high", "Ask the DBA", FRI, None, []),  # its first line
        ("Reply by fri !high", "Reply by fri", None, HIGH, []),
        ("Fri !high", "Fri", None, HIGH, []),
        ("24 Dec !high", "24 Dec", None, HIGH, []),
        ("#oracle #dba", "#oracle", None, None, ["dba"]),
    ],
)  # fmt: skip
def test_a_day_a_priority_and_tags_are_read_in_any_order(s, line, title, due, priority, tags):
    assert read(s, line) == (title, due, priority, tags)


@pytest.mark.parametrize(
    "line",
    [
        "", "Order 66", "Fix #1234", "Plan for May", "Meet Fri", "C#", "Learn C#", "Raise it 50% !",
        "Read https://example.com/a#part", "Read #", "Read #oracle/", "Read #/a", "Read #a//b",
        "Read #a.b", "Look at it !!", "Look at it !hi", "Look at it high!",
        "fri", "24 Dec", "thu 24 Dec", "next week", "!high", "#oracle", "today",
        "Mua cá thu", "Mua cá ngon thu", "Ask fri about the lock", "Set !high up",
        "Ask #oracle about the lock",
        "Reply by fri", "Reply By fri", "Report for 24 Dec", "Notes of the meeting on fri",
        "Clean up next fri", "Read the alerts every mon", "Read what came last fri",
        "Put it in the sun", "Meeting notes - 24 Dec", "Deadline: fri", "News of today",
        "Look into #oracle", "Read the report 1 Dec",  # that day is over
        "Work sat, sun", "Move it from thu to fri", "Meet thu fri", "Set it !high !low",
        "Pay the bill fri 14:00", "Reply tue 24 Dec",
    ],
)  # fmt: skip
def test_what_is_in_doubt_stays_in_the_title(s, line):
    assert read(s, line) == (line, None, None, [])


@pytest.mark.parametrize(
    "words",
    [
        "a an the this that these those my our your his her its their every each next last past",
        "by for on of in at to into from until till since before after about with without within",
        "through between during against and or nor but than as is are was be vs via per not no",
        "- \u2013 \u2014 & + / = > < | \u2192",
    ],
)
def test_a_day_belongs_to_a_word_that_leads_to_it(s, words):
    for word in words.split():
        for line in (f"Close it {word} tomorrow", f"Close it {word.upper()} tomorrow"):
            assert read(s, line)[:2] == (line, None)


def test_of_two_days_neither_is_read_and_the_rest_is(s):
    assert read(s, "Meet thu #oracle fri !high") == ("Meet thu fri", None, HIGH, ORACLE)
    assert read(s, "Meet !low #oracle fri !high") == ("Meet !low !high", FRI, None, ORACLE)


def test_what_its_writer_put_back_stays_in_the_title_as_it_stands(s):
    line = "Ask the DBA fri !high #oracle"
    assert read(s, line, keep=["fri"]) == ("Ask the DBA fri", None, HIGH, ORACLE)
    assert read(s, line, keep=["#oracle"]) == ("Ask the DBA #oracle", FRI, HIGH, [])
    assert read(s, line, keep=["#oracle", "fri"]) == ("Ask the DBA fri #oracle", None, HIGH, [])
    assert read(s, line, keep=["fri", "!high", "#oracle"]) == (line, None, None, [])
    assert read(s, line, keep=["Fri", "#ORACLE"]) == ("Ask the DBA fri #oracle", None, HIGH, [])
    capitals = "Ask the DBA Thu, 24 Dec !High"  # as `read` says them, and as they are typed
    assert read(s, capitals, keep=["Thu, 24 Dec", "!High"]) == (capitals, None, None, [])
    assert read(s, line, keep=["thu", "Ask"]) == ("Ask the DBA", FRI, HIGH, ORACLE)
    assert read(s, "Ask Ann, fri #q3", keep=["fri"]) == ("Ask Ann, fri", None, None, ["q3"])
    # of two days one is put back: the other is the only one
    assert read(s, "Meet thu fri", keep=["thu"]) == ("Meet thu", FRI, None, [])


@pytest.mark.parametrize(
    ("line", "title", "due"),
    [
        ("Check the load 28 Dec", "Check the load 28 Dec", None),  # a week ago, not in a year
        ("Check the load 24 Dec !high", "Check the load 24 Dec", None),
        ("Check the load 11 Jan", "Check the load", "2027-01-11"),
        ("Check the load 28 Dec 2027", "Check the load", "2027-12-28"),
    ],
)
def test_a_day_that_went_before_new_year_is_over(s, clock, line, title, due):
    clock.set(2027, 1, 4)
    assert read(s, line)[:2] == (title, due)


@pytest.mark.parametrize(
    ("line", "keep"),
    [("Read it #vi\u1ec7c", "#vie\u0323\u0302c"), ("Meet Thu, 24  Dec.", "thu 24 dec"),
     ("Meet thu 24 Dec", "Thu, 24 Dec")],
)  # fmt: skip
def test_words_stay_however_they_are_typed(s, line, keep):
    """A keyboard may type a letter and its marks each by itself."""
    assert read(s, line, keep=[keep]) == (line, None, None, [])


def test_each_word_that_was_read_is_said_as_it_was_typed(s):
    said = ok(s.read("work.read_line", line="Ask the DBA Thu, 24 Dec !High #oracle"))
    assert said["read"] == [
        {"what": "day", "words": "Thu, 24 Dec", "value": "2026-12-24"},
        {"what": "priority", "words": "!High", "value": "high"},
        {"what": "tag", "words": "#oracle", "value": "oracle"},
    ]
    assert ok(s.read("work.read_line", line="Ask the DBA"))["read"] == []
    commas = ok(s.read("work.read_line", line="Ask the DBA fri, !high, #Oracle,"))
    assert [one["words"] for one in commas["read"]] == ["fri", "!high", "#Oracle"]


def test_a_note_hears_of_the_day_that_stays_in_its_title(s):
    """Only a task has a day or a priority: a note that ends in one is told so, and keeps the
    words (ticket 59)."""
    said = ok(s.read("work.read_line", line="Notes fri !high #oracle", leave=["day", "priority"]))
    assert (said["title"], said["tags"]) == ("Notes fri !high", ORACLE)
    assert (said["due"], said["priority"]) == (None, None)
    assert [(one["words"], one["value"]) for one in said["left"]] == [("fri", FRI), ("!high", HIGH)]
    assert [one["words"] for one in said["read"]] == ["#oracle"]


@pytest.mark.parametrize(("line", "words"), [("Notes fri", ["fri"]), ("Notes", [])])
def test_a_note_hears_of_its_day_also_when_nothing_else_is_read(s, line, words):
    said = ok(s.read("work.read_line", line=line, leave=["day", "priority"]))
    assert (said["title"], said["due"], said["read"]) == (line, None, [])
    assert [one["words"] for one in said["left"]] == words


def test_a_tag_that_can_t_be_kept_stays_in_the_title(s):
    for tag in ("#" + "a" * 101, "#ghp_" + "a1B2" * 9):
        assert read(s, f"Ask the DBA {tag}") == (f"Ask the DBA {tag}", None, None, [])


def test_a_line_of_marks_alone_is_read_in_no_time(s):
    line = "Ask " + "#a " * 60_000
    title, _, _, tags = read(s, line)
    assert (title, tags) == ("Ask", ["a"])
    assert read(s, "x" * 200_000)[1:] == (None, None, [])


def test_reading_a_line_is_no_run_and_keeps_no_word_of_it(s):
    ok(s.read("work.read_line", line="Call Atreyu fri", keep=["Morla"]))
    refused(s.read("work.read_line", line="Call Atreyu fri", leave=["title"]), "INVALID_PARAMS")
    assert ok(s.read("runs.list", all=True))["runs"] == []


def test_a_line_is_read_on_the_day_it_is_asked_for(s):
    said = ok(s.read("work.read_line", line="Ask the DBA fri", read_on="2026-01-05"))
    assert (said["due"], said["read_on"]) == ("2026-01-09", "2026-01-05")
