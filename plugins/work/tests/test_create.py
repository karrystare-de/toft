"""work.create: a task needs only a title."""

from __future__ import annotations

import pytest

import toft_work
from toft.testing import act_before, inline_session
from toft_work.tasks import Tasks

from .conftest import listed, new, ok, refused, rows, runs, show, titles

DBA = "Reply to the DBA team about SCN retention"


def test_every_operation_runs_in_main_and_the_module_registers_what_it_keeps():
    assert {handler.runs_in for handler in toft_work.MODULE.handlers} == {"main"}
    assert toft_work.MODULE.artifact_types == ("task", "initiative")


def test_a_task_needs_only_a_title_and_starts_open_with_no_date(s):
    made = ok(s.dispatch("work.create", title=DBA))
    task = show(s, made["id"])
    assert (task["title"], task["status"], task["due"]) == (DBA, "open", None)
    assert (task["priority"], task["repeats"], task["description"]) == ("normal", None, "")
    artifact = ok(s.dispatch("artifacts.get", id=made["id"]))
    assert (artifact["type"], artifact["module"], artifact["name"]) == ("task", "work", DBA)
    assert artifact["unsorted"] is False


def test_a_task_can_say_when_how_pressing_and_what_there_is_to_say(s):
    id_ = new(s, DBA, due="24 Dec", priority="high", description="Ask for 48 h.\r\n\r\n- SCN")
    task = show(s, id_)
    assert (task["due"], task["priority"]) == ("2026-12-24", "high")
    assert task["description"] == "Ask for 48 h.\n\n- SCN"


@pytest.mark.parametrize(
    ("typed", "day"),
    [("today", "2026-12-21"), ("tomorrow", "2026-12-22"), ("fri", "2026-12-25"),
     ("next week", "2026-12-28"), ("2027-01-04", "2027-01-04")],
)  # fmt: skip
def test_a_day_is_typed_as_a_person_says_it(s, typed, day):
    assert show(s, new(s, "x", due=typed))["due"] == day


def test_a_task_can_have_tags_from_the_start(s):
    made = ok(s.dispatch("work.create", title=DBA, tags=["oracle, Oracle", "dwh/exit"]))
    assert made["tags"] == ["oracle", "dwh/exit"] == show(s, made["id"])["tags"]
    refused(s.dispatch("work.create", title=DBA, tags=["a//b"]), "INVALID_PARAMS")
    assert titles(s) == [DBA]


def test_today_is_the_day_at_the_owner_s_computer(s, clock):
    from datetime import timedelta, timezone

    clock.set(2026, 12, 22, 0, 30)  # 23:30 on the 21st in UTC
    assert show(s, new(s, "a", due="today"))["due"] == "2026-12-22"
    clock.set(2026, 12, 21, 23, 30, tz=timezone(timedelta(hours=-8)))  # the 22nd in UTC
    assert show(s, new(s, "b", due="today"))["due"] == "2026-12-21"


def test_two_tasks_may_have_one_title(s):
    first, second = new(s, "Test it"), new(s, "test it")
    assert first != second and titles(s) == ["Test it", "test it"]


@pytest.mark.parametrize("title", ["", "   ", "two\nlines", "x" * 10_000, "\u202eabc", "@last"])
def test_a_title_is_one_line_of_what_shows(s, title):
    error = refused(s.dispatch("work.create", title=title), "INVALID_PARAMS")
    assert "`title`" in error.message and listed(s) == []


def test_a_title_may_be_in_any_script(s):
    assert show(s, new(s, "اكتب التقرير 😀"))["title"] == "اكتب التقرير 😀"


@pytest.mark.parametrize(
    ("given", "field"),
    [({"due": "someday"}, "due"), ({"due": "2026-02-30"}, "due"),
     ({"repeat": "each full moon"}, "repeat"), ({"repeat": "FREQ=WEEKLY;INTERVAL=2"}, "repeat")],
)  # fmt: skip
def test_what_is_no_day_or_no_rule_is_refused_before_anything_is_made(s, given, field):
    error = refused(s.dispatch("work.create", title="x", **given), "INVALID_PARAMS")
    assert f"`{field}`" in error.message
    assert ok(s.dispatch("artifacts.find", type="task"))["artifacts"] == []


@pytest.mark.parametrize(
    ("param", "value"),
    [("title", "two\nlines"), ("title", "password=hunter2-hunter2"), ("due", "fryday"),
     ("repeat", "each full moon"),
     ("description", "a" * 100_001), ("description", "password=hunter2-hunter2"),
     ("parent", "Nothing"), ("initiative", "Nothing")],
)  # fmt: skip
def test_a_refusal_says_which_param_it_is_about_for_a_form_to_say_it_there(s, param, value):
    result = s.dispatch("work.create", **{"title": "x", param: value})
    assert [error.param for error in result.errors] == [param]


def test_a_rule_is_kept_whole_with_its_first_day(s):
    """Without a date, a task that repeats is due on the rule's first day from today."""
    weekly = show(s, new(s, "Read the alerts", repeat="FREQ=WEEKLY;BYDAY=TH"))
    assert (weekly["due"], weekly["repeat"]) == ("2026-12-24", "FREQ=WEEKLY;BYDAY=TH")
    assert weekly["repeats"] == "every Thu"
    daily = show(s, new(s, "Water the plant", repeat="daily"))
    assert daily["due"] == "2026-12-21"
    monthly = show(s, new(s, "Close the month", due="31 Dec", repeat="monthly"))
    assert monthly["repeat"] == "FREQ=MONTHLY;BYMONTHDAY=31"


def test_a_rule_that_ends_before_the_task_is_due_is_refused(s):
    error = refused(
        s.dispatch("work.create", title="x", due="31 Dec", repeat="FREQ=DAILY;UNTIL=20261224"),
        "INVALID_PARAMS",
    )
    assert "`repeat`" in error.message and "UNTIL" in error.hint


def test_subtasks_go_one_level_deep(s):
    parent = new(s, "Build customer billing")
    sub = new(s, "Agree the columns", parent=parent)
    assert show(s, sub)["part_of"] == {"id": parent, "title": "Build customer billing"}
    assert [one["id"] for one in show(s, parent)["subtasks"]] == [sub]
    error = refused(s.dispatch("work.create", title="deeper", parent=sub), "SUBTASK_DEPTH")
    assert "one level deep" in error.hint and parent in error.hint
    assert ok(s.dispatch("artifacts.find", type="task", name="deeper"))["artifacts"] == []


def test_a_subtask_of_a_task_that_is_not_there_is_refused(s):
    assert refused(s.dispatch("work.create", title="x", parent="Nothing"), "TASK_NOT_FOUND")
    assert listed(s, subtasks=True) == []


def test_a_secret_is_refused_wherever_it_is_typed(s):
    secret = "password=hunter2-hunter2"
    for given in ({"title": secret}, {"title": "x", "description": secret}):
        error = refused(s.dispatch("work.create", **given), "SECRET_IN_TEXT")
        assert "hunter2" not in error.message + (error.hint or "")
    assert listed(s) == []


def test_a_description_that_is_a_document_is_refused(s):
    error = refused(
        s.dispatch("work.create", title="x", description="a" * 100_001), "INVALID_PARAMS"
    )
    assert "toft docs new" in error.hint


def test_run_history_keeps_no_word_of_the_owner_s(s):
    sub = "A subtask called Falkor"
    parent = new(s, "Call Atreyu", description="About Bastian", due="today")
    new(s, sub, parent="call atreyu")
    s.dispatch("work.set_status", status="waiting", tasks=["Call Atreyu"], waiting_for="Morla")
    renamed = s.dispatch("work.update", task=parent, title="Call Artax", description="Swamp")
    s.dispatch("work.update", task="Call Artex", due="today")  # not found, and close
    s.dispatch("work.undo", run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV")
    assert ok(s.dispatch("work.undo", run_id=ok(renamed)["undo"]))["tasks"] == [parent]
    kept = str(rows("SELECT * FROM runs", module="runs"))
    assert "work.create" in kept
    for word in ("Atreyu", "atreyu", "Bastian", "Falkor", "Morla", "Artax", "Artex", "Swamp"):
        assert word not in kept, word


def test_making_a_task_is_one_run_and_the_artifact_s(s):
    new(s, "x")
    assert runs()[-2:] == [("work.create", None), ("artifacts.register", "work")]


def test_a_subtask_that_can_t_be_made_makes_no_artifact_for_a_moment(s):
    sub = new(s, "Agree the columns", parent=new(s, "Build customer billing"))
    before = [op for op, _ in runs()].count("artifacts.register")
    refused(s.dispatch("work.create", title="Deeper", parent=sub), "SUBTASK_DEPTH")
    assert [op for op, _ in runs()].count("artifacts.register") == before


def test_a_parent_that_becomes_a_subtask_meanwhile_takes_none(s, monkeypatch):
    parent, other = new(s, "Becomes a subtask"), new(s, "Build customer billing")

    def meanwhile():
        with inline_session(modules=(toft_work.MODULE,)) as window:
            ok(window.dispatch("work.update", task=parent, parent=other))

    act_before(monkeypatch, Tasks, "marks", meanwhile)
    refused(s.dispatch("work.create", title="Too deep", parent=parent), "SUBTASK_DEPTH")
    assert "Too deep" not in str(rows("SELECT * FROM artifacts", module="artifacts"))
