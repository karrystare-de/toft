"""schedule.doctor: what is out of step, and its repair."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.testing import act_before, inline_session
from toft_schedule.entries import Entries

from .conftest import MODULES, findings, listed, new, ok, refused, rows, seen, show, update


def codes(s) -> list[str]:
    return [one["code"] for one in findings(s)]


def mended(s, code: str) -> None:
    """There is one finding of that code, which repair puts right."""
    assert codes(s) == [code]
    result = s.dispatch("schedule.doctor", repair=True)
    assert [one["outcome"] for one in result.report["repaired"]] == ["fixed"]
    assert codes(s) == []


def test_a_schedule_in_step_has_no_finding(s):
    id_ = new(s, repeat="weekly")
    update(s, id_, on="24 Dec", at="10:00")
    assert codes(s) == []


def test_an_entry_whose_artifact_is_gone_is_listed_again(s):
    id_, talk = new(s), new(s, "Talk")
    ok(s.dispatch("artifacts.link", source=talk, type="references", target=id_))
    rows("DELETE FROM artifacts WHERE id = ?", id_, module="artifacts")
    mended(s, "ENTRY_UNREGISTERED")
    assert seen(s, title="recovered") == [f"2026-12-24 14:30-15:15 Recovered entry {id_}"]
    (link,) = show(s, talk)["links"]
    assert link["id"] == listed(s, title="recovered")[0]["id"]


def test_a_rule_toft_cannot_read_is_taken_away(s):
    id_ = new(s, repeat="weekly")
    rows("UPDATE entries SET repeat = 'FREQ=SOMETIMES'")
    mended(s, "ENTRY_DAMAGED")
    assert seen(s) == ["2026-12-24 14:30-15:15 Grants review"]
    update(s, id_, repeat="weekly")


@pytest.mark.parametrize(
    ("day", "repeat", "many"), [("2026-12-01", "daily", 7), ("24 Dec", None, 1)]
)
def test_a_wrong_last_day_that_hides_an_entry_is_found(s, day, repeat, many):
    new(s, "Stand-up", day, repeat=repeat)
    rows("UPDATE entries SET last = '2026-12-05'")
    assert listed(s) == []
    mended(s, "ENTRY_DAMAGED")
    assert len(listed(s)) == many


def test_repair_leaves_an_entry_that_was_changed_as_it_looked(s, monkeypatch):
    id_ = new(s, repeat="weekly;COUNT=3")
    rows("UPDATE entries SET last = '2026-12-31'")

    def meanwhile() -> None:
        with inline_session(modules=MODULES) as other:
            update(other, id_, every=True, repeat="daily;COUNT=3")

    act_before(monkeypatch, Entries, "to_write", meanwhile)
    s.dispatch("schedule.doctor", repair=True)
    assert (codes(s), len(listed(s))) == ([], 3)
    assert show(s, id_)["repeats"] == "every day, 3 times"


def test_an_entry_whose_row_is_lost_is_the_owners_to_remove(s, clock):
    id_ = new(s)
    rows("DELETE FROM entries")
    clock.at = datetime.now(UTC) + timedelta(minutes=2)
    (finding,) = findings(s)
    assert finding["code"] == "ENTRY_UNFINISHED"
    assert f"toft artifacts set-status {id_} archived" in finding["fix"]
    ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    assert codes(s) == []


def test_a_computer_without_a_time_zone_says_so_and_puts_nothing_at_a_wrong_time(s, monkeypatch):
    new(s)

    def unknown():
        raise HandlerError(ErrorCategory.RESOURCE, "ZONE_UNKNOWN", "no zone", "Set one.")

    monkeypatch.setattr("toft_schedule.clock.zone", unknown)
    refused(s.dispatch("schedule.list"), "ZONE_UNKNOWN")
    refused(s.dispatch("schedule.create", title="x", day="fri", at="9"), "ZONE_UNKNOWN")
    assert codes(s) == ["ZONE_UNKNOWN"]


def test_an_entry_of_a_zone_this_computer_has_not_got_is_told_and_hides_no_other(s):
    """A backup came from a computer with newer time zones."""
    id_ = new(s, "Call", repeat="weekly")
    new(s, "Talk")
    rows("UPDATE entries SET zone = 'Mars/Olympus' WHERE id = ?", id_)
    result = s.dispatch("schedule.list")
    assert [one["title"] for one in result.report["entries"]] == ["Talk"]
    assert [one.code for one in result.warnings] == ["ZONE_UNKNOWN"]
    assert "Mars/Olympus" in findings(s)[0]["what"] and codes(s) == ["ZONE_UNKNOWN"]
    refused(s.dispatch("schedule.show", entry=id_), "ZONE_UNKNOWN")
