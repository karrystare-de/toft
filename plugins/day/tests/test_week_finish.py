"""`day.week_finish`: a week is finished once nothing of it is left to decide, and its review is
kept as a document. What must never happen: that it says so while something is left, that one week
has two reviews, that an undo takes back a half, or that notes are lost."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime

import pytest

from toft.artifacts.drafts import Draft, TypedTexts
from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.locks import LockFolder, unlock
from toft.core.tenant import resolve_tenant, toft_home
from toft.runs.failing import Failures
from toft.testing import inline_session, tenant_command
from toft_day import finishing
from toft_day.asked import Asked

from .conftest import (
    MODULES,
    after_a_look,
    clean_up,
    damage,
    gone,
    new,
    ok,
    ran,
    refused,
    rows,
    runs,
    save_log,
    time_block,
)  # fmt: skip

THIS, LAST = "2026-W52", "2026-W51"  # Monday 21 December 2026 is today


def finish(s, week: str = "this", **params):
    return ok(s.dispatch("day.week_finish", week=week, **params))


def finished(s, week: str = "this"):
    """What `day.week` says of the week."""
    return ok(s.dispatch("day.week", week=week))["finished"]


def show(s, id_: str):
    return ok(s.dispatch("docs.show", doc=id_))


def documents(level: str = "t") -> list[str]:
    """The titles of the documents that are in no trash."""
    sql = "SELECT name FROM artifacts WHERE type = 'document' AND status = 'active' ORDER BY name"
    return [name for (name,) in rows("artifacts", sql, level=level)]


def weeks(level: str = "t"):
    return rows("day", "SELECT monday, document_id, run_id FROM weeks", level=level)


def typed(s, week: str = THIS):
    return ok(s.dispatch("artifacts.typed", save="day.week_finish", of=week))


def type_(s, notes: str, week: str = THIS) -> None:
    base = typed(s, week)["edit"]
    ok(s.dispatch(
        "artifacts.draft", save="day.week_finish", of=week, texts={"notes": notes}, base=base,
    ))  # fmt: skip


def at(clock, day: str) -> None:
    clock.at = datetime.fromisoformat(day).astimezone()


def held_since(s, at: str) -> None:
    """Have the level hold something that was made then."""
    id_ = new(s, "Made then", due="fri")
    rows("artifacts", "UPDATE artifacts SET created_at = ? WHERE id = ?", at, id_)


# -- it is finished only when all is decided -------------------------------------------------------


def test_a_finished_week_is_kept_as_a_document_and_says_so(s, clock):
    report = finish(s, notes="A good week.")
    assert report["week"] == THIS and report["title"] == "Weekly review 2026-W52"
    kept = show(s, report["id"])
    assert kept["title"] == report["title"] and "A good week." in kept["text"]
    assert finished(s) == {
        "at": "2026-12-21 09:00:00", "document": report["title"], "state": "there",
        "id": report["id"], "hint": f"Read it: toft docs show {report['id']}",
    }  # fmt: skip
    assert finished(s, "last") is None
    ((monday, id_, run_id),) = weeks()
    assert (monday, id_, run_id) == ("2026-12-21", report["id"], report["undo"])


def test_it_is_one_run_with_the_document_made_under_it(s):
    finish(s, notes="x")
    assert [name for name, by in runs() if by in (None, "day")] == ["day.week_finish", "docs.new"]
    (keys,) = rows("runs", "SELECT params_json, result_json FROM runs"
                   " WHERE operation = 'day.week_finish'")  # fmt: skip
    assert "Weekly review" not in str(keys) and THIS in str(keys)


@pytest.mark.parametrize(
    ("left", "how"),
    [
        ("a task with no day", "toft work set-due"),
        ("one whose day went by", "toft work set-status dropped"),
        ("one that waits", "toft work set-due"),
        ("a capture", "toft inbox sort"),
        ("a capture", "toft inbox delete"),
        ("a step of a task that is done", "toft work set-due"),
        ("a task that artifacts lost", "toft work doctor"),
        ("a task that has no row", "toft work doctor"),
    ],
)
def test_it_is_refused_while_anything_is_left(s, left, how):
    if left == "a capture":
        ok(s.dispatch("inbox.capture", text="A thought"))
    elif left == "a step of a task that is done":
        whole = new(s, "whole")
        new(s, "step", parent=whole)
        ok(s.dispatch("work.set_status", status="done", tasks=[whole]))
    else:
        id_ = new(s, "Call Anna", **({"due": "18 Dec"} if "went by" in left else {}))
        if "waits" in left:
            ok(s.dispatch("work.set_status", status="waiting", tasks=[id_], waiting_for="Bo"))
        if "lost" in left:
            rows("artifacts", "DELETE FROM artifacts WHERE id = ?", id_)
        if "no row" in left:
            rows("work", "DELETE FROM tasks WHERE id = ?", id_)
    before = runs()
    error = refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    assert runs()[len(before) :] == [("day.week_finish", None)]
    assert "1 open entry is" in error.message and how in (error.hint or "")
    assert "Call Anna" not in error.message + (error.hint or "")
    assert weeks() == [] and "Weekly review 2026-W52" not in documents()


def test_a_task_that_is_done_as_they_are_read_hides_no_other(s, monkeypatch):
    new(s, "Undecided")
    planned = new(s, "Planned", due="fri")
    done = {"status": "done", "tasks": [planned]}
    after_a_look(monkeypatch, lambda: ok(s.dispatch("work.set_status", **done)))
    refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    assert weeks() == []


def test_a_week_is_not_finished_when_the_tasks_catalog_is_gone(s):
    new(s, "Call Anna", due="fri")
    gone("work")
    error = refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    assert "toft work doctor --repair" in error.hint
    ok(s.dispatch("work.doctor", repair=True))  # it is an open task again, with no day
    refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")


def test_an_inbox_that_lacks_what_it_asks_for_is_not_an_empty_one(s, without):
    """What each capture may be filed as it asks of the tasks module, which is not here."""
    ok(s.dispatch("inbox.capture", text="A thought"))
    error = refused(without("work").dispatch("day.week_finish"), "UNKNOWN_OPERATION")
    assert "is not finished" in error.message
    assert weeks() == []


def test_a_capture_that_is_made_a_task_as_it_is_read_is_seen_in_one_of_the_two(s, monkeypatch):
    """The Inbox is read first, so what leaves it for the tasks meanwhile is among them."""
    one = ok(s.dispatch("inbox.capture", text="A thought"))["id"]
    read, sorted_ = Asked.read, []

    def filed_between(self, operation, **params):
        if operation in ("inbox.list", "work.list"):
            sorted_.append(operation)
            if len(sorted_) == 2:
                ok(s.dispatch("inbox.sort", captures=[one], as_="task"))
        return read(self, operation, **params)

    monkeypatch.setattr(Asked, "read", filed_between)
    refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")


@pytest.mark.parametrize("operation", ["work.list", "inbox.list", "docs.written", "runs.failures"])
def test_what_a_read_says_it_left_out_refuses_it(s, monkeypatch, operation):
    """It counts nothing that is left, and says that this is not all: that is no finished week."""
    new(s, "Call Anna", due="fri")
    read = Asked.read

    def leaves_out(self, asked, **params):
        said = read(self, asked, **params)
        if asked == operation:
            self.lacks(Issue("LEFT_OUT", "2 of them are left out", "Mend it."))
        return said

    monkeypatch.setattr(Asked, "read", leaves_out)
    error = refused(s.dispatch("day.week_finish"), "LEFT_OUT")
    assert "not all of it is known: 2 of them are left out" in error.message
    assert error.hint == "Mend it."
    assert weeks() == [] and "Weekly review 2026-W52" not in documents()


def test_a_task_that_got_done_and_that_artifacts_lost_refuses_it_until_it_is_back(s):
    """The review is kept for good, so it would lack that task for good."""
    id_ = new(s, "Call Anna")
    ok(s.dispatch("work.set_status", status="done", tasks=[id_]))
    rows("artifacts", "DELETE FROM artifacts WHERE id = ?", id_)
    error = refused(s.dispatch("day.week_finish"), "TASK_UNREGISTERED")
    assert "is not finished" in error.message and "toft work doctor --repair" in error.hint
    assert weeks() == []
    ok(s.dispatch("work.doctor", repair=True))
    assert finish(s)["done"] == 1


def test_a_document_that_artifacts_lost_refuses_it_until_it_is_back(s):
    id_ = ok(s.dispatch("docs.new", title="What I found"))["id"]
    rows("artifacts", "DELETE FROM artifacts WHERE id = ?", id_)
    error = refused(s.dispatch("day.week_finish"), "DOCUMENT_UNREGISTERED")
    assert "is not finished" in error.message and "toft docs doctor --repair" in error.hint
    assert weeks() == []
    ok(s.dispatch("docs.doctor", repair=True))
    assert finish(s)["written"] == 1


def test_a_finish_that_was_refused_is_no_failure_of_the_week(s):
    new(s, "left")
    refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    failed = ok(s.dispatch("day.week"))["failed"]
    assert failed["runs"] == [] and failed["total"] == 0


@pytest.mark.parametrize("fails", [False, True])
def test_a_review_says_that_runs_of_its_week_were_deleted(s, clock, monkeypatch, fails):
    held_since(s, "2026-12-14T09:00:00.000+00:00")
    for day in ("2026-12-15T10:00", "2026-12-15T11:00", *(["2026-12-20T20:00"] if fails else [])):
        at(clock, day)
        ran(s, clock)
    at(clock, "2026-12-21T09:00")
    ran(s, clock)
    clean_up(s, clock, monkeypatch, "2d")
    text = show(s, finish(s, "last", notes="x")["id"])["text"]
    told = text.partition("## Failed\n")[2].partition("\n## ")[0]
    assert "toft runs gc" in told and "No run failed" not in told
    assert ("\n- " in told) is fails


def test_it_says_how_many_are_left(s):
    for title in "abc":
        new(s, title)
    ok(s.dispatch("inbox.capture", text="A thought"))
    error = refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    assert "4 open entries are neither planned nor dropped" in error.message
    assert "toft work set-due" in error.hint and "toft inbox sort" in error.hint


def test_what_is_planned_or_dropped_or_done_lets_it_finish(s):
    planned, dropped, done = (new(s, title) for title in ("plan", "drop", "do"))
    refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    ok(s.dispatch("work.set_due", due="mon", tasks=[planned]))
    ok(s.dispatch("work.set_status", status="dropped", tasks=[dropped]))
    refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    ok(s.dispatch("work.set_status", status="done", tasks=[done]))
    report = finish(s)
    assert (report["planned"], report["dropped"], report["done"]) == (1, 1, 1)


def test_a_task_that_a_time_block_is_about_is_planned_until_that_is_over(s, clock):
    load = new(s, "Load", due="18 Dec")
    time_block(s, load, day="21 Dec")
    at(clock, "2026-12-21T11:00")
    refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    next_ = time_block(s, load, day="22 Dec")
    time_block(s, load, day="20 Jan 2027")
    report = finish(s)
    assert report["planned"] == 1
    assert "- Load: a time block on Tue 22 Dec\n" in show(s, report["id"])["text"]
    ok(s.dispatch("day.undo", run_id=report["undo"]))
    ok(s.dispatch("schedule.remove", entry=next_))
    text = show(s, finish(s)["id"])["text"]
    assert "No task has a day soon.\n\nWith a later day: 1." in text


def test_a_schedule_that_cant_be_read_is_said_as_the_finish_is_refused(s):
    time_block(s, new(s, "Load"), day="22 Dec")
    damage("schedule")
    error = refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    assert "1 open entry is neither planned nor dropped" in error.message
    assert "whether a time block plans more of the open tasks is not known: " in error.message
    assert "toft work set-due" in error.hint and "For the time blocks: " in error.hint
    ok(s.dispatch("work.set_due", due="fri", tasks=["Load"]))
    assert finish(s)["planned"] == 1


@pytest.mark.parametrize(
    "handler",
    [
        "toft_work.listing.List", "toft_inbox.listing.List", "toft_docs.written.Written",
        Failures,
    ],
)  # fmt: skip
def test_what_cant_be_read_refuses_it(s, breaks, handler):
    breaks(handler)
    error = refused(s.dispatch("day.week_finish"), "BROKEN")
    assert "not finished" in error.message and "it can't be read" in error.message
    assert weeks() == []


def test_a_level_finishes_its_own_weeks(s, personal):
    new(personal, "Personal's")
    finish(s)
    assert finished(personal) is None
    refused(personal.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    ok(personal.dispatch("work.set_due", due="fri", tasks=["Personal's"]))
    id_ = finish(personal)["id"]
    assert show(personal, id_)["level"] == "personal"
    assert len(weeks()) == len(weeks("personal")) == 1


def test_what_the_owner_wrote_is_in_no_history_and_not_in_the_weeks_row(s):
    ok(s.dispatch("work.create", title="Marker of a task", due="fri"))
    report = finish(s, notes="Marker of the notes")
    ok(s.dispatch("day.undo", run_id=report["undo"]))
    finish(s)
    kept = str(rows("runs", "SELECT * FROM runs")) + str(rows("day", "SELECT * FROM weeks"))
    assert "Marker" not in kept and "Weekly review" not in kept


def test_an_archived_level_finishes_nothing_and_shows_what_was(s):
    id_ = finish(s)["id"]
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=MODULES) as archived:
        refused(archived.dispatch("day.week_finish", week="last"), "TENANT_ARCHIVED")
        assert finished(archived)["id"] == id_


# -- which week ------------------------------------------------------------------------------------


def test_an_earlier_week_and_the_one_before_a_week(s, clock):
    held_since(s, clock.ago(days=14))
    assert finish(s, "last")["week"] == LAST
    report = ok(s.dispatch("day.week"))
    assert report["finished"] is None
    assert report["before"] == {
        "week": LAST, "finished": True, "hint": "Look at it: toft day week 2026-W51",
    }  # fmt: skip
    assert ok(s.dispatch("day.week", week="last"))["before"] == {
        "week": "2026-W50", "finished": False, "hint": "Finish it: toft day week-finish 2026-W50",
    }  # fmt: skip


def test_a_level_that_held_nothing_before_the_week_has_none_to_finish(s, clock):
    assert ok(s.dispatch("day.week"))["before"] is None
    held_since(s, clock.ago(hours=10))  # Sunday, 23:00
    assert ok(s.dispatch("day.week"))["before"]["finished"] is False
    assert ok(s.dispatch("day.week", week="last"))["before"] is None


def test_a_week_that_has_not_begun_is_not_finished(s):
    refused(s.dispatch("day.week_finish", week="2026-W53"), "WEEK_NOT_BEGUN")


def test_a_week_is_finished_once(s, clock):
    first = finish(s)
    clock.later(hours=3)
    error = refused(s.dispatch("day.week_finish", notes="again"), "WEEK_FINISHED")
    assert first["id"] in error.hint and THIS in error.message
    assert documents() == ["Weekly review 2026-W52"]


def test_a_finished_week_has_nothing_left_to_decide(s):
    finish(s)
    new(s, "Of the next week")
    report = ok(s.dispatch("day.week"))
    assert "open" not in report and "done" in report
    assert ok(s.dispatch("day.week", parts=["open"]))["open"]["to_decide"] == 1


# -- its document is not what says that it is finished ---------------------------------------------


def test_a_week_is_finished_whatever_becomes_of_its_document(s, clock):
    id_ = finish(s)["id"]
    ok(s.dispatch("docs.delete", doc=id_))
    said = finished(s)
    assert (said["state"], said["restore"]) == ("trash", f"toft docs restore {id_}")
    assert said["until"] == "2027-01-20 09:00:00" and said["document"] == "Weekly review 2026-W52"
    refused(s.dispatch("day.week_finish"), "WEEK_FINISHED")
    ok(s.dispatch("docs.restore", doc=id_))
    assert finished(s)["state"] == "there"
    ok(s.dispatch("docs.delete", doc=id_))
    clock.later(days=40)
    ok(s.dispatch("docs.gc"))
    said = finished(s, THIS)
    assert (said["state"], said["id"], "restore" in said) == ("gone", id_, False)
    refused(s.dispatch("day.week_finish", week=THIS), "WEEK_FINISHED")


def test_what_is_not_known_of_the_document_is_said_and_the_week_is_finished(s, breaks):
    finish(s)
    breaks("toft_docs.whereabouts.WhereIs")
    result = s.dispatch("day.week")
    assert result.report["finished"]["state"] is None
    assert [one.code for one in result.warnings] == ["BROKEN"]
    assert "where its document is" in result.warnings[0].message


def test_a_review_is_no_document_of_the_week(s):
    ok(s.dispatch("docs.new", title="Note", text="x\n"))
    finish(s, "last")
    finish(s)
    written = ok(s.dispatch("day.week"))["written"]
    assert [one["title"] for one in written["documents"]] == ["Note"]


def test_a_document_of_the_owners_with_that_title_is_never_taken(s):
    own = ok(s.dispatch("docs.new", title="Weekly review 2026-W52", text="mine\n"))["id"]
    report = finish(s)
    assert report["title"] == "Weekly review 2026-W52 (2)" and report["id"] != own
    assert show(s, own)["text"] == "mine\n"


# -- the notes -------------------------------------------------------------------------------------


def test_what_is_typed_as_notes_is_in_the_document_and_no_draft_any_more(s):
    type_(s, "Asked Bo about the *lock*.\n\n- one\n- two")
    type_(s, "of another week", LAST)
    id_ = finish(s)["id"]
    assert (
        "## Notes\n\n\nAsked Bo about the *lock*.\n\n- one\n- two\n\n\n## Done"
        in show(s, id_)["text"]
    )
    assert typed(s)["texts"] is None and typed(s, LAST)["texts"] == {"notes": "of another week"}


def test_what_was_typed_stays_when_other_notes_are_given(s):
    type_(s, "typed")
    text = show(s, s.dispatch("day.week_finish", notes="given").report["id"])["text"]
    assert "given" in text and "typed" not in text
    assert typed(s)["texts"] == {"notes": "typed"}


@pytest.mark.parametrize("given", ["given", ""])
def test_it_says_that_notes_which_are_typed_elsewhere_stay_a_draft(s, given):
    type_(s, "typed")
    result = s.dispatch("day.week_finish", notes=given)
    (warning,) = result.warnings
    assert result.ok and warning.code == "NOTES_STAY_A_DRAFT" and "typed" in warning.message
    assert f"toft day undo {result.report['undo']}" in warning.hint


@pytest.mark.parametrize("draft", [None, "typed"])
def test_it_says_nothing_of_a_draft_when_there_is_no_other(s, draft):
    if draft is not None:
        type_(s, draft)
    finish(s, notes="typed")


def test_what_is_typed_while_the_week_is_finished_stays_a_draft(s, monkeypatch):
    type_(s, "first")
    keep = finishing.FinishWeek.keep

    def slow(self, *given):
        type_(s, "first and more")
        return keep(self, *given)

    monkeypatch.setattr(finishing.FinishWeek, "keep", slow)
    text = show(s, finish(s)["id"])["text"]
    assert "first" in text and "first and more" not in text
    assert typed(s)["texts"] == {"notes": "first and more"}


def test_a_refused_finish_keeps_the_notes(s):
    type_(s, "typed")
    new(s, "left")
    refused(s.dispatch("day.week_finish"), "WEEK_NOT_DECIDED")
    assert typed(s)["texts"] == {"notes": "typed"}


# -- one at a time, and a call that ends halfway ---------------------------------------------------


def test_two_windows_that_finish_one_week_at_once_make_one_review(s, monkeypatch):
    """Each thread has a session of its own, as two windows have."""
    said, keep = [], finishing.FinishWeek.keep
    begun = threading.Barrier(2, timeout=30)

    def slow(self, *given):
        threading.Event().wait(0.3)  # the other one waits at the lock meanwhile
        return keep(self, *given)

    monkeypatch.setattr(finishing.FinishWeek, "keep", slow)

    def window() -> None:
        with inline_session(modules=MODULES) as own:
            begun.wait()
            said.append(own.dispatch("day.week_finish"))

    both = [threading.Thread(target=window) for _ in range(2)]
    for one in both:
        one.start()
    for one in both:
        one.join(60)
    assert sorted(one.status for one in said) == [Status.FAILED, Status.SUCCESS]
    (lost,) = [one for one in said if not one.ok]
    assert lost.errors[0].code == "WEEK_FINISHED"
    assert documents() == ["Weekly review 2026-W52"] and len(weeks()) == 1


def test_a_call_that_waits_too_long_says_so(s, monkeypatch):
    monkeypatch.setattr(finishing, "WAIT_S", 0.0)
    held = LockFolder.of(resolve_tenant(toft_home(), "t"), "day", "weeks").take_gate()
    assert held is not None
    try:
        refused(s.dispatch("day.week_finish"), "WEEK_BUSY")
    finally:
        unlock(held)
    finish(s)


def test_a_lock_that_cant_be_taken_is_said(s, monkeypatch):
    def denied(self):
        raise PermissionError(13, "Permission denied", "C:/somewhere/of/theirs")

    monkeypatch.setattr(LockFolder, "take_gate", denied)
    error = refused(s.dispatch("day.week_finish"), "WEEK_LOCK_FAILED")
    assert "PermissionError" in error.message and "somewhere" not in error.message
    assert finished(s) is None


def refuses(monkeypatch, method: str) -> None:
    """The next call of this method of the catalog's fails."""

    def fails():
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is busy", "Try again.")

    _once(monkeypatch, method, fails)


def _once(monkeypatch, method: str, does) -> None:
    real = getattr(finishing.DayCatalog, method)

    def once(self, *given):
        monkeypatch.setattr(finishing.DayCatalog, method, real)
        does()

    monkeypatch.setattr(finishing.DayCatalog, method, once)


@pytest.fixture(params=["killed", "Ctrl+C"])
def ends(request, monkeypatch):
    """`ends("finish_week", call)`: `call()` ends at that method of the catalog's. Its run is over,
    and history has it as cancelled, or as running in a process that is gone."""

    def ended(method: str, call) -> None:
        def stop():
            raise KeyboardInterrupt

        _once(monkeypatch, method, stop)
        with pytest.raises(KeyboardInterrupt):
            call()
        if request.param == "killed":
            goes_on(0)  # the process that nobody has

    return ended


def goes_on(pid: int) -> None:
    """Have history say that the runs which were cancelled go on, in that process."""
    rows(
        "runs",
        "UPDATE runs SET status = 'running', finished_at = NULL, result_json = NULL, pid = ?, "
        "process_started = NULL WHERE status = 'cancelled'",
        pid,
    )


def cut_short(s, ends, **params) -> str:
    """The document that a finish of this week left, which ended before the week had its row."""
    before = {one["id"] for one in found(s)}
    ends("finish_week", lambda: s.dispatch("day.week_finish", **params))
    (left,) = [one for one in found(s) if one["id"] not in before]
    return left["id"]


def found(s, status: str = "active"):
    return ok(s.dispatch("artifacts.find", type="document", status=status))["artifacts"]


def written(s) -> list[str]:
    return [one["title"] for one in ok(s.dispatch("day.week"))["written"]["documents"]]


TITLE = "Weekly review 2026-W52"


def test_what_a_finish_left_that_was_cut_short_makes_way_and_that_is_told(s, clock, ends):
    type_(s, "first")
    left = cut_short(s, ends)
    assert finished(s) is None and typed(s)["texts"] == {"notes": "first"}
    clock.later(minutes=5)
    type_(s, "first and second")
    result = s.dispatch("day.week_finish")
    (warning,) = result.warnings
    assert result.ok and warning.code == "REVIEW_PUT_AWAY" and TITLE in warning.message
    assert f"toft docs restore {left}" in warning.hint
    assert documents() == [TITLE] == [result.report["title"]]
    assert "first and second" in show(s, result.report["id"])["text"]
    ok(s.dispatch("day.undo", run_id=result.report["undo"]))
    assert documents() == []


def test_a_finish_that_is_cut_short_again_and_again_leaves_one_document(s, clock, ends):
    for _ in range(3):
        cut_short(s, ends, notes="one")
        clock.later(minutes=1)
        assert documents() == [TITLE]
    result = s.dispatch("day.week_finish", notes="one and two")
    assert result.ok and "one and two" in show(s, result.report["id"])["text"]
    assert documents() == [TITLE]


def test_what_a_cut_finish_left_stays_with_notes_that_the_review_has_not(s, ends):
    left = cut_short(s, ends, notes="given on the command line")
    result = s.dispatch("day.week_finish")
    (warning,) = result.warnings
    assert result.ok and warning.code == "REVIEW_STAYS" and left in warning.hint
    assert result.report["title"] == f"{TITLE} (2)" and documents() == [TITLE, f"{TITLE} (2)"]
    assert "given on the command line" in show(s, left)["text"]
    assert written(s) == []  # it is no work of the week, though it stays


@pytest.mark.parametrize("how", ["wrote", "typed", "described", "deleted and restored"])
def test_what_a_cut_finish_left_is_the_owners_once_they_did_something_with_it(s, clock, ends, how):
    left = cut_short(s, ends)
    clock.later(minutes=1)
    if how == "wrote":
        ok(s.dispatch("docs.save", doc=left, text="mine\n"))
    elif how == "typed":
        ok(s.dispatch("docs.draft", id=left, text="mine\n", base=1))
    elif how == "described":
        ok(s.dispatch("artifacts.tag", id=left, tags=["mine"]))
    else:
        ok(s.dispatch("docs.delete", doc=left))
        ok(s.dispatch("docs.restore", doc=left))
    assert finish(s)["title"] == f"{TITLE} (2)" and documents() == [TITLE, f"{TITLE} (2)"]


def test_a_review_that_the_owner_brought_back_is_theirs(s):
    """It has the title, the text and the one version that a finish gives, and its notes may be
    nowhere else."""
    first = finish(s, notes="saved")
    type_(s, "typed since")
    assert undo(s, first["undo"]).ok
    ok(s.dispatch("docs.restore", doc=first["id"]))
    again = finish(s)
    assert again["title"] == f"{TITLE} (2)" and documents() == [TITLE, f"{TITLE} (2)"]
    assert "saved" in show(s, first["id"])["text"]


@pytest.mark.parametrize("lost", ["day", "runs"])
def test_a_review_stays_when_what_knows_of_it_is_lost(s, ends, lost):
    """Without the row nobody knows that the week was finished, and without history nobody knows
    that a finish was cut short: in doubt it is the owner's."""
    if lost == "day":
        finish(s)
        gone("day")
    else:
        cut_short(s, ends)
        rows("runs", "DELETE FROM runs")
    assert finish(s)["title"] == f"{TITLE} (2)" and documents() == [TITLE, f"{TITLE} (2)"]


def test_the_document_of_a_finish_that_may_still_go_on_is_left_alone(s, ends):
    cut_short(s, ends)
    rows("runs", "UPDATE runs SET status = 'cancelled' WHERE status = 'running'")
    goes_on(os.getpid())
    assert finish(s)["title"] == f"{TITLE} (2)" and documents() == [TITLE, f"{TITLE} (2)"]
    assert written(s) == []


def test_a_review_that_was_promoted_is_no_rest_in_personal(s, personal):
    id_ = finish(s)["id"]
    result = s.dispatch("tenant.promote", items=[id_], confirm=True)
    assert result.ok, result.errors
    assert ok(personal.dispatch("day.week_finish"))["title"] == f"{TITLE} (2)"
    assert documents("personal") == [TITLE, f"{TITLE} (2)"]


def test_a_finish_that_is_refused_its_row_has_made_no_document(s, monkeypatch):
    type_(s, "mine")
    refuses(monkeypatch, "finish_week")
    refused(s.dispatch("day.week_finish"), "CATALOG_BUSY")
    assert finished(s) is None and documents() == [] and written(s) == []
    assert typed(s)["texts"] == {"notes": "mine"}
    report = finish(s)
    assert report["title"] == TITLE and report["written"] == 0
    assert TITLE not in show(s, report["id"])["text"]


def test_a_finish_that_is_refused_its_row_brings_back_what_made_way(s, monkeypatch, ends):
    left = cut_short(s, ends)
    refuses(monkeypatch, "finish_week")
    refused(s.dispatch("day.week_finish"), "CATALOG_BUSY")
    assert [one["id"] for one in found(s)] == [left]
    assert s.dispatch("day.week_finish").ok and documents() == [TITLE]


def test_what_a_cut_finish_left_is_nothing_that_was_written(s, clock, ends):
    """Also not in the review of the week in which it was made, of an earlier one."""
    ok(s.dispatch("docs.new", title="Note", text="x\n"))
    ends("finish_week", lambda: s.dispatch("day.week_finish", week="last"))
    assert documents() == ["Note", "Weekly review 2026-W51"] and written(s) == ["Note"]
    report = finish(s)
    assert report["written"] == 1 and "Weekly review 2026-W51" not in show(s, report["id"])["text"]
    assert "Weekly review 2026-W51" in documents()  # that week's finish takes it away


@pytest.mark.parametrize("notes", ["", "mine"])
def test_a_finish_that_stopped_as_it_made_the_document_is_made_good(s, monkeypatch, notes):
    """Its artifact is there, with no text: `docs.new` takes that over."""

    def stop(*given):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        patched.setattr("toft_docs.making.add_text", stop)
        s.dispatch("day.week_finish", notes="before")
    assert documents() == [TITLE]
    report = finish(s, notes=notes)
    assert report["title"] == TITLE and documents() == [TITLE]
    assert notes in show(s, report["id"])["text"]


def test_a_review_whose_delete_stopped_halfway_is_in_nobodys_way(s, monkeypatch):
    report = finish(s)

    def stop(*given, **more):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        patched.setattr("toft_docs.trash.put_away", stop)
        undo(s, report["undo"])
    assert undo(s, report["undo"]).ok and documents() == [TITLE]  # of one that is in the trash
    assert finish(s)["title"] == TITLE and documents() == [TITLE]


# -- taking it back --------------------------------------------------------------------------------


def undo(s, run_id: str):
    return s.dispatch("day.undo", run_id=run_id)


def undoable(s):
    return ok(s.dispatch("day.undoable"))["changes"]


def test_an_undo_opens_the_week_and_the_notes_are_typed_again(s, clock):
    report = finish(s, notes="A good week.\n\n## Done\n\nmy own heading")
    (one,) = undoable(s)
    assert (one["operation"], one["artifact"]) == ("day.week_finish", report["id"])
    clock.later(minutes=30)
    said = ok(undo(s, report["undo"]))
    assert said == {
        "undone": "day.week_finish", "run_id": report["undo"], "week": THIS, "id": report["id"],
    }  # fmt: skip
    assert finished(s) is None and weeks() == [] and undoable(s) == []
    assert show(s, report["id"])["status"] == "trashed"
    assert typed(s)["texts"] == {"notes": "A good week.\n\n## Done\n\nmy own heading"}
    refused(undo(s, report["undo"]), "CHANGE_NOT_FOUND")
    assert finish(s)["title"] == report["title"]


def test_notes_that_were_typed_since_stay_the_draft(s):
    report = finish(s, notes="saved")
    type_(s, "typed since")
    result = undo(s, report["undo"])
    (warning,) = result.warnings
    assert result.ok and warning.code == "NOTES_NOT_TYPED" and report["id"] in warning.hint
    assert "others are typed" in warning.message
    assert typed(s)["texts"] == {"notes": "typed since"}
    assert "saved" in show(s, report["id"])["text"]


def test_notes_with_a_password_are_told_not_to_be_typed_again(s):
    report = finish(s, notes="Ask Bo.\npassword: hunter2-Zx81-qqLm")
    result = undo(s, report["undo"])
    assert result.ok and [one.code for one in result.warnings] == ["NOTES_NOT_TYPED"]
    assert "password" in result.warnings[0].message
    assert typed(s)["texts"] == {"notes": "Ask Bo."}
    assert "hunter2" in show(s, report["id"])["text"]


@pytest.mark.parametrize("how", ["saved", "typed"])
def test_an_undo_takes_back_neither_once_somebody_wrote_in_the_document(s, clock, how):
    report = finish(s)
    clock.later(minutes=1)
    if how == "saved":
        ok(s.dispatch("docs.save", doc=report["id"], text="mine\n"))
    else:
        ok(s.dispatch("docs.draft", id=report["id"], text="mine\n", base=1))
    error = refused(undo(s, report["undo"]), "CHANGED_SINCE")
    assert f"toft docs delete {report['id']}" in error.hint
    assert finished(s)["state"] == "there" and show(s, report["id"])["text"] == "mine\n"
    ok(s.dispatch("docs.delete", doc=report["id"]))
    ok(undo(s, report["undo"]))
    assert finished(s) is None


def test_an_undo_works_when_the_document_is_away_already(s, clock):
    report = finish(s, notes="kept")
    ok(s.dispatch("docs.delete", doc=report["id"]))
    ok(undo(s, report["undo"]))
    assert finished(s) is None and typed(s)["texts"] == {"notes": "kept"}
    again = finish(s)
    rows("docs", "PRAGMA foreign_keys = OFF")
    rows("docs", "DELETE FROM documents WHERE id = ?", again["id"])  # its trash was emptied
    ok(undo(s, again["undo"]))
    assert finished(s) is None


@pytest.mark.parametrize("fails", ["the row", "the document"])
def test_an_undo_that_fails_has_undone_nothing(s, monkeypatch, fails):
    report = finish(s, notes="mine")
    if fails == "the row":
        refuses(monkeypatch, "open_week")
        refused(undo(s, report["undo"]), "CATALOG_BUSY")
    else:  # the delete stops halfway: the document says it is in the trash, its artifact does not

        def busy(*given, **more):
            raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is busy", "Try again.")

        with monkeypatch.context() as patched:
            patched.setattr("toft_docs.trash.put_away", busy)
            refused(undo(s, report["undo"]), "CATALOG_BUSY")
    assert finished(s)["state"] == "there" and documents() == [report["title"]]
    assert "mine" in show(s, report["id"])["text"] and typed(s)["texts"] is None
    ok(undo(s, report["undo"]))
    assert finished(s) is None and documents() == [] and typed(s)["texts"] == {"notes": "mine"}


def test_an_undo_that_fails_leaves_what_was_typed_since(s, monkeypatch):
    report = finish(s, notes="mine")
    type_(s, "typed since")
    refuses(monkeypatch, "open_week")
    refused(undo(s, report["undo"]), "CATALOG_BUSY")
    assert typed(s)["texts"] == {"notes": "typed since"}


def test_an_undo_that_fails_and_cant_bring_the_document_back_says_where_it_is(s, monkeypatch):
    report = finish(s, notes="mine")
    refuses(monkeypatch, "open_week")
    with monkeypatch.context() as patched:
        patched.setattr("toft_docs.trash.Restore.change", _broken)
        error = refused(undo(s, report["undo"]), "CATALOG_BUSY")
    assert "still finished" in error.message and "in the trash" in error.message
    assert f"toft docs restore {report['id']}" in error.hint
    assert finished(s)["state"] == "trash"


def _broken(self, request):
    raise HandlerError(ErrorCategory.RESOURCE, "BROKEN", "it can't be brought back", "Mend it.")


@pytest.mark.parametrize("point", ["before", "after"])
def test_an_undo_that_is_killed_as_the_week_opens_loses_no_notes(s, monkeypatch, point):
    report = finish(s, notes="mine")
    opens = finishing.DayCatalog.open_week

    def stop(self, monday):
        if point == "after":
            opens(self, monday)
            self._con.execute("COMMIT")
        raise KeyboardInterrupt

    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        patched.setattr(finishing.DayCatalog, "open_week", stop)
        undo(s, report["undo"])
    assert typed(s)["texts"] == {"notes": "mine"}
    if point == "before":
        ok(undo(s, report["undo"]))
    assert finished(s) is None and typed(s)["texts"] == {"notes": "mine"}


@pytest.mark.parametrize("handler", [TypedTexts, Draft])
def test_notes_that_cant_be_typed_are_told_and_the_undo_is_done(s, monkeypatch, handler):
    report = finish(s, notes="mine")
    with monkeypatch.context() as patched:
        patched.setattr(handler, "run", _broken_run)
        result = undo(s, report["undo"])
    (warning,) = result.warnings
    assert result.ok and warning.code == "NOTES_NOT_TYPED" and "it is busy" in warning.message
    assert f"toft docs show {report['id']}" in warning.hint
    assert finished(s) is None and "mine" in show(s, report["id"])["text"]


def _broken_run(self, levels, params, request):
    raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is busy", "Try again.")


def test_an_undo_that_waited_for_the_same_one_finds_nothing_left_to_do(s, monkeypatch):
    report, back = finish(s, notes="mine"), finishing.take_back

    def late(*given):
        monkeypatch.setattr(finishing, "take_back", back)
        ok(undo(s, report["undo"]))  # another window's
        return back(*given)

    monkeypatch.setattr(finishing, "take_back", late)
    refused(undo(s, report["undo"]), "CHANGE_NOT_FOUND")
    assert finished(s) is None and typed(s)["texts"] == {"notes": "mine"}


def test_an_undo_is_there_for_an_hour(s, clock):
    report = finish(s)
    clock.later(minutes=61)
    assert undoable(s) == []
    refused(undo(s, report["undo"]), "CHANGE_NOT_FOUND")
    assert finished(s)["id"] == report["id"]


# -- the document ----------------------------------------------------------------------------------


def test_the_document_says_what_the_week_held(s, clock):
    at(clock, "2026-12-15T10:00")
    ok(s.dispatch("docs.new", title="Runbook [draft]", text="x\n", kind="runbook"))
    save_log(s, "## Plan\n\n- [ ] Read\n")
    whole = new(s, "Load the *orders*")
    done, dropped = new(s, "1. Get the grant", parent=whole), new(s, "# Not after all")
    ok(s.dispatch("work.set_status", status="done", tasks=[done]))
    ok(s.dispatch("work.set_status", status="dropped", tasks=[dropped]))
    ran(s, clock)
    at(clock, "2026-12-21T09:00")
    ok(s.dispatch("work.set_due", due="wed", tasks=[whole]))
    new(s, "Next year", due="2027-06-01")
    text = show(s, finish(s, "last", notes="Mine.")["id"])["text"]
    assert (
        text
        == """\
The weekly review of Mon 14 Dec 2026 to Sun 20 Dec 2026, finished on Mon 21 Dec 2026.

## Notes


Mine.


## Done

- 1\\. Get the grant, of Load the \\*orders\\*

## Dropped

- \\# Not after all

## Planned

- Load the \\*orders\\*: Wed 23 Dec

With a later day: 1.

## Written

- Runbook \\[draft\\] (runbook, new)

The daily logs of Tue 15 Dec.

## Failed

- docs.archive
"""
    )


def test_an_empty_week_says_so_in_each_part(s):
    text = show(s, finish(s)["id"])["text"]
    for said in ("No task was marked done.", "No task has a day soon.", "No run failed.",
                 "No document was made or changed.", "No task was dropped."):  # fmt: skip
        assert said in text
    assert "## Notes\n\n## Done" in text


def test_it_is_of_the_kind_review_and_starts_from_the_levels_own_template(s, clock):
    first = finish(s, "last")
    assert show(s, first["id"])["kind"] == "review"
    own = "# {{title}}, {{date}}\n\n## Done\n\n## Thanks\n"
    s.dispatch("docs.template_save", template="review", text=own)
    report = ok(s.dispatch("day.week_finish", notes="Ask {{title}}\n\n\n\nBo"))
    text = show(s, report["id"])["text"]
    assert text.startswith(f"# Weekly review {THIS}, Mon 21 Dec 2026\n\nThe weekly review of")
    assert "No task was marked done.\n\n## Thanks\n\n## Notes" in text and "Failed" not in text
    ok(s.dispatch("docs.template_reset", template="review"))
    undo(s, report["undo"])
    assert typed(s)["texts"] == {"notes": "Ask {{title}}\n\n\n\nBo"}


# -- in a terminal ---------------------------------------------------------------------------------


def test_the_cli_finishes_a_week_and_takes_it_back(cli):
    assert cli("work", "create", "Call Anna")[0] == 0
    code, out, err = cli("day", "week-finish")
    assert code != 0 and "1 open entry is neither planned nor dropped" in err
    plan = "toft --tenant acme work set-due mon TASK, or a time block of the schedule about it"
    assert f"hint: Plan a task ({plan})" in err
    assert cli("work", "set-due", "mon", "Call Anna")[0] == 0
    code, out, err = cli("--json", "day", "week-finish", "--notes", "Mine.")
    assert code == 0, err
    result = json.loads(out)
    assert (result["operation"], result["status"]) == ("day.week_finish", "success")
    report = result["report"]
    assert report["week"] == THIS and report["planned"] == 1
    code, out, err = cli("day", "week")
    assert code == 0 and "Weekly review 2026-W52" in out and "{" not in out, out
    assert cli("day", "week-finish", "last")[0] == 0
    assert "Look at it: toft --tenant acme day week 2026-W51" in cli("day", "week")[1]
    assert "{" not in cli("day", "week")[1]
    assert cli("day", "undo", report["undo"])[0] == 0
    assert json.loads(cli("--json", "day", "week")[1])["report"]["finished"] is None


def test_notes_come_from_a_pipe_too(cli, monkeypatch):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("From a pipe.\n"))
    code, out, err = cli("--json", "day", "week-finish", "--notes", "-")
    assert code == 0, err
    id_ = json.loads(out)["report"]["id"]
    assert "From a pipe." in cli("docs", "show", id_)[1]


def test_a_week_that_holds_nothing_is_no_raw_dict_either(cli):
    for argv in (("day", "week"), ("day", "week", "--parts", "open")):
        code, out, err = cli(*argv)
        assert code == 0 and "{" not in out, out
    assert "No task has a day until then" in out and "unlisted" not in out


def test_the_commands_of_the_hint_let_it_finish(cli):
    """As it says them: to plan, to drop, to file, and which are left."""
    for title in ("Plan me", "Drop me"):
        assert cli("work", "create", title)[0] == 0
    assert cli("capture", "File me")[0] == 0
    hint = cli("day", "week-finish")[2]
    for said, thing in (
        ("toft work set-due mon TASK", "Plan me"), ("toft work set-status dropped TASK", "Drop me"),
        ("toft inbox sort CAPTURE", "File me"), ("toft day week --parts open", ""),
    ):  # fmt: skip
        assert said.replace("toft ", "toft --tenant acme ") in hint
        argv = [thing if word in ("TASK", "CAPTURE") else word for word in said.split()[1:]]
        code, _, err = cli(*argv)
        assert code == 0, (argv, err)
    assert cli("day", "week-finish")[0] == 0
