"""Screen 8, Initiatives, as its page asks for it (ticket 64): what it shows is read with recording
off, the list beside the level's session, every change is a dispatch, and Global hears counts
alone."""

from __future__ import annotations

import pytest

from .conftest import FakeSession

ACME = "/api/levels/acme/"
A = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
TASK = "01JF3ZK8Q2N4V6W8Y0A2C4E6G9"


@pytest.mark.parametrize(
    ("target", "operation", "params"),
    [
        ("initiatives/counts", "work.initiative_counts", {}),
        ("initiatives/names", "work.initiative_names", {}),
        (f"initiatives/{A}", "work.initiative_show", {"initiative": A}),
        (f"initiatives/personal:{A}", "work.initiative_show", {"initiative": f"personal:{A}"}),
    ],
)
def test_what_the_page_reads_is_dispatched_with_recording_off(start, target, operation, params):
    up = start()
    assert up.browser.get(ACME + target).status == 200
    assert up.session("acme").calls == [("read", operation, params)]


def test_what_a_thing_belongs_to_is_asked_of_one_operation(start):
    said = {"id": TASK, "initiatives": [{"id": A, "name": "Billing", "link_id": "L"}]}
    up = start({"work.initiatives_of": {"things": [said]}})
    assert (
        up.browser.get(f"{ACME}initiatives/of/{TASK}").json()["initiatives"] == said["initiatives"]
    )
    assert up.session("acme").calls == [("read", "work.initiatives_of", {"things": [TASK]})]


@pytest.mark.parametrize(
    ("target", "body", "operation", "params"),
    [
        (f"initiatives/{A}/status", {"status": "done"}, "work.initiative_set_status",
         {"initiative": A, "status": "done"}),
        (f"initiatives/{A}/link", {"things": [TASK], "instead": True}, "work.initiative_link",
         {"initiative": A, "things": [TASK], "instead": True}),
        (f"initiatives/{A}/unlink", {"things": [TASK]}, "work.initiative_unlink",
         {"initiative": A, "things": [TASK]}),
        ("tasks/create", {"title": "Load erp", "initiative": A}, "work.create",
         {"title": "Load erp", "initiative": A}),
    ],
)  # fmt: skip
def test_what_changes_something_is_a_dispatch(start, target, body, operation, params):
    up = start()
    assert up.browser.post(ACME + target, body).status == 200
    assert up.session("acme").calls == [("dispatch", operation, params)]


def test_global_s_counts_open_no_session_and_the_list_is_read_beside_the_level_s(start):
    readers: list[FakeSession] = []

    def reader(level: str) -> FakeSession:
        readers.append(FakeSession(level, {}))
        return readers[-1]

    up = start(open_reader=reader)
    assert up.browser.get(f"{ACME}initiatives/counts").status == 200
    assert up.opened == []  # what is asked of every level begins nothing there
    assert up.browser.get(f"{ACME}initiatives/{A}").status == 200
    assert up.browser.get(f"{ACME}initiatives?archived=true").status == 200
    assert up.session("acme").calls == [("read", "work.initiative_show", {"initiative": A})]
    assert [call for one in readers for call in one.calls] == [
        ("read", "work.initiative_counts", {}),
        ("read", "work.initiatives", {"limit": 500, "archived": "true"}),
    ]
