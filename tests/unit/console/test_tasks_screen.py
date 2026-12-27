"""Screen 6, Tasks, as its page asks for it (ticket 57): what it shows is read with recording off,
every change is a dispatch, and Global hears counts alone."""

from __future__ import annotations

import pytest

from toft.core.errors import ErrorCategory

from .conftest import failed

ACME = "/api/levels/acme/"
A = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
RUN = "01JF3ZK8Q2N4V6W8Y0A2C4E6G9"
LISTED = {"status": "all", "subtasks": True, "limit": 2000}
WAITING = {"type": "task", "unsorted": True, "status": "all", "level": "tenant", "limit": 2000}
SAID = {
    "work.list": {"tasks": [], "total": 0},
    "artifacts.find": {"artifacts": []},
    "artifacts.get": {"unsorted": False},
    "work.show": {"id": A, "read_only": False},
}


@pytest.mark.parametrize(
    ("target", "calls"),
    [
        ("tasks", [("work.list", {**LISTED, "closed": "7d"}), ("work.counts", {}),
                   ("work.counts", {"level": "personal"}), ("artifacts.find", WAITING)]),
        ("tasks?closed=all", [("work.list", LISTED), ("work.counts", {}),
                              ("work.counts", {"level": "personal"}),
                              ("artifacts.find", WAITING)]),
        ("tasks/counts", [("work.counts", {})]),
        (f"tasks/{A}", [("work.show", {"task": A}), ("artifacts.get", {"id": A})]),
    ],
)  # fmt: skip
def test_what_the_page_reads_is_dispatched_with_recording_off(start, target, calls):
    up = start(SAID)
    said = up.browser.get(ACME + target)
    assert said.status == 200, said.text
    assert up.session("acme").calls == [("read", *call) for call in calls]


@pytest.mark.parametrize(
    ("target", "body", "operation", "params"),
    [
        ("tasks/create", {"title": "Reply", "due": "fri"}, "work.create",
         {"title": "Reply", "due": "fri"}),
        ("tasks/status", {"status": "done", "tasks": [A], "dry_run": True}, "work.set_status",
         {"status": "done", "tasks": [A], "dry_run": True}),
        ("tasks/status", {"status": "waiting", "tasks": [A], "waiting_for": "the DBA"},
         "work.set_status", {"status": "waiting", "tasks": [A], "waiting_for": "the DBA"}),
        (f"tasks/{A}/update", {"due": "none"}, "work.update", {"task": A, "due": "none"}),
        (f"tasks/{A}/update", {"description": "b", "was": "a"}, "work.update",
         {"task": A, "description": "b", "was": "a"}),
        ("tasks/add", {"line": "Reply fri", "keep": ["fri"], "parent": A,
                       "read_on": "2026-12-24"}, "work.add",
         {"line": "Reply fri", "keep": ["fri"], "parent": A, "read_on": "2026-12-24"}),
        ("tasks/due", {"due": "fri", "tasks": [A], "seen": {A: 2}, "dry_run": True},
         "work.set_due", {"due": "fri", "tasks": [A], "seen": {A: 2}, "dry_run": True}),
        ("tasks/priority", {"priority": "low", "tasks": [A], "seen": {A: 2}},
         "work.set_priority", {"priority": "low", "tasks": [A], "seen": {A: 2}}),
        ("tasks/status", {"status": "done", "tasks": [A], "seen": {A: 2}}, "work.set_status",
         {"status": "done", "tasks": [A], "seen": {A: 2}}),
    ],
)  # fmt: skip
def test_what_changes_something_is_a_dispatch(start, target, body, operation, params):
    up = start()
    assert up.browser.post(ACME + target, body).status == 200
    assert up.session("acme").calls == [("dispatch", operation, params)]


def test_a_task_that_waits_in_the_inbox_is_said_so_and_one_of_personals_is_not_asked(start):
    waits = {"artifacts.find": {"artifacts": [{"id": A}]}, "artifacts.get": {"unsorted": True}}
    up = start({**SAID, **waits, "work.list": {"tasks": [{"id": A}, {"id": "B"}], "total": 2}})
    tasks = up.browser.get(ACME + "tasks").json()["tasks"]
    assert [(one["id"], one["unsorted"]) for one in tasks] == [(A, True), ("B", False)]
    assert up.browser.get(f"{ACME}tasks/{A}").json()["unsorted"] is True
    theirs = {"id": f"personal:{A}", "read_only": True}
    other = start({**waits, "work.show": theirs})
    assert other.browser.get(f"{ACME}tasks/personal:{A}").json()["unsorted"] is False
    assert [one[1] for one in other.session("acme").calls] == ["work.show"]


def test_a_line_is_read_as_it_is_typed_in_no_run_and_in_no_address(start):
    up = start()
    line = {"line": "Reply fri !high", "keep": ["fri"]}
    assert up.browser.post(ACME + "tasks/line", line).status == 200
    assert up.session("acme").calls == [("read", "work.read_line", line)]
    assert up.browser.get(ACME + "tasks/line?line=Reply").status == 400


def test_each_level_s_counts_are_told_apart(start):
    def of(session, level=None):
        return {"done": 3 if level else 9}

    up = start({**SAID, "work.counts": of})
    assert up.browser.get(ACME + "tasks").json()["counts"] == {
        "acme": {"done": 9}, "personal": {"done": 3},
    }  # fmt: skip
    own = up.browser.get("/api/levels/personal/tasks").json()["counts"]
    assert own == {"personal": {"done": 9}}


def test_a_personal_that_can_t_be_read_leaves_the_tenant_s_tasks(start):
    def of(session, level=None):
        if level:
            return failed("work.counts", "CATALOG_OUTDATED", ErrorCategory.CONFLICT)
        return {"done": 9}

    up = start({**SAID, "work.list": {"tasks": [{"id": A}], "total": 1}, "work.counts": of})
    said = up.browser.get(ACME + "tasks")
    assert said.status == 200
    assert said.json()["counts"] == {"acme": {"done": 9}} and said.json()["total"] == 1


@pytest.mark.parametrize(
    ("operation", "undo"),
    [("work.set_status", "work.undo"), ("artifacts.tag", "artifacts.undo"),
     ("storage.create", "artifacts.undo")],
)  # fmt: skip
def test_a_change_is_taken_back_by_the_module_that_made_it(start, operation, undo):
    up = start({"runs.show": {"operation": operation}})
    assert up.browser.post(f"{ACME}changes/{RUN}/undo", {}).status == 200
    assert up.session("acme").calls == [
        ("read", "runs.show", {"run_id": RUN}), ("dispatch", undo, {"run_id": RUN}),
    ]  # fmt: skip


def test_a_change_whose_run_can_t_be_read_is_not_said_to_be_gone(start):
    """Only a run that isn't there means there is nothing to undo; a busy catalog is no answer."""
    up = start({"runs.show": failed("runs.show", "CATALOG_BUSY", ErrorCategory.RESOURCE)})
    assert up.browser.post(f"{ACME}changes/{RUN}/undo", {}).error["code"] == "CATALOG_BUSY"
    assert [call[0] for call in up.session("acme").calls] == ["read"]
    up = start({"runs.show": failed("runs.show", "RUN_NOT_FOUND", ErrorCategory.NOT_FOUND)})
    assert up.browser.post(f"{ACME}changes/{RUN}/undo", {}).status == 200
    assert up.session("acme").calls[-1] == ("dispatch", "artifacts.undo", {"run_id": RUN})
