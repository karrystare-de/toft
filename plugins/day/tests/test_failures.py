"""Which failures show, and what counts as seen: nothing that nobody saw."""

from __future__ import annotations

import pytest

from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft.runs import failing
from toft.runs.failing import Failures

from .conftest import clean_up, ok, ran, refused, rows, runs, show


def failures(s, **params):
    return show(s, "failures", **params)["failures"]


def ids(s) -> list[str]:
    return [one["run_id"] for one in failures(s)["runs"]]


def visit(s, clock) -> None:
    ok(s.dispatch("day.visit", at=clock.ago()))


def test_what_failed_in_the_last_three_days(s, clock):
    new = ran(s, clock, hours=2)
    ran(s, clock, days=4)
    said = failures(s)
    assert [one["run_id"] for one in said["runs"]] == [new]
    assert (said["total"], said["older"], said["back_to"]) == (1, 0, None)
    line = said["runs"][0]
    assert (line["operation"], line["status"]) == ("docs.archive", "failed")
    assert line["ended"] == "2026-12-21 07:00:00" and line["error"]


def test_what_the_page_itself_refused_was_told_there_and_is_none(s, clock):
    refused(s.dispatch("day.seen", runs=["01J000000000000000000000AA"]), "FAILURE_NOT_FOUND")
    refused(s.dispatch("day.tick", line=1, closes=""), "LINE_NOT_FOUND")
    assert ids(s) == []


def test_a_refused_tick_from_before_is_not_left_when_the_rest_was_seen(s, clock):
    visit(s, clock)
    clock.later(days=5)
    missed, tick = ran(s, clock, days=4), ran(s, clock, days=4)
    rows("runs", "UPDATE runs SET operation = 'day.tick' WHERE id = ?", tick)
    assert (ids(s), failures(s)["older"]) == ([missed], 1)
    assert ok(s.dispatch("day.seen", runs=[missed]))["left"] == 0
    assert failures(s)["back_to"] is None


def test_after_more_than_three_days_away_they_go_back_to_the_last_look(s, clock):
    ran(s, clock, hours=1)  # seen: it stood on the page
    visit(s, clock)
    looked = clock.ago()
    clock.later(days=5)
    missed, new = ran(s, clock, days=4), ran(s, clock, hours=1)
    said = failures(s)
    assert [one["run_id"] for one in said["runs"]] == [new, missed]
    assert (said["back_to"], said["older"]) == (looked, 1)
    assert "toft day seen" in said["hint"]
    # the page is told which of them "Seen" is for
    whole = failures(s, wide=True)["runs"]
    assert [(one["run_id"], one["older"]) for one in whole] == [(new, False), (missed, True)]


def test_three_days_away_are_not_more_than_three(s, clock):
    visit(s, clock)
    clock.later(days=2, hours=23)
    assert failures(s)["back_to"] is None
    clock.later(hours=2)
    assert failures(s)["back_to"] is not None


def test_they_stay_until_they_were_seen_however_often_the_page_is_opened(s, clock):
    visit(s, clock)
    looked = clock.ago()
    clock.later(days=5)
    missed = ran(s, clock, days=4)
    for _ in range(3):
        visit(s, clock)
        clock.later(days=1)
        assert (ids(s), failures(s)["back_to"]) == ([missed], looked)
    clock.later(days=30)
    assert missed in ids(s)
    done = ok(s.dispatch("day.seen", runs=[missed]))
    assert (done["seen"], done["left"]) == (1, 0)
    assert ids(s) == [] and failures(s)["back_to"] is None


def test_a_quiet_time_away_is_over_with_the_next_look(s, clock):
    """Nothing had failed: there is nothing to say "Seen" to, and what fails from then on goes after
    three days, as ever."""
    visit(s, clock)
    clock.later(days=5)
    assert failures(s)["back_to"] is not None  # until they look
    visit(s, clock)
    assert failures(s)["back_to"] is None
    for _ in range(4):
        clock.later(days=1)
        ran(s, clock, hours=1)
        visit(s, clock)
    said = failures(s)
    assert (said["total"], said["older"], said["back_to"]) == (3, 0, None)


def test_a_look_lets_go_of_nothing_that_it_does_not_know(s, clock, monkeypatch):
    visit(s, clock)
    looked = clock.ago()
    clock.later(days=5)

    def broken(self, request):
        raise HandlerError(ErrorCategory.CONFLICT, "BROKEN", "it can't be read", "Mend it.")

    with monkeypatch.context() as only:
        only.setattr(Failures, "on_handle", broken)
        visit(s, clock)
    assert failures(s)["back_to"] == looked


def test_what_failed_after_the_list_was_read_is_not_let_go_with_a_time_away(s, clock):
    """The page stood open for days and was then used, before it asked again."""
    visit(s, clock)
    clock.later(days=5)
    read = clock.ago()
    clock.later(days=5)
    unseen = ran(s, clock, days=4)
    ok(s.dispatch("day.visit", at=read))
    assert ids(s) == [unseen]


def test_seen_is_only_of_what_stood_on_the_page(s, clock):
    """One that failed meanwhile, and one that a long list did not show yet, stay."""
    visit(s, clock)
    looked = clock.ago()
    clock.later(days=9)
    first, second, third = (ran(s, clock, days=days) for days in (8, 7, 5))
    new = ran(s, clock, hours=1)
    done = ok(s.dispatch("day.seen", runs=[first, third]))
    assert (done["seen"], done["left"]) == (2, 1)
    assert ids(s) == [new, second] and failures(s)["back_to"] == looked
    ok(s.dispatch("day.seen", runs=[second]))
    assert ids(s) == [new]  # what failed in the last three days shows in any case


def test_one_of_the_last_three_days_shows_though_it_was_seen(s, clock):
    new = ran(s, clock, hours=1)
    ok(s.dispatch("day.seen", runs=[new]))
    assert ids(s) == [new]
    clock.later(days=4)
    assert ids(s) == []


def test_what_failed_after_the_page_was_read_is_not_taken_for_seen_by_a_later_look(s, clock):
    """The page was read, then a run failed, and only then did its owner touch the page and go away
    for a week."""
    read = clock.ago()
    clock.later(minutes=20)
    unseen = ran(s, clock, minutes=1)
    ok(s.dispatch("day.visit", at=read))
    clock.later(days=7)
    assert ids(s) == [unseen]


def test_one_that_ended_as_the_page_was_read_shows_again(s, clock):
    unseen = ran(s, clock, seconds=5)  # written into history just after the read
    visit(s, clock)
    clock.later(days=7)
    assert ids(s) == [unseen]


def test_the_day_after_the_last_was_seen_nothing_has_been_lost(s, clock):
    """Saying it does not say that the three days were seen: the next time away goes back to
    where they began, at the most."""
    visit(s, clock)
    clock.later(days=5)
    missed, new = ran(s, clock, days=4), ran(s, clock, hours=1)
    ok(s.dispatch("day.seen", runs=[missed]))
    clock.later(days=10)
    assert ids(s) == [new]


def test_a_look_is_never_put_back_nor_forward(s, clock):
    visit(s, clock)
    ok(s.dispatch("day.visit", at=clock.ago(days=9)))  # a page that slept
    ok(s.dispatch("day.visit", at=clock.ago(days=-9)))  # a clock that was wrong
    clock.later(days=5)
    missed = ran(s, clock, days=4)
    assert ids(s) == [missed]
    ran(s, clock, days=8)
    assert ids(s) == [missed]


def test_one_whose_end_nobody_saw_goes_once_it_was_seen(s, clock):
    killed = ran(s, clock, days=9)
    sql = "UPDATE runs SET status = 'running', finished_at = NULL, pid = ? WHERE id = ?"
    rows("runs", sql, 2**30, killed)
    said = failures(s)
    assert (said["runs"][0]["status"], said["runs"][0]["ended"]) == ("interrupted", None)
    assert said["older"] == 1
    ok(s.dispatch("day.seen", runs=[killed]))
    assert ids(s) == []


def test_undo_shows_them_again(s, clock):
    visit(s, clock)
    looked = clock.ago()
    clock.later(days=5)
    a, b = ran(s, clock, days=4), ran(s, clock, days=4, hours=1)
    ok(s.dispatch("day.seen", runs=[a]))
    done = ok(s.dispatch("day.seen", runs=[b]))
    assert ids(s) == []
    changes = ok(s.read("day.undoable"))["changes"]
    assert [one["operation"] for one in changes] == ["day.seen"] * 2
    assert changes[0]["run_id"] == done["undo"]
    visit(s, clock)
    ok(s.dispatch("day.undo", run_id=done["undo"].lower()))
    assert ids(s) == [b] and failures(s)["back_to"] == looked
    refused(s.dispatch("day.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")
    clock.later(hours=2)
    assert ok(s.read("day.undoable"))["changes"] == []


def test_a_run_that_is_no_failure_that_shows_is_refused(s, clock):
    fine = s.dispatch("docs.daily").run_id
    refused(s.dispatch("day.seen", runs=[fine, "NOTHING"]), "FAILURE_NOT_FOUND")
    refused(s.dispatch("day.undo", run_id="NOTHING"), "CHANGE_NOT_FOUND")


def test_a_look_is_no_run_and_what_was_seen_is_one(s, clock):
    missed = ran(s, clock, hours=1)
    before = runs()
    visit(s, clock)
    failures(s)
    assert runs() == before
    ok(s.dispatch("day.seen", runs=[missed]))
    assert runs() == [*before, ("day.seen", None)]


def test_when_it_is_not_known_when_the_owner_looked_the_last_days_stand_and_it_is_said(s, clock):
    from toft.core.tenant import toft_home

    new = ran(s, clock, hours=1)
    visit(s, clock)
    file = toft_home() / "tenants/t/catalogs/day.sqlite"
    file.write_bytes(b"no catalog at all, and more than sixteen bytes of it")
    result = s.dispatch("day.show", parts=["failures"])
    assert (result.status, result.report["not_whole"]) == (Status.PARTIAL, ["failures"])
    assert [one["run_id"] for one in result.report["failures"]["runs"]] == [new]
    assert "last three days" in result.warnings[0].message and result.warnings[0].hint


@pytest.mark.parametrize("many", [3])
def test_the_rest_of_a_long_list_is_counted_and_so_are_the_older_ones(s, clock, monkeypatch, many):
    monkeypatch.setattr("toft_day.failures.SHOWN", many)
    visit(s, clock)
    clock.later(days=9)
    for days in (8, 7, 6, 5):
        ran(s, clock, days=days)
    said = failures(s)
    assert (len(said["runs"]), said["total"], said["older"]) == (3, 4, 4)


def test_those_from_a_time_away_show_beside_a_long_list_of_new_ones(s, clock, monkeypatch):
    """Else nobody could see them, nor say so, for as long as newer ones fill the list."""
    monkeypatch.setattr("toft_day.failures.SHOWN", 2)
    visit(s, clock)
    clock.later(days=9)
    old = [ran(s, clock, days=days) for days in (8, 7, 6)]
    new = [ran(s, clock, hours=hours) for hours in (3, 2, 1)]
    said = failures(s, wide=True)
    assert [one["run_id"] for one in said["runs"]] == [new[2], new[1], old[2], old[1]]
    assert (said["total"], said["older"]) == (6, 3)
    assert ok(s.dispatch("day.seen", runs=old[1:]))["left"] == 1
    assert ids(s) == [new[2], new[1], old[0]]


def test_how_many_are_to_be_looked_at_leaves_out_what_ran_well_since(s, clock, monkeypatch):
    first, _ = ran(s, clock, hours=3), ran(s, clock, hours=2)
    well = {"run_id": "01J000000000000000000000AA", "at": clock.ago(hours=1)}
    monkeypatch.setattr(failing, "_ran_well", lambda cat, rows: {first: well})
    said = failures(s)
    assert (said["total"], said["to_look_at"]) == (2, 1)


def test_a_clean_up_of_the_history_leaves_the_failures_that_show(s, clock, monkeypatch):
    """`runs.gc` asks `day.needs_runs`: a failure that nobody saw is not to go in silence, and one
    that ran well since is not to come back."""
    seen = ran(s, clock, hours=1)
    visit(s, clock)
    clock.later(days=5)
    missed, well = ran(s, clock, days=4), ran(s, clock, "success", days=4)
    ran(s, clock, days=2), ran(s, clock, "success", days=2)  # the last ones of the operation
    rows("runs", "UPDATE runs SET rerun_of = ? WHERE id = ?", missed, well)
    before = failures(s, wide=True)
    assert [one["ran_well"] is not None for one in before["runs"]] == [False, True]
    assert clean_up(s, clock, monkeypatch, "1d") == 2
    assert failures(s, wide=True) == before
    left = {id_ for (id_,) in rows("runs", "SELECT id FROM runs")}
    assert {missed, well} <= left and seen not in left


def test_a_clean_up_leaves_them_where_nobody_opened_today_yet(s, clock, monkeypatch):
    missed = ran(s, clock, hours=5)
    ran(s, clock, hours=4), ran(s, clock, "success", hours=3)  # the last ones of the operation
    assert not (toft_home() / "tenants/t/catalogs/day.sqlite").exists()
    before = failures(s, wide=True)
    assert missed in ids(s) and clean_up(s, clock, monkeypatch, "2h") >= 0
    assert failures(s, wide=True) == before
