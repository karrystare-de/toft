"""schedule.create: an entry made by hand."""

from __future__ import annotations

import pytest

from toft.core.errors import ErrorCategory

from .conftest import listed, new, ok, refused, rows, seen, show, undo


def test_a_meeting_stands_where_it_was_put(s):
    made = ok(
        s.dispatch(
            "schedule.create", title="Grants review", day="24 Dec", at="14:30", length="45 min"
        )
    )
    assert (made["when"], made["kind"]) == ("Thu 24 Dec 14:30-15:15", "meeting")
    assert (made["day"], made["at"], made["until"]) == ("2026-12-24", "14:30", "15:15")
    assert made["start"] == "2026-12-24T14:30+01:00" and made["notes"] == []
    assert seen(s) == ["2026-12-24 14:30-15:15 Grants review"]
    assert rows("SELECT start, zone, length, last FROM entries") == [
        ("2026-12-24T14:30", "Europe/Oslo", 45, "2026-12-24")
    ]


def test_a_meeting_lasts_an_hour_when_nobody_says(s):
    made = ok(s.dispatch("schedule.create", title="Stand-up", day="tomorrow", at="9"))
    assert made["when"] == "Tue 22 Dec 09:00-10:00"


def test_a_deadline_is_a_moment_or_a_day(s):
    moment = ok(s.dispatch("schedule.create", title="Report", day="wed", at="12:00",
                           kind="deadline"))  # fmt: skip
    day = ok(s.dispatch("schedule.create", title="Tax", day="thu", kind="deadline"))
    assert (moment["when"], day["when"]) == ("Wed 23 Dec 12:00", "Thu 24 Dec, all day")
    assert (moment["length"], day["length"]) == (None, "1 day")


def test_whole_days(s):
    made = ok(s.dispatch("schedule.create", title="Offsite", day="24 Dec", all_day=True,
                         length="3 days"))  # fmt: skip
    assert made["when"] == "Thu 24 Dec to Sat 26 Dec"
    assert seen(s, "26 Dec") == ["2026-12-24 all day Offsite"]
    one = ok(s.dispatch("schedule.create", title="Holiday", day="25 Dec", all_day=True))
    assert one["when"] == "Fri 25 Dec, all day"


@pytest.mark.parametrize(
    ("given", "param", "says"),
    [
        ({"day": "31 Feb"}, "day", "28 Feb"),
        ({"day": "someday"}, "day", "24 Dec"),
        ({"day": "2026-12-24", "at": "25:00"}, "at", "14:30"),
        ({"at": None}, "at", "--all-day"),
        ({"length": "a while"}, "length", "45 min"),
        ({"length": "1"}, "length", "1 h"),
        ({"length": "2 days"}, "length", "--all-day"),
        ({"all_day": True}, "at", "one of the two"),
        ({"all_day": True, "at": None, "length": "2 h"}, "length", "2 days"),
        ({"kind": "deadline", "length": "1 h"}, "length", "time_block"),
        ({"repeat": "every blue moon"}, "repeat", "FREQ=DAILY"),
        ({"repeat": "FREQ=WEEKLY;INTERVAL=2"}, "repeat", "every second"),
        ({"repeat": "FREQ=DAILY;UNTIL=20261201"}, "repeat", "later UNTIL"),
        ({"day": "9999-12-31"}, "day", "2026-12-24"),
        ({"clock": "Oslo time"}, "clock", "America/New_York"),
        ({"clock": "Europe/Osl"}, "clock", "Europe/Oslo"),
        ({"title": " "}, "title", ""),
        ({"title": "Two\nlines"}, "title", ""),
        ({"title": "personal:Mine"}, "title", "personal"),
    ],
)
def test_what_is_no_entry_is_refused_with_how_to_say_it(s, given, param, says):
    call = {"title": "Review", "day": "24 Dec", "at": "14:30", **given}
    result = s.dispatch("schedule.create", **{k: v for k, v in call.items() if v is not None})
    assert result.errors[0].hint and says in result.errors[0].hint
    assert result.errors[0].category is not ErrorCategory.INTERNAL
    assert result.errors[0].param == param
    assert listed(s) == []


def test_a_time_the_night_has_not_got_is_refused(s, clock):
    error = refused(
        s.dispatch("schedule.create", title="Backup", day="2027-03-28", at="02:30"),
        "INVALID_PARAMS",
    )
    assert "there is no 02:30 on Sun 28 Mar 2027" in error.message and "03:30" in error.hint


def test_a_time_that_comes_twice_is_the_first_and_says_so(s, clock):
    clock.on("2026-10-20")
    made = ok(s.dispatch("schedule.create", title="Backup", day="2026-10-25", at="02:30"))
    assert made["start"] == "2026-10-25T02:30+02:00"
    assert "comes twice" in made["notes"][0] and "first" in made["notes"][0]


def test_a_length_over_a_change_of_the_clocks_says_when_it_ends(s):
    made = ok(s.dispatch("schedule.create", title="Watch", day="2027-03-27", at="22:00",
                         length="8 h"))  # fmt: skip
    assert made["until"] == "07:00" and "it ends at 07:00" in made["notes"][0]


def test_an_entry_that_goes_by_another_clock(s):
    made = ok(s.dispatch("schedule.create", title="Call", day="2027-03-08", at="10:00",
                         repeat="weekly", clock="America/New_York"))  # fmt: skip
    assert (made["at"], made["clock"], made["clock_at"]) == ("16:00", "America/New_York", "10:00")
    week = "2027-03-15..2027-03-21"
    assert seen(s, week) == ["2027-03-15 15:00-16:00 Call"]  # they changed their clocks before us


def test_a_computer_that_travels_shows_the_same_moment(s, clock):
    new(s, "Call")
    clock.travel("Asia/Ho_Chi_Minh")
    assert seen(s) == ["2026-12-24 20:30-21:15 Call"]


def test_a_series_is_there_on_every_day_it_falls_on(s):
    new(s, "Stand-up", "21 Dec", repeat="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", at="9:30")
    assert [line[:10] for line in seen(s, "next week")] == [
        f"2026-12-{day}" for day in range(28, 32)
    ] + ["2027-01-01"]
    assert len(listed(s, "2027-03-01..2027-03-31")) == 23


def test_a_first_day_the_rule_does_not_fall_on_is_told(s):
    made = ok(s.dispatch("schedule.create", title="Yoga", day="21 Dec", at="18:00",
                         repeat="FREQ=WEEKLY;BYDAY=TH"))  # fmt: skip
    assert seen(s) == ["2026-12-21 18:00-19:00 Yoga", "2026-12-24 18:00-19:00 Yoga"]
    assert "none of its rule's" in made["notes"][0]


def test_it_is_about_what_it_was_linked_to(s):
    plan = new(s, "The plan")
    id_ = new(s, "Talk", about=["The plan"])
    links = show(s, id_)["links"]
    assert [(link["type"], link["id"]) for link in links] == [("related_to", plan)]
    refused(s.dispatch("schedule.create", title="Talk", day="fri", at="9", about=["Nothing"]),
            "ARTIFACT_NOT_FOUND")  # fmt: skip
    assert len(listed(s)) == 2


def test_making_one_is_undone(s):
    made = ok(s.dispatch("schedule.create", title="Oops", day="fri", at="9"))
    undo(s, made)
    assert listed(s) == [] and rows("SELECT * FROM entries") == []
    assert rows("SELECT * FROM artifacts WHERE type = 'schedule_entry'", module="artifacts") == []


def test_no_word_of_the_owners_is_in_the_run_history(s):
    new(s, "Distinctive title", description="Distinctive text")
    refused(s.dispatch("schedule.show", entry="Distinctive titel"), "ENTRY_NOT_FOUND")
    kept = str(rows("SELECT * FROM runs", module="runs"))
    assert "Distinctive" not in kept


def test_a_secret_in_the_text_is_refused_and_a_meetings_address_is_not(s):
    refused(s.dispatch("schedule.create", title="A", day="fri", at="9",
                       description="password=Hunter22secret"), "SECRET_IN_TEXT")  # fmt: skip
    zoom = "Join: https://us02web.example/j/8123?pwd=Q2FybGFhbmRCb2IrVGhy.1\nMeeting ID: 812"
    id_ = new(s, "B", description=zoom)
    shown = show(s, id_)
    assert shown["join"] == "https://us02web.example/j/8123?pwd=Q2FybGFhbmRCb2IrVGhy.1"
    assert shown["description"] == zoom
    assert listed(s)[0]["join"] == shown["join"]
