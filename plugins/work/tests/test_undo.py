"""work.undo of a change that made tasks: it takes them away again only while nobody has worked on
them, by whichever door."""

from __future__ import annotations

import pytest

from .conftest import done, listed, new, ok, refused, show, titles


def undo_refused(s, run_id):
    """`work.undo` refuses with CHANGED_SINCE, and `work.undo_refused` says the same before it."""
    (said,) = ok(s.dispatch("work.undo_refused", run_ids=[run_id]))["refused"]
    error = refused(s.dispatch("work.undo", run_id=run_id), "CHANGED_SINCE")
    assert said == {"run_id": run_id, "code": error.code, "why": error.message}
    return error


def update(s, task, **given):
    ok(s.dispatch("work.update", task=task, **given))


def artifact(s, operation, **params):
    return ok(s.dispatch(f"artifacts.{operation}", **params))


def sub_of(s, task) -> str:
    return show(s, task)["subtasks"][0]["id"]


def unlink(s, task):
    artifact(s, "unlink", link_id=show(s, task)["links"][0]["link_id"])


def linked_again(s, task):
    """As many links as before, and another one."""
    link = show(s, task)["links"][0]
    artifact(s, "unlink", link_id=link["link_id"])
    artifact(s, "link", source=task, type="related_to", target=new(s, "Another"))


# what the owner may do to a task, each by its own door
DOORS = {
    "a title": lambda s, task: update(s, task, title="Weekly, with Lena"),
    "a date": lambda s, task: update(s, task, due="tomorrow"),
    "a description": lambda s, task: update(s, task, description="Words"),
    "a subtask": lambda s, task: new(s, "Another kid", parent=task),
    "a status": lambda s, task: done(s, task),
    "a tag": lambda s, task: artifact(s, "tag", id=task, tags=["mine"]),
    "a tag less": lambda s, task: artifact(s, "untag", id=task, tags=["old"]),
    "an artifact's description": lambda s, task: artifact(s, "describe", id=task, text="Words"),
    "archived": lambda s, task: artifact(s, "set_status", id=task, status="archived"),
    "a link": lambda s, task: artifact(
        s, "link", source=task, type="used_by", target=new(s, "Another")
    ),
    "a link to it": lambda s, task: artifact(
        s, "link", source=new(s, "Another"), type="related_to", target=task
    ),
    "a pin": lambda s, task: artifact(s, "views", action="pin", id=task),
}
OF_THE_NEXT = {  # what only a task that came from another one has when it is new
    "a link less": unlink,
    "a link for another": linked_again,
    "a subtask's title": lambda s, task: update(s, sub_of(s, task), title="Kid, with Lena"),
    "a subtask's status": lambda s, task: done(s, sub_of(s, task)),
    "a subtask's tag": lambda s, task: artifact(s, "tag", id=sub_of(s, task), tags=["mine"]),
    "a subtask archived": lambda s, task: artifact(
        s, "set_status", id=sub_of(s, task), status="archived"
    ),
    "a subtask moved": lambda s, task: update(s, sub_of(s, task), parent="none"),
}


@pytest.fixture
def weekly(s) -> str:
    """A task that comes back each week, with a tag, a subtask and a link."""
    task = new(s, "Weekly", due="2026-12-21", repeat="weekly")
    new(s, "Kid", parent=task)
    artifact(s, "tag", id=task, tags=["old"])
    artifact(s, "link", source=task, type="related_to", target=new(s, "Its page"))
    return task


@pytest.mark.parametrize("door", [*DOORS, *OF_THE_NEXT])
def test_a_next_task_that_was_worked_on_is_not_taken_away(s, weekly, door):
    report = done(s, weekly)
    after = report["tasks"][0]["next_id"]
    (DOORS | OF_THE_NEXT)[door](s, after)
    was = listed(s, status="all", subtasks=True)
    error = undo_refused(s, report["undo"])
    if door != "a subtask moved":  # it can be put away all the same, and its subtasks with it
        assert f"toft work set-status dropped {after}" in error.hint
    assert listed(s, status="all", subtasks=True) == was
    assert show(s, weekly)["status"] == "done"


@pytest.mark.parametrize("door", DOORS)
def test_a_new_task_that_was_worked_on_is_not_taken_away(s, door):
    made = ok(s.dispatch("work.create", title="Draft"))
    if door == "a tag less":  # it has none to lose: one put on it and taken off is work too
        artifact(s, "tag", id=made["id"], tags=["old"])
    DOORS[door](s, made["id"])
    undo_refused(s, made["undo"])
    assert show(s, made["id"])["id"] == made["id"]


def undo_all_but(s, first):
    """Take back each change there is, the newest first, but for the run `first`."""
    while True:
        kept = {
            one["run_id"]: module
            for module in ("work", "artifacts")
            for one in ok(s.dispatch(f"{module}.undoable"))["changes"]
        }
        if (last := max(kept)) == first:
            return
        ok(s.dispatch(f"{kept[last]}.undo", run_id=last))


WITH_UNDO = [door for door in DOORS if door != "a pin"]


@pytest.mark.parametrize("door", WITH_UNDO)
def test_a_new_task_whose_later_changes_were_undone_is_taken_away(s, door):
    """An undo puts back what lets the change before it go on: two presses, two changes."""
    made = ok(s.dispatch("work.create", title="Draft"))
    if door == "a tag less":
        artifact(s, "tag", id=made["id"], tags=["old"])
    DOORS[door](s, made["id"])
    undo_all_but(s, made["undo"])
    ok(s.dispatch("work.undo", run_id=made["undo"]))
    assert "Draft" not in titles(s, status="all", subtasks=True)


@pytest.mark.parametrize("door", [*WITH_UNDO, *OF_THE_NEXT])
def test_a_next_task_whose_later_changes_were_undone_is_taken_away(s, weekly, door):
    report = done(s, weekly)
    (DOORS | OF_THE_NEXT)[door](s, report["tasks"][0]["next_id"])
    undo_all_but(s, report["undo"])
    ok(s.dispatch("work.undo", run_id=report["undo"]))
    assert show(s, weekly)["status"] == "open"


def test_several_changes_of_a_new_task_are_undone_and_then_the_task(s):
    made = ok(s.dispatch("work.create", title="Draft"))
    for given in ({"due": "tomorrow"}, {"title": "Draft 2", "due": "fri"}, {"priority": "high"}):
        update(s, made["id"], **given)
    undo_all_but(s, made["undo"])
    assert (show(s, made["id"])["title"], show(s, made["id"])["due"]) == ("Draft", None)
    ok(s.dispatch("work.undo", run_id=made["undo"]))


def test_a_change_by_hand_that_puts_back_what_was_is_work_all_the_same(s):
    """Only an undo lets the one before it go on: this may have been meant."""
    made = ok(s.dispatch("work.create", title="Draft"))
    update(s, made["id"], due="tomorrow")
    update(s, made["id"], due="none")
    refused(s.dispatch("work.undo", run_id=made["undo"]), "CHANGED_SINCE")


def test_what_was_changed_between_is_not_lost_with_the_undo_of_the_last(s):
    made = ok(s.dispatch("work.create", title="Draft"))
    update(s, made["id"], priority="high")
    last = ok(s.dispatch("work.update", task=made["id"], due="tomorrow"))["undo"]
    ok(s.dispatch("work.undo", run_id=last))
    refused(s.dispatch("work.undo", run_id=made["undo"]), "CHANGED_SINCE")
    assert show(s, made["id"])["priority"] == "high"


def test_reading_a_task_is_no_work_on_it(s, weekly):
    """Its page was opened, which artifacts keeps among the recent ones; and the done one and
    others were changed."""
    report = done(s, weekly)
    after = report["tasks"][0]["next_id"]
    artifact(s, "visit", page=f"tasks/{after}")
    show(s, after)
    artifact(s, "tag", id=weekly, tags=["another"])
    ok(s.dispatch("work.undo", run_id=report["undo"]))
    assert sorted(titles(s, status="all", subtasks=True)) == ["Its page", "Kid", "Weekly"]
    assert show(s, weekly)["status"] == "open"


def test_nothing_of_a_task_is_undone_while_it_is_archived(s):
    task = new(s, "x")
    run = ok(s.dispatch("work.update", task=task, title="y", due="fri"))["undo"]
    artifact(s, "set_status", id=task, status="archived")
    error = refused(s.dispatch("work.undo", run_id=run), "TASK_ARCHIVED")
    assert f"toft artifacts set-status {task} active" in error.hint
    assert (show(s, task)["title"], show(s, task)["due"]) == ("y", "2026-12-25")
    artifact(s, "set_status", id=task, status="active")
    ok(s.dispatch("work.undo", run_id=run))
    assert (show(s, task)["title"], show(s, task)["due"]) == ("x", None)


def test_what_would_be_refused_is_said_for_each_change_and_nothing_is_undone(s):
    kept = ok(s.dispatch("work.create", title="Kept"))
    changed = ok(s.dispatch("work.create", title="Changed"))
    link = artifact(s, "link", source=changed["id"], type="related_to", target=kept["id"])
    asked = {"run_ids": [kept["undo"], changed["undo"], "01MARSEXHB1CT4QNR91RJVXV5J"]}

    def said(**but):
        found = ok(s.dispatch("work.undo_refused", **asked, **but))["refused"]
        return [(one["run_id"], one["code"]) for one in found]

    gone = (asked["run_ids"][2], "CHANGE_NOT_FOUND")
    linked = [(kept["undo"], "CHANGED_SINCE"), (changed["undo"], "CHANGED_SINCE")]
    assert said() == [*linked, gone]
    assert said(but=[link["link_id"]]) == [gone]  # it goes before
    assert titles(s) == ["Kept", "Changed"]
