"""Which failures show, and what counts as seen: nothing that nobody saw."""

from __future__ import annotations

import pytest

from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft.runs.failing import Failures
from toft.session import Session

from .conftest import clean_up, mend, ok, ran, refused, rows, runs, show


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
    refused(s.dispatch("runs.cancel", run_id="@last-run"), "NOT_A_RUNNING_JOB")
    assert ids(s) == []


def test_a_seen_names_what_is_no_failure_and_what_is_no_run_of_this_level(s, clock):
    failed, old = ran(s, clock, hours=2), ran(s, clock, days=9)
    well = ran(s, clock, hours=1)
    rows("runs", "UPDATE runs SET status = 'success' WHERE id = ?", well)
    with Session("personal") as other:
        theirs = ran(other, clock, hours=1)
    done = s.dispatch("day.seen", runs=[failed.lower(), well, theirs, old])
    assert done.report["seen"] == 1  # what the page sends may have gone meanwhile: the rest is done
    here, there = done.warnings
    assert here.code == there.code == "FAILURE_NOT_FOUND"
    assert here.message == f"{well}, {old} are not among the failures that show"
    assert "toft today failures" in here.hint
    assert there.message == f"{theirs} is no run of this level"
    assert "toft --tenant personal day seen" in there.hint
    error = refused(s.dispatch("day.seen", runs=[theirs]), "FAILURE_NOT_FOUND")
    assert theirs in error.message and "toft --tenant personal day seen" in error.hint
    with Session("personal") as other:
        error = refused(other.dispatch("day.seen", runs=[failed]), "FAILURE_NOT_FOUND")
        assert failed in error.message and "toft --tenant NAME day seen" in error.hint
    error = refused(s.dispatch("day.seen", runs=[well]), "FAILURE_NOT_FOUND")
    assert well in error.message and "toft today failures" in error.hint


def test_what_a_person_typed_and_was_refused_is_none_and_the_card_says_how_many(s, clock):
    """17 of the first 23 were such: a name, a field, a value that was mended at once."""
    with Session("t", opened_by="console") as typed:
        ran(typed, clock, hours=2), ran(typed, clock, hours=1)
    worked = ran(s, clock, hours=3)  # nobody typed it: a script's
    said = failures(s)
    assert ids(s) == [worked] and said["total"] == 1
    assert said["refused"] == 2
    ok(s.dispatch("day.seen", runs=[worked]))
    said = failures(s)
    assert (said["total"], said["refused"]) == (0, 2)
    assert "2 calls" in said["hint"] and "toft runs list --status failed" in said["hint"]
    assert failures(s, wide=True)["refused"] == 2


@pytest.mark.parametrize("operation", ["pipeline.run", "toolkit.csvdoctor"])
def test_a_pipeline_and_a_kit_that_were_refused_are_failures(s, clock, operation):
    """What stands in a pipeline was not typed with the call: a table that is gone is NOT_FOUND."""
    with Session("t", opened_by="console") as typed:
        run = ran(typed, clock, hours=1)
    assert ids(s) == []
    rows("runs", "UPDATE runs SET operation = ? WHERE id = ?", operation, run)
    assert ids(s) == [run]


def test_a_seen_that_was_taken_back_keeps_nothing_longer_than_the_days(s, clock):
    visit(s, clock)
    run = ran(s, clock, minutes=-1)
    clock.later(minutes=5)
    undo = ok(s.dispatch("day.seen", runs=[run]))["undo"]
    ok(s.dispatch("day.undo", run_id=undo))
    assert ids(s) == [run]
    for _ in range(4):
        clock.later(days=1)
        visit(s, clock)
    assert ids(s) == [] and failures(s)["back_to"] is None


def test_who_never_opened_the_console_has_the_last_three_days_also_after_a_seen(s, clock):
    """`toft day seen` in a terminal says nothing of when its reader looks: once it was kept as a
    look, every failure from then on stayed until it was seen."""
    first, *_ = (ran(s, clock, hours=hours) for hours in (3, 2, 1))
    ok(s.dispatch("day.seen", runs=[first]))
    assert failures(s)["back_to"] is None and rows("day", "SELECT * FROM looked") == []
    for days in (4, 6, 8, 30):
        clock.later(days=days)
        assert ids(s) == [] and failures(s)["back_to"] is None


def test_a_seen_that_is_taken_back_after_a_later_one_goes_back_to_the_look_before_it_only(s, clock):
    """Looked on day 0; seen and looked on day 2, which was no time away. Taken back on day 2, it
    is as it was: back on day 6, the days go back to the look of day 2."""
    visit(s, clock)
    clock.later(days=2)
    run = ran(s, clock, minutes=1)
    undo = ok(s.dispatch("day.seen", runs=[run]))["undo"]
    clock.later(minutes=10)
    visit(s, clock)
    looked = clock.ago()
    ok(s.dispatch("day.undo", run_id=undo))
    clock.later(days=4)
    assert failures(s)["back_to"] == looked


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
    assert (done["seen"], done["left"]) == (2, 2)
    assert ids(s) == [new, second] and failures(s)["back_to"] == looked
    ok(s.dispatch("day.seen", runs=[second]))
    assert ids(s) == [new]


def test_one_of_today_goes_as_it_is_seen_with_its_counts_and_comes_back_with_its_undo(s, clock):
    first, second, third = (ran(s, clock, hours=hours) for hours in (3, 2, 1))
    done = ok(s.dispatch("day.seen", runs=[first, third]))
    assert (done["seen"], done["left"]) == (2, 1)
    said = failures(s)
    assert (ids(s), said["total"], said["older"]) == ([second], 1, 0)
    ok(s.dispatch("day.seen", runs=[second]))
    said = failures(s)
    assert (said["runs"], said["total"]) == ([], 0) and said["hint"]
    assert len(ok(s.dispatch("runs.list", operation="docs.archive"))["runs"]) == 3  # kept
    ok(s.dispatch("day.undo", run_id=done["undo"]))
    assert ids(s) == [third, first]


def test_one_that_was_seen_stays_away_after_a_time_away(s, clock):
    """The days go back to the visit before; what was seen since then does not come again."""
    visit(s, clock)
    seen, new = ran(s, clock, minutes=-5), ran(s, clock, minutes=-9)
    clock.later(minutes=10)
    ok(s.dispatch("day.seen", runs=[seen]))
    clock.later(days=5)
    assert ids(s) == [new]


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
    assert ok(s.dispatch("day.seen", runs=old[1:]))["left"] == 4
    assert ids(s) == [new[2], new[1], old[0]]


def test_what_ran_well_since_is_left_out_and_counted(s, clock):
    """In a terminal, whose hint says where they are, as for the page, which has them too."""
    first, second = ran(s, clock, hours=3), ran(s, clock, hours=2)
    assert "mended" not in failures(s)
    again = mend(s, clock, first, hours=1)
    said = failures(s)
    assert (ids(s), said["total"], said["mended"]) == ([second], 1, 1)
    assert "1 failed and ran well since: toft today failures --wide" in said["hint"]
    assert "toft day seen" in said["hint"] and "mended_runs" not in said
    wide = failures(s, wide=True)
    assert (wide["total"], wide["mended"]) == (1, 1)
    (one,) = wide["mended_runs"]
    assert (one["run_id"], one["ran_well_run"], one["older"]) == (first, again, False)
    # as a person reads it, and as a page does
    assert (one["ran_well"], one["ran_well_at"]) == ("2026-12-21 08:00:00", clock.ago(hours=1))
    assert wide["runs"][0]["ran_well"] is None
    assert "--wide" not in wide["hint"]  # that is what was asked
    mend(s, clock, second, minutes=5)
    said = failures(s)
    assert (said["runs"], said["total"], said["mended"]) == ([], 0, 2)
    assert "Nothing failed" not in said["hint"]
    assert said["hint"].startswith("Nothing is left to look at. 2 failed and ran well since: toft ")


def test_midnight_is_no_matter_and_what_failed_after_it_went_well_is_a_failure(s, clock):
    clock.later(hours=-8, minutes=-50)  # ten past midnight
    before = ran(s, clock, minutes=20)  # yesterday
    mend(s, clock, before, minutes=5)
    assert (ids(s), failures(s)["mended"]) == ([], 1)
    last = ran(s, clock, minutes=1)
    assert (ids(s), failures(s)["mended"]) == ([last], 1)


def test_a_dry_run_says_so_and_is_mended_by_one_that_went_well(s, clock):
    """Re-run makes a dry run again: what that one was to tell was told then."""
    dry, real = ran(s, clock, minutes=9), ran(s, clock, minutes=8)
    params = "UPDATE runs SET params_json = ? WHERE id = ?"
    rows("runs", params, '{"dry_run": true}', dry)
    wide = failures(s, wide=True)["runs"]
    assert [(one["run_id"], one["dry_run"]) for one in wide] == [(real, False), (dry, True)]
    rows("runs", params, '{"dry_run": true}', mend(s, clock, dry, minutes=4))
    assert (ids(s), failures(s)["mended"]) == ([real], 1)


def test_the_day_and_the_week_go_by_one_rule(s, clock):
    """What a later dry run, or one that somebody cancelled, did not do is still to be looked at.
    Each says when the same call ran well, as one reads it, and a page gets its run too."""
    well, dry, cancelled, _ = (ran(s, clock, minutes=minutes) for minutes in (9, 8, 7, 6))
    mend(s, clock, well, minutes=5)
    params = "UPDATE runs SET params_json = ? WHERE id = ?"
    rows("runs", params, '{"dry_run": true}', mend(s, clock, dry, minutes=4))
    status = "UPDATE runs SET status = 'cancelled' WHERE id = ?"
    rows("runs", status, mend(s, clock, cancelled, minutes=3))
    said = failures(s)
    assert (said["total"], said["mended"]) == (3, 1)
    week = ok(s.dispatch("day.week", parts=["failed"]))["failed"]
    assert (week["total"], week["still"]) == (4, 3)
    assert [(one["run_id"], one["ran_well"]) for one in week["runs"] if one["ran_well"]] == [
        (well, "2026-12-21 08:55:00")
    ]
    assert {one["dry_run"] for one in week["runs"]} == {False}
    wide = ok(s.dispatch("day.week", parts=["failed"], wide=True))["failed"]["runs"]
    (one,) = [one for one in wide if one["run_id"] == well]
    assert (one["ran_well"], one["ran_well_at"]) == ("2026-12-21 08:55:00", clock.ago(minutes=5))


def test_one_that_was_seen_is_not_among_those_that_ran_well_either(s, clock):
    seen, other = ran(s, clock, hours=3), ran(s, clock, hours=2)
    undo = ok(s.dispatch("day.seen", runs=[seen]))["undo"]
    mend(s, clock, seen, hours=1)
    assert (ids(s), "mended" in failures(s)) == ([other], False)
    ok(s.dispatch("day.undo", run_id=undo))
    assert (ids(s), failures(s)["mended"]) == ([other], 1)
    # the page may have it still as its reader says so: that is no wrong name
    done = ok(s.dispatch("day.seen", runs=[seen]))
    assert (done["seen"], done["left"]) == (1, 1) and "mended" not in failures(s)


def test_a_question_offers_none_that_ran_well_since_and_has_none_left_then(s, clock):
    first, second = ran(s, clock, hours=3), ran(s, clock, hours=2)
    mend(s, clock, first, hours=1)
    assert [one["run_id"] for one in ok(s.read("day.unseen"))["failures"]] == [second]
    assert ok(s.dispatch("day.seen", runs=[second]))["left"] == 0
    assert ok(s.read("day.unseen"))["asks"]["runs"] is None
    none = ok(s.dispatch("day.seen"))
    assert none["seen"] == 0 and "is left to look at" in none["hint"]


def test_one_that_ran_well_since_holds_no_time_away_open(s, clock):
    """Nobody says "Seen" to what is not shown: the days would go back to that visit for good."""
    visit(s, clock)
    clock.later(days=5)
    missed, other = ran(s, clock, days=4), ran(s, clock, days=4)
    mend(s, clock, missed, days=3, hours=1)
    said = failures(s)
    assert (ids(s), said["older"], said["mended"]) == ([other], 1, 1)
    ok(s.dispatch("day.seen", runs=[other]))
    assert failures(s)["back_to"] is None
    clock.later(days=9)
    missed = ran(s, clock, days=5)
    mend(s, clock, missed, days=4)
    assert failures(s)["back_to"] is not None
    visit(s, clock)
    assert failures(s)["back_to"] is None


def test_a_page_that_stays_open_has_what_its_look_began_with(s, clock):
    """It is looked at as it opens, which ends the time away: the next page has the three days."""
    visit(s, clock)
    clock.later(days=10)
    old = [ran(s, clock, days=days) for days in (6, 5)]
    for one in old:
        mend(s, clock, one, days=2)
    began = failures(s, wide=True)
    assert [one["older"] for one in began["mended_runs"]] == [True, True]
    visit(s, clock)
    assert "mended" not in failures(s, wide=True)
    assert failures(s, wide=True, back_to=began["back_to"]) == began
    clock.later(hours=1)
    now = failures(s, wide=True, back_to=began["back_to"])
    assert (now["back_to"], now["mended_runs"]) == (began["back_to"], began["mended_runs"])
    # where it stands it is seen too, and nowhere else
    refused(s.dispatch("day.seen", runs=old[:1]), "FAILURE_NOT_FOUND")
    assert ok(s.dispatch("day.seen", runs=old[:1], back_to=began["back_to"]))["seen"] == 1
    now = failures(s, wide=True, back_to=began["back_to"])
    assert [one["run_id"] for one in now["mended_runs"]] == old[1:]


def test_all_seen_leaves_a_page_those_that_ran_well_since(s, clock):
    visit(s, clock)
    clock.later(days=10)
    missed, mended = ran(s, clock, days=6), ran(s, clock, days=5)
    mend(s, clock, mended, days=2)
    began = failures(s, wide=True)
    assert (began["older"], began["mended"]) == (1, 1)
    ok(s.dispatch("day.seen", runs=[missed]))
    now = failures(s, wide=True, back_to=began["back_to"])
    assert (now["total"], now["mended_runs"]) == (0, began["mended_runs"])


def test_a_page_goes_no_less_far_back_than_the_days_do(s, clock):
    visit(s, clock)
    visited = failures(s)["since"]
    assert failures(s, back_to=clock.ago(hours=5))["since"] == visited
    clock.later(days=9)
    missed = ran(s, clock, days=8)
    assert ids(s) == [missed]
    assert [one["run_id"] for one in failures(s, back_to=clock.ago(days=5))["runs"]] == [missed]
    for name in ("day.show", "day.seen"):
        refused(s.dispatch(name, back_to="yesterday-ish"), "INVALID_PARAMS")
    refused(s.dispatch("day.show", standup=True, back_to=visited), "INVALID_PARAMS")  # no failures


def test_those_that_ran_well_since_fill_no_place_of_what_is_to_be_looked_at(s, clock, monkeypatch):
    monkeypatch.setattr("toft_day.failures.SHOWN", 2)
    left = ran(s, clock, hours=9)
    mended = [ran(s, clock, hours=hours) for hours in (5, 4, 3)]
    for one in mended:
        mend(s, clock, one, hours=1)
    said = failures(s, wide=True)
    assert [one["run_id"] for one in said["runs"]] == [left]
    assert [one["run_id"] for one in said["mended_runs"]] == mended[:0:-1]
    assert (said["total"], said["mended"]) == (1, 3)


def test_a_clean_up_of_the_history_leaves_the_failures_that_show(s, clock):
    """`runs.gc` asks `day.needs_runs`: a failure that nobody saw is not to go in silence, and one
    that ran well since is not to come back."""
    seen = ran(s, clock, hours=1)
    visit(s, clock)
    clock.later(days=5)
    missed = ran(s, clock, days=4)
    well = mend(s, clock, missed, days=4)
    ran(s, clock, days=2), ran(s, clock, "success", days=2)  # the last ones of the operation
    before = failures(s, wide=True)
    assert (before["total"], before["mended"]) == (1, 1)
    assert clean_up(s, "1d") == 2
    assert failures(s, wide=True) == before
    left = {id_ for (id_,) in rows("runs", "SELECT id FROM runs")}
    assert {missed, well} <= left and seen not in left


def test_a_clean_up_leaves_them_where_nobody_opened_today_yet(s, clock):
    missed = ran(s, clock, hours=5)
    ran(s, clock, hours=4), ran(s, clock, "success", hours=3)  # the last ones of the operation
    assert not (toft_home() / "tenants/t/catalogs/day.sqlite").exists()
    before = failures(s, wide=True)
    assert missed in ids(s) and clean_up(s, "2h") >= 0
    assert failures(s, wide=True) == before
