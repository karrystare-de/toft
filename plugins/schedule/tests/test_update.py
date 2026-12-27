"""schedule.update, remove and put_back: an entry that is changed, one day of it or every one."""

from __future__ import annotations

import sqlite3

import pytest

from .conftest import everything, listed, new, ok, refused, remove, rows, seen, show, undo, update
from .files import event

NEXT = "2026-12-28..2027-01-10"
NEW_YORK, KOLKATA = "America/New_York", "Asia/Kolkata"


def days(s, when: str = "month") -> list[str]:
    return [f"{one['day'][5:]} {one['at']}" for one in listed(s, when)]


@pytest.fixture
def weekly(s) -> str:
    """A meeting on Thursdays at 14:30 for 45 minutes, from 3 December to the last of January."""
    return new(s, "Grants review", "2026-12-03", repeat="FREQ=WEEKLY;BYDAY=TH;UNTIL=20270128")


# -- one that does not repeat --------------------------------------------------------------------


def test_what_is_not_given_stays(s):
    id_ = new(s)
    assert update(s, id_, at="15:00")["when"] == "Thu 24 Dec 15:00-15:45"
    assert update(s, id_, length="1 h")["when"] == "Thu 24 Dec 15:00-16:00"
    assert update(s, id_, day="fri")["when"] == "Fri 25 Dec 15:00-16:00"
    changed = update(s, id_, title="Grants", kind="time_block", description="In room 4")
    assert (changed["when"], changed["changed"]) == ("Fri 25 Dec 15:00-16:00", True)
    shown = show(s, id_)
    assert (shown["title"], shown["kind"], shown["description"]) == (
        "Grants", "time_block", "In room 4",
    )  # fmt: skip


def test_a_change_that_changes_nothing_is_none(s):
    id_ = new(s)
    same = update(s, id_, at="14:30", title="Grants review")
    assert same["changed"] is False and "undo" not in same
    refused(s.dispatch("schedule.update", entry=id_), "INVALID_PARAMS")


def test_whole_days_and_a_time_become_each_other(s):
    id_ = new(s)
    assert update(s, id_, all_day=True)["when"] == "Thu 24 Dec, all day"
    assert update(s, id_, length="2 days")["when"] == "Thu 24 Dec to Fri 25 Dec"
    error = refused(s.dispatch("schedule.update", entry=id_, all_day=False), "INVALID_PARAMS")
    assert "`at`" in error.message
    # a time alone says that it has one
    assert update(s, id_, at="10:00")["when"] == "Thu 24 Dec 10:00-11:00"


def test_a_deadline_has_no_length_and_a_meeting_has_one(s):
    id_ = new(s)
    assert update(s, id_, kind="deadline")["when"] == "Thu 24 Dec 14:30"
    assert update(s, id_, kind="meeting")["when"] == "Thu 24 Dec 14:30-15:30"
    refused(s.dispatch("schedule.update", entry=id_, kind="deadline", length="1 h"),
            "INVALID_PARAMS")  # fmt: skip
    offsite = new(s, "Offsite", all_day=True, length="3 days")
    assert update(s, offsite, kind="deadline")["when"] == "Thu 24 Dec, all day"


def test_a_new_length_moves_no_start_where_the_night_has_no_such_hour(s):
    id_ = new(s, "Backup", "2027-03-27", at="02:30", repeat="daily")
    longer = update(s, id_, on="2027-03-28T02:30", length="1 h")
    assert longer["when"] == "Sun 28 Mar 2027 03:30-04:30"
    longer = update(s, id_, every=True, length="30 min")
    assert rows("SELECT start, length FROM entries") == [("2027-03-27T02:30", 30)]
    assert longer["stays"] == ["Sun 28 Mar 2027 03:30-04:30 was changed by itself, and stays there"]
    longer = update(s, id_, on="2027-03-28", every=True, length="30 min")
    assert (longer["when"], longer["stays"]) == ("Sun 28 Mar 2027 03:30-04:00", [])


def test_it_is_changed_only_as_it_was_seen(s):
    id_ = new(s)
    edit = show(s, id_)["edit"]
    update(s, id_, at="15:00", seen=edit)
    error = refused(
        s.dispatch("schedule.update", entry=id_, at="16:00", seen=edit), "ENTRY_CHANGED"
    )
    assert "toft schedule show" in error.hint
    refused(s.dispatch("schedule.remove", entry=id_, seen=edit), "ENTRY_CHANGED")
    assert seen(s) == ["2026-12-24 15:00-15:45 Grants review"]


def test_what_it_is_about_is_changed_with_it(s):
    plan, notes = new(s, "The plan"), new(s, "The notes")
    id_ = new(s, "Talk", about=["The plan"])

    def about() -> list[str]:
        return [link["id"] for link in show(s, id_)["links"]]

    changed = update(s, id_, about=["The notes"])
    assert about() == [notes] and changed["changed"]
    undo(s, changed)
    assert about() == [plan]
    update(s, id_, about=["none"])
    assert about() == []


# -- one that repeats ----------------------------------------------------------------------------


def test_a_series_is_changed_only_by_who_says_which(s, weekly):
    for operation, given in (("update", {"at": "15:00"}), ("remove", {})):
        error = refused(s.dispatch(f"schedule.{operation}", entry=weekly, **given), "ENTRY_REPEATS")
        assert "--on 2026-12-24" in error.hint and "--every" in error.hint
    assert days(s) == ["12-03 14:30", "12-10 14:30", "12-17 14:30", "12-24 14:30", "12-31 14:30"]


def test_one_day_alone(s, weekly):
    moved = update(s, weekly, on="24 Dec", day="23 Dec", at="10:00", title="Grants, early")
    assert moved["when"] == "Wed 23 Dec 10:00-10:45" and moved["one_day"]
    assert seen(s) == ["2026-12-23 10:00-10:45 Grants, early"]
    assert seen(s, "31 Dec") == ["2026-12-31 14:30-15:15 Grants review"]
    # it is named by where it is now, and by its day and time in the series
    assert update(s, weekly, on="23 Dec", at="11:00")["when"] == "Wed 23 Dec 11:00-11:45"
    assert update(s, weekly, on="2026-12-24T14:30", at="12:00")["at"] == "12:00"
    error = refused(s.dispatch("schedule.update", entry=weekly, on="24 Dec", at="9"),
                    "NOT_ON_THAT_DAY")  # fmt: skip
    assert "Wed 23 Dec 12:00-12:45 now: --on 2026-12-23" in error.hint


def test_a_day_that_is_like_the_others_again_is_none_of_its_own(s, weekly):
    update(s, weekly, on="24 Dec", at="16:00", title="Late")
    update(s, weekly, on="24 Dec", at="14:30", title="Grants review")
    assert rows("SELECT * FROM days") == []


def test_a_day_s_own_time_that_it_takes_stays_when_every_one_takes_none(s, weekly):
    """`free` of a day is its own only where it isn't the series': also when that is the other
    way round."""
    update(s, weekly, on="24 Dec", free=False)
    assert rows("SELECT * FROM days") == []
    update(s, weekly, every=True, free=True)
    update(s, weekly, on="24 Dec", free=False)
    assert rows("SELECT day, free FROM days") == [("2026-12-24", 0)]
    held = everything()
    late = update(s, weekly, on="24 Dec", at="16:00")
    assert rows("SELECT free, start FROM days") == [(0, "2026-12-24T16:00")]
    undo(s, late)
    assert everything() == held
    put_back = ok(s.dispatch("schedule.put_back", entry=weekly, on="24 Dec"))
    assert rows("SELECT * FROM days") == [] and show(s, weekly, on="24 Dec")["free"]
    undo(s, put_back)
    assert everything() == held


def test_a_day_that_was_taken_out_keeps_nothing_of_its_own(s, weekly):
    """By the catalog itself: such a row would come back otherwise than its series."""
    remove(s, weekly, on="24 Dec")
    for column, value in (("free", 0), ("title", "Late"), ("description", "")):
        with pytest.raises(sqlite3.IntegrityError):
            rows(f"UPDATE days SET {column} = ?", value)


def test_only_the_whole_has_a_rule_and_links(s, weekly):
    for given in ({"repeat": "daily"}, {"about": ["Grants review"]}):
        error = refused(s.dispatch("schedule.update", entry=weekly, on="24 Dec", **given),
                        "INVALID_PARAMS")  # fmt: skip
        assert "--every" in error.hint


def test_every_one_goes_as_far_as_the_one_it_is_seen_from(s, weekly):
    moved = update(s, weekly, on="24 Dec", every=True, day="fri", at="9:00")
    assert moved["when"] == "Fri 25 Dec 09:00-09:45"
    assert days(s) == ["12-04 09:00", "12-11 09:00", "12-18 09:00", "12-25 09:00"]
    # and its last day goes with it: 28 January was the last Thursday, 29 January is the last Friday
    assert days(s, "2027-01-20..2027-03-31") == ["01-22 09:00", "01-29 09:00"]
    assert rows("SELECT repeat, last FROM entries") == [
        ("FREQ=WEEKLY;BYDAY=FR;UNTIL=20270129", "2027-01-29")
    ]


@pytest.mark.parametrize(
    ("today", "to", "first", "said"),
    [
        ("2026-12-21", "fri", "2026-12-04", "Thu 24 Dec, and every one, 1 day on"),
        ("2026-12-21", "tue", "2026-12-01", "Thu 24 Dec, and every one, 2 days back"),
        ("2026-12-21", "thu", "2026-12-03", "Thu 24 Dec, and every one, stays on its day"),
        # on a Thursday `thu` is the next one, and the one of today isn't over
        ("2026-12-24", "thu", "2026-12-03", "Thu 31 Dec, and every one, stays on its day"),
        ("2026-12-24", "fri", "2026-12-04", "Thu 24 Dec, and every one, 1 day on"),
        ("2026-12-25", "fri", "2026-12-04", "Thu 31 Dec, and every one, 1 day on"),
        # a date: the one before it goes there, and none is passed
        ("2026-12-21", "8 Jan", "2026-12-04", "Thu 7 Jan 2027, and every one, 1 day on"),
        ("2026-12-21", "2026-12-04", "2026-12-04", "Thu 3 Dec, and every one, 1 day on"),
        ("2026-12-21", "2026-12-01", "2026-12-01", "Thu 3 Dec, and every one, 2 days back"),
        ("2027-01-30", "sun", "2026-12-06", "Thu 28 Jan, and every one, 3 days on"),
    ],
)
def test_without_a_day_every_one_is_counted_from_the_next(s, clock, weekly, today, to, first, said):
    """From the first one of the series, three weeks were lost, and nothing said so."""
    clock.on(today)
    asks = {"entry": weekly, "every": True, "day": to}
    form = ok(s.dispatch("schedule.read", **asks))
    changed = update(s, weekly, every=True, day=to)
    assert (changed["notes"], form["notes"], form["when"]) == ([said], [said], changed["when"])
    assert rows("SELECT start FROM entries") == [(f"{first}T14:30",)]
    assert len(listed(s, "2026-12-01..2027-02-28")) == 9
    # from a day it was said already
    assert update(s, weekly, on=changed["day"], every=True, day="2027-02-01")["notes"] == []


def test_the_next_day_counts_whatever_became_of_it_by_itself(s, weekly):
    update(s, weekly, on="24 Dec", at="15:00")
    update(s, weekly, every=True, day="fri")
    assert days(s, "2026-12-01..2027-01-31") == [
        "12-04 14:30", "12-11 14:30", "12-18 14:30", "12-24 15:00", "01-01 14:30", "01-08 14:30",
        "01-15 14:30", "01-22 14:30", "01-29 14:30",
    ]  # fmt: skip


def test_every_one_takes_along_the_day_it_is_seen_from(s, weekly):
    """The very one that was picked up stayed on Thursday, and the answer named a Friday on which
    nothing was."""
    update(s, weekly, on="24 Dec", at="15:00")
    update(s, weekly, on="31 Dec", at="16:00")
    remove(s, weekly, on="17 Dec")
    before = everything()
    asks = {"on": "24 Dec", "every": True, "day": "fri"}
    form = ok(s.dispatch("schedule.read", entry=weekly, **asks))
    changed = update(s, weekly, **asks)
    assert changed["when"] == form["when"] == "Fri 25 Dec 15:00-15:45"
    assert (
        changed["notes"]
        == form["notes"]
        == ["it keeps a time of its own: as the others it would be Fri 25 Dec 14:30-15:15"]
    )
    assert (
        changed["stays"]
        == form["stays"]
        == ["Thu 31 Dec 16:00-16:45 was changed by itself, and stays there"]
    )
    assert days(s, "2026-12-10..2027-01-08") == [
        "12-11 14:30", "12-25 15:00", "12-31 16:00", "01-08 14:30",
    ]  # fmt: skip
    undo(s, changed)
    assert everything() == before


@pytest.mark.parametrize(
    ("own", "asks", "when", "left"),
    [
        # a new time is that one's too: it is as the others again
        ({"at": "15:00"}, {"at": "16:00"}, "Thu 24 Dec 16:00-16:45", 0),
        ({"at": "15:00"}, {"day": "fri", "at": "14:30"}, "Fri 25 Dec 14:30-15:15", 0),
        ({"at": "15:00"}, {"length": "2 h"}, "Thu 24 Dec 15:00-17:00", 1),
        ({"at": "15:00"}, {"all_day": True}, "Thu 24 Dec, all day", 0),
        # it was on another day by itself, and is where it is put
        ({"day": "23 Dec", "at": "10:00"}, {"day": "22 Dec"}, "Tue 22 Dec 10:00-10:45", 1),
        ({"day": "23 Dec"}, {"day": "24 Dec"}, "Thu 24 Dec 14:30-15:15", 0),
        ({"day": "23 Dec"}, {"at": "9:00"}, "Wed 23 Dec 09:00-09:45", 1),
        ({"all_day": True}, {"day": "fri"}, "Fri 25 Dec, all day", 1),
        # hours are no length of a whole day or of a deadline
        ({"all_day": True}, {"length": "2 h"}, "Thu 24 Dec, all day", 1),
        ({"all_day": True}, {"clock": NEW_YORK}, "Thu 24 Dec, all day", 1),
        ({"all_day": True, "length": "2 days"}, {"all_day": True}, "Thu 24 Dec to Fri 25 Dec", 1),
        # a time makes it one that has a time, and as long as the others
        ({"all_day": True}, {"at": "16:00"}, "Thu 24 Dec 16:00-16:45", 0),
        ({"all_day": True}, {"all_day": False}, "Thu 24 Dec 14:30-15:15", 0),
        ({"at": "23:00", "length": "2 h"}, {"all_day": True}, "Thu 24 Dec, all day", 0),
        ({"kind": "deadline", "at": "17:00"}, {"length": "2 h"}, "Thu 24 Dec 17:00", 1),
        ({"kind": "deadline", "all_day": True}, {"all_day": False}, "Thu 24 Dec 14:30", 1),
        ({"kind": "deadline", "at": "17:00"}, {"day": "fri"}, "Fri 25 Dec 17:00", 1),
        ({"at": "15:00"}, {"kind": "deadline"}, "Thu 24 Dec 15:00", 1),
        # nothing is said of when it is
        ({"at": "15:00"}, {"title": "Grants"}, "Thu 24 Dec 15:00-15:45", 1),
    ],
)
def test_what_every_one_gets_the_day_it_is_seen_from_gets_too(s, weekly, own, asks, when, left):
    picked = update(s, weekly, on="24 Dec", **own)["day"]
    form = {"when": when}
    if "title" not in asks:
        form = ok(s.dispatch("schedule.read", entry=weekly, on=picked, every=True, **asks))
    changed = update(s, weekly, on=picked, every=True, **asks)
    assert (changed["when"], form["when"], changed["stays"]) == (when, when, [])
    assert rows("SELECT count(*) FROM days") == [(left,)] and len(changed["notes"]) == left
    of_day = seen(s, changed["day"])
    assert len(of_day) == 1 and (changed["at"] or "all day") in of_day[0]


def test_a_day_that_every_one_makes_as_the_others_is_as_short_as_a_file_s_are(s, bring):
    """Typed, a length is at least 5 minutes; a calendar has shorter ones."""
    bring(event("DTSTART:20261224T133000Z\nDURATION:PT3M\nRRULE:FREQ=WEEKLY"))
    ((id_,),) = rows("SELECT id FROM entries")
    update(s, id_, on="24 Dec", all_day=True)
    changed = update(s, id_, on="24 Dec", every=True, at="16:00")
    assert (changed["when"], rows("SELECT * FROM days")) == ("Thu 24 Dec 16:00-16:03", [])


def test_a_day_that_every_one_makes_as_the_others_goes_by_their_clock(s):
    # 23:00 in New York is five in the morning of the next day here
    late = new(s, "Batch", "2026-12-17", at="23:00", clock=NEW_YORK, repeat="weekly")
    for asks in ({"all_day": False}, {"at": "06:00"}, {"day": "26 Dec", "at": "05:00"}):
        update(s, late, on="25 Dec", all_day=True)
        changed = update(s, late, on="25 Dec", every=True, **asks)
        assert rows("SELECT * FROM days") == []
        undo(s, changed)


def test_a_new_clock_for_every_one_is_the_named_day_s_too(s, weekly):
    update(s, weekly, on="24 Dec", at="15:00")
    update(s, weekly, on="24 Dec", every=True, clock=NEW_YORK)
    assert rows("SELECT start, zone FROM days") == [("2026-12-24T09:00", NEW_YORK)]


def test_a_time_of_its_own_that_reads_as_the_others_is_no_news(s, weekly):
    update(s, weekly, on="24 Dec", at="14:30", clock="Europe/Copenhagen")
    changed = update(s, weekly, on="24 Dec", every=True, title="Grants")
    assert (changed["when"], changed["notes"]) == ("Thu 24 Dec 14:30-15:15", [])


def test_the_words_every_one_gets_are_those_of_the_day_it_is_seen_from(s, weekly):
    for day in ("24 Dec", "31 Dec"):
        update(s, weekly, on=day, title="Late one", description="Room 4", free=True)
    changed = update(s, weekly, on="24 Dec", every=True, title="Board", description="Room 5",
                     free=False)  # fmt: skip
    assert (changed["title"], changed["free"], changed["stays"]) == ("Board", False, [])
    one, other = (show(s, weekly, on=day) for day in ("24 Dec", "31 Dec"))
    assert (one["title"], one["description"], one["free"]) == ("Board", "Room 5", False)
    assert (other["title"], other["description"], other["free"]) == ("Late one", "Room 4", True)


@pytest.mark.parametrize(
    ("asks", "when"),
    [
        ({"kind": "time_block"}, "Thu 10 Dec 14:30-15:15"),
        ({"at": "9:00"}, "Thu 10 Dec 09:00-09:45"),
        ({"repeat": "FREQ=WEEKLY;BYDAY=TH"}, "Thu 10 Dec 14:30-15:15"),
    ],
)
def test_the_answer_names_no_day_that_was_taken_out(s, clock, weekly, asks, when):
    clock.on("2026-12-01")
    remove(s, weekly, on="3 Dec")
    form = ok(s.dispatch("schedule.read", entry=weekly, every=True, **asks))
    assert (update(s, weekly, every=True, **asks)["when"], form["when"]) == (when, when)


def test_what_every_one_is_told_of_is_the_series_own(s, weekly):
    update(s, weekly, on="24 Dec", at="15:00", title="Late one", kind="deadline", free=True)
    changed = update(s, weekly, on="24 Dec", every=True, day="fri")
    assert (changed["when"], changed["title"], changed["kind"], changed["free"]) == (
        "Fri 25 Dec 15:00", "Grants review", "meeting", False,
    )  # fmt: skip


def test_the_answer_names_a_day_that_is_there(s, clock, weekly):
    # the next one is elsewhere by itself, and stays: the one after it is as every one is now
    update(s, weekly, on="24 Dec", at="15:00")
    changed = update(s, weekly, every=True, day="fri")
    assert changed["when"] == "Fri 1 Jan 2027 14:30-15:15"
    assert changed["notes"] == ["Thu 24 Dec, and every one, 1 day on"]
    # also when that is a year ahead
    yearly = new(s, "Party", "30 Dec", repeat="yearly")
    remove(s, yearly, on="30 Dec")
    assert update(s, yearly, every=True, at="9:00")["when"] == "Thu 30 Dec 2027 09:00-09:45"
    # none after it is: the last before it
    clock.on("2026-12-23")
    once = new(s, "Short", "21 Dec", repeat="FREQ=DAILY;COUNT=3")
    remove(s, once, on="23 Dec")
    assert update(s, once, every=True, at="8:00")["when"] == "Tue 22 Dec 08:00-08:45"
    remove(s, once, on="22 Dec")
    assert update(s, once, every=True, at="9:00")["when"] == "Mon 21 Dec 09:00-09:45"
    # none at all: one that was changed by itself
    update(s, once, on="21 Dec", at="17:00")
    changed = update(s, once, every=True, at="10:00")
    assert (changed["when"], changed["notes"]) == ("Mon 21 Dec 17:00-17:45", [])
    assert changed["stays"] == ["Mon 21 Dec 17:00-17:45 was changed by itself, and stays there"]
    remove(s, once, on="21 Dec")
    assert update(s, once, every=True, at="11:00")["notes"] == [
        "it is on no day: each one was removed by itself"
    ]


def test_a_day_that_was_removed_stays_so_when_every_one_gets_another_time(s, weekly):
    remove(s, weekly, on="24 Dec")
    remove(s, weekly, on="31 Dec")
    before = [day[:5] for day in days(s, "2026-12-01..2027-01-31")]
    changed = update(s, weekly, every=True, day="thu", at="9:00")
    assert days(s, "2026-12-01..2027-01-31") == [f"{day} 09:00" for day in before]
    assert changed["changed"] and len(before) == 7


@pytest.mark.parametrize(
    ("rule", "first", "to", "then", "said"),
    [
        ("monthly", "2026-10-10", "12 Jan", "2026-10-12",
         "Sun 10 Jan 2027, and every one, 2 days on"),
        ("monthly", "2026-10-28", "3 Feb", "2026-11-03",
         "Thu 28 Jan 2027 goes to Wed 3 Feb 2027, and every one with it"),
        ("daily", "2026-12-01", "fri", "2026-12-01", "Fri 25 Dec, and every one, stays on its day"),
    ],
)  # fmt: skip
def test_a_month_s_days_are_counted_so_too(s, rule, first, to, then, said):
    id_ = new(s, "It", first, repeat=rule)
    assert update(s, id_, every=True, day=to)["notes"] == [said]
    assert rows("SELECT start FROM entries") == [(f"{then}T14:30",)]


def test_a_new_rule_with_a_new_day_says_where_its_first_one_goes(s, weekly):
    changed = update(s, weekly, every=True, day="fri", repeat="daily")
    assert changed["notes"] == ["Thu 24 Dec, and its first one with it, 1 day on"]
    assert (changed["day"], changed["repeats"]) == ("2026-12-04", "every day")


def test_one_that_lasts_into_another_day_is_counted_from_the_one_before(s, clock):
    """On call from Friday to Monday: said on Monday, `fri` is the one that comes."""
    id_ = new(s, "On call", "2026-12-04", at="17:00", length="63 h", repeat="weekly")
    assert update(s, id_, every=True, day="fri")["notes"] == [
        "Fri 25 Dec, and every one, stays on its day"
    ]
    night = new(s, "Load", "2026-12-03", at="22:00", length="8 h", repeat="weekly")
    clock.on("2026-12-25", "05:00")
    assert update(s, night, every=True, day="fri")["notes"] == [
        "Thu 31 Dec, and every one, 1 day on"
    ]


def test_a_new_day_by_another_clock_is_counted_by_that_one(s):
    """Two at night on Thursdays here is Wednesday evening in New York."""
    id_ = new(s, "Load", "2026-12-03", at="02:00", repeat="weekly")
    changed = update(s, id_, every=True, day="30 Dec", clock=NEW_YORK)
    assert changed["notes"] == ["Thu 31 Dec, and every one, stays on its day"]
    assert days(s, "2026-12-01..2026-12-31")[0] == "12-03 02:00"


def test_a_series_that_moves_back_gets_no_day_more(s):
    id_ = new(s, "Review", "2026-12-03", repeat="FREQ=WEEKLY;BYDAY=TH;UNTIL=20261230")
    update(s, id_, on="24 Dec", every=True, day="23 Dec")
    assert [day[:5] for day in days(s)] == ["12-02", "12-09", "12-16", "12-23"]


def test_a_changed_day_is_not_lost_when_its_series_changes(s, weekly):
    update(s, weekly, on="24 Dec", day="23 Dec", at="10:00")
    remove(s, weekly, on="31 Dec")
    update(s, weekly, on="7 Jan", title="The big one")
    changed = update(s, weekly, on="14 Jan", every=True, day="15 Jan", at="9:00")
    assert days(s, "2026-12-17..2027-01-22") == [
        "12-18 09:00", "12-23 10:00", "01-08 09:00", "01-15 09:00", "01-22 09:00",
    ]  # fmt: skip
    assert seen(s, "8 Jan") == ["2027-01-08 09:00-09:45 The big one"]
    assert changed["stays"] == ["Wed 23 Dec 10:00-10:45 was changed by itself, and stays there"]


def test_a_changed_day_is_told_of_when_the_new_rule_falls_on_it_no_more(s, weekly):
    update(s, weekly, on="24 Dec", at="10:00")
    remove(s, weekly, on="31 Dec")
    changed = update(s, weekly, every=True, repeat="FREQ=WEEKLY;BYDAY=TU")
    assert changed["when"] == "Tue 8 Dec 14:30-15:15"
    assert changed["stays"] == [
        "Thu 24 Dec 10:00-10:45 was changed by itself, and stays, a day the series falls on no "
        "more",
        "Thu 31 Dec 14:30-15:15 was removed, and the series falls on that day no more",
    ]
    assert days(s) == ["12-08 14:30", "12-15 14:30", "12-22 14:30", "12-24 10:00", "12-29 14:30"]


@pytest.mark.parametrize("every", [False, True])
def test_a_day_the_series_falls_on_no_more_keeps_the_time_that_is_the_series_too(s, weekly, every):
    update(s, weekly, on="24 Dec", at="10:00")
    update(s, weekly, every=True, repeat="FREQ=WEEKLY;BYDAY=TU")
    changed = update(s, weekly, on="24 Dec", every=every, at="14:30")
    assert changed["when"] == "Thu 24 Dec 14:30-15:15"
    alone = "it is there by itself: the series doesn't fall on that day"
    assert changed["notes"] == ([alone] if every else [])
    assert days(s) == ["12-08 14:30", "12-15 14:30", "12-22 14:30", "12-24 14:30", "12-29 14:30"]


def test_a_day_that_was_taken_out_is_told_of_when_a_new_rule_falls_on_it_too(s, weekly):
    for day in ("17 Dec", "7 Jan"):
        remove(s, weekly, on=day)
    asks = {"every": True, "repeat": "FREQ=DAILY;UNTIL=20270115"}
    away = ["Thu 7 Jan 2027 14:30-15:15 was removed by itself, and stays away"]  # the other is over
    assert ok(s.dispatch("schedule.read", entry=weekly, **asks))["stays"] == away
    assert update(s, weekly, **asks)["stays"] == away
    assert "01-07 14:30" not in days(s, "2027-01-01..2027-01-31")
    # what is no news is not said
    assert update(s, weekly, every=True, at="15:00")["stays"] == []


def test_a_changed_day_after_an_earlier_end_is_told_of_too(s, weekly):
    update(s, weekly, on="21 Jan", at="10:00")
    changed = update(s, weekly, every=True, repeat="FREQ=WEEKLY;BYDAY=TH;UNTIL=20270110")
    assert days(s, "2027-01-01..2027-01-31") == ["01-07 14:30", "01-21 10:00"]
    assert len(changed["stays"]) == 1


@pytest.mark.parametrize(
    ("series", "own", "to", "stays"),
    [
        ("meeting", {"at": "10:00"}, {"kind": "deadline"}, "meeting 10:00-10:45"),
        ("meeting", {"kind": "time_block"}, {"kind": "deadline"}, "time_block 14:30-15:15"),
        ("meeting", {"kind": "time_block"}, {"kind": "deadline", "at": "9:00"},
         "time_block 14:30-15:15"),
        ("meeting", {"kind": "deadline"}, {"kind": "deadline"}, "deadline 14:30-None"),
        ("meeting", {"title": "Alone"}, {"kind": "deadline"}, "deadline 14:30-None"),
        ("meeting", {"at": "10:00"}, {"kind": "time_block"}, "time_block 10:00-10:45"),
        ("deadline", {"at": "10:00"}, {"kind": "meeting"}, "deadline 10:00-None"),
        ("deadline", {"kind": "meeting", "length": "2 h"}, {"kind": "meeting"},
         "meeting 14:30-16:30"),
    ],
)  # fmt: skip
def test_a_changed_day_stays_what_it_is_when_its_series_becomes_a_deadline_or_none(
    s, series, own, to, stays
):
    """A deadline has no length, and all else has one: a day that kept its time and not its kind
    was neither, and the next change of its title gave it another time."""

    def on_24() -> str:
        (one,) = (one for one in listed(s, "month") if one["day"] == "2026-12-24")
        return f"{one['kind']} {one['at']}-{one['until']}"

    id_ = new(s, day="3 Dec", kind=series, at="14:30", repeat="weekly",
              length=None if series == "deadline" else "45 min")  # fmt: skip
    update(s, id_, on="24 Dec", **own)
    before = on_24()
    changed = update(s, id_, every=True, **to)
    assert on_24() == stays
    assert update(s, id_, on="24 Dec", title="Another")["changed"] and on_24() == stays
    undo(s, {"undo": s.dispatch("schedule.undoable").report["changes"][0]["run_id"]})
    undo(s, changed)
    assert on_24() == before


@pytest.mark.parametrize(
    ("series", "own", "stays"),
    [("deadline", "meeting", "meeting None"), ("meeting", "deadline", "deadline None"),
     ("deadline", None, "deadline 09:00"), ("meeting", "time_block", "time_block 09:00")],
)  # fmt: skip
def test_a_whole_day_of_another_kind_stays_one_when_its_series_gets_a_time(s, series, own, stays):
    """The series' new time has a length, or none, and that does not go with the day's own kind."""
    id_ = new(s, day="3 Dec", kind=series, all_day=True, repeat="weekly")
    update(s, id_, on="24 Dec", **({"title": "Alone"} if own is None else {"kind": own}))
    before = listed(s, "month")
    changed = update(s, id_, every=True, all_day=False, at="9:00")
    (one,) = (one for one in listed(s, "month") if one["day"] == "2026-12-24")
    assert f"{one['kind']} {one['at']}" == stays
    assert (one["minutes"] or 0) == (60 if stays == "time_block 09:00" else 0)
    assert len(changed["stays"]) == stays.endswith("None")
    undo(s, changed)
    assert listed(s, "month") == before


@pytest.mark.parametrize("own", [{"title": "The big one"}, {"kind": "deadline"}, {"at": "10:00"}])
def test_a_changed_day_that_its_series_no_longer_reaches_is_not_lost(s, weekly, own):
    """Whatever it has of its own: its time may be the series', which has ended before it, or
    begins after it."""
    update(s, weekly, on="10 Dec", **own)
    update(s, weekly, on="21 Jan", **own)
    ends = update(s, weekly, every=True, repeat="FREQ=WEEKLY;BYDAY=TH;UNTIL=20261231")
    assert ends["stays"][-1].startswith("Thu 21 Jan 2027 ")
    assert [day[:5] for day in days(s, "2027-01-18..2027-01-24")] == ["01-21"]
    update(s, weekly, on="31 Dec", every=True, repeat="none")
    assert [day[:5] for day in days(s, "2026-12-07..2026-12-13")] == ["12-10"]
    assert [day[:5] for day in days(s, "2026-12-01..2027-01-31")] == ["12-10", "12-31", "01-21"]


@pytest.mark.parametrize(
    ("rule", "first", "on", "to", "then"),
    [
        ("FREQ=DAILY;COUNT=4", "2026-12-21", "22 Dec", "23 Dec", "12-22 12-23 12-24 12-25"),
        ("FREQ=WEEKLY;BYDAY=MO,TH", "2026-12-21", "24 Dec", "25 Dec", "12-22 12-25 12-29"),
        ("FREQ=WEEKLY;BYDAY=SA,SU", "2026-12-19", "20 Dec", "21 Dec", "12-20 12-21 12-27"),
        ("FREQ=MONTHLY;BYMONTHDAY=15", "2026-10-15", "15 Dec", "18 Dec", "10-18 11-18 12-18"),
        # the last day of the month put on the 28th is on every 28th, and not three days earlier
        ("FREQ=MONTHLY;BYMONTHDAY=-1", "2026-10-31", "31 Dec", "28 Dec", "10-28 11-28 12-28"),
        # over the end of a month: the 31st put on the 1st
        ("FREQ=MONTHLY;BYMONTHDAY=31", "2026-08-31", "31 Oct", "1 Nov", "09-01 10-01 11-01"),
        # a month without the new day has none
        ("FREQ=MONTHLY;BYMONTHDAY=28", "2026-10-28", "28 Dec", "31 Dec", "10-31 12-31 01-31"),
        ("FREQ=YEARLY;BYMONTH=12;BYMONTHDAY=24", "2024-12-24", "24 Dec", "1 Jan", "01-01 01-01"),
    ],
)
def test_a_rule_that_is_moved(s, clock, rule, first, on, to, then):
    if "Oct" in on:
        clock.on("2026-10-20")
    id_ = new(s, "It", first, repeat=rule)
    update(s, id_, on=on, every=True, day=to)
    found = [
        one["day"][5:]
        for year in (2024, 2025, 2026)
        for one in listed(s, f"{year}-12-01..{year + 1}-11-30")
    ]
    assert " ".join(found).startswith(then)


def test_a_new_rule_begins_on_its_own_first_day_and_an_entry_stays_on_its_day(s, weekly):
    changed = update(s, weekly, every=True, repeat="FREQ=WEEKLY;BYDAY=MO")
    assert changed["day"] == "2026-12-07" and changed["notes"] == []
    one = new(s, "Yoga", "21 Dec")
    changed = update(s, one, repeat="FREQ=WEEKLY;BYDAY=WE")
    assert changed["day"] == "2026-12-21" and "none of its rule's" in changed["notes"][0]


@pytest.mark.parametrize(
    ("rule", "then"),
    [
        ("FREQ=WEEKLY;BYDAY=FR;COUNT=1", "12-04"),
        ("FREQ=WEEKLY;BYDAY=FR;UNTIL=20261204", "12-04"),
        ("FREQ=MONTHLY;BYMONTHDAY=15;UNTIL=20270101", "12-15"),
    ],
)
def test_a_new_rule_with_one_day_alone_is_on_that(s, weekly, rule, then):
    form = ok(s.dispatch("schedule.read", entry=weekly, every=True, repeat=rule))
    changed = update(s, weekly, every=True, repeat=rule)
    assert changed["day"] == form["day"] == f"2026-{then}"
    assert days(s, "2026-12-01..2027-02-28") == [f"{then} 14:30"]


@pytest.mark.parametrize(
    "rule",
    ["FREQ=WEEKLY;BYDAY=FR;UNTIL=20261203", "FREQ=MONTHLY;BYMONTHDAY=15;UNTIL=20261214"],
)
def test_a_new_rule_that_ends_before_its_first_day_is_refused(s, weekly, rule):
    """It was an IndexError: `a bug in toft`."""
    before = days(s, "2026-12-01..2027-02-28")
    asks = {"entry": weekly, "every": True, "repeat": rule}
    error = refused(s.dispatch("schedule.update", **asks), "INVALID_PARAMS")
    assert error.param == "repeat" and "Dec 2026: give a later UNTIL" in error.hint
    wrong = ok(s.dispatch("schedule.read", **asks))["wrong"]
    assert (wrong["param"], wrong["hint"]) == ("repeat", error.hint)
    assert days(s, "2026-12-01..2027-02-28") == before


def test_a_series_that_ends_is_on_the_day_it_is_seen_from(s, weekly):
    remove(s, weekly, on="24 Dec")
    update(s, weekly, on="31 Dec", every=True, repeat="none")
    assert days(s, "2026-12-01..2027-01-31") == ["12-31 14:30"]
    other = new(s, "Yoga", "2026-12-01", repeat="daily")
    remove(s, other, on="2026-12-01")
    update(s, other, every=True, repeat="none")
    assert "12-01 14:30" in days(s)  # and never on no day at all


def test_a_series_goes_by_its_own_clock_when_its_time_is_changed_here(s):
    id_ = new(s, "Call", "2027-03-01", at="10:00", repeat="weekly", clock="America/New_York")
    changed = update(s, id_, on="2027-03-08", every=True, at="17:00")
    assert (changed["at"], changed["clock_at"]) == ("17:00", "11:00")
    assert days(s, "2027-03-14..2027-04-04") == ["03-15 16:00", "03-22 16:00", "03-29 17:00"]
    # by this computer's from now on
    changed = update(s, id_, on="2027-03-15", every=True, clock="here")
    assert (changed["at"], changed["clock"]) == ("16:00", None)
    assert days(s, "2027-03-14..2027-04-04") == ["03-15 16:00", "03-22 16:00", "03-29 16:00"]


YEAR = ("2027-01-01..2027-12-31", "2028-01-01..2028-12-31")


def every_day(s) -> list[str]:
    return [one["day"] for when in YEAR for one in listed(s, when)]


@pytest.mark.parametrize(
    ("rule", "first", "at", "there", "then"),
    [
        ("FREQ=MONTHLY;BYMONTHDAY=10", "2027-01-10", "02:00", NEW_YORK, "every month on the 9th"),
        # its first day is none of its rule's, and all go to the evening before
        ("FREQ=MONTHLY;BYMONTHDAY=10", "2027-01-05", "02:00", NEW_YORK, "every month on the 9th"),
        # the night to the 1st is the evening of a month's last day, however long the month is
        ("FREQ=MONTHLY;BYMONTHDAY=1", "2027-01-01", "02:00", NEW_YORK,
         "every month on the last day"),
        ("FREQ=MONTHLY;BYMONTHDAY=-1", "2027-01-31", "22:00", KOLKATA, "every month on the 1st"),
        ("FREQ=YEARLY;BYMONTH=1;BYMONTHDAY=1", "2027-01-01", "02:00", NEW_YORK,
         "every year on 31 Dec"),
        ("FREQ=WEEKLY;BYDAY=MO,FR", "2027-01-05", "02:00", NEW_YORK, "every Thu, Sun"),
    ],
)  # fmt: skip
def test_a_new_clock_puts_no_day_of_a_series_on_another(s, rule, first, at, there, then):
    id_ = new(s, "Call", first, at=at, repeat=rule)
    before = every_day(s)
    changed = update(s, id_, every=True, clock=there)
    assert (every_day(s), changed["repeats"]) == (before, then)
    undo(s, changed)
    assert every_day(s) == before


@pytest.mark.parametrize(
    ("rule", "first", "at", "there"),
    [
        ("FREQ=MONTHLY;BYMONTHDAY=-1", "2027-01-31", "02:00", NEW_YORK),
        ("FREQ=MONTHLY;BYMONTHDAY=31", "2027-01-31", "02:00", NEW_YORK),
        ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=28", "2027-02-28", "22:00", KOLKATA),
    ],
)
def test_a_new_clock_by_which_no_rule_has_its_days_is_refused(s, rule, first, at, there):
    """The 30th is not the day before each month's last one: February and others were lost."""
    id_ = new(s, "Call", first, at=at, repeat=rule)
    before = every_day(s)
    error = refused(s.dispatch("schedule.update", entry=id_, every=True, clock=there),
                    "INVALID_PARAMS")  # fmt: skip
    assert (error.param, every_day(s)) == ("clock", before)
    assert "--repeat" in error.hint


def test_a_time_that_is_the_day_before_by_the_entry_s_own_clock(s):
    id_ = new(s, "There", "2027-01-31", at="09:00", clock=NEW_YORK,
              repeat="FREQ=MONTHLY;BYMONTHDAY=-1")  # fmt: skip
    before = every_day(s)
    error = refused(s.dispatch("schedule.update", entry=id_, every=True, at="03:00"),
                    "INVALID_PARAMS")  # fmt: skip
    assert (error.param, every_day(s)) == ("at", before)


@pytest.mark.parametrize(
    ("rule", "first", "to", "then"),
    [
        ("FREQ=MONTHLY;BYMONTHDAY=10", "2027-01-05", "2027-01-12", "01-12 01-17 02-17 03-17"),
        ("FREQ=MONTHLY;BYMONTHDAY=10;COUNT=3", "2027-01-05", "2027-01-12", "01-12 01-17 02-17"),
        ("FREQ=MONTHLY;BYMONTHDAY=10;UNTIL=20270210", "2027-01-05", "2027-01-12",
         "01-12 01-17 02-17"),
        ("FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=10", "2027-03-05", "2027-03-12", "03-12 03-17 03-17"),
        ("FREQ=MONTHLY;BYMONTHDAY=20", "2027-01-05", "2027-01-02", "01-02 01-17 02-17 03-17"),
    ],
)  # fmt: skip
def test_a_first_day_outside_the_rule_takes_the_others_along(s, rule, first, to, then):
    """It went alone, and past the others: those between were lost, or came anew."""
    id_ = new(s, "It", first, repeat=rule)
    update(s, id_, on=first, every=True, day=to)
    found = [day[5:] for day in every_day(s)]
    assert found[: len(then.split())] == then.split()
    if "MONTHLY" not in rule or ";COUNT" in rule or ";UNTIL" in rule:
        assert len(found) == len(then.split())


def test_the_others_can_t_all_go_as_far(s):
    id_ = new(s, "It", "2027-01-05", repeat="FREQ=MONTHLY;BYMONTHDAY=25")
    before = every_day(s)
    asks = {"entry": id_, "on": "2027-01-05", "day": "2027-01-12"}
    error = refused(s.dispatch("schedule.update", every=True, **asks), "INVALID_PARAMS")
    assert (error.param, every_day(s)) == ("day", before)
    assert "without --every" in error.hint
    changed = update(s, id_, on="2027-01-05", day="2027-01-12")
    assert every_day(s)[:3] == ["2027-01-12", "2027-01-25", "2027-02-25"]
    undo(s, changed)
    update(s, id_, on="2027-01-05", every=True, day="2027-01-12", repeat="monthly")
    assert every_day(s)[:3] == ["2027-01-12", "2027-02-12", "2027-03-12"]


@pytest.mark.parametrize(
    ("rule", "first", "on", "to"),
    [
        # 31 days on, the first day would pass the next one, which goes 28
        ("FREQ=MONTHLY;BYMONTHDAY=10", "2027-02-09", "2027-03-10", "2027-04-10"),
        # 28 days on, the first day would be before one that there never was
        ("FREQ=MONTHLY;BYMONTHDAY=10", "2027-01-11", "2027-02-10", "2027-03-10"),
        # 366 days on, both would be on one day
        ("FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=10", "2026-03-09", "2027-03-10", "2028-03-10"),
    ],
)
def test_a_first_day_outside_the_rule_never_passes_the_others(s, rule, first, on, to):
    id_ = new(s, "It", first, repeat=rule)
    before = every_day(s)
    error = refused(s.dispatch("schedule.update", entry=id_, on=on, every=True, day=to),
                    "INVALID_PARAMS")  # fmt: skip
    assert (error.param, every_day(s)) == ("day", before)
    near = f"{on[:8]}12"
    update(s, id_, on=on, every=True, day=near)
    assert rows("SELECT start FROM entries")[0][0][:10] == f"{first[:8]}{int(first[8:]) + 2:02}"
    assert len(every_day(s)) == len(before) and near in every_day(s)


def test_every_one_moved_from_a_day_the_series_falls_on_no_more(s):
    id_ = new(s, "It", "2027-01-10", repeat="monthly")
    update(s, id_, on="2027-03-10", at="16:00")
    update(s, id_, every=True, repeat="FREQ=MONTHLY;BYMONTHDAY=15")
    assert every_day(s)[:4] == ["2027-01-15", "2027-02-15", "2027-03-10", "2027-03-15"]
    changed = update(s, id_, on="2027-03-10", every=True, day="2027-03-12")
    assert changed["repeats"] == "every month on the 17th"
    # the one that was picked up goes where it is put, and the others as far
    assert changed["when"] == "Fri 12 Mar 2027 16:00-16:45"
    assert every_day(s)[:4] == ["2027-01-17", "2027-02-17", "2027-03-12", "2027-03-17"]


def test_a_day_that_is_another_one_by_the_entry_s_own_clock(s):
    # eight in the evening of the 9th in New York is two at night of the 10th here
    id_ = new(s, "Late call", "2027-01-09", at="20:00", repeat="monthly", clock=NEW_YORK)
    assert every_day(s)[:2] == ["2027-01-10", "2027-02-10"]
    update(s, id_, on="2027-01-10", every=True, day="2027-01-12")
    assert every_day(s)[:3] == ["2027-01-12", "2027-02-12", "2027-03-12"]
    # the 1st here is a last day there, which is no 31st
    before = every_day(s)
    error = refused(s.dispatch("schedule.update", entry=id_, on="2027-01-12", every=True,
                               day="2027-02-01"), "INVALID_PARAMS")  # fmt: skip
    assert (error.param, every_day(s)) == ("day", before)


def test_a_new_clock_reads_the_time_that_comes_with_it(s):
    id_ = new(s, "Call", "2027-01-11")
    changed = update(s, id_, clock="America/New_York", at="9:00")
    assert (changed["at"], changed["clock_at"]) == ("15:00", "09:00")


def test_one_day_of_another_zone_that_is_another_day_there(s):
    # Mondays at eight in the evening in New York are Tuesdays at two at night here
    id_ = new(s, "Late call", "21 Dec", at="20:00", repeat="weekly", clock="America/New_York")
    assert days(s) == ["12-22 02:00", "12-29 02:00"]
    update(s, id_, on="29 Dec", at="03:00")
    assert days(s) == ["12-22 02:00", "12-29 03:00"]
    assert rows("SELECT day, start FROM days") == [("2026-12-28", "2026-12-28T21:00")]
    update(s, id_, on="22 Dec", every=True, day="23 Dec")
    assert days(s) == ["12-23 02:00", "12-29 03:00"]
    assert rows("SELECT repeat FROM entries") == [("FREQ=WEEKLY;BYDAY=TU",)]


def test_two_on_one_day_are_told_apart(s):
    id_ = new(s, "Stand-up", "21 Dec", at="9:30", repeat="daily")
    update(s, id_, on="22 Dec", day="23 Dec", at="16:00")
    error = refused(s.dispatch("schedule.update", entry=id_, on="23 Dec", at="17:00"),
                    "ENTRY_AMBIGUOUS")  # fmt: skip
    assert "--on 2026-12-23T09:30 or --on 2026-12-22T09:30" in error.hint
    assert update(s, id_, on="2026-12-22T09:30", at="17:00")["when"] == "Wed 23 Dec 17:00-17:45"


def test_two_whole_days_on_one_day_are_told_apart(s):
    """A whole day has no time that says which one is meant: its date in the series is its name."""
    id_ = new(s, "Leave", "21 Dec", all_day=True, repeat="daily")
    update(s, id_, on="23 Dec", day="22 Dec", title="Moved here")
    error = refused(s.dispatch("schedule.update", entry=id_, on="22 Dec", title="Which?"),
                    "ENTRY_AMBIGUOUS")  # fmt: skip
    assert "--on 2026-12-22 or --on 2026-12-23" in error.hint

    def on_22() -> list[str]:
        return sorted(one["title"] for one in listed(s) if one["day"] == "2026-12-22")

    update(s, id_, on="2026-12-22", title="Its own")
    assert on_22() == ["Its own", "Moved here"]
    update(s, id_, on="2026-12-23", title="Moved")
    assert on_22() == ["Its own", "Moved"]
    remove(s, id_, on="2026-12-22")
    assert on_22() == ["Moved"]
    # the date of the one that is gone is never taken for the other's
    error = refused(s.dispatch("schedule.remove", entry=id_, on="2026-12-22"), "NOT_ON_THAT_DAY")
    assert "--on 2026-12-23" in error.hint and "put-back" in error.hint


def test_a_day_by_the_time_its_series_had_before_is_refused(s, weekly):
    update(s, weekly, every=True, at="16:00")
    for on in ("2026-12-24T14:30", "2026-12-25T16:00", "2026-13-25T16:00"):
        refused(s.dispatch("schedule.update", entry=weekly, on=on, at="9"), "NOT_ON_THAT_DAY")


# -- removing, and putting back --------------------------------------------------------------------


def test_one_day_is_removed_and_put_back(s, weekly):
    gone = remove(s, weekly, on="24 Dec")
    assert (gone["when"], gone["one_day"]) == ("Thu 24 Dec 14:30-15:15", True)
    assert days(s) == ["12-03 14:30", "12-10 14:30", "12-17 14:30", "12-31 14:30"]
    error = refused(s.dispatch("schedule.update", entry=weekly, on="24 Dec", at="9"),
                    "NOT_ON_THAT_DAY")  # fmt: skip
    assert "toft schedule put-back" in error.hint
    refused(s.dispatch("schedule.update", entry=weekly, on="2026-12-24T14:30", at="9"),
            "NOT_ON_THAT_DAY")  # fmt: skip
    ok(s.dispatch("schedule.put_back", entry=weekly, on="24 Dec"))
    assert days(s)[3] == "12-24 14:30"


def test_a_changed_day_is_put_back_by_where_it_was_or_is(s, weekly):
    for on in ("24 Dec", "23 Dec", "2026-12-24T14:30"):
        update(s, weekly, on="24 Dec", day="23 Dec", title="Early")
        back = ok(s.dispatch("schedule.put_back", entry=weekly, on=on))
        assert back["when"] == "Thu 24 Dec 14:30-15:15"
    error = refused(s.dispatch("schedule.put_back", entry=weekly, on="24 Dec"), "DAY_NOT_CHANGED")
    assert "none" in error.hint


def test_a_day_the_series_falls_on_no_more_is_removed_and_not_put_back(s, weekly):
    update(s, weekly, on="24 Dec", at="10:00")
    update(s, weekly, every=True, repeat="FREQ=WEEKLY;BYDAY=TU")
    error = refused(s.dispatch("schedule.put_back", entry=weekly, on="24 Dec"), "NOT_IN_SERIES")
    remove(s, weekly, on=error.hint.split("--on ")[1])
    assert rows("SELECT * FROM days") == [] and "12-24 10:00" not in days(s)


def test_a_whole_entry_is_removed_and_can_be_brought_back(s, weekly):
    remove(s, weekly, every=True)
    assert listed(s, "month") == []
    error = refused(s.dispatch("schedule.update", entry=weekly, every=True, at="9"),
                    "ENTRY_REMOVED")  # fmt: skip
    assert f"toft artifacts set-status {weekly} active" in error.hint
    ok(s.dispatch("artifacts.set_status", id=weekly, status="active"))
    assert len(listed(s, "month")) == 5


def test_a_changed_day_of_one_that_repeats_no_more_can_still_be_named(s, weekly):
    update(s, weekly, on="24 Dec", at="10:00")
    update(s, weekly, every=True, repeat="none")
    assert days(s) == ["12-03 14:30", "12-24 10:00"]
    refused(s.dispatch("schedule.remove", entry=weekly), "ENTRY_REPEATS")
    remove(s, weekly, on="24 Dec")
    assert days(s) == ["12-03 14:30"]


def test_an_entry_is_named_by_its_title(s, weekly):
    assert update(s, "grants REVIEW", on="24 Dec", at="9")["at"] == "09:00"
    new(s, "Grants review", "31 Dec")
    error = refused(s.dispatch("schedule.show", entry="Grants review"), "ENTRY_AMBIGUOUS")
    assert weekly in error.hint
    # the one that is not over, when the other is
    new(s, "Tax", "2026-12-01")
    left = new(s, "Tax", "23 Dec")
    assert show(s, "Tax")["id"] == left


@pytest.mark.parametrize("own", [{"day": "23 Dec"}, {"description": "Bring the forms."}])
def test_a_series_that_has_only_a_changed_day_left_is_not_over(s, own):
    """Its rule has ended, and one day of it is still to come: its title is not another's alone."""
    ended = new(s, "Tax", "3 Dec", repeat="FREQ=WEEKLY;BYDAY=TH;UNTIL=20261224")
    update(s, ended, on="24 Dec", **own)
    update(s, ended, on="3 Dec", every=True, repeat="FREQ=WEEKLY;BYDAY=TH;UNTIL=20261217")
    new(s, "Tax", "2026-12-31")
    error = refused(s.dispatch("schedule.show", entry="Tax"), "ENTRY_AMBIGUOUS")
    assert ended in error.hint
