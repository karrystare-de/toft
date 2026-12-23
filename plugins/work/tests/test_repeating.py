"""A repeating task that is done makes the next one: when, and with what."""

from __future__ import annotations

import pytest

from toft.testing import act_before
from toft_work.catalog import WorkCatalog

from .conftest import done, killed_adding, listed, new, ok, refused, rows, show


def next_after(s, task: str) -> dict:
    """The task made when `task` was done, as it says itself."""
    id_ = show(s, task)["next"]["id"]
    return show(s, id_)


def test_done_makes_the_next_one_and_the_done_one_stays_done(s):
    id_ = new(s, "Read the alerts", due="today", repeat="weekly", priority="high",
              description="All of them.")  # fmt: skip
    report = done(s, id_)
    assert report["made"] == 1 and report["tasks"][0]["next_due"] == "2026-12-28"
    was, after = show(s, id_), next_after(s, id_)
    assert (was["status"], was["due"]) == ("done", "2026-12-21")
    assert (after["title"], after["status"], after["due"]) == (
        "Read the alerts", "open", "2026-12-28",
    )  # fmt: skip
    assert (after["priority"], after["description"]) == ("high", "All of them.")
    assert after["repeat"] == "FREQ=WEEKLY;BYDAY=MO" and after["closed_at"] is None
    assert after["previous"]["id"] == id_


@pytest.mark.parametrize(
    ("due", "today", "comes"),
    [
        ("2026-12-21", "2026-12-21", "2026-12-28"),  # done the day it is due
        ("2026-12-21", "2026-12-17", "2026-12-28"),  # early: not on the day it was due anyway
        ("2026-12-21", "2026-12-23", "2026-12-28"),  # a little late
        ("2026-11-30", "2026-12-21", "2026-12-28"),  # three weeks late: once, not three times
        ("2026-11-30", "2026-12-20", "2026-12-21"),
    ],
)
def test_the_next_date_is_the_first_after_the_due_day_and_after_today(s, clock, due, today, comes):
    id_ = new(s, "x", due=due, repeat="FREQ=WEEKLY;BYDAY=MO")
    clock.on(today)
    done(s, id_)
    assert next_after(s, id_)["due"] == comes


def test_a_monthly_task_on_the_31st_passes_over_the_short_months(s):
    id_ = new(s, "Close the month", due="2027-01-31", repeat="monthly")
    done(s, id_)
    assert next_after(s, id_)["due"] == "2027-03-31"
    last = new(s, "Last day", due="2027-01-31", repeat="FREQ=MONTHLY;BYMONTHDAY=-1")
    done(s, last)
    assert next_after(s, last)["due"] == "2027-02-28"


def test_a_yearly_task_on_29_february_waits_for_a_leap_year(s):
    id_ = new(s, "x", due="2028-02-29", repeat="yearly")
    done(s, id_)
    assert next_after(s, id_)["due"] == "2032-02-29"


def test_a_rule_ends_on_its_day_and_after_its_count(s, clock):
    until = new(s, "a", due="today", repeat="FREQ=WEEKLY;BYDAY=MO;UNTIL=20261228")
    done(s, until)
    second = next_after(s, until)
    assert second["due"] == "2026-12-28"
    clock.on("2026-12-28")
    assert done(s, second["id"])["made"] == 0
    count = new(s, "b", due="today", repeat="FREQ=DAILY;COUNT=2")
    done(s, count)
    last = next_after(s, count)
    assert last["repeat"] == "FREQ=DAILY;COUNT=1"
    assert done(s, last["id"])["made"] == 0


def test_with_no_due_date_the_next_one_counts_from_the_day_it_is_done(s, clock):
    id_ = new(s, "x", repeat="FREQ=WEEKLY;BYDAY=FR")
    ok(s.dispatch("work.update", task=id_, due="none"))
    assert show(s, id_)["due"] is None
    clock.on("2026-12-25")
    done(s, id_)
    assert next_after(s, id_)["due"] == "2027-01-01"


def test_done_again_makes_no_second_next_one(s):
    id_ = new(s, "x", due="today", repeat="weekly")
    done(s, id_)
    ok(s.dispatch("work.set_status", status="open", tasks=[id_]))
    assert done(s, id_)["made"] == 0
    assert len(listed(s, status="all")) == 2


def test_a_dropped_task_does_not_come_back(s):
    id_ = new(s, "x", due="today", repeat="weekly")
    report = ok(s.dispatch("work.set_status", status="dropped", tasks=[id_]))
    assert report["made"] == 0 and "does not come back" in report["note"]
    assert listed(s) == []


def test_the_next_one_keeps_the_tags_and_the_links_it_makes(s):
    about = ok(s.dispatch("storage.create", scope="erp"))["id"]
    old, id_ = new(s, "Old"), new(s, "x", due="today", repeat="weekly")
    ok(s.dispatch("artifacts.tag", id=id_, tags=["ops", "each week"]))
    ok(s.dispatch("artifacts.link", source=id_, type="references", target=about))
    ok(s.dispatch("artifacts.link", source=id_, type="supersedes", target=old))
    ok(s.dispatch("artifacts.link", source=old, type="part_of", target=id_))
    ok(s.dispatch("work.set_status", status="waiting", tasks=[id_], waiting_for="the DBA"))
    done(s, id_)
    after = next_after(s, id_)
    assert sorted(after["tags"]) == ["each week", "ops"] and after["waiting_for"] is None
    links = ok(s.dispatch("artifacts.related", id=after["id"]))["links"]
    assert [(one["type"], one["id"]) for one in links] == [("references", about)]


def test_a_link_to_what_is_gone_does_not_stop_the_next_one(s):
    about, id_ = new(s, "Gone"), new(s, "x", due="today", repeat="weekly")
    ok(s.dispatch("artifacts.link", source=id_, type="references", target=about))
    rows("DELETE FROM artifacts WHERE id = ?", about, module="artifacts")
    result = s.dispatch("work.set_status", status="done", tasks=[id_])
    assert ok(result)["made"] == 1
    assert next_after(s, id_)["due"] == "2026-12-28"


def test_the_next_one_has_the_subtasks_again_open_and_as_much_later(s):
    parent = new(s, "Release", due="today", repeat="weekly")
    for title, due in (("Tests", "20 Dec"), ("Notes", None), ("Skipped", None)):
        new(s, title, parent=parent, **({"due": due} if due else {}))
    done(s, "Tests")
    ok(s.dispatch("work.set_status", status="dropped", tasks=["Skipped"]))
    done(s, parent)
    subs = next_after(s, parent)["subtasks"]
    assert [(one["title"], one["status"]) for one in subs] == [("Tests", "open"), ("Notes", "open")]
    assert [one["due"] for one in subs][1] is None
    was = show(s, parent)["subtasks"]
    assert [one["status"] for one in was] == ["done", "open", "dropped"]


def test_a_subtask_that_was_archived_does_not_go_along(s):
    id_ = new(s, "Read the alerts", due="today", repeat="weekly")
    new(s, "Open them", parent=id_)
    away = new(s, "Print them", parent=id_)
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))
    report = ok(s.dispatch("work.set_status", status="done", tasks=[id_]))
    assert report["tasks"][0]["subtasks_open"] == 1
    after = show(s, report["tasks"][0]["next_id"])
    assert [sub["title"] for sub in after["subtasks"]] == ["Open them"]


def test_a_subtask_that_repeats_comes_back_under_the_same_task(s):
    parent = new(s, "Move house")
    sub = new(s, "Pack a box", parent=parent, due="today", repeat="daily")
    done(s, sub)
    assert next_after(s, sub)["part_of"]["id"] == parent


def test_a_kill_before_the_change_is_written_leaves_the_task_as_it_was(s):
    """The next one's artifact is made by then: it has no row, so no list shows it, and
    `work.doctor` finds it."""
    id_ = new(s, "x", due="today", repeat="weekly")

    killed_adding("work.set_status", status="done", tasks=[id_])
    assert [one["id"] for one in listed(s)] == [id_]
    assert (show(s, id_)["status"], show(s, id_)["next"]) == ("open", None)
    assert len(ok(s.dispatch("artifacts.find", type="task"))["artifacts"]) == 2


def test_what_a_failed_change_made_is_taken_back(s, monkeypatch):
    id_ = new(s, "x", due="today", repeat="weekly")

    def failing():
        raise OSError(28, "No space left on device")

    act_before(monkeypatch, WorkCatalog, "add", failing)
    assert not s.dispatch("work.set_status", status="done", tasks=[id_]).ok
    assert [one["id"] for one in ok(s.dispatch("artifacts.find", type="task"))["artifacts"]] == [
        id_
    ]
    assert show(s, id_)["status"] == "open"


def test_a_rule_toft_cannot_read_breaks_only_itself(s):
    id_, other = new(s, "x", due="today", repeat="weekly"), new(s, "y")
    rows("UPDATE tasks SET repeat = 'FREQ=NEVER' WHERE id = ?", id_)
    assert {one["title"] for one in listed(s)} == {"x", "y"}
    assert show(s, id_)["repeats"] is None and show(s, id_)["repeat"] == "FREQ=NEVER"
    assert done(s, id_, other)["made"] == 0


def test_the_task_page_says_what_comes(s):
    id_ = new(s, "x", due="24 Dec", repeat="weekly")
    assert show(s, id_)["coming"] == ["2026-12-31", "2027-01-07", "2027-01-14"]
    assert show(s, new(s, "y"))["coming"] == []


def test_an_undone_done_takes_the_next_one_away(s):
    id_ = new(s, "x", due="today", repeat="weekly")
    sub = new(s, "sub", parent=id_)
    report = done(s, id_)
    ok(s.dispatch("work.undo", run_id=report["undo"]))
    was = show(s, id_)
    assert (was["status"], was["next"], was["closed_at"]) == ("open", None, None)
    left = ok(s.dispatch("artifacts.find", type="task"))["artifacts"]
    assert {one["id"] for one in left} == {id_, sub}
    assert done(s, id_)["made"] == 1


def test_done_is_not_undone_once_the_next_one_was_worked_on(s):
    id_ = new(s, "x", due="today", repeat="weekly")
    report = done(s, id_)
    ok(s.dispatch("work.update", task=show(s, id_)["next"]["id"], priority="high"))
    refused(s.dispatch("work.undo", run_id=report["undo"]), "CHANGED_SINCE")
    assert show(s, id_)["status"] == "done" and len(listed(s)) == 1
