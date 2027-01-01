"""work.list, work.counts and work.names."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

import pytest

import toft_work
from toft.testing import inline_session
from toft_work.catalog import WorkCatalog

from .conftest import (
    MAKER,
    catalog_file,
    done,
    listed,
    many_more,
    new,
    ok,
    refused,
    rows,
    runs,
    show,
    titles,
)


@pytest.fixture
def week(s):
    """Tasks of each kind of date: Monday 21 December is today."""
    for title, due in (
        ("late", "18 Dec"), ("today", "today"), ("sunday", "27 Dec"), ("monday", "28 Dec"),
        ("someday", None),
    ):  # fmt: skip
        new(s, title, **({"due": due} if due else {}))
    return s


def test_a_list_has_what_is_left_to_do_the_soonest_first(week):
    done(week, "sunday")
    ok(week.dispatch("work.set_status", status="dropped", tasks=["monday"]))
    assert titles(week) == ["late", "today", "someday"]
    assert titles(week, status="all")[:3] == ["late", "today", "someday"]
    assert titles(week, status="done") == ["sunday"]


@pytest.mark.parametrize("typed", ["doi soat", "HANG doi", "đơn đối"])
def test_a_title_is_found_by_its_words_without_their_marks(s, typed):
    new(s, "Đối soát đơn hàng")
    new(s, "Đối chiếu kho")
    assert titles(s, title=typed) == ["Đối soát đơn hàng"]


def test_of_one_day_the_most_pressing_comes_first(s):
    for title, priority in (("c", "low"), ("b", "normal"), ("a", "high")):
        new(s, title, due="today", priority=priority)
    assert titles(s) == ["a", "b", "c"]
    assert titles(s, priority="low") == ["c"]


@pytest.mark.parametrize(
    ("due", "found"),
    [
        ("overdue", ["late"]),
        ("late", ["late"]),
        ("today", ["today"]),
        ("week", ["today", "sunday"]),
        ("none", ["someday"]),
        ("28 Dec", ["monday"]),
        ("2026-12-21..2026-12-27", ["today", "sunday"]),
        ("..21 Dec", ["late", "today"]),
        ("tomorrow..", ["sunday", "monday"]),
    ],
)
def test_a_list_by_due_date(week, due, found):
    assert titles(week, due=due) == found


def test_a_list_of_these_by_their_ids(s, personal):
    """What another module asks that knows of tasks by their links: their state, whatever it is."""

    def those(ids: list[str], **more: Any) -> list[dict[str, Any]]:
        with inline_session(modules=(toft_work.MODULE, MAKER)) as maker:
            args = {"ids": ids, **more}
            return ok(maker.dispatch("maker.call", op="work.list", args=args))["tasks"]

    a, b, _ = (new(s, title) for title in "abc")
    under = new(s, "under a", parent=a)
    mine = f"personal:{new(personal, 'mine')}"
    done(s, b)
    every = those([a, b, under, mine, "NONE"], status="all")
    assert sorted(one["title"] for one in every) == ["a", "b", "personal:mine", "under a"]
    assert [one["title"] for one in those([a, b])] == ["a"]
    assert those([]) == [] == those(["NONE"])
    assert those([mine])[0]["read_only"] is True


@pytest.mark.parametrize("due", ["someday", "..", "2026-12-27..2026-12-21", "a..b"])
def test_what_is_no_day_or_range_is_refused(week, due):
    assert "`due`" in refused(week.dispatch("work.list", due=due), "INVALID_PARAMS").message


def test_a_task_is_late_from_the_day_after_it_was_due_at_the_owner_s_clock(s, clock):
    new(s, "x", due="today")
    clock.set(2026, 12, 21, 23, 59)
    assert [one["late"] for one in listed(s)] == [False]
    clock.set(2026, 12, 22, 0, 1)  # still the 21st in UTC
    assert [one["late"] for one in listed(s)] == [True]
    done(s, "x")
    assert [one["late"] for one in listed(s, status="done")] == [False]


def of_each_status(s) -> None:
    """A task of each status whose day has passed, and those that wait for today, for another day
    and for none; `week` has one that is late, and one of today."""
    for status in ("in_progress", "waiting", "done", "dropped"):
        ok(s.dispatch("work.set_status", status=status, tasks=[new(s, status, due="18 Dec")]))
    for title, due in {"waits now": "today", "waits on": "tomorrow", "waits long": None}.items():
        ok(s.dispatch("work.set_status", status="waiting", tasks=[new(s, title, due=due)]))
    new(s, "part", parent=new(s, "whole"), due="18 Dec")


def test_who_waits_is_to_chase_from_its_day_on_and_never_late(s, week):
    of_each_status(s)
    found = listed(s, status="all", subtasks=True)
    assert {one["title"] for one in found if one["late"]} == {"late", "in_progress", "part"}
    assert {one["title"] for one in found if one["to_chase"]} == {"waiting", "waits now"}
    for one in found:
        shown = show(s, one["id"])
        assert (shown["late"], shown["to_chase"]) == (one["late"], one["to_chase"])


def test_what_is_late_is_listed_as_it_is_counted(s, week):
    """`overdue` has all whose day has passed, also those that wait for somebody."""
    of_each_status(s)
    late, counts = titles(s, due="late"), ok(s.dispatch("work.counts"))
    assert sorted(late) == ["in_progress", "late", "part"] == sorted(titles(s, due="LATE "))
    assert sorted(titles(s, due="late", status="all")) == sorted(late)
    assert titles(s, due="late", status="in_progress") == ["in_progress"]
    for status in ("waiting", "done"):
        assert titles(s, due="late", status=status) == []
    assert sorted(titles(s, due="overdue")) == ["in_progress", "late", "part", "waiting"]
    chased = titles(s, due="..today", status="waiting")
    assert (counts["late"], counts["to_chase"]) == (len(late), len(chased)) == (3, 2)
    assert counts["late"] + counts["to_chase"] + counts["today"] == len(titles(s, due="..today"))


def test_a_list_says_how_many_there_are_past_its_limit(s):
    for n in range(5):
        new(s, f"Task {n}")
    report = ok(s.dispatch("work.list", limit=2))
    assert (len(report["tasks"]), report["total"]) == (2, 5)
    refused(s.dispatch("work.list", limit=0), "INVALID_PARAMS")


def after_a_look(monkeypatch, do) -> None:
    """`do()` right after the first read of the tasks' rows, as another window does it."""
    query, did = WorkCatalog.query, []

    def reads(self, sql, *args, **given):
        found = query(self, sql, *args, **given)
        if "FROM tasks t" in sql and not did:
            did.append(True)
            do()
        return found

    monkeypatch.setattr(WorkCatalog, "query", reads)


def test_the_tasks_and_their_number_are_of_one_moment(s, monkeypatch):
    new(s, "Undecided")
    new(s, "Planned", due="24 Dec")
    after_a_look(monkeypatch, lambda: done(s, "Planned"))
    report = ok(s.dispatch("work.list"))
    assert (len(report["tasks"]), report["total"], report["lost"]) == (2, 2, 0)


def test_a_list_of_closed_ones_can_stop_at_an_age(s, clock):
    for day in ("2026-12-01", "2026-12-20"):
        clock.on(day)
        done(s, new(s, day))
    new(s, "left")
    clock.on("2026-12-21")
    report = ok(s.dispatch("work.list", status="all", closed="7d"))
    assert [one["title"] for one in report["tasks"]] == ["left", "2026-12-20"]
    assert report["total"] == 2 and ok(s.dispatch("work.counts"))["done"] == 2


def test_a_list_can_be_of_what_was_closed_on_some_days_by_this_computers_clock(s, clock):
    for at in ("2026-12-13T23:59", "2026-12-14T00:00", "2026-12-20T23:59", "2026-12-21T00:00"):
        clock.at = datetime.fromisoformat(at).astimezone()
        done(s, new(s, at))
    clock.on("2026-12-22")
    new(s, "left")

    def closed(days: str) -> list[str]:
        return titles(s, status="done", closed=days)

    week = ["2026-12-20T23:59", "2026-12-14T00:00"]
    assert closed("2026-12-14..2026-12-20") == week
    assert closed("14 Dec .. 27 Dec") == ["2026-12-21T00:00", *week]  # it may end after today
    assert closed("..2026-12-13") == ["2026-12-13T23:59"]
    assert closed("2026-12-21..") == closed("2026-12-21") == ["2026-12-21T00:00"]
    report = ok(s.dispatch("work.list", status="all", closed="2026-12-14..2026-12-20", limit=1))
    assert report["total"] == 3  # as with an age, what is left to do stays


@pytest.mark.parametrize("days", ["..", "2026-12-20..2026-12-14", "soon", "fri", "1 Jan 2027.."])
def test_days_on_which_nothing_can_have_been_closed_are_refused(s, days):
    error = refused(s.dispatch("work.list", closed=days), "INVALID_PARAMS")
    assert "`closed`" in error.message and days not in error.message
    assert "2026-12-14" in error.hint or "2026-12-01" in error.hint


def test_subtasks_are_listed_with_their_task_and_alone_when_asked_for(s):
    parent = new(s, "Build it")
    new(s, "a part", parent=parent, due="today")
    done(s, new(s, "another", parent=parent))
    (line,) = listed(s)
    assert (line["title"], line["subtasks"], line["subtasks_done"]) == ("Build it", 2, 1)
    for asked in ({"due": "today"}, {"title": "PART"}, {"subtasks": True, "limit": 1}):
        assert "a part" in titles(s, **asked), asked
    (part,) = listed(s, due="today")
    assert (part["part_of"], part["parent_id"]) == ("Build it", parent)
    assert titles(s, parent=parent) == ["a part"]
    assert len(titles(s, parent="build it", status="all")) == 2


def test_an_archived_task_is_in_no_list_and_no_count(s):
    id_ = new(s, "x", due="today")
    ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    report = ok(s.dispatch("work.list", status="all"))
    assert (report["tasks"], report["total"]) == ([], 0)
    assert ok(s.dispatch("work.counts"))["open"] == 0
    assert show(s, id_)["archived"] is True
    ok(s.dispatch("artifacts.set_status", id=id_, status="active"))
    assert titles(s) == ["x"]


def test_an_archived_subtask_is_no_part_of_its_task_any_more(s):
    parent = new(s, "Compare the engines")
    new(s, "Run them", parent=parent)
    away = new(s, "Draw a chart", parent=parent)
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))
    assert [sub["title"] for sub in show(s, parent)["subtasks"]] == ["Run them"]
    (line,) = listed(s)
    assert line["subtasks"] == 1


def test_a_subtask_of_an_archived_task_is_put_away_with_it(s):
    parent = new(s, "x")
    new(s, "part", parent=parent, due="today")
    ok(s.dispatch("artifacts.set_status", id=parent, status="archived"))
    assert titles(s, due="today") == []
    assert ok(s.dispatch("work.names"))["tasks"] == []


def test_counts_are_of_whole_tasks_but_for_a_day_of_a_subtasks_own(s):
    parent = new(s, "a", due="18 Dec")
    new(s, "b", parent=parent, due="today")
    new(s, "c", due="today")
    done(s, new(s, "d"))
    ok(s.dispatch("work.set_status", status="waiting", tasks=["c"]))
    assert ok(s.dispatch("work.counts")) == {
        "open": 1, "in_progress": 0, "waiting": 1, "done": 1, "dropped": 0,
        "late": 1, "today": 1, "to_chase": 1,
    }  # fmt: skip
    ok(s.dispatch("artifacts.set_status", id=parent, status="archived"))
    assert [ok(s.dispatch("work.counts"))[one] for one in ("late", "today")] == [0, 0]


def test_a_list_in_a_level_with_no_tasks_makes_no_catalog(s):
    from .conftest import catalog_file

    assert listed(s) == [] and ok(s.dispatch("work.counts"))["open"] == 0
    assert not catalog_file().exists()


def test_reading_tasks_records_no_run(s):
    id_ = new(s, "x", due="today")
    before = runs()
    for operation, params in (
        ("work.list", {"title": "x", "due": "today"}), ("work.show", {"task": "x"}),
        ("work.show", {"task": id_}), ("work.counts", {}), ("work.names", {}),
    ):  # fmt: skip
        ok(s.dispatch(operation, **params))
    assert runs() == before


def test_the_names_to_complete_are_the_unfinished_titles_once_each(s):
    for title in ("Test it", "Test it", "Write it", "Old"):
        new(s, title)
    done(s, "Old")
    names = ok(s.dispatch("work.names"))["tasks"]
    assert [one["name"] for one in names] == ["Test it", "Write it"]
    assert [n["name"] for n in ok(s.dispatch("work.names", typed="wr"))["tasks"]] == ["Write it"]
    new(s, "Tổng kết đợt viết")
    for typed in ("tong", "viet dot"):  # a form's field: with or without marks, in any order
        (one,) = ok(s.dispatch("work.names", typed=typed))["tasks"]
        assert one["name"] == "Tổng kết đợt viết"
    said = ok(s.dispatch("work.names", typed="t"))["tasks"]  # those that start so come first
    assert [one["name"] for one in said] == ["Test it", "Tổng kết đợt viết", "Write it"]


def test_a_task_whose_artifact_is_lost_breaks_no_list(s):
    lost = new(s, "x")
    new(s, "y")
    rows("DELETE FROM artifacts WHERE id = ?", lost, module="artifacts")
    result = s.dispatch("work.list")
    assert [one["title"] for one in ok(result)["tasks"]] == ["y"]
    assert (result.report["total"], result.report["lost"]) == (2, 1)
    assert [w.code for w in result.warnings] == ["TASK_UNREGISTERED"]
    refused(s.dispatch("work.show", task=lost), "TASK_UNREGISTERED")


def test_a_task_that_has_only_its_title_is_counted_though_no_list_has_it(s):
    """What made it stopped halfway, or its row was lost: `work.doctor` makes it an open task."""
    assert ok(s.dispatch("work.unfinished"))["tasks"] == 0
    half, archived = new(s, "Half made"), new(s, "Put away")
    new(s, "whole")
    rows("DELETE FROM tasks WHERE id IN (?, ?)", half, archived)
    ok(s.dispatch("artifacts.set_status", id=archived, status="archived"))
    assert titles(s) == ["whole"]
    assert ok(s.dispatch("work.unfinished"))["tasks"] == 1


def test_all_of_them_have_when_the_catalog_is_gone(s):
    for title in ("x", "y"):
        new(s, title)
    file = catalog_file()
    for one in file.parent.glob(f"{file.name}*"):
        one.unlink()
    assert ok(s.dispatch("work.unfinished"))["tasks"] == 2
    assert not file.exists()


def test_five_thousand_tasks_are_listed_in_a_moment(s):
    new(s, "x")
    many_more(5000, "iif(i % 2, 'open', 'done')")
    start = time.process_time()  # not by the clock: another program may have the processor
    report = ok(s.dispatch("work.list", status="all", limit=2000))
    took = time.process_time() - start
    assert (len(report["tasks"]), report["total"]) == (2000, 5001)
    assert took < 2, f"{took:.2f} s"  # a fifth of this on an idle machine


def test_a_mistyped_status_is_answered_with_the_closest(s):
    error = refused(s.dispatch("work.list", status="opn"), "INVALID_PARAMS")
    assert "Did you mean `open`?" in error.hint and "all" in error.hint
