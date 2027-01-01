"""work.set_status: one task or several, all of them or none."""

from __future__ import annotations

import threading

import pytest

import toft_work
from toft.testing import act_before, clock_at, inline_session
from toft_work.catalog import WorkCatalog
from toft_work.tasks import Tasks

from .conftest import done, listed, new, ok, refused, rows, runs, show


def set_status(s, status, *tasks, **given):
    return s.dispatch("work.set_status", status=status, tasks=list(tasks), **given)


def test_a_status_is_one_of_five(s):
    id_ = new(s, "x")
    for status in ("in_progress", "waiting", "done", "dropped", "open"):
        ok(set_status(s, status, id_))
        assert show(s, id_)["status"] == status


@pytest.mark.parametrize(
    ("typed", "meant"), [("in-progress", "in_progress"), ("dne", "done"), ("wating", "waiting")]
)
def test_another_status_is_refused_with_the_closest(s, typed, meant):
    id_ = new(s, "x")
    error = refused(set_status(s, typed, id_), "INVALID_PARAMS")
    assert f"Did you mean `{meant}`?" in error.hint and "dropped" in error.hint
    assert show(s, id_)["status"] == "open"


def test_a_closed_task_says_when_and_an_opened_one_no_more(s, clock):
    id_ = new(s, "x")
    clock.on("2026-12-21")
    with clock_at(clock.at) as still:  # it ticks no more: a time is compared to the millisecond
        done(s, id_)
        assert show(s, id_)["closed_at"] == "2026-12-21T08:00:00.000+00:00"
        still.move(days=1)
        ok(set_status(s, "dropped", id_))  # closed anew
        assert show(s, id_)["closed_at"] == "2026-12-22T08:00:00.000+00:00"
    ok(set_status(s, "open", id_))
    assert show(s, id_)["closed_at"] is None


def test_a_waiting_task_says_what_it_waits_for_and_forgets_it_when_it_goes_on(s):
    id_ = new(s, "x")
    report = ok(set_status(s, "waiting", id_, waiting_for="  the DBA team, since Monday "))
    assert show(s, id_)["waiting_for"] == "the DBA team, since Monday" and "note" not in report
    ok(set_status(s, "waiting", id_))  # it is so already, and keeps what it said
    assert show(s, id_)["waiting_for"] == "the DBA team, since Monday"
    ok(set_status(s, "in_progress", id_))
    assert show(s, id_)["waiting_for"] is None
    report = ok(set_status(s, "waiting", id_))  # it asks, and does not insist
    assert f"toft work update {id_} --waiting-for" in report["note"]


def test_what_a_task_waits_for_goes_with_waiting_alone_and_is_one_line(s):
    id_ = new(s, "x")
    assert "waiting" in refused(set_status(s, "open", id_, waiting_for="A"), "INVALID_PARAMS").hint
    for text in ("a\nb", "x" * 201):
        error = refused(set_status(s, "waiting", id_, waiting_for=text), "INVALID_PARAMS")
        assert "`waiting_for`" in error.message
    refused(set_status(s, "waiting", id_, waiting_for="token=abcdef123456"), "SECRET_IN_TEXT")
    assert show(s, id_)["status"] == "open"


def test_several_tasks_change_together(s):
    ids = [new(s, f"Task {n}") for n in range(3)]
    done(s, ids[2])
    report = ok(set_status(s, "done", *ids, ids[0]))
    assert (report["changed"], report["unchanged"], report["made"]) == (2, 1, 0)
    assert [one["changes"] for one in report["tasks"]] == [True, True, False]
    assert listed(s) == []
    changes = [r for r in runs() if r == ("work.set_status", None)]
    assert len(changes) == 2


def test_a_dry_run_says_what_would_change_and_changes_nothing(s):
    weekly = new(s, "Read the alerts", due="today", repeat="weekly")
    plain, ended = new(s, "b"), new(s, "c")
    done(s, ended)
    before = rows("SELECT * FROM tasks ORDER BY id")
    report = ok(set_status(s, "done", weekly, plain, ended, dry_run=True))
    assert (report["changed"], report["unchanged"], report["made"]) == (2, 1, 1)
    assert report["dry_run"] is True and "undo" not in report
    says = [(one["was"], one["status"], one["changes"], one["next_due"]) for one in report["tasks"]]
    assert says == [("open", "done", True, "2026-12-28"), ("open", "done", True, None),
                    ("done", "done", False, None)]  # fmt: skip
    assert rows("SELECT * FROM tasks ORDER BY id") == before
    assert len(ok(s.dispatch("artifacts.find", type="task"))["artifacts"]) == 3


def test_one_bad_task_among_good_ones_changes_none_and_says_which(s):
    a, b = new(s, "a"), new(s, "b")
    error = refused(set_status(s, "done", a, "Nothing of the kind", b), "TASK_NOT_FOUND")
    assert "task 2 of 3" in error.message and "Nothing" not in error.message
    assert [show(s, one)["status"] for one in (a, b)] == ["open", "open"]


def test_none_and_too_many_are_refused(s):
    assert refused(set_status(s, "done"), "INVALID_PARAMS")
    assert refused(set_status(s, "done", *["x"] * 501), "INVALID_PARAMS")


def test_a_title_names_the_task_that_has_it_alone_or_alone_among_the_open(s):
    first, second = new(s, "Test it"), new(s, "Test it")
    error = refused(set_status(s, "done", "test it"), "TASK_AMBIGUOUS")
    assert first in error.hint and second in error.hint and "Test" not in error.message
    done(s, first)
    ok(set_status(s, "in_progress", "TEST IT"))
    assert show(s, second)["status"] == "in_progress"


def test_an_id_that_is_no_task_s_is_refused(s):
    other = ok(s.dispatch("storage.create", scope="erp"))["id"]
    assert "scope" in refused(set_status(s, "done", other), "NOT_A_TASK").message
    gone = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    refused(set_status(s, "done", gone), "TASK_NOT_FOUND")


def test_a_wrong_title_is_answered_with_the_closest(s):
    new(s, "Reply to the DBA team")
    error = refused(s.dispatch("work.show", task="Reply to the DBA taem"), "TASK_NOT_FOUND")
    assert "`Reply to the DBA team`" in error.hint


def test_done_with_subtasks_left_says_so_and_leaves_them(s):
    parent = new(s, "Build it")
    subs = [new(s, name, parent=parent) for name in ("a", "b")]
    done(s, subs[0])
    report = done(s, parent)
    assert report["tasks"][0]["subtasks_open"] == 1 and "1 subtask" in report["note"]
    assert show(s, subs[1])["status"] == "open"


def test_two_changes_at_once_leave_one_whole(s):
    """Two processes set the same tasks' status: each change is whole, one after the other."""
    ids = [new(s, f"Task {n}") for n in range(20)]
    failures = []

    def change(status):
        with inline_session(modules=(toft_work.MODULE,)) as other:
            for _ in range(3):
                result = set_status(other, status, *ids)
                if not result.ok:
                    failures.append(result.errors)

    threads = [threading.Thread(target=change, args=(x,)) for x in ("in_progress", "waiting")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failures == []
    assert len({show(s, id_)["status"] for id_ in ids}) == 1


def test_a_change_worked_out_on_what_is_gone_is_worked_out_again(s, monkeypatch):
    """Another window marks the task done between the look and the change: it is done once, and
    makes one next task."""
    id_ = new(s, "Read the alerts", due="today", repeat="weekly")

    def meanwhile():
        with inline_session(modules=(toft_work.MODULE,)) as other:
            done(other, id_)

    act_before(monkeypatch, WorkCatalog, "transaction", meanwhile)
    done(s, id_)
    left = listed(s)
    assert [one["due"] for one in left] == ["2026-12-28"]
    assert len(ok(s.dispatch("artifacts.find", type="task"))["artifacts"]) == 2


def test_a_change_tells_lists_the_task_changed(s, clock):
    first, second = new(s, "a"), new(s, "b")
    clock.move(seconds=1)
    ok(set_status(s, "in_progress", first))
    found = ok(s.dispatch("artifacts.find", type="task"))["artifacts"]
    assert [one["id"] for one in found] == [first, second]


@pytest.mark.parametrize("status", ["archived", "superseded"])
def test_an_archived_task_takes_no_change_until_it_is_active_again(s, status):
    away, other = new(s, "Away", due="today", repeat="weekly"), new(s, "Other")
    by = {"superseded_by": other} if status == "superseded" else {}
    ok(s.dispatch("artifacts.set_status", id=away, status=status, **by))
    was = show(s, away)
    for operation, given in (
        ("work.set_status", {"status": "done", "tasks": [away]}),
        ("work.set_status", {"status": "done", "tasks": [away], "dry_run": True}),
        ("work.set_status", {"status": "done", "tasks": [other, away]}),
        ("work.update", {"task": away, "title": "Another"}),
        ("work.update", {"task": other, "parent": away}),
        ("work.create", {"title": "Its subtask", "parent": away}),
    ):
        error = refused(s.dispatch(operation, **given), "TASK_ARCHIVED")
        assert away in error.message and status in error.message
        assert f"toft artifacts set-status {away} active" in error.hint
    assert (show(s, away), show(s, other)["status"]) == (was, "open")
    ok(s.dispatch("artifacts.set_status", id=away, status="active"))
    assert ok(set_status(s, "done", away, other))["changed"] == 2


def test_a_change_that_others_keep_overtaking_is_refused_whole(s, monkeypatch):
    task = new(s, "x", due="today", repeat="weekly")
    titles_were = rows("SELECT id, name FROM artifacts", module="artifacts")
    real, days = Tasks.marks, iter(range(22, 31))

    def overtaken(self, ids):
        with inline_session(modules=(toft_work.MODULE,)) as window:
            ok(window.dispatch("work.update", task=task, due=f"2026-12-{next(days)}"))
        return real(self, ids)

    with monkeypatch.context() as patch:
        patch.setattr(Tasks, "marks", overtaken)
        error = refused(set_status(s, "done", task), "TASK_BUSY")
    assert "again" in error.hint and show(s, task)["status"] == "open"
    assert rows("SELECT id, name FROM artifacts", module="artifacts") == titles_were


def test_a_title_names_the_active_one_of_two(s):
    away, here = new(s, "Reply"), new(s, "Reply")
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))
    assert show(s, "Reply")["id"] == here
    ok(s.dispatch("artifacts.set_status", id=here, status="archived"))
    assert refused(s.dispatch("work.show", task="Reply"), "TASK_AMBIGUOUS").hint.count("open") == 2
