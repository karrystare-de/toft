"""`day.week`: what got done in a week, what is still open, what was written and what failed.

What is still open is what matters most here: the review is finished by it, so a task that is
neither planned nor dropped must never be missing from it (`toft_day.deciding`)."""

from __future__ import annotations

from datetime import datetime

import pytest

from toft.contracts import Issue, Status
from toft.session import Session
from toft_day.asked import Asked

from .conftest import after_a_look, clean_up, damage, new, ok, ran, refused, rows, runs, time_block

THIS, LAST = "2026-W52", "2026-W51"  # Monday 21 December 2026 is today


def week(s, *parts: str, **params):
    return ok(s.dispatch("day.week", **({"parts": list(parts)} if parts else {}), **params))


def still_open(s, **params):
    return week(s, "open", **params)["open"]


def to_decide(s) -> list[str]:
    return [one["title"] for one in still_open(s)["tasks"]]


def set_status(s, status: str, *tasks: str, **params) -> None:
    ok(s.dispatch("work.set_status", status=status, tasks=list(tasks), **params))


def at(clock, day: str) -> None:
    clock.at = datetime.fromisoformat(day).astimezone()


def capture(s, text: str, **params) -> str:
    return ok(s.dispatch("inbox.capture", text=text, **params))["id"]


# -- which week ------------------------------------------------------------------------------------


def test_this_week_is_shown_unless_another_is_asked_for(s):
    report = week(s)
    said = {key: report[key] for key in ("week", "first", "last", "over")}
    assert said == {
        "week": THIS, "first": "2026-12-21", "last": "2026-12-27", "over": False,
    }  # fmt: skip
    assert list(report)[4:] == ["finished", "before", "done", "open", "written", "failed"]
    assert week(s, week="this") == report


@pytest.mark.parametrize(
    "asked", ["last", LAST, "2026-w51", "51", "w51", "2026-12-14", "2026-12-20", " Last "]
)
def test_an_earlier_week_is_asked_for_by_its_number_or_a_day_in_it(s, asked):
    report = week(s, "done", week=asked)
    assert (report["week"], report["first"], report["last"], report["over"]) == (
        LAST, "2026-12-14", "2026-12-20", True,
    )  # fmt: skip


def test_a_number_is_the_last_week_that_had_it(s, clock):
    at(clock, "2027-01-02T10:00")  # still the last week of 2026, which has 53
    assert week(s, "done")["week"] == "2026-W53"
    assert week(s, "done", week="53")["first"] == "2026-12-28"
    assert week(s, "done", week="1")["week"] == "2026-W01"
    at(clock, "2027-01-04T10:00")
    assert week(s, "done", week="1")["week"] == "2027-W01"
    assert week(s, "done", week="53")["week"] == "2026-W53"


@pytest.mark.parametrize("asked", ["2026-W53", "2027-W01", "2026-12-28", "2027-01-04"])
def test_a_week_that_has_not_begun_has_nothing_to_look_back_at(s, asked):
    error = refused(s.dispatch("day.week", week=asked), "WEEK_NOT_BEGUN")
    assert "toft day week" in error.hint


@pytest.mark.parametrize("asked", ["2025-W53", "0", "54", "2026-W00", "soon", "2026-02-30", ""])
def test_what_is_no_week_is_refused(s, asked):
    error = refused(s.dispatch("day.week", week=asked), "INVALID_PARAMS")
    assert "2026-W51" in error.hint and (not asked or asked not in error.message)


def test_a_part_that_the_week_has_not_is_refused(s):
    assert "done, open" in refused(s.dispatch("day.week", parts=["tasks"]), "INVALID_PARAMS").hint


def test_it_is_no_run_and_makes_nothing(s):
    new(s, "Call Anna")
    capture(s, "A thought")
    ok(s.dispatch("docs.new", title="Note", text="x\n"))
    before = runs()
    week(s)
    week(s, wide=True)
    assert runs() == before


# -- what got done ---------------------------------------------------------------------------------


def test_what_got_done_is_of_the_weeks_own_days(s, clock):
    for moment in ("2026-12-13T23:59", "2026-12-14T00:00", "2026-12-20T23:59", "2026-12-21T00:00"):
        at(clock, moment)
        set_status(s, "done", new(s, moment))
    at(clock, "2026-12-21T09:00")
    done = week(s, "done", week="last")["done"]
    assert [(one["title"], one["closed"]) for one in done["tasks"]] == [
        ("2026-12-20T23:59", "2026-12-20 23:59:00"), ("2026-12-14T00:00", "2026-12-14 00:00:00"),
    ]  # fmt: skip
    assert (done["total"], done["dropped"]) == (2, 0)
    assert [one["title"] for one in week(s, "done")["done"]["tasks"]] == ["2026-12-21T00:00"]


def test_a_step_is_told_with_its_task_and_alone_when_that_is_still_open(s):
    whole, left = new(s, "Build it"), new(s, "Move it")
    set_status(s, "done", new(s, "a step of it", parent=whole), new(s, "one box", parent=left))
    set_status(s, "done", whole)
    done = week(s, "done")["done"]
    assert {(one["title"], one["part_of"]) for one in done["tasks"]} == {
        ("Build it", None), ("one box", "Move it"),
    }  # fmt: skip
    assert done["total"] == 2


def test_a_repeating_task_counts_each_time(s, clock):
    first = new(s, "Read the alerts", due="today", repeat="daily")
    set_status(s, "done", first)
    clock.later(days=1)
    (after,) = ok(s.dispatch("work.list"))["tasks"]
    set_status(s, "done", after["id"])
    assert [one["title"] for one in week(s, "done")["done"]["tasks"]] == ["Read the alerts"] * 2


def test_what_was_dropped_is_counted_beside_what_got_done(s):
    set_status(s, "dropped", new(s, "Not after all"))
    done = week(s, "done")["done"]
    assert (done["total"], done["dropped"], done["tasks"]) == (0, 1, [])


# -- what is still open ----------------------------------------------------------------------------


def test_a_task_is_to_decide_until_it_has_a_day_from_today_on(s):
    for title, due in (
        ("late", "18 Dec"), ("today", "today"), ("friday", "fri"), ("next year", "2027-06-01"),
        ("someday", None),
    ):  # fmt: skip
        new(s, title, **({"due": due} if due else {}))
    report = still_open(s)
    assert [(one["title"], one["due"]) for one in report["tasks"]] == [
        ("late", "2026-12-18"), ("someday", None),
    ]  # fmt: skip
    assert report["to_decide"] == 2
    assert report["planned"]["total"] == 3
    assert [one["title"] for one in report["planned"]["tasks"]] == ["today", "friday"]
    assert report["planned"]["last"] == "2027-01-03"  # the Sunday of the week after this one


def made_on(day: str) -> None:
    """All that there is was made at noon of `day`, but for what was given a day before."""
    rows("artifacts", "UPDATE artifacts SET created_at = ? WHERE created_at > '2026-12-28'",
         f"{day}T12:00:00.000000+00:00")  # fmt: skip


def test_of_a_week_long_ago_only_what_was_made_by_then_is_to_decide(s, clock):
    """A year later, a week in June had the tasks of December to plan or to drop."""
    new(s, "made in time")
    new(s, "for February", due="2027-02-10")
    capture(s, "A thought of then")
    made_on("2026-12-27")
    at(clock, "2027-02-01T09:00")
    whole = new(s, "made later")
    new(s, "its step", parent=whole, due="2027-01-20")
    capture(s, "A thought of later")
    made_on("2026-12-28")
    then = still_open(s, week=THIS)
    assert [one["title"] for one in then["tasks"]] == ["made in time"]
    assert [one["name"] for one in then["captures"]] == ["A thought of then"]
    assert (then["to_decide"], then["later"]) == (2, 3)
    assert then["planned"]["total"] == 1
    for waits in ("this", "last"):  # their reviews are the ones that wait: to plan them is one work
        now = still_open(s, week=waits)
        assert now["to_decide"] == 5 and "later" not in now
    new(s, "made this morning")
    made_on("2027-02-01")
    now = still_open(s, week="last")
    assert now["to_decide"] == 6 and "later" not in now
    ok(s.dispatch("work.set_due", due="2027-02-10", tasks=["made in time"]))
    ok(s.dispatch("inbox.delete", captures=["A thought of then"]))
    assert still_open(s, week=THIS)["to_decide"] == 0
    ok(s.dispatch("day.week_finish", week=THIS))  # what came later is left to a later review
    refused(s.dispatch("day.week_finish", week="last"), "WEEK_NOT_DECIDED")


def test_a_half_of_a_task_that_is_lost_counts_in_any_week(s, clock):
    rows("artifacts", "DELETE FROM artifacts WHERE id = ?", new(s, "lost"))
    made_on("2026-12-24")
    at(clock, "2027-02-01T09:00")
    new(s, "made later")
    made_on("2026-12-28")
    then = s.dispatch("day.week", week=THIS, parts=["open"]).report["open"]
    assert (then["to_decide"], then["unlisted"], then["later"]) == (1, 1, 1)


def test_a_task_that_waits_or_is_begun_is_to_decide_like_any_other(s):
    set_status(s, "waiting", new(s, "Get the grant"), waiting_for="the DBA team")
    set_status(s, "in_progress", new(s, "Half done"))
    set_status(s, "waiting", new(s, "Asked again on Friday", due="fri"), waiting_for="Bo")
    assert sorted(to_decide(s)) == ["Get the grant", "Half done"]


def test_one_that_is_done_or_dropped_or_archived_is_not_open(s):
    set_status(s, "done", new(s, "done"))
    set_status(s, "dropped", new(s, "dropped"))
    ok(s.dispatch("artifacts.set_status", id=new(s, "archived"), status="archived"))
    assert to_decide(s) == []


def test_a_task_that_artifacts_lost_is_to_decide_though_nobody_can_say_which(s):
    rows("artifacts", "DELETE FROM artifacts WHERE id = ?", new(s, "x"))
    result = s.dispatch("day.week", parts=["open"])
    report = result.report["open"]
    assert (report["to_decide"], report["unlisted"], report["tasks"]) == (1, 1, [])
    assert "toft work doctor --repair" in report["hint"] and "more" not in report["hint"]
    assert [one.code for one in result.warnings] == ["TASK_UNREGISTERED"]


def test_a_part_of_which_something_was_left_out_is_not_whole_and_never_says_nothing(s):
    lost = new(s, "x")
    set_status(s, "done", lost)
    rows("artifacts", "DELETE FROM artifacts WHERE id = ?", lost)
    result = s.dispatch("day.week")
    assert (result.status, result.report["not_whole"]) == (Status.PARTIAL, ["done"])
    assert "No task got done" not in result.report["done"]["hint"]
    assert "Nothing is left" in result.report["open"]["hint"]  # all of that was read


@pytest.mark.parametrize(
    ("operation", "part"),
    [("inbox.list", "open"), ("docs.written", "written"), ("runs.failures", "failed")],
)
def test_no_part_says_that_there_is_nothing_when_not_all_was_read(s, monkeypatch, operation, part):
    read = Asked.read

    def leaves_out(self, asked, **params):
        said = read(self, asked, **params)
        if asked == operation:
            self.lacks(Issue("LEFT_OUT", "2 of them are left out"))
        return said

    monkeypatch.setattr(Asked, "read", leaves_out)
    report = s.dispatch("day.week", parts=[part]).report
    assert report["not_whole"] == [part]
    said = [report[part]["hint"], report[part].get("planned", {}).get("hint", "There may be more")]
    assert all(hint.startswith("There may be more") for hint in said)


def test_a_planned_task_that_is_done_as_they_are_read_takes_none_away(s, monkeypatch):
    new(s, "Undecided")
    planned = new(s, "Planned", due="fri")
    after_a_look(monkeypatch, lambda: set_status(s, "done", planned))
    report = still_open(s)
    assert (report["to_decide"], [one["title"] for one in report["tasks"]]) == (1, ["Undecided"])
    assert "unlisted" not in report


@pytest.mark.parametrize("made", ["inbox.capture", "work.create"])
def test_a_task_that_was_made_halfway_is_to_decide(s, made):
    """A kill after its artifact and before its row: the Inbox shows such a capture as waiting."""
    given = {"text": "Call the notary", "kind": "task"} if "inbox" in made else {"title": "Renew"}
    id_ = ok(s.dispatch(made, **given))["id"]
    rows("work", "DELETE FROM tasks WHERE id = ?", id_)
    report = s.dispatch("day.week", parts=["open"]).report["open"]
    assert (report["to_decide"], report["unlisted"]) == (1, 1)
    assert "toft work doctor --repair" in report["hint"]


def test_a_step_with_no_day_goes_with_its_task_while_that_is_open(s):
    planned, unplanned = new(s, "Planned", due="fri"), new(s, "Not planned")
    for whole in (planned, unplanned):
        new(s, "a step", parent=whole)
    new(s, "a late step", parent=planned, due="18 Dec")
    over = new(s, "Over")
    new(s, "left of it", parent=over)
    set_status(s, "done", over)
    report = still_open(s, wide=True)
    assert [(one["title"], one["part_of"]) for one in report["tasks"]] == [
        ("a late step", "Planned"), ("Not planned", None), ("left of it", "Over"),
    ]  # fmt: skip
    (step,) = report["tasks"][1]["steps"]  # what is dropped with it
    assert set(step) == {"id", "edit"}
    assert [len(one["steps"]) for one in report["tasks"]] == [0, 1, 0]


def test_a_time_block_that_is_not_over_plans_the_task_it_is_about(s, clock):
    """Whatever day the task has, or none, and whatever its status; and it alone."""
    bare, late, waits, whole = (new(s, title) for title in ("bare", "late", "waits", "whole"))
    ok(s.dispatch("work.set_due", due="18 Dec", tasks=[late]))
    set_status(s, "waiting", waits, waiting_for="Anna")
    step = new(s, "step", parent=whole, due="18 Dec")
    new(s, "friday", due="fri")
    time_block(s, bare, waits, day="24 Dec")
    time_block(s, late, step, day="22 Dec")
    time_block(s, whole, day="24 Dec", kind="meeting")
    report = still_open(s)
    assert (report["to_decide"], [one["title"] for one in report["tasks"]]) == (1, ["whole"])
    said = [(one["title"], one["due"], one["time_block"]) for one in report["planned"]["tasks"]]
    assert said == [
        ("late", "2026-12-18", "2026-12-22"), ("step", "2026-12-18", "2026-12-22"),
        ("bare", None, "2026-12-24"), ("waits", None, "2026-12-24"),
        ("friday", "2026-12-25", None),
    ]  # fmt: skip
    at(clock, "2026-12-22T11:00")
    assert sorted(to_decide(s)) == ["late", "step", "whole"]
    at(clock, "2026-12-24T11:00")
    assert sorted(to_decide(s)) == ["bare", "late", "step", "waits", "whole"]


def test_what_a_time_block_plans_after_next_week_is_counted_as_planned(s):
    time_block(s, new(s, "bare"), day="4 Jan 2027")
    report = still_open(s)
    assert (report["to_decide"], report["planned"]["total"], report["planned"]["tasks"]) == (
        0, 1, [],
    )  # fmt: skip


def test_the_schedule_is_asked_only_of_what_has_no_day(s, breaks):
    breaks("toft_schedule.free.SetAside")
    new(s, "friday", due="fri")
    assert still_open(s)["to_decide"] == 0


def test_a_toft_without_the_schedule_has_its_review(s, without):
    s = without("schedule")
    new(s, "bare")
    assert to_decide(s) == ["bare"]


@pytest.mark.parametrize("how", ["the catalog", "one rule"])
def test_a_schedule_that_cant_be_read_plans_nothing_and_that_is_told(s, how):
    bare, sure = new(s, "bare"), new(s, "sure")
    time_block(s, bare, day="24 Dec", repeat="weekly")
    if how == "the catalog":
        damage("schedule")
    else:
        rows("schedule", "UPDATE entries SET repeat = 'FREQ=SOMETIMES'")
        time_block(s, sure, day="24 Dec")
    result = s.dispatch("day.week", parts=["open"])
    assert result.status is Status.SUCCESS and "not_whole" not in result.report
    left = ["bare", "sure"] if how == "the catalog" else ["bare"]
    assert [one["title"] for one in result.report["open"]["tasks"]] == left
    (said,) = result.warnings
    assert said.message.startswith(
        "whether a time block plans more of the open tasks is not known: "
    )
    assert said.hint
    if how == "one rule":  # it can't be read still, and all are planned
        time_block(s, bare, day="24 Dec", title="Another")
    else:
        ok(s.dispatch("work.set_due", due="fri", tasks=[bare, sure]))
    assert still_open(s)["to_decide"] == 0


def test_a_capture_is_to_decide_until_it_is_sorted(s):
    thought = capture(s, "The lock is held by the night job")
    capture(s, "Call Anna fri", kind="task")
    capture(s, "Ask Bo", kind="task")
    report = still_open(s)
    assert [(one["name"], one["kind"]) for one in report["captures"]] == [
        ("The lock is held by the night job", "note"),
    ]  # fmt: skip
    assert [one["title"] for one in report["tasks"]] == ["Ask Bo"]  # counted once
    assert report["to_decide"] == 2 and report["planned"]["total"] == 1
    ok(s.dispatch("inbox.sort", captures=[thought]))
    assert still_open(s)["to_decide"] == 1


def test_each_level_reviews_its_own(s, personal):
    new(s, "The tenant's")
    new(personal, "Personal's")
    capture(personal, "A thought of my own")
    assert to_decide(s) == ["The tenant's"] and still_open(s)["to_decide"] == 1
    assert still_open(personal)["to_decide"] == 2


def test_the_rest_of_a_long_list_is_counted_and_a_page_has_every_one(s, monkeypatch):
    monkeypatch.setattr("toft_day.week.LINES", 2)
    for title in "abc":
        new(s, title)
    report = still_open(s)
    assert (len(report["tasks"]), report["to_decide"]) == (2, 3)
    assert "1 more: toft day week --parts open --wide." in report["hint"]
    assert len(still_open(s, wide=True)["tasks"]) == 3


def test_a_task_that_was_archived_is_put_away_and_not_to_decide(s):
    """Whether it was done, and archived since, is another thing: that is told."""
    for title in ("open", "done", "dropped"):
        id_ = new(s, title)
        if title != "open":
            ok(s.dispatch("work.set_status", status=title, tasks=[id_]))
        ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    report = ok(s.dispatch("day.week"))
    assert report["open"]["to_decide"] == 0 and "Nothing is left" in report["open"]["hint"]
    assert [one["title"] for one in report["done"]["tasks"]] == ["done"]
    assert (report["done"]["total"], report["done"]["dropped"]) == (1, 1)


def test_a_week_of_long_ago_is_an_empty_one(s):
    """Windows knows no zone of a day before 1970."""
    assert ok(s.dispatch("day.week", week="1969-W30"))["first"] == "1969-07-21"


# -- what was written, what failed -----------------------------------------------------------------


def test_what_was_written_with_the_days_that_have_a_log(s, clock):
    at(clock, "2026-12-15T10:00")
    note = ok(s.dispatch("docs.new", title="Note", text="x\n"))["id"]
    ok(s.dispatch("docs.daily"))
    at(clock, "2026-12-21T09:00")
    written = week(s, "written", week="last")["written"]
    assert written["documents"] == [
        {"title": "Note", "kind": "note", "new": True, "versions": 1, "id": note}
    ]
    assert (written["total"], written["logs"]) == (1, 1)
    assert week(s, "written")["written"]["total"] == 0


@pytest.mark.parametrize("params", ["{}", '{"name": "nightly", "vars": "<0 not recorded>"}'])
def test_what_failed_and_what_ran_well_since(s, clock, params):
    gone = "2026-12-14T00:00", "2026-12-20T23:59"
    inside = []
    for moment in ("2026-12-13T23:59", *gone, "2026-12-21T00:00"):
        at(clock, moment)
        inside.append(ran(s, clock))
    at(clock, "2026-12-21T09:00")
    failed = week(s, "failed", week="last")["failed"]
    assert [one["run_id"] for one in failed["runs"]] == [inside[2], inside[1]]
    assert (failed["total"], failed["still"]) == (2, 2)
    assert failed["runs"][0]["ended"] == "2026-12-20 23:59:00"
    # each was run again, and that ended well
    again = s.dispatch("docs.new", title="x", text="x\n").run_id
    same = "UPDATE runs SET operation = 'docs.new', params_json = ? WHERE id = ?"
    for run_id in (*inside[1:3], again):
        rows("runs", same, params, run_id)
    failed = week(s, "failed", week="last")["failed"]
    assert (failed["total"], failed["still"]) == (2, 0) and failed["runs"][0]["ran_well"]


def test_what_a_person_typed_and_was_refused_did_not_fail_in_the_week_either(s, clock):
    at(clock, "2026-12-15T10:00")
    worked = ran(s, clock)
    with Session("t", opened_by="console") as typed:
        ran(typed, clock)
    at(clock, "2026-12-21T09:00")
    failed = week(s, "failed", week="last")["failed"]
    assert [one["run_id"] for one in failed["runs"]] == [worked]
    assert (failed["total"], failed["still"], failed["refused"]) == (1, 1, 1)
    assert "refused" not in week(s, "failed")["failed"]  # this week had none
    rows("runs", "DELETE FROM runs WHERE id = ?", worked)
    hint = week(s, "failed", week="last")["failed"]["hint"]
    assert "Nothing failed. 1 call was refused as typed: toft runs list --status failed" in hint


def test_one_that_was_interrupted_is_told_in_the_week_it_began(s, clock):
    at(clock, "2026-12-15T10:00")
    run_id = ran(s, clock)
    rows("runs", "UPDATE runs SET status = 'running', finished_at = NULL, pid = 1,"
         " process_started = 'never' WHERE id = ?", run_id)  # fmt: skip
    at(clock, "2026-12-21T09:00")
    assert week(s, "failed", week="last")["failed"]["total"] == 1
    assert week(s, "failed")["failed"]["total"] == 0


def test_a_week_whose_runs_were_deleted_never_says_that_nothing_failed(s, clock, monkeypatch):
    for day in ("2026-12-15T10:00", "2026-12-15T11:00", "2026-12-21T08:00"):
        at(clock, day)
        failed = ran(s, clock)
    at(clock, "2026-12-21T09:00")
    before = week(s, "failed", week="last")["failed"]
    assert before["total"] == 2 and "deleted" not in before
    assert clean_up(s, clock, monkeypatch, "2d") == 4  # each with the run it made
    after = week(s, "failed", week="last")["failed"]
    assert after["total"] == 0 and "toft runs gc" in after["deleted"] and "hint" not in after
    assert week(s, "failed", week="last", wide=True)["failed"]["deleted"] == after["deleted"]
    this = week(s, "failed")["failed"]  # it began after what went
    assert this["runs"][0]["run_id"] == failed and "deleted" not in this
    ran(s, clock, "success"), ran(s, clock, "success")
    at(clock, "2026-12-23T09:00")
    ran(s, clock)
    assert clean_up(s, clock, monkeypatch, "1d") > 0
    this = week(s, "failed")["failed"]
    # `day.needs_runs` keeps the failures of the last days; what else of them went is not known
    assert this["total"] == 2 and "toft runs gc" in this["deleted"]
    assert "What happened" in this["hint"]


# -- a part that can't be read ---------------------------------------------------------------------


def test_a_part_that_cant_be_read_is_never_an_empty_one(s, breaks):
    breaks("toft_work.listing.List")
    result = s.dispatch("day.week")
    assert result.status is Status.PARTIAL
    assert result.report["not_known"] == ["done", "open"]
    assert "open" not in result.report and "written" in result.report
    assert result.errors[0].message == "done not known: it can't be read"
    refused(s.dispatch("day.week", parts=["open"]), "BROKEN")


@pytest.mark.parametrize("handler", ["toft_inbox.listing.List", "toft_work.listing.List"])
def test_what_is_open_is_not_known_without_its_captures_or_its_tasks(s, breaks, handler):
    new(s, "a")
    breaks(handler)
    refused(s.dispatch("day.week", parts=["open"]), "BROKEN")


def test_a_toft_without_a_module_says_so(without):
    s = without("docs")
    report = ok(s.dispatch("day.week"))
    assert report["not_here"] == ["written"] and report["open"]["to_decide"] == 0


def test_an_empty_part_says_what_to_do_next(s):
    report = week(s)
    for part, says in (
        ("done", "toft work"), ("open", "toft day"), ("written", "toft docs new"),
        ("failed", "toft runs list"),
    ):  # fmt: skip
        assert says in report[part]["hint"], part
