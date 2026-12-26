"""The day's entries of the schedule, on Today and in `toft today`."""

from __future__ import annotations

from typing import Any

import pytest

from toft.contracts import Status

from .conftest import Clock, damage, new, ok, rows, show


def entry(s: Any, title: str, day: str = "today", at: str | None = None, **more: Any) -> str:
    return ok(s.dispatch("schedule.create", title=title, day=day, at=at, **more))["id"]


def lines(s: Any, *keys: str, **params: Any) -> list[tuple[Any, ...]]:
    return [
        tuple(one[key] for key in keys)
        for one in show(s, "schedule", **params)["schedule"]["entries"]
    ]


def test_the_days_entries_by_the_hour_with_what_is_on_and_what_is_next(s):
    """It is Monday 21 December 2026, nine in the morning."""
    entry(s, "Focus", at="15:30", length="2h", kind="time_block")
    entry(s, "Send the figures", at="17:00", kind="deadline")
    entry(s, "Fair", all_day=True)
    call = "Bring the plan. https://meet.example.com/dba"
    entry(s, "DBA review", at="08:45", length="30 min", description=call)
    entry(s, "Stand-up", at="08:30", length="15 min")
    entry(s, "yesterday's", "20 Dec", "09:00")
    entry(s, "tomorrow's", "22 Dec", "09:00")
    said = show(s, "schedule")["schedule"]
    assert [(one["when"], one["state"], one["title"]) for one in said["entries"]] == [
        ("all day", None, "Fair"), ("08:30-08:45", "over", "Stand-up"),
        ("08:45-09:15", "on now", "DBA review"), ("15:30-17:30", "next", "Focus"),
        ("17:00", None, "Send the figures"),
    ]  # fmt: skip
    assert said["total"] == 5 and "hint" not in said


def test_the_address_of_what_is_on_and_next_is_whole(s):
    """A table would cut it. What is over, or for later, says it in `toft schedule show`."""
    address = f"https://meet.example.com/{'a' * 60}?pwd=mAdeUp1"
    for title, at in (("over", "08:00"), ("on", "08:30"), ("next", "10:00"), ("later", "11:00")):
        entry(s, title, at=at, length="45 min", description=f"Here: {address}{title}")
    entry(s, "no address", at="10:00", length="1h")
    said = show(s, "schedule")["schedule"]
    assert said["join"] == [f"on: {address}on", f"next: {address}next"]
    wide = show(s, "schedule", wide=True)["schedule"]
    assert [one["join"] for one in wide["entries"] if one["title"] == "later"] == [
        f"{address}later"
    ]


def test_what_begins_and_ends_now_and_two_that_begin_at_once(s):
    entry(s, "ends now", at="08:00", length="1h")
    entry(s, "begins now", at="09:00", length="1h")
    entry(s, "due now", at="09:00", kind="deadline")
    for title in ("this", "that"):
        entry(s, title, at="10:00", length="1h")
    entry(s, "after", at="11:00", length="1h")
    assert dict(lines(s, "title", "state")) == {
        "ends now": "over", "begins now": "on now", "due now": "over",
        "that": "next", "this": "next", "after": None,
    }  # fmt: skip


def test_a_series_is_there_on_its_day_as_that_day_is_now(s):
    weekly = entry(s, "Stand-up", "14 Dec", "10:00", length="15 min", repeat="weekly")
    gone = entry(s, "Call", "14 Dec", "11:00", length="15 min", repeat="weekly")
    ok(
        s.dispatch(
            "schedule.update", entry=weekly, on="21 Dec", at="12:30", title="Longer stand-up"
        )
    )
    ok(s.dispatch("schedule.remove", entry=gone, on="21 Dec"))
    assert lines(s, "when", "title", "id") == [("12:30-12:45", "Longer stand-up", weekly)]


def test_what_began_before_today_or_goes_on_after_it_says_until_and_from_when(s):
    entry(s, "Night shift", "20 Dec", "22:00", length="12h")
    entry(s, "Move", "20 Dec", "22:00", length="50h")
    entry(s, "Load", at="23:00", length="3h")
    entry(s, "Watch", at="23:00", length="1h")
    entry(s, "Fair", "20 Dec", all_day=True, length="3d")
    assert lines(s, "when", "state", "title") == [
        ("all day", None, "Fair"), ("until 10:00", "on now", "Night shift"),
        ("all day", "on now", "Move"), ("23:00-24:00", "next", "Watch"),
        ("from 23:00", "next", "Load"),
    ]  # fmt: skip


def test_midnight_is_the_same_as_for_every_part(s, clock: Clock):
    entry(s, "of the next day", "22 Dec", "00:30", length="1h")
    clock.later(hours=14, minutes=59)
    assert lines(s, "title") == []
    clock.later(minutes=1)
    assert lines(s, "title", "state") == [("of the next day", "next")]


def test_a_page_gets_all_that_the_schedules_own_has_of_each(s):
    id_ = entry(s, "DBA review", at="10:00", length="30 min", repeat="weekly")
    (one,) = ok(s.dispatch("schedule.list", when="today"))["entries"]
    said = show(s, "schedule", wide=True)["schedule"]
    assert said["now"][:16] == "2026-12-21T09:00"
    assert said["entries"] == [one | {"when": "10:00-10:30", "state": "next"}] and one["id"] == id_


def test_personals_stand_in_a_tenants_day_and_can_only_be_read(s, personal):
    entry(personal, "Dentist", at="16:00", length="1h")
    entry(s, "Focus", at="10:00", length="1h")
    assert lines(s, "title", "read_only", wide=True) == [
        ("Focus", False), ("personal:Dentist", True),
    ]  # fmt: skip
    assert lines(s, "title", own=True) == [("Focus",)]


def test_a_day_with_nothing_on_says_what_to_do_next(s):
    said = show(s, "schedule")["schedule"]
    assert (said["entries"], said["total"]) == ([], 0)
    assert "Nothing is on today" in said["hint"] and "toft schedule create" in said["hint"]


@pytest.mark.parametrize("fault", ["personal's", "a rule", "lost"])
def test_a_schedule_that_was_not_read_whole_says_so_and_never_nothing(s, personal, fault):
    if fault == "personal's":
        entry(personal, "Dentist", at="16:00", length="1h")
        damage("schedule", "personal")
    else:
        entry(s, "Stand-up", at="10:00", length="15 min", repeat="weekly")
        if fault == "a rule":
            rows("schedule", "UPDATE entries SET repeat = 'FREQ=NEVER'")
        else:
            rows("artifacts", "DELETE FROM artifacts WHERE type = 'schedule_entry'")
    result = s.dispatch("day.show", parts=["schedule"])
    assert (result.status, result.report["not_whole"]) == (Status.PARTIAL, ["schedule"])
    assert "left out" in result.warnings[0].message and result.warnings[0].hint
    said = result.report["schedule"]
    assert (said["entries"], "Nothing" in said["hint"], "may be more" in said["hint"]) == (
        [],
        False,
        True,
    )


def test_tasks_that_cant_be_read_are_the_tasks_own_fault(s, breaks):
    """They stand in a part of their own: the schedule is whole without them."""
    new(s, "Call Anna", due="today")
    entry(s, "Focus", at="10:00", length="1h")
    breaks("toft_work.listing.List")
    result = s.dispatch("day.show", parts=["schedule", "tasks"])
    assert result.report["not_known"] == ["tasks"] and "not_whole" not in result.report
    assert [one["title"] for one in result.report["schedule"]["entries"]] == ["Focus"]
    assert result.warnings == ()
