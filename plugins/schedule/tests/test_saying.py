"""schedule.read: what is typed of when an entry is, as the page says it while it is typed."""

from __future__ import annotations

import pytest

from .conftest import new, ok, refused, remove, runs, show, update


def read(s, **given):
    return ok(s.dispatch("schedule.read", **given))


def test_what_is_typed_for_a_new_entry(s):
    said = read(s, day="fri", at="14:30", length="1:30")
    assert (said["when"], said["day"], said["wrong"]) == ("Fri 25 Dec 14:30-16:00", "2026-12-25",
                                                          None)  # fmt: skip
    assert read(s, day="fri", kind="deadline")["when"] == "Fri 25 Dec, all day"


@pytest.mark.parametrize(
    ("given", "param"),
    [
        ({"at": "10:00"}, "day"),
        ({"day": "someday", "at": "10:00"}, "day"),
        ({"day": "fri"}, "at"),
        ({"day": "fri", "at": "25:00"}, "at"),
        ({"day": "fri", "at": "10:00", "length": "long"}, "length"),
        ({"day": "28 Mar 2027", "at": "02:30"}, "at"),
        ({"day": "fri", "at": "10:00", "repeat": "FREQ=WEEKLY;INTERVAL=2"}, "repeat"),
        ({"day": "fri", "at": "10:00", "repeat": "weekly", "clock": "Oslo"}, "clock"),
    ],
)
def test_what_is_wrong_is_said_of_its_param_with_how_to_write_it(s, given, param):
    wrong = read(s, **given)["wrong"]
    assert wrong["param"] == param and wrong["message"] and wrong["hint"]


def test_what_comes_next_is_not_the_one_that_is_typed(s):
    """Also where it lasts into the next day, or into the next one of its series."""
    said = read(s, day="24 Dec", at="22:00", length="26 h", repeat="weekly")
    assert said["coming"] == ["2026-12-31", "2027-01-07", "2027-01-14"]
    said = read(s, day="24 Dec", all_day=True, length="3 days", repeat="daily")
    assert said["coming"] == ["2026-12-25", "2026-12-26", "2026-12-27"]


def test_a_rule_is_said_with_the_days_it_falls_on_next(s):
    said = read(s, day="24 Dec", at="10:00", repeat="weekly")
    assert (said["repeat"], said["repeats"]) == ("FREQ=WEEKLY;BYDAY=TH", "every Thu")
    assert said["coming"] == ["2026-12-31", "2027-01-07", "2027-01-14"]
    other = read(s, day="24 Dec", at="10:00", repeat="FREQ=WEEKLY;BYDAY=FR")
    assert "none of its rule's" in other["notes"][0]


@pytest.mark.parametrize(
    ("day", "rule", "note"),
    [
        ("2027-01-31", "monthly", "a month with no 31st has no day of it"),
        ("2027-01-29", "monthly", "a month with no 29th has no day of it"),
        ("2028-02-29", "yearly", "a year with no 29 Feb has no day of it"),
        ("2027-01-28", "monthly", None),
        ("2027-01-31", "FREQ=MONTHLY;BYMONTHDAY=-1", None),
        ("2027-03-31", "yearly", None),
        ("2027-01-31", "weekly", None),
    ],
)
def test_a_day_that_not_every_month_has_is_told(s, day, rule, note):
    """Nobody finds out in February that a meeting on each 31st is on in seven months."""
    said = read(s, day=day, at="10:00", repeat=rule)
    made = ok(s.dispatch("schedule.create", title="It", day=day, at="10:00", repeat=rule))
    assert said["notes"] == made["notes"]
    assert [one.split(":")[0] for one in made["notes"]] == ([] if note is None else [note])


def test_a_series_that_is_put_on_such_a_day_says_so(s):
    id_ = new(s, "It", "2027-01-28", repeat="monthly")
    asks = {"entry": id_, "on": "2027-01-28", "every": True, "day": "2027-01-31"}
    said = read(s, **asks)["notes"]
    assert "a month with no 31st" in said[0]
    assert ok(s.dispatch("schedule.update", **asks))["notes"] == said
    # another title changes no day, and one day alone is no rule's
    assert ok(s.dispatch("schedule.update", entry=id_, every=True, title="That"))["notes"] == []
    one = s.dispatch("schedule.update", entry=id_, on="2027-01-31", day="2027-01-30")
    assert ok(one)["notes"] == []


def test_a_clock_change_is_said_with_when_it_ends(s):
    said = read(s, day="27 Mar 2027", at="22:00", length="8 h")
    assert said["until"] == "07:00"
    assert said["notes"] == ["the clocks go forward while it lasts: it ends at 07:00"]


def test_what_is_on_at_the_same_time_is_named(s, personal):
    new(s, "Standup", at="14:00", length="45 min")
    new(s, "Right after", at="15:30")
    new(s, "Payday", all_day=True)
    new(s, "Report", kind="deadline", at="14:45")
    new(personal, "Dentist", at="15:00", length="30 min")
    said = read(s, day="24 Dec", at="14:30", length="1 h")["beside"]
    assert [(one["title"], one["when"], one["level"]) for one in said] == [
        ("Standup", "Thu 24 Dec 14:00-14:45", "tenant"),
        ("personal:Dentist", "Thu 24 Dec 15:00-15:30", "personal"),
    ]
    assert read(s, day="24 Dec", at="16:15", length="1 h")["beside"] == []


def test_what_takes_no_time_is_at_nobody_s_time(s):
    new(s, "Lunch is served", at="14:00", length="2 h", free=True)
    id_ = new(s, "Standup", at="14:30")
    typed = {"day": "24 Dec", "at": "14:30", "length": "1 h"}
    assert [one["title"] for one in read(s, **typed)["beside"]] == ["Standup"]
    assert read(s, **typed, free=True)["beside"] == []
    new(s, "Beside it", at="14:45")
    assert read(s, entry=id_)["beside"] != [] and read(s, entry=id_, free=True)["beside"] == []


def test_what_a_change_would_make_of_an_entry(s):
    id_ = new(s)
    said = read(s, entry=id_, at="15:00")
    assert (said["when"], said["beside"]) == ("Thu 24 Dec 15:00-15:45", [])  # not itself


def test_what_a_change_of_one_day_or_of_every_one_would_be(s):
    id_ = new(s, repeat="weekly")
    update(s, id_, on="31 Dec", at="9:00")
    one = read(s, entry=id_, on="2027-01-07", day="8 Jan")
    assert (one["when"], one["stays"]) == ("Fri 8 Jan 2027 14:30-15:15", [])
    every = read(s, entry=id_, on="2027-01-07", every=True, day="8 Jan")
    assert every["repeats"] == "every Fri" and every["coming"][0] == "2027-01-15"
    assert every["stays"] == ["Thu 31 Dec 09:00-09:45 was changed by itself, and stays there"]
    wrong = read(s, entry=id_, on="2027-01-07", repeat="daily")["wrong"]
    assert wrong["param"] == "repeat"
    refused(s.dispatch("schedule.read", entry=id_, at="15:00"), "ENTRY_REPEATS")


def test_it_changes_nothing_and_is_no_run(s):
    id_ = new(s)
    before = runs()
    read(s, entry=id_, at="15:00", length="2 h")
    assert runs() == before and show(s, id_)["at"] == "14:30"


def test_the_day_that_was_opened_is_gone_by_now(s):
    id_ = new(s, repeat="weekly")
    remove(s, id_, on="31 Dec")
    assert read(s, entry=id_, on="31 Dec", at="9:00")["wrong"]["param"] == "on"
