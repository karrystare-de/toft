"""What a level's schedule comes to in the global view: the hours of each day, and when its owner is
busy. Times alone: what an entry is stays where it is."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import busy_of, tally_of
from toft_schedule import zones

from .conftest import Clock, new, ok, remove, rows, update, warned

DAYS = ("2026-12-21", "2026-12-24")  # Monday to Thursday
H = 3600


@pytest.fixture(autouse=True)
def here(clock: Clock) -> Clock:
    """The days of the global view are this computer's own, so its clock is, too."""
    clock.zone = zones.this_zone()
    clock.on("2026-12-24", "12:00")
    return clock


def hours(s: Session, *days: str) -> tuple[Any, Any]:
    daily = tally_of(s, "schedule", *(days or DAYS))["daily"]
    return daily["meeting_seconds"], daily["block_seconds"]


def utc(day: str, at: str) -> str:
    """A moment by this computer's clock, as the gate lets one through."""
    moment = datetime.fromisoformat(f"{day}T{at}").astimezone(UTC)
    return moment.isoformat(timespec="milliseconds")


def test_a_level_with_no_schedule_has_none(s):
    none = {"held": {"entries": 0}, "first": None, "last_active": None, "unread": None}
    assert tally_of(s, "schedule", *DAYS) == {
        **none, "daily": {"meeting_seconds": [0] * 4, "block_seconds": [0] * 4},
    }  # fmt: skip
    assert busy_of(s, "schedule", *DAYS) == {"times": [], "days": [], "left_out": 0}
    assert not (toft_home() / "tenants/t/catalogs/schedule.sqlite").exists()  # counting makes none


def test_the_hours_of_each_day_are_told_by_kind(s):
    new(s, day="21 Dec", length="1 h 30")
    new(s, day="21 Dec", at="15:00", length="1 h")  # at once with the other: both count
    new(s, "Writing", day="23 Dec", at="09:00", length="2 h", kind="time_block")
    new(s, "Report", day="23 Dec", at="10:00", kind="deadline")
    new(s, "Fair", day="22 Dec", all_day=True, length="2 days")  # whole days have no hours
    assert hours(s) == ([2.5 * H, 0, 0, 0], [0, 0, 2 * H, 0])
    assert tally_of(s, "schedule", *DAYS)["held"] == {"entries": 5}


def test_one_that_takes_no_time_has_no_hours_and_keeps_nobody_busy(s):
    """A birthday, say: the free hours pass over it, and so do these."""
    new(s, "Birthday", day="21 Dec", all_day=True, repeat="FREQ=YEARLY", free=True)
    new(s, "Radio", day="21 Dec", at="09:00", length="2 h", kind="time_block", free=True)
    series = new(s, day="21 Dec", at="14:00", length="1 h", repeat="FREQ=DAILY", free=True)
    update(s, series, on="2026-12-22", free=False)  # that day alone takes its hour
    other = new(s, day="21 Dec", at="16:00", length="1 h", repeat="FREQ=DAILY;COUNT=3")
    update(s, other, on="2026-12-23", free=True)
    assert hours(s) == ([H, 2 * H, 0, 0], [0] * 4)
    found = busy_of(s, "schedule", *DAYS)
    assert [begins for begins, _ in found["times"]] == [
        utc("2026-12-21", "16:00"), utc("2026-12-22", "14:00"), utc("2026-12-22", "16:00"),
    ]  # fmt: skip
    assert found["days"] == [] and found["left_out"] == 0
    assert tally_of(s, "schedule", *DAYS)["held"] == {"entries": 4}  # the level holds them


def test_hours_go_up_to_now(s, here):
    new(s, day="24 Dec", at="11:30", length="1 h")  # it is on
    new(s, day="24 Dec", at="14:00", length="1 h")
    assert hours(s)[0] == [0, 0, 0, H / 2]
    here.on("2026-12-24", "18:00")
    assert hours(s)[0] == [0, 0, 0, 2 * H]


def test_one_that_goes_past_midnight_is_told_on_both_days(s):
    new(s, day="20 Dec", at="23:00", length="3 h")
    new(s, day="22 Dec", at="23:30", length="1 h")
    assert hours(s)[0] == [2 * H, H / 2, H / 2, 0]


def test_a_series_counts_on_each_day_it_is_on_and_as_that_was_changed(s):
    series = new(s, day="21 Dec", at="08:00", length="30 min", repeat="FREQ=DAILY")
    update(s, series, on="2026-12-22", length="2 h")
    remove(s, series, on="2026-12-23")
    assert hours(s)[0] == [H / 2, 2 * H, 0, H / 2]
    assert len(busy_of(s, "schedule", *DAYS)["times"]) == 3
    remove(s, new(s, day="21 Dec"))
    assert hours(s)[0] == [H / 2, 2 * H, 0, H / 2]
    assert tally_of(s, "schedule", *DAYS)["held"] == {"entries": 1}


def test_when_its_owner_is_busy_is_told_in_times_and_whole_days_alone(s):
    new(s, "Zanzibar", day="22 Dec", at="10:00", length="45 min", description="Zanzibar")
    new(s, "Zanzibar", day="22 Dec", at="10:15", length="1 h", kind="time_block")
    new(s, "Zanzibar", day="24 Dec", all_day=True, length="3 days")
    new(s, "Zanzibar", day="22 Dec", kind="deadline")  # it takes no time
    new(s, "Zanzibar", day="25 Dec", at="10:00")  # after those days
    found = busy_of(s, "schedule", *DAYS)
    assert found == {
        "times": [
            [utc("2026-12-22", "10:00"), utc("2026-12-22", "10:45")],
            [utc("2026-12-22", "10:15"), utc("2026-12-22", "11:15")],
        ],
        "days": [["2026-12-24", "2026-12-26"]],
        "left_out": 0,
    }
    assert "zanzibar" not in str(found).lower()


def test_what_nobody_can_say_when_it_is_makes_the_hours_not_known(s):
    """An hour that looks free may not be: the list says so, and so do these."""
    new(s, day="21 Dec")
    series = new(s, day="21 Dec", repeat="FREQ=WEEKLY")
    rows("UPDATE entries SET repeat = 'zanzibar' WHERE id = ?", series)
    warned(s.dispatch("schedule.list", when="week"), "ENTRY_DAMAGED")
    told = s._own.tallies({"since": DAYS[0], "until": DAYS[1]})
    (result,) = (one.result for one in told if one.module == "schedule")
    assert [e.code for e in result.errors] == ["ENTRY_DAMAGED"]
    found = busy_of(s, "schedule", *DAYS)
    assert (len(found["times"]), found["left_out"]) == (1, 1)


def test_each_entry_that_nobody_can_say_the_time_of_is_told_as_left_out(s):
    new(s, day="21 Dec")
    lost, damaged = new(s, day="21 Dec"), new(s, day="21 Dec", repeat="FREQ=WEEKLY")
    far = new(s, day="21 Dec")
    rows("DELETE FROM artifacts WHERE id = ?", lost, module="artifacts")
    assert busy_of(s, "schedule", *DAYS)["left_out"] == 1
    rows("UPDATE entries SET repeat = 'zanzibar' WHERE id = ?", damaged)
    assert busy_of(s, "schedule", *DAYS)["left_out"] == 2
    rows("UPDATE entries SET zone = 'Mars/Olympus' WHERE id = ?", far)
    found = busy_of(s, "schedule", *DAYS)
    assert (len(found["times"]), found["left_out"]) == (1, 3)


def test_the_session_s_level_alone_is_asked(s, personal: Session):
    new(personal, day="21 Dec")
    assert hours(s)[0] == [0] * 4 and hours(personal)[0] == [H * 3 / 4, 0, 0, 0]
    assert busy_of(s, "schedule", *DAYS)["times"] == []
    assert ok(s.dispatch("schedule.list", when="week"))["total"] == 1  # its page shows personal's
