"""A line of the plan names a task by its title, and any two tasks may have the same one: a task
that repeats has it each time. What such a line shows, and what a tick of it closes, is the one that
is to do; when that is not clear, the line is ticked alone and says why."""

from __future__ import annotations

import pytest

from .conftest import new, ok, refused, save_log, show


def planned(s, *lines: str) -> None:
    save_log(s, "# Today\n\n## Plan\n\n" + "\n".join(f"- [ ] {one}" for one in lines) + "\n")


def plan(s) -> list[dict]:
    return show(s, "log", wide=True)["log"]["plan"]


def says(s) -> list[tuple[str, str | None]]:
    """What the terminal says of each line."""
    return [(one["text"], one["task"]) for one in show(s, "log")["log"]["plan"]]


def of_line(line: dict) -> list[tuple[str, str | None]]:
    return [(one["status"], one["due"]) for one in line["tasks"]]


def links(line: dict) -> list[str]:
    """Where a press on its words leads."""
    return [part["to"]["id"] for part in line["says"] if part["to"]]


def tick(s, line: dict):
    """As the page does it."""
    return s.dispatch("day.tick", line=line["line"], key=line["key"], closes=line["closes"] or "")


def left(s) -> list[tuple[str, str | None]]:
    return [(one["title"], one["due"]) for one in ok(s.dispatch("work.list"))["tasks"]]


WATER = "Water the plants"


@pytest.fixture
def second_day(s, clock) -> tuple[str, str]:
    """A daily task that was done yesterday, by its line, and today's, which has a line too."""
    first = new(s, WATER, due="today", repeat="daily")
    planned(s, f"[[{WATER}]]")
    assert ok(tick(s, plan(s)[0]))["task"] == first
    clock.later(days=1)
    planned(s, "Coffee", f"[[{WATER}]]")
    (today,) = ok(s.dispatch("work.list"))["tasks"]
    return first, today["id"]


def test_a_daily_task_s_line_is_about_today_s_one_on_its_second_day_too(s, second_day):
    first, today = second_day
    line = plan(s)[1]
    assert (line["closes"], of_line(line), links(line)) == (
        today,
        [("open", "2026-12-22")],
        [today],
    )
    done = ok(tick(s, line))
    assert (done["task"], done["next_due"]) == (today, "2026-12-23")
    assert show(s, "tasks")["tasks"]["due"] == []
    # what it closed shows, done, and not the one of tomorrow
    line = plan(s)[1]
    assert (line["ticked"], of_line(line), links(line)) == (True, [("done", "2026-12-22")], [today])
    ok(s.dispatch("day.undo", run_id=done["undo"]))
    line = plan(s)[1]
    assert (line["ticked"], line["closes"], left(s)) == (False, today, [(WATER, "2026-12-22")])


def test_a_line_that_is_ticked_again_by_its_number_leaves_tomorrow_s_one(s, second_day):
    line = plan(s)[1]["line"]
    assert ok(s.dispatch("day.tick", line=line))["task"] == second_day[1]
    assert ok(s.dispatch("day.tick", line=line))["already"] is True
    assert left(s) == [(WATER, "2026-12-23")]


def test_two_windows_that_tick_one_line_close_one_task(s, second_day):
    line = plan(s)[1]
    ok(tick(s, line))
    assert ok(tick(s, line))["already"] is True
    assert left(s) == [(WATER, "2026-12-23")]


def test_a_line_whose_task_was_done_elsewhere_today_closes_not_the_next_one(s, second_day):
    before = plan(s)[1]
    ok(s.dispatch("work.set_status", status="done", tasks=[second_day[1]]))
    line = plan(s)[1]
    assert (line["closes"], of_line(line), links(line)) == (
        None, [("done", "2026-12-22")], [second_day[1]],
    )  # fmt: skip
    # a page that was open since before says that it closes the one that is done by now
    assert ok(tick(s, before))["task"] is None
    assert plan(s)[1]["ticked"] is True and left(s) == [(WATER, "2026-12-23")]


def test_of_two_open_ones_neither_is_closed_and_the_line_says_so(s):
    a, b = new(s, "Follow up", due="2026-12-28"), new(s, "Follow up", due="today")
    planned(s, "[[Follow up]] with the bank")
    (line,) = plan(s)
    assert (line["closes"], line["alike"], line["links"]) == (None, 2, 1)
    assert {one["id"] for one in line["tasks"]} == {a, b} and links(line) == []
    assert says(s) == [("Follow up with the bank", "2 open tasks are called so")]
    assert ok(tick(s, line))["task"] is None
    assert ok(s.dispatch("work.list"))["total"] == 2
    refused(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=a), "TASK_CHANGED")


def test_many_open_ones_are_counted_and_three_are_shown(s):
    for n in range(5):
        new(s, "Follow up", due=f"2026-12-2{9 - n}")
    planned(s, "[[Follow up]]")
    (line,) = plan(s)
    assert line["alike"] == 5
    assert [one["due"] for one in line["tasks"]] == ["2026-12-25", "2026-12-26", "2026-12-27"]


@pytest.mark.parametrize("open_first", [True, False])
def test_the_one_that_is_open_counts_before_those_that_are_done(s, clock, open_first):
    made = [new(s, "Follow up") for _ in range(3)]
    still = made.pop(0 if open_first else 2)
    ok(s.dispatch("work.set_status", status="done", tasks=made))
    clock.later(days=2)
    planned(s, "[[Follow up]]")
    (line,) = plan(s)
    assert (line["closes"], links(line), line["alike"]) == (still, [still], 0)


def test_of_those_that_are_all_done_the_last_one_shows_as_done(s, clock):
    a, b, c = (new(s, "Follow up") for _ in range(3))
    for one in (a, c, b):
        ok(s.dispatch("work.set_status", status="done", tasks=[one]))
        clock.later(days=2)
    planned(s, "[[Follow up]]")
    (line,) = plan(s)
    assert [one["id"] for one in line["tasks"]] == [b] == links(line)
    assert (line["tasks"][0]["status"], line["closes"]) == ("done", None)
    assert says(s) == [("Follow up", "done")]


def test_one_that_was_archived_is_none_of_them(s):
    a, b = new(s, "Follow up"), new(s, "Follow up")
    ok(s.dispatch("artifacts.set_status", id=b, status="archived"))
    planned(s, "[[Follow up]]")
    assert plan(s)[0]["closes"] == a


def test_a_title_that_the_task_had_before_is_no_other_s(s):
    a = new(s, "Follow up")
    ok(s.dispatch("work.update", task=a, title="Ring the bank"))
    new(s, "Ring the bank")
    planned(s, "[[Follow up]]")
    (line,) = plan(s)
    assert (line["closes"], line["alike"]) == (a, 0)


def test_personal_s_ones_are_told_apart_from_the_level_s(s, personal):
    own = new(s, "Dentist")
    theirs = new(personal, "Dentist")
    planned(s, "[[Dentist]]", "[[personal:Dentist]]")
    mine, other = plan(s)
    assert (mine["closes"], mine["alike"]) == (own, 0)
    assert ([one["id"] for one in other["tasks"]], other["closes"]) == (
        [f"personal:{theirs}"],
        None,
    )


def test_two_links_of_which_one_has_two_tasks_are_two_links(s):
    new(s, "Follow up"), new(s, "Follow up"), new(s, "Call Anna")
    planned(s, "[[Follow up]] and [[Call Anna]]")
    (line,) = plan(s)
    assert (line["links"], line["alike"], line["closes"]) == (2, 2, None)
