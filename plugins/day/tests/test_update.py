"""What is told to others of the work: plain lines under Done, In progress, Waiting and Next. What
must never happen: that something of Personal's stands in a tenant's, or that a line says more than
the title that the owner wrote."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from toft.contracts import Status
from toft_day.update import text_of

from .conftest import after_a_look, damage, new, ok, refused, rows, runs, show
from .test_week import at, set_status

HEADS = ("done", "in_progress", "waiting", "next")


def update(s, **params):
    return show(s, "update", **params)["update"]


def titles(report) -> dict[str, list[str]]:
    """The titles under each head that has any."""
    return {head: [one["title"] for one in report[head]] for head in HEADS if report[head]}


def test_each_task_stands_under_what_it_is(s):
    done, going, waits = (new(s, one) for one in ("Load it", "Agree the names", "Get the grant"))
    set_status(s, "done", done)
    set_status(s, "in_progress", going)
    set_status(s, "waiting", waits, waiting_for="Bo of the DBA team")
    set_status(s, "dropped", new(s, "A report nobody reads"))
    new(s, "Write the contract", due="today")
    new(s, "Some day")
    report = update(s)
    assert titles(report) == {
        "done": ["Load it"], "in_progress": ["Agree the names"], "waiting": ["Get the grant"],
        "next": ["Write the contract"],
    }  # fmt: skip
    assert report["text"] == (
        "Done\n- Load it\n\nIn progress\n- Agree the names\n\nWaiting\n- Get the grant\n\n"
        "Next\n- Write the contract"
    )


@pytest.mark.parametrize(
    ("today", "since", "until"),
    [
        ("2026-12-21T09:00", "2026-12-18", "2026-12-22"),  # a Monday: Friday, and the weekend
        ("2026-12-23T09:00", "2026-12-22", "2026-12-24"),
        ("2026-12-25T09:00", "2026-12-24", "2026-12-28"),  # a Friday: until Monday
        ("2026-12-26T09:00", "2026-12-25", "2026-12-28"),
        ("2026-12-27T09:00", "2026-12-25", "2026-12-28"),
    ],
)
def test_it_is_of_the_working_day_before_and_the_one_after(s, clock, today, since, until):
    late, before, last = (new(s, one, due=until) for one in ("late", "before", "last"))
    after = new(s, "after", due=until)
    ok(s.dispatch("work.set_due", due=str(datetime.fromisoformat(today).date()), tasks=[late]))
    for id_, day in ((before, since), (last, since)):
        at(clock, f"{day}T00:00")
        clock.later(minutes=-1 if id_ == before else 1)
        set_status(s, "done", id_)
    at(clock, today)
    report = update(s)
    assert (report["first"], report["due_by"]) == (since, until)
    assert report["last"] == today[:10]
    assert titles(report) == {"done": ["last"], "next": ["late", "after"]}
    at(clock, f"{until}T09:00")
    clock.later(days=-10)
    ok(s.dispatch("work.set_due", due="2027-01-04", tasks=[after]))
    at(clock, today)
    assert titles(update(s))["next"] == ["late"]


def test_what_is_late_is_next(s):
    new(s, "late", due="14 Dec")
    assert titles(update(s)) == {"next": ["late"]}


def test_a_subtask_goes_with_its_task_when_both_are_the_same(s):
    whole = new(s, "Move the ledger")
    for title in ("one", "two"):
        new(s, title, parent=whole)
    set_status(s, "in_progress", whole, "one")
    set_status(s, "done", "two")
    assert titles(update(s)) == {"done": ["two"], "in_progress": ["Move the ledger"]}


def test_one_that_gets_done_while_it_is_read_is_told_once(s, monkeypatch):
    id_ = new(s, "Load it")
    set_status(s, "in_progress", id_)
    after_a_look(monkeypatch, lambda: set_status(s, "done", id_))
    assert titles(update(s)) == {"done": ["Load it"]}


def test_personals_tasks_are_no_tenants_update(s, personal):
    for session, title in ((s, "ours"), (personal, "mine")):
        set_status(session, "done", new(session, title))
        new(session, f"{title}, today", due="today")
    assert titles(update(s)) == {"done": ["ours"], "next": ["ours, today"]}
    assert titles(update(personal)) == {"done": ["mine"], "next": ["mine, today"]}
    damage("work", "personal")
    assert titles(update(s)) == {"done": ["ours"], "next": ["ours, today"]}


def test_a_title_stands_as_it_is_written(s):
    title = "Load <b>raw</b> *_orders_* | [[x]] # 1"
    set_status(s, "done", new(s, title))
    assert update(s)["text"] == f"Done\n- {title}"
    assert text_of({"done": [{"title": title}], "next": []}) == f"Done\n- {title}"


def test_it_is_no_part_of_the_day_unless_it_is_asked_for(s):
    assert "update" not in show(s)
    assert "update" not in ok(s.dispatch("day.week"))
    new(s, "Call Anna", due="today")
    before = runs()
    update(s)
    assert runs() == before


def test_what_can_not_be_read_is_no_empty_update(s, breaks):
    breaks("toft_work.listing.List")
    refused(s.dispatch("day.show", parts=["update"]), "BROKEN")
    refused(s.dispatch("day.show", standup=True), "BROKEN")


def test_an_update_that_lacks_something_says_so(s):
    set_status(s, "done", new(s, "Load it"))
    set_status(s, "done", new(s, "Lost"))
    rows("artifacts", "DELETE FROM artifacts WHERE name = 'Lost'")
    result = s.dispatch("day.show", standup=True)
    assert result.status is Status.PARTIAL and result.report["not_whole"] == ["update"]
    assert result.report["text"] == "Done\n- Load it"
    assert [one.code for one in result.warnings] == ["TASK_UNREGISTERED"]


# -- of a week -------------------------------------------------------------------------------------


def test_a_weeks_is_what_got_done_in_it_and_what_is_planned_until_the_end_of_the_next(s, clock):
    at(clock, "2026-12-15T10:00")
    set_status(s, "done", new(s, "last week"))
    at(clock, "2026-12-21T09:00")
    set_status(s, "done", new(s, "this week"))
    new(s, "next week", due="2027-01-03")
    new(s, "after that", due="2027-01-04")
    said = ok(s.dispatch("day.week", parts=["update"]))["update"]
    assert titles(said) == {"done": ["this week"], "next": ["next week"]}
    days = ("first", "last", "due_by")
    assert [said[key] for key in days] == ["2026-12-21", "2026-12-27", "2027-01-03"]
    said = ok(s.dispatch("day.week", week="last", parts=["update"]))["update"]
    assert titles(said) == {"done": ["last week"], "next": ["next week"]}
    assert [said[key] for key in days] == ["2026-12-14", "2026-12-20", "2027-01-03"]


# -- in a terminal ---------------------------------------------------------------------------------


def test_toft_today_standup_prints_plain_lines_alone(cli):
    assert cli("work", "create", "Load the orders", "--due", "today")[0] == 0
    assert cli("work", "create", "Agree the names")[0] == 0
    assert cli("work", "set-status", "in_progress", "Agree the names")[0] == 0
    said = "In progress\n- Agree the names\n\nNext\n- Load the orders"
    assert cli("today", "--standup") == (0, f"{said}\n", "")
    report = json.loads(cli("today", "--standup", "--json")[1])["report"]
    assert report == {"text": said}


def test_one_with_nothing_to_tell_says_what_is_told(cli):
    code, out, _ = cli("today", "--standup")
    assert code == 0 and "since Fri 18 Dec" in out and "toft today" not in out


def test_it_goes_without_parts(cli):
    code, _, err = cli("today", "tasks", "--standup")
    assert code == 2 and "INVALID_PARAMS" in err and "hint: " in err
