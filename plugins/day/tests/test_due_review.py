"""Which week's review waits, as the day says it, and how many entries of it are left."""

from __future__ import annotations

import pytest

from toft.contracts import Issue, Status
from toft.testing import inline_session, tenant_command
from toft_day.asked import Asked

from .conftest import MODULES, damage, new, ok, refused, runs, show, time_block
from .test_week import LAST, THIS, at, capture, set_status
from .test_week_finish import finish, held_since, type_


def review(s, **params):
    return show(s, "review", **params)["review"]


def due(s) -> tuple[str | None, int | None]:
    report = review(s)
    return report["week"], report.get("left")


def test_last_weeks_waits_until_it_is_finished(s):
    held_since(s, "2026-12-18T10:00:00.000000+00:00")
    new(s, "no day")
    capture(s, "not sorted")
    report = review(s)
    assert (report["week"], report["over"], report["left"]) == (LAST, True, 2)
    assert f"toft day week {LAST} --parts open" in report["hint"]
    set_status(s, "dropped", "no day")
    ok(s.dispatch("inbox.delete", captures=["not sorted"]))
    report = review(s)
    assert report["left"] == 0 and f"toft day week-finish {LAST}" in report["hint"]
    finish(s, "last")
    assert due(s) == (None, None)


def test_nothing_is_left_only_when_all_was_read(s, clock, monkeypatch):
    at(clock, "2026-12-25T09:00")
    read = Asked.read

    def leaves_out(self, asked, **params):
        if asked == "inbox.list":
            self.lacks(Issue("LEFT_OUT", "2 of them are left out"))
        return read(self, asked, **params)

    monkeypatch.setattr(Asked, "read", leaves_out)
    report = s.dispatch("day.show", parts=["review"]).report
    assert report["not_whole"] == ["review"] and report["review"]["left"] == 0
    assert report["review"]["hint"].startswith("There may be more")


def test_of_a_level_that_held_nothing_then_none_waits(s):
    new(s, "made this week")
    report = review(s)
    assert report["week"] is None and "toft day week" in report["hint"]


@pytest.mark.parametrize(("day", "waits"), [("2026-12-24", None), ("2026-12-25", THIS)])
def test_this_weeks_waits_from_friday(s, clock, day, waits):
    at(clock, f"{day}T09:00")
    assert due(s)[0] == waits
    if waits:
        assert review(s)["over"] is False
        finish(s)
        assert due(s)[0] is None


def test_this_weeks_waits_as_soon_as_its_notes_are_typed(s):
    type_(s, "Ask Anna")
    assert due(s) == (THIS, 0)
    type_(s, "")
    assert due(s) == (None, None)


def test_the_earlier_one_comes_first_and_goes_with_this_weeks(s, clock):
    held_since(s, "2026-12-18T10:00:00.000000+00:00")
    at(clock, "2026-12-25T09:00")
    ok(s.dispatch("work.set_due", due="mon", tasks=["Made then"]))
    assert due(s)[0] == LAST
    finish(s, "this")  # what is open is decided with it, and so for both
    assert due(s)[0] is None


def test_what_is_left_is_what_a_finish_is_refused_for(s):
    held_since(s, "2026-12-18T10:00:00.000000+00:00")
    new(s, "waits")
    set_status(s, "waiting", "waits", waiting_for="Anna")
    new(s, "late", due="18 Dec")
    assert due(s) == (LAST, 2)
    assert "2 open entries" in refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED").message


def test_what_a_time_block_plans_is_not_left(s):
    held_since(s, "2026-12-18T10:00:00.000000+00:00")
    load = new(s, "Load")
    assert due(s) == (LAST, 1)
    time_block(s, load, day="22 Dec")
    assert due(s) == (LAST, 0)
    damage("schedule")
    result = s.dispatch("day.show", parts=["review"])
    assert result.report["review"]["left"] == 1
    assert "a time block" in result.warnings[0].message


def test_what_is_not_known_is_never_none_left(s, breaks, clock):
    at(clock, "2026-12-25T09:00")
    breaks("toft_work.listing.List")
    refused(s.dispatch("day.show", parts=["review"]), "BROKEN")
    result = s.dispatch("day.show", parts=["review", "inbox"])
    assert result.status is Status.PARTIAL and result.report["not_known"] == ["review"]


def test_whether_it_was_finished_is_not_known_either(s):
    finish(s)
    damage("day")
    assert not s.dispatch("day.show", parts=["review"]).ok


def test_an_archived_level_has_none_to_finish(s, clock):
    at(clock, "2026-12-25T09:00")
    assert due(s)[0] == THIS
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=MODULES) as archived:
        assert due(archived)[0] is None


def test_looking_is_no_run(s, clock):
    at(clock, "2026-12-25T09:00")
    new(s, "Call Anna", due="today")
    before = runs()
    review(s)
    assert runs() == before
