"""Screen 11, Daily log, as its page asks for it (ticket 55): looking at a day makes nothing and is
no run, today's log is made when its reader asks for it, and Global is told of no log by name."""

from __future__ import annotations

import pytest

from toft.core.errors import ErrorCategory

from .conftest import failed

ACME = "/api/levels/acme/"
OF = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8:3"


@pytest.mark.parametrize(
    ("target", "operation", "params"),
    [
        ("daily", "docs.daily_days", {}),
        ("daily/today", "docs.daily_days", {"day": "today"}),
        ("daily/2026-12-11", "docs.daily_days", {"day": "2026-12-11"}),
        ("daily/days?day=11%20Dec&count=35", "docs.daily_days", {"day": "11 Dec", "count": "35"}),
        ("daily/due", "work.list", {"due": "..today"}),
    ],
)
def test_what_the_page_reads_is_dispatched_with_recording_off(start, target, operation, params):
    up = start()
    assert up.browser.get(ACME + target).status == 200
    assert up.session("acme").calls == [("read", operation, params)]


@pytest.mark.parametrize(
    ("target", "body", "operation"),
    [
        ("daily/start", {}, "docs.daily"),
        ("daily/carry", {"lines": [4, 6], "of": OF}, "docs.daily_carry"),
        ("daily/carry", {"lines": [4], "of": OF}, "docs.daily_carry"),
        ("daily/carry", {"leave": True}, "docs.daily_carry"),
    ],
)
def test_what_changes_something_is_a_dispatch(start, target, body, operation):
    up = start()
    assert up.browser.post(ACME + target, body).status == 200
    assert up.session("acme").calls == [("dispatch", operation, body)]


def test_what_was_changed_meanwhile_is_said_with_its_hint(start):
    refusal = failed("docs.daily_carry", "OFFER_CHANGED", ErrorCategory.CONFLICT)
    up = start({"docs.daily_carry": refusal})
    said = up.browser.post(ACME + "daily/carry", {"lines": [4], "of": OF}).json()["error"]
    assert (said["code"], said["hint"]) == ("OFFER_CHANGED", "Do this.")


def test_the_undo_of_a_carry_over_is_that_of_docs(start):
    run = "01JF3ZK8Q2N4V6W8Y0A2C4E6G9"
    up = start({"runs.show": {"operation": "docs.daily_carry"}})
    assert up.browser.post(f"{ACME}changes/{run}/undo", {}).status == 200
    assert up.session("acme").calls[-1] == ("dispatch", "docs.undo", {"run_id": run})


def test_no_other_name_is_taken(start):
    up = start()
    assert up.browser.get(ACME + "daily/today?count=9").status == 400
    assert up.browser.post(ACME + "daily/carry", {"dry_run": True}).status == 400
