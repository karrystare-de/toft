"""work.doctor, which `toft doctor` runs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

import toft_work
from toft.testing import act_before, inline_session
from toft_work.catalog import WorkCatalog
from toft_work.tasks import Tasks

from .conftest import (
    GOAL,
    done,
    initiative,
    initiatives,
    killed_adding,
    killed_linking,
    link,
    new,
    ok,
    refused,
    rows,
    show,
    start,
    titles,
)


@pytest.fixture(autouse=True)
def later(clock):
    """Two minutes from now: what was left halfway is old enough to be found."""
    clock.at = datetime.now(UTC).astimezone() + timedelta(minutes=2)


def found(s, **params) -> list[str]:
    return [one["code"] for one in ok(s.dispatch("work.doctor", **params))["findings"]]


def names(s) -> list[str]:
    """The titles that artifacts has, of the tasks with a row or none."""
    kept = ok(s.dispatch("artifacts.find", type="task", status="all"))["artifacts"]
    return sorted(one["name"] for one in kept)


def test_tasks_in_step_have_no_finding(s):
    new(s, "sub", parent=new(s, "x", repeat="weekly"))
    assert found(s) == []


def test_a_task_made_halfway_is_found_and_taken_back(s, clock):
    new(s, "x")
    killed_adding("work.create", title="Half")
    assert titles(s) == ["x"]
    refused(s.dispatch("work.show", task="Half"), "TASK_UNFINISHED")
    refused(s.dispatch("work.set_status", status="done", tasks=["Half"]), "TASK_UNFINISHED")
    assert found(s) == ["TASK_UNFINISHED"]
    assert titles(s) == ["x"]  # found, not mended
    clock.at -= timedelta(minutes=2)
    assert found(s) == []  # another window may be making it right now
    clock.at += timedelta(minutes=2)
    found(s, repair=True)
    assert found(s) == [] and titles(s) == ["x"] == names(s)


def test_a_task_whose_row_is_lost_becomes_an_open_task(s, clock):
    """Also beside a change that stopped halfway: that takes back only what it began itself, a task
    of its title that is made after it began."""
    clock.at -= timedelta(minutes=2)  # the one that is killed has the computer's clock
    older, other = new(s, "Half"), new(s, "Another")
    killed_adding("work.create", title="Half")
    later = new(s, "Later")
    assert len(names(s)) == 4
    rows("DELETE FROM tasks")
    clock.at += timedelta(minutes=2)
    assert found(s) == ["TASK_UNFINISHED"] * 4
    found(s, repair=True)
    assert found(s) == [] and names(s) == ["Another", "Half", "Later"]
    assert {show(s, id_)["status"] for id_ in (older, other, later)} == {"open"}


def test_what_stopped_is_said_with_what_repair_does_about_it(s, monkeypatch, clock):
    made = ok(s.dispatch("work.create", title="Undone"))["undo"]

    def pressed():
        raise KeyboardInterrupt

    act_before(monkeypatch, Tasks, "unregister", pressed)
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("work.undo", run_id=made)
    killed_adding("work.create", title="Half")
    clock.at += timedelta(minutes=2)
    first, second = ok(s.dispatch("work.doctor"))["findings"]
    assert (first["what"][:7], first["fix"][-7:]) == ("an undo", "ends it")
    assert (second["what"][:8], second["fix"][-13:]) == ("a change", "what it began")
    assert "Half" not in str(second)  # the owner's words are in no finding, which is recorded
    found(s, repair=True)
    assert found(s) == names(s) == []


def test_a_task_whose_artifact_is_gone_is_listed_again_with_all_it_had(s):
    parent = new(s, "x", due="2027-01-04", description="Text", repeat="weekly")
    sub = new(s, "sub", parent=parent)
    done(s, parent)
    after = show(s, parent)["next"]["id"]
    rows("DELETE FROM artifacts WHERE id = ?", parent, module="artifacts")
    assert found(s) == ["TASK_UNREGISTERED"]
    found(s, repair=True)
    assert found(s) == []
    task = show(s, f"Recovered task {parent}")
    assert (task["due"], task["description"], task["status"]) == ("2027-01-04", "Text", "done")
    assert show(s, sub)["part_of"]["id"] == task["id"] and task["next"]["id"] == after


def test_a_rule_toft_can_t_read_is_found_and_taken_away(s):
    id_ = new(s, "x", due="2027-01-04", repeat="weekly")
    rows("UPDATE tasks SET repeat = 'FREQ=NEVER'")
    assert found(s) == ["TASK_DAMAGED"]
    found(s, repair=True)
    assert found(s) == [] and show(s, id_)["repeat"] is None


def test_an_older_personal_catalog_is_found_from_a_tenant(s, personal):
    new(personal, "x")
    rows("PRAGMA user_version = 0", level="personal")
    assert found(s) == ["CATALOG_OUTDATED"]


def test_an_initiative_whose_row_is_lost_is_active_again_with_its_goal_to_write(s, clock):
    id_ = start(s, "Billing")
    link(s, id_, new(s, "Load erp"))
    rows("DELETE FROM initiatives")
    clock.at += timedelta(minutes=2)
    assert initiatives(s) == []
    error = refused(s.dispatch("work.initiative_show", initiative=id_), "INITIATIVE_UNFINISHED")
    assert "doctor" in error.hint
    assert found(s) == ["INITIATIVE_UNFINISHED"]
    found(s, repair=True)
    assert found(s) == []
    one = initiative(s, "Billing")
    assert (one["id"], one["status"], one["tasks_open"]) == (id_, "active", 1)
    assert "write it again" in one["goal"]


def test_what_was_linked_halfway_is_found_and_taken_back(s):
    id_, other, task = start(s, "Billing"), start(s, "Payroll"), new(s, "Load erp")
    link(s, other, task)

    def tasks() -> list[list[str]]:
        return [[one["title"] for one in initiative(s, ref)["tasks"]] for ref in (id_, other)]

    killed_linking("work.initiative_link", initiative=id_, things=[task], instead=True)
    assert tasks() == [["Load erp"], []]
    (line,) = ok(s.dispatch("work.doctor"))["findings"]
    assert line["code"] == "INITIATIVE_UNFINISHED" and "stopped halfway: the run" in line["what"]
    found(s, repair=True)
    assert found(s) == [] and tasks() == [[], ["Load erp"]]


def test_an_initiative_whose_artifact_is_gone_keeps_what_belongs_to_it(s):
    id_, task = start(s, "Billing", end="2031-03-31"), new(s, "Load erp")
    ok(s.dispatch("storage.create", scope="erp"))
    link(s, id_, task, "erp")
    rows("DELETE FROM artifacts WHERE id = ?", id_, module="artifacts")
    listed = s.dispatch("work.initiatives")
    assert ok(listed)["initiatives"] == []
    assert [one.code for one in listed.warnings] == ["INITIATIVE_UNREGISTERED"]
    refused(s.dispatch("work.initiative_show", initiative=id_), "INITIATIVE_UNREGISTERED")
    assert found(s) == ["INITIATIVE_UNREGISTERED"]
    found(s, repair=True)
    assert found(s) == []
    (line,) = initiatives(s)
    assert line["name"] == f"Recovered initiative {id_}" and line["end"] == "2031-03-31"
    assert (line["goal"], line["tasks_open"], line["things"]) == (GOAL, 1, 2)
    ok(s.dispatch("work.initiative_update", initiative=line["id"], name="Billing"))
    assert [one["name"] for one in show(s, task)["initiatives"]] == ["Billing"]


def test_an_initiative_made_halfway_is_found_and_taken_back(s, clock):
    """And is called what it is, not a task."""
    killed_adding("work.initiative_create", name="Half", goal=GOAL)
    assert initiatives(s) == []
    (line,) = ok(s.dispatch("work.doctor"))["findings"]
    assert line["code"] == "INITIATIVE_UNFINISHED"
    assert line["what"].startswith("a change of initiatives stopped halfway: the run ")
    found(s, repair=True)
    assert found(s) == [] and initiatives(s) == []
    start(s, "Half")


def test_an_undo_of_an_initiative_s_making_that_stopped_halfway_is_ended(s, clock, monkeypatch):
    made = ok(s.dispatch("work.initiative_create", name="Billing", goal=GOAL))

    def stops(*args, **kwargs):
        raise RuntimeError("the power went")

    with monkeypatch.context() as patch:
        patch.setattr("toft_work.undo.end_undo", stops)
        assert not s.dispatch("work.undo", run_id=made["undo"]).ok
    ok(s.dispatch("work.initiative_update", initiative=start(s, "Payroll"), name="Wages"))
    clock.at += timedelta(minutes=2)
    (line,) = ok(s.dispatch("work.doctor"))["findings"]
    assert line["code"] == "INITIATIVE_UNFINISHED"
    assert line["what"].startswith("an undo of initiatives stopped halfway: the run ")
    found(s, repair=True)
    assert found(s) == [] and [one["name"] for one in initiatives(s)] == ["Wages"]
    start(s, "Billing")


def test_two_repairs_at_once_mend_a_task_once(s, monkeypatch, clock):
    task = new(s, "x")
    rows("DELETE FROM tasks")
    clock.at += timedelta(minutes=2)

    def meanwhile():
        with inline_session(modules=(toft_work.MODULE,)) as window:
            found(window, repair=True)

    act_before(monkeypatch, WorkCatalog, "transaction", meanwhile)
    (mended,) = ok(s.dispatch("work.doctor", repair=True))["repaired"]
    assert mended["outcome"] == "fixed"
    assert show(s, task)["status"] == "open" and found(s) == []
