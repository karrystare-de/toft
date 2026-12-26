"""Personal's entries from a tenant, an archived tenant, and an older personal catalog."""

from __future__ import annotations

import pytest

from toft.testing import inline_session, tenant_command

from .conftest import MODULES, findings, listed, new, ok, refused, rows, seen, show


def test_personal_s_entries_are_read_from_a_tenant(s, personal):
    mine = new(personal, "Dentist", at="13:00", description="Second floor")
    new(s, "Grants review")
    assert seen(s) == [
        "2026-12-24 13:00-13:45 personal:Dentist",
        "2026-12-24 14:30-15:15 Grants review",
    ]
    line = listed(s)[0]
    assert (line["id"], line["level"], line["read_only"]) == (f"personal:{mine}", "personal", True)
    assert [one["title"] for one in listed(s, level="tenant")] == ["Grants review"]
    assert [one["title"] for one in listed(s, level="personal")] == ["personal:Dentist"]
    for ref in (f"personal:{mine}", "personal:dentist"):
        shown = show(s, ref)
        assert (shown["description"], shown["read_only"]) == ("Second floor", True)
    assert seen(personal) == ["2026-12-24 13:00-13:45 Dentist"]
    refused(personal.dispatch("schedule.list", level="tenant"), "INVALID_PARAMS")


def test_no_change_reaches_personal_from_a_tenant(s, personal):
    mine = new(personal, "Dentist", repeat="weekly")
    before = rows("SELECT * FROM entries", level="personal")
    for operation, params in (
        ("create", {"title": "personal:Another", "day": "fri", "at": "9"}),
        ("update", {"entry": f"personal:{mine}", "every": True, "at": "9"}),
        ("update", {"entry": "personal:Dentist", "on": "24 Dec", "at": "9"}),
        ("remove", {"entry": f"personal:{mine}", "every": True}),
        ("put_back", {"entry": f"personal:{mine}", "on": "24 Dec"}),
    ):
        refused(s.dispatch(f"schedule.{operation}", **params), "PERSONAL_READ_ONLY")
    assert rows("SELECT * FROM entries", level="personal") == before
    assert listed(personal)[0]["title"] == "Dentist"


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("create", {"title": "y", "day": "fri", "at": "9"}),
        ("update", {"entry": "x", "every": True, "at": "9"}),
        ("update", {"entry": "x", "on": "24 Dec", "at": "9"}),
        ("remove", {"entry": "x", "every": True}),
        ("put_back", {"entry": "x", "on": "24 Dec"}),
        ("undo", {"run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}),
        ("doctor", {"repair": True}),
        ("import", {"file": "no matter.ics"}),
        ("import", {"file": "no matter.ics", "dry_run": True}),
    ],
)
def test_an_archived_tenant_s_schedule_is_read_and_never_changed(operation, params, s):
    new(s, "x", repeat="weekly")
    s.close()
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=MODULES) as archived:
        before = seen(archived, "month")
        assert before and show(archived, "x")["read_only"] is True
        refused(archived.dispatch(f"schedule.{operation}", **params), "TENANT_ARCHIVED")
        assert seen(archived, "month") == before


def test_an_older_personal_catalog_is_left_out_with_how_to_bring_it_in(s, personal):
    new(personal, "Dentist")
    new(s, "Call")
    rows("PRAGMA user_version = 0", level="personal")
    result = s.dispatch("schedule.list")
    assert [one["title"] for one in result.report["entries"]] == ["Call"]
    (warning,) = result.warnings
    assert warning.code == "CATALOG_OUTDATED" and "personal schedule list" in warning.hint
    refused(s.dispatch("schedule.list", level="personal"), "CATALOG_OUTDATED")
    assert [one["code"] for one in findings(s)] == ["CATALOG_OUTDATED"]


def test_a_schedule_nobody_made_is_read_as_an_empty_one(s):
    assert listed(s) == [] and ok(s.dispatch("schedule.doctor"))["findings"] == []
    refused(s.dispatch("schedule.show", entry="x"), "ENTRY_NOT_FOUND")
    refused(s.dispatch("schedule.undo", run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV"), "CHANGE_NOT_FOUND")
