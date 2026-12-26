"""Screen 7, Schedule, as its page asks for it (ticket 65): what it shows is read with recording
off, a change is one dispatch, what is typed is in no address, and Global hears counts alone."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pytest

from toft.console.transfers import SENT
from toft.core.errors import ErrorCategory

from .conftest import Browser, failed

ACME = "/api/levels/acme/"
MINE = "/api/levels/personal/"
A = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
TASK = "01JF3ZK8Q2N4V6W8Y0A2C4E6G9"
SAID = {
    "schedule.list": {"entries": [], "total": 3},
    "schedule.free": {"free": [], "full": []},
    "schedule.unplanned": {"tasks": [{"id": TASK}]},
}
ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:one@a.example
DTSTAMP:20261201T080000Z
SUMMARY:Grants review
DTSTART:20270105T090000Z
DTEND:20270105T100000Z
LOCATION:https://meet.example/abc
END:VEVENT
END:VCALENDAR
""".replace(b"\n", b"\r\n")


@pytest.mark.parametrize(
    ("target", "calls"),
    [
        ("schedule", [("schedule.list", {})]),
        ("schedule?when=2026-11-30..2027-01-03",
         [("schedule.list", {"when": "2026-11-30..2027-01-03"})]),
        ("schedule/counts", [("schedule.list", {"when": "week", "level": "tenant"})]),
        # what is due by the end of the week that shows, and not of this one
        ("schedule/plan?when=2026-12-28..2027-01-03",
         [("schedule.free", {"when": "2026-12-28..2027-01-03"}),
          ("schedule.unplanned", {"when": "2026-12-28..2027-01-03"})]),
        ("schedule/plan", [("schedule.free", {}), ("schedule.unplanned", {})]),
        ("schedule/free?when=2026-12-21..2027-01-17&length=30%20min",
         [("schedule.free", {"when": "2026-12-21..2027-01-17", "length": "30 min"})]),
        (f"schedule/{A}", [("schedule.show", {"entry": A})]),
        (f"schedule/{A}?on=2026-12-31", [("schedule.show", {"entry": A, "on": "2026-12-31"})]),
    ],
)  # fmt: skip
def test_what_the_page_reads_is_dispatched_with_recording_off(start, target, calls):
    up = start(SAID)
    said = up.browser.get(ACME + target)
    assert said.status == 200, said.text
    assert up.session("acme").calls == [("read", *call) for call in calls]


def test_global_hears_how_many_and_personal_counts_its_own(start):
    up = start(SAID)
    for at in (ACME, MINE):
        assert up.browser.get(at + "schedule/counts").json()["week"] == 3
    ((_, _, asked),) = up.session("personal").calls
    assert asked == {"when": "week", "level": "personal"}


@pytest.mark.parametrize(
    ("target", "body", "operation", "params"),
    [
        ("create", {"title": "Review", "day": "fri", "at": "14:30", "about": [TASK]},
         "schedule.create", {"title": "Review", "day": "fri", "at": "14:30", "about": [TASK]}),
        (f"{A}/update", {"day": "mon", "on": "2026-12-31", "seen": A}, "schedule.update",
         {"entry": A, "day": "mon", "on": "2026-12-31", "seen": A}),
        (f"{A}/remove", {"every": True}, "schedule.remove", {"entry": A, "every": True}),
        (f"{A}/put-back", {"on": "2026-12-31"}, "schedule.put_back",
         {"entry": A, "on": "2026-12-31"}),
        (f"{A}/notes", {"on": "2026-12-31"}, "schedule.notes", {"entry": A, "on": "2026-12-31"}),
        ("import", {"file": "C:/x/invite.ics", "dry_run": True}, "schedule.import",
         {"file": "C:/x/invite.ics", "dry_run": True}),
    ],
)  # fmt: skip
def test_what_changes_something_is_a_dispatch(start, target, body, operation, params):
    up = start()
    assert up.browser.post(ACME + "schedule/" + target, body).status == 200
    assert up.session("acme").calls == [("dispatch", operation, params)]


def test_what_is_typed_is_read_in_no_run_and_in_no_address(start):
    up = start()
    body = {"day": "fri", "at": "14:30", "length": "45 min"}
    assert up.browser.post(ACME + "schedule/read", body).status == 200
    assert up.session("acme").calls == [("read", "schedule.read", body)]
    assert up.browser.get(ACME + "schedule/read?day=fri").status == 400


# -- over toft's own sessions ----------------------------------------------------------------------


def send(browser: Browser, data: bytes, **said: Any) -> Any:
    body = json.dumps({"name": "invite.ics"} | said).encode() + b"\n" + data
    return browser.ask("POST", ACME + "schedule/sent", body, content_type=SENT)


def runs(browser: Browser) -> list[str]:
    return [one["operation"] for one in browser.get(ACME + "runs").json()["runs"]]


def titles(browser: Browser, when: str = "2027-01-01..2027-01-31") -> list[str]:
    said = browser.get(ACME + f"schedule?when={when}").json()
    return [one["title"] for one in said["entries"]]


def test_an_entry_is_made_moved_and_brought_back_by_the_page(real):
    made = real.post(ACME + "schedule/create", {
        "title": "Review", "day": "2027-01-04", "at": "09:00", "repeat": "FREQ=WEEKLY;BYDAY=MO",
    })  # fmt: skip
    assert made.status == 200, made.text
    id_ = made.json()["id"]
    edit = real.get(ACME + f"schedule/{id_}?on=2027-01-11").json()["edit"]
    on = {"on": "2027-01-11", "at": "10:00", "seen": edit}
    moved = real.post(ACME + f"schedule/{id_}/update", on).json()
    said = real.get(ACME + "schedule?when=2027-01-01..2027-01-31").json()
    assert [one["at"] for one in said["entries"]] == ["09:00", "10:00", "09:00", "09:00"]
    assert datetime.fromisoformat(said["now"]).utcoffset() is not None
    back = real.post(ACME + f"changes/{moved['undo']}/undo")
    assert back.status == 200, back.text
    said = real.get(ACME + "schedule?when=2027-01-01..2027-01-31").json()
    assert {one["at"] for one in said["entries"]} == {"09:00"}
    late = real.post(ACME + f"schedule/{id_}/update", on | {"seen": moved["undo"]})
    assert (late.status, late.error["code"]) == (409, "ENTRY_CHANGED")
    assert runs(real)[1:] == ["schedule.undo", "schedule.update", "schedule.create"]


def test_a_file_that_is_sent_says_what_it_would_add_and_is_brought_in_once(real):
    first = send(real, ICS, dry_run=True)
    assert first.status == 200, first.text
    said = first.json()
    assert (said["new"], said["added"][0]["title"], said["added"][0]["join"]) == (
        1, "Grants review", "https://meet.example/abc",
    )  # fmt: skip
    assert titles(real) == []
    assert send(real, ICS, seen=said["seen"]).json()["new"] == 1
    again = send(real, ICS).json()
    assert (again["new"], again["already"]) == (0, 1)
    assert titles(real) == ["Grants review"]
    other = send(real, ICS.replace(b"T090000Z", b"T080000Z"), seen=said["seen"])
    assert (other.status, other.error["code"]) == (409, "FILE_CHANGED")


def test_what_is_over_can_be_left_out_of_a_file(real):
    said = send(real, ICS, dry_run=True, since="2028-01-01").json()
    assert (said["new"], said["earlier"]) == (0, 1)


def test_a_file_that_is_no_calendar_or_has_no_name_is_refused(real):
    refused = send(real, b"PK\x03\x04 no calendar")
    assert refused.status == 400 and refused.error["hint"]
    body = b"{}\n" + ICS
    nameless = real.ask("POST", ACME + "schedule/sent", body, content_type=SENT)
    assert nameless.status == 400 and "name" in nameless.error["message"]
    assert titles(real) == []


def test_a_save_is_refused_with_how_to_mend_it_and_its_words_are_in_no_run(real):
    said = real.post(ACME + "schedule/create", {"title": "Secret review", "day": "2027-01-04"})
    assert said.status == 400 and "14:30" in said.error["hint"]
    wrong = real.post(ACME + "schedule/read", {"day": "2027-01-04"}).json()["wrong"]
    assert (wrong["param"], wrong["message"]) == ("at", said.error["message"])
    assert "Secret" not in json.dumps(real.get(ACME + "runs").json())


def test_nothing_of_personal_is_changed_from_a_tenant(real):
    made = real.post(MINE + "schedule/create", {"title": "Dentist", "day": "2027-01-04",
                                                "at": "09:00"}).json()  # fmt: skip
    said = real.get(ACME + "schedule?when=2027-01-01..2027-01-31").json()["entries"]
    assert [(one["title"], one["level"]) for one in said] == [("personal:Dentist", "personal")]
    for what, body in (("update", {"at": "10:00"}), ("remove", {}), ("notes", {})):
        no = real.post(ACME + f"schedule/personal:{made['id']}/{what}", body)
        assert (no.status, no.error["code"]) == (403, "PERSONAL_READ_ONLY"), what


def test_a_read_that_fails_is_said(start):
    up = start({"schedule.list": failed("schedule.list", "CATALOG_BUSY", ErrorCategory.RESOURCE)})
    assert up.browser.get(ACME + "schedule").error["code"] == "CATALOG_BUSY"
