"""schedule.free and schedule.unplanned: when there is time, and for which tasks none is set aside;
and the tasks that are due, beside the entries."""

from __future__ import annotations

import pytest

from toft.core.errors import HandlerError
from toft_schedule.configs import ScheduleConfig

from .conftest import listed, new, ok, refused, remove, rows, runs, show, update, warned


def free(s, when="week", **given):
    """The free hours a line each, and why there are none on a day."""
    report = ok(s.dispatch("schedule.free", when=when, **given))
    return (
        [f"{one['day'][-2:]} {one['at']}-{one['until']}" for one in report["free"]],
        [f"{one['day'][-2:]} {one['why']}" for one in report["full"]],
    )


def test_the_gaps_between_entries_on_the_days_one_works(s, clock):
    clock.on("2026-12-21", "13:10")
    new(s, "Grants", "22 Dec", at="10:00", length="1 h")
    new(s, "Beside it", "22 Dec", at="10:30", length="1 h")
    new(s, "Lunch", "22 Dec", at="12:00", length="30 min")
    new(s, "Report", "22 Dec", kind="deadline", at="15:00")
    assert free(s) == (
        ["21 13:15-17:00", "22 09:00-10:00", "22 12:30-17:00", "23 09:00-17:00", "24 09:00-17:00",
         "25 09:00-17:00"], [],
    )  # fmt: skip


def test_only_what_is_long_enough_and_why_there_is_none(s):
    new(s, "Workshop", "22 Dec", at="9:45", length="6 h 45", kind="time_block")
    new(s, "Offsite", "23 Dec", all_day=True, length="2 days")
    slots, why = free(s, "2026-12-22..2026-12-24")
    assert (slots, why) == ([], ["22 nothing long enough", "23 Offsite", "24 Offsite"])
    assert free(s, "22 Dec", length="30 min")[0] == ["22 09:00-09:45", "22 16:30-17:00"]
    refused(s.dispatch("schedule.free", length="1 day"), "INVALID_PARAMS")


def test_one_that_goes_past_midnight_takes_the_morning_too(s):
    new(s, "Night load", "21 Dec", at="22:00", length="12 h")
    assert free(s, "22 Dec")[0] == ["22 10:00-17:00"]


def test_personal_s_entries_take_their_time_and_removed_ones_none(s, personal):
    new(personal, "Dentist", "22 Dec", at="9:00", length="1 h")
    gone = new(s, "Cancelled", "22 Dec", at="12:00")
    remove(s, gone)
    assert free(s, "22 Dec")[0] == ["22 10:00-17:00"]


def test_what_takes_no_time_is_passed_over(s, personal):
    """A birthday and a holiday stand on their day, and the day's hours are free all the same."""
    new(personal, "Anna's birthday", "22 Dec", all_day=True, repeat="yearly", free=True)
    lunch = new(s, "Lunch is served", "22 Dec", at="12:00", length="2 h", free=True)
    assert free(s, "22 Dec") == (["22 09:00-17:00"], [])
    update(s, lunch, free=False)
    assert free(s, "22 Dec")[0] == ["22 09:00-12:00", "22 14:00-17:00"]


def test_one_day_of_a_series_may_take_no_time_or_be_the_only_one_that_does(s):
    taken = new(s, "Shift", "21 Dec", at="9:00", length="8 h", repeat="daily")
    update(s, taken, on="22 Dec", free=True)
    assert free(s) == (
        ["22 09:00-17:00"],
        [f"{day} nothing long enough" for day in (21, 23, 24, 25)],
    )
    update(s, taken, every=True, free=True)
    assert len(free(s)[0]) == 5
    update(s, taken, on="23 Dec", free=False)
    assert free(s)[1] == ["23 nothing long enough"]
    assert [one["free"] for one in listed(s)] == [True, True, False, True, True, True, True]
    assert (show(s, taken)["free"], show(s, taken, on="23 Dec")["free"]) == (True, False)


def test_a_day_that_is_over_is_not_free_nor_is_what_is_before_now(s, clock):
    clock.on("2026-12-23", "16:20")
    assert free(s) == (["24 09:00-17:00", "25 09:00-17:00"], ["23 nothing long enough"])
    clock.on("2026-12-23", "18:00")
    assert free(s)[1] == ["23 over for today"]


def test_the_days_and_hours_are_the_config_s():
    config = ScheduleConfig(free_days=("sunday", "Mon"), free_from="8:30", free_until="24:00")
    assert (config.free_days, config.free_from) == (("Mon", "Sun"), "08:30")
    for wrong in (
        {"free_days": ("someday",)},
        {"free_days": ()},
        {"free_from": "18:00"},
        {"free_until": "25:00"},
    ):
        with pytest.raises(HandlerError) as caught:
            ScheduleConfig(**wrong)
        assert caught.value.code == "INVALID_CONFIG" and caught.value.hint


def test_the_config_says_where_free_hours_are_looked_for(clock):
    from toft.testing import inline_session

    from .conftest import MODULES

    config = ScheduleConfig(free_days=("Sun",), free_from="00:00", free_until="24:00")
    with inline_session(modules=MODULES, schedule=config) as s:
        report = ok(s.dispatch("schedule.free", when="2027-03-22..2027-03-28"))
    # the night the clocks go forward has an hour less
    assert [(one["at"], one["until"], one["length"]) for one in report["free"]] == [
        ("00:00", "24:00", "23 h")
    ]


# -- tasks -------------------------------------------------------------------------------------


def task(s, title, due=None, **given):
    return ok(s.dispatch("work.create", title=title, due=due, **given))["id"]


def due(s, when="week", **given):
    report = ok(s.dispatch("schedule.list", when=when, **given))
    return [(one["due"], one["title"]) for one in report["tasks"]]


def test_open_tasks_with_a_due_date_show_and_move_with_it(full):
    id_ = task(full, "Load the grants", "24 Dec")
    task(full, "No date")
    task(full, "Next year", "12 Jan 2027")
    assert due(full) == [("2026-12-24", "Load the grants")]
    assert ok(full.dispatch("schedule.list"))["entries"] == []  # it is no entry
    ok(full.dispatch("work.set_due", tasks=[id_], due="22 Dec"))
    assert due(full) == [("2026-12-22", "Load the grants")]
    assert due(full, title="load") and not due(full, title="other")
    assert due(full, kind="meeting") == []
    ok(full.dispatch("work.set_status", tasks=[id_], status="done"))
    assert due(full) == []


def test_a_list_without_the_tasks_asks_nothing_of_them(full, monkeypatch):
    """Today has them in a part of their own."""
    task(full, "Load the grants", "24 Dec")
    monkeypatch.setattr("toft_work.listing.List.on_handle", None)
    assert due(full, tasks=False) == []


def test_a_toft_without_tasks_lists_the_entries_alone(s):
    new(s)
    assert ok(s.dispatch("schedule.list"))["tasks"] == []
    assert ok(s.dispatch("schedule.unplanned"))["tasks"] == []


def test_a_list_stands_when_the_tasks_cannot_be_read(full, monkeypatch):
    from toft.core.errors import ErrorCategory

    def fails(*_, **__):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "busy", "Try again.")

    new(full)
    monkeypatch.setattr("toft_work.listing.level_tasks", fails)
    report = warned(full.dispatch("schedule.list"), "CATALOG_BUSY")
    assert [one["title"] for one in report["entries"]] == ["Grants review"]


def unplanned(s, **given):
    return [one["title"] for one in ok(s.dispatch("schedule.unplanned", **given))["tasks"]]


def test_the_tasks_that_are_due_and_have_no_time_set_aside(full):
    late = task(full, "Late", "18 Dec")
    task(full, "This week", "27 Dec")
    task(full, "Next week", "28 Dec")
    waits = task(full, "Waits", "23 Dec")
    ok(full.dispatch("work.set_status", tasks=[waits], status="waiting", waiting_for="Anna"))
    task(full, "A part", "23 Dec", parent=late)
    assert unplanned(full) == ["Late", "This week"]
    assert unplanned(full, when="next week") == ["Late", "This week", "Next week"]
    block = new(full, "Late", "22 Dec", kind="time_block", about=[late])
    assert unplanned(full) == ["This week"]
    update(full, block, kind="meeting")
    assert unplanned(full) == ["Late", "This week"]


def test_time_that_is_over_is_set_aside_no_more(full, clock):
    id_ = task(full, "Load", "23 Dec")
    new(full, "Load", "21 Dec", at="10:00", kind="time_block", about=[id_])
    assert unplanned(full) == []
    clock.on("2026-12-21", "10:50")
    assert unplanned(full) == ["Load"]
    weekly = new(full, "Every week", "14 Dec", at="10:00", kind="time_block", repeat="weekly",
                 about=[id_])  # fmt: skip
    assert unplanned(full) == []
    remove(full, weekly, every=True)
    assert unplanned(full) == ["Load"]


def planned(s, *ids):
    report = ok(s.dispatch("schedule.set_aside", tasks=list(ids)))
    return {one["id"]: one["day"] for one in report["tasks"]}


def test_of_the_tasks_that_are_asked_for_it_says_which_a_time_block_is_about(full, clock):
    """Whatever they are due, and one that waits or is a part of another too."""
    bare, parts = task(full, "No date"), task(full, "Whole", "24 Dec")
    step = task(full, "A part", parent=parts)
    waits = task(full, "Waits", "18 Dec")
    ok(full.dispatch("work.set_status", tasks=[waits], status="waiting", waiting_for="Anna"))
    met = task(full, "Only talked about")
    new(full, "Two of them", "12 Jan 2027", kind="time_block", about=[bare, step])
    new(full, "Sooner", "23 Dec", kind="time_block", about=[bare])
    new(full, "Ask her", "22 Dec", kind="time_block", all_day=True, about=[waits])
    new(full, "Talk", "22 Dec", about=[met])
    new(full, "Say it", "22 Dec", at="10:00", kind="deadline", about=[met])
    assert planned(full, bare, parts, step, waits, met) == {
        bare: "2026-12-23", step: "2027-01-12", waits: "2026-12-22",
    }  # fmt: skip
    assert planned(full, parts) == planned(full) == {}
    clock.on("2027-02-01")
    assert planned(full, bare, parts, step, waits, met) == {}


def test_a_block_is_on_the_next_day_of_its_series_that_is_not_over(full, clock):
    id_ = task(full, "Load")
    weekly = new(full, "Load", "14 Dec", at="10:00", kind="time_block", repeat="weekly",
                 about=[id_])  # fmt: skip
    assert planned(full, id_) == {id_: "2026-12-21"}
    clock.on("2026-12-21", "10:50")
    assert planned(full, id_) == {id_: "2026-12-28"}
    update(full, weekly, on="28 Dec", day="30 Dec")
    assert planned(full, id_) == {id_: "2026-12-30"}
    ok(full.dispatch("artifacts.set_status", id=weekly, status="archived"))
    assert planned(full, id_) == {}


def test_a_block_that_began_yesterday_is_on_today(full, clock):
    id_ = task(full, "Load")
    new(full, "Night shift", "21 Dec", at="22:00", length="8 h", kind="time_block", about=[id_])
    clock.on("2026-12-22", "03:00")
    assert planned(full, id_) == {id_: "2026-12-22"}
    clock.on("2026-12-22", "06:00")
    assert planned(full, id_) == {}


def test_a_day_of_a_series_that_is_of_another_kind_counts_as_that(full):
    """Two that are left, and both are meetings now."""
    id_ = task(full, "Load")
    days = new(full, "Load", "21 Dec", kind="time_block", repeat="FREQ=DAILY;COUNT=3", about=[id_])
    for day in ("21 Dec", "22 Dec"):
        update(full, days, on=day, kind="meeting")
    assert planned(full, id_) == {id_: "2026-12-23"}
    remove(full, days, on="23 Dec")
    assert planned(full, id_) == {}
    talks = new(full, "Talk", "28 Dec", repeat="FREQ=DAILY;COUNT=3", about=[id_])
    update(full, talks, on="30 Dec", kind="time_block")
    assert planned(full, id_) == {id_: "2026-12-30"}


@pytest.mark.parametrize(
    ("damage", "code"),
    [
        ("UPDATE entries SET repeat = 'FREQ=SOMETIMES'", "ENTRY_DAMAGED"),
        ("UPDATE entries SET zone = 'Mars/Olympus'", "ZONE_UNKNOWN"),
    ],
)
def test_a_block_that_nobody_can_say_the_days_of_plans_nothing_and_that_is_told(full, damage, code):
    id_ = task(full, "Load", "23 Dec")
    new(full, "Load", kind="time_block", repeat="weekly", about=[id_])
    rows(damage)
    assert warned(full.dispatch("schedule.set_aside", tasks=[id_]), code)["tasks"] == []
    report = warned(full.dispatch("schedule.unplanned"), code)
    assert [one["title"] for one in report["tasks"]] == ["Load"]


def test_only_a_time_block_that_is_about_it_matters(full):
    """Not one that is linked to it another way, nor a meeting, also one that can't be read."""
    id_ = task(full, "Load")
    new(full, "Talk", repeat="weekly", about=[id_])
    rows("UPDATE entries SET repeat = 'FREQ=SOMETIMES'")
    other = new(full, "Other work", kind="time_block")
    ok(full.dispatch("artifacts.link", source=other, type="references", target=id_))
    assert planned(full, id_) == {}


def test_a_block_that_artifacts_lost_plans_nothing_and_that_is_told(full):
    id_ = task(full, "Load")
    block = new(full, "Load", kind="time_block", about=[id_])
    rows("DELETE FROM artifacts WHERE id = ?", block, module="artifacts")
    report = warned(full.dispatch("schedule.set_aside", tasks=[id_]), "ENTRY_UNREGISTERED")
    assert report["tasks"] == []


def test_none_of_them_is_a_run(full):
    task(full, "Load", "23 Dec")
    before = runs()
    for operation in ("schedule.free", "schedule.unplanned", "schedule.list"):
        ok(full.dispatch(operation))
    assert runs() == before
