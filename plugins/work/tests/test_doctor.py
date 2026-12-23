"""work.doctor, which `toft doctor` runs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from .conftest import done, killed_adding, new, ok, refused, rows, show, titles


@pytest.fixture(autouse=True)
def later(clock):
    """Two minutes from now: what was left halfway is old enough to be found."""
    clock.at = datetime.now(UTC).astimezone() + timedelta(minutes=2)


def found(s, **params) -> list[str]:
    return [one["code"] for one in ok(s.dispatch("work.doctor", **params))["findings"]]


def test_tasks_in_step_have_no_finding(s):
    new(s, "sub", parent=new(s, "x", repeat="weekly"))
    assert found(s) == []


def test_a_task_made_halfway_is_found_and_finished(s, clock):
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
    assert found(s) == [] and sorted(titles(s)) == ["Half", "x"]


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
