"""`day.tick`: one press ticks a line of today's plan and marks the task that it is about done, both
or neither, and one undo takes both back. It never closes another task than the one that was
meant."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft_day.catalog import DayCatalog

from .conftest import damage, new, ok, refused, rows, runs, save_log, show


def plan(s) -> list[dict]:
    return show(s, "log", wide=True)["log"]["plan"]


def state(s, task: str) -> str:
    return ok(s.dispatch("work.show", task=task))["status"]


def planned(s, *lines: str) -> None:
    save_log(s, "# Today\n\n## Plan\n\n" + "\n".join(f"- [ ] {one}" for one in lines) + "\n")


@pytest.fixture
def one(s) -> str:
    """A task, with a line of today's plan that is about it, after one that is about nothing."""
    id_ = new(s, "Load the ledger", due="today")
    planned(s, "Call Anna", "First [[Load the ledger]]")
    return id_


def ticked(s) -> list[bool]:
    return [one["ticked"] for one in plan(s)]


def test_one_tick_does_both_and_one_undo_takes_both_back(s, one):
    line = plan(s)[1]
    assert line["closes"] == one
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    assert (done["task"], done["already"], done["undo"] is not None) == (one, False, True)
    assert (ticked(s), state(s, one)) == ([False, True], "done")
    assert plan(s)[1]["closes"] is None
    (kept,) = ok(s.dispatch("day.undoable"))["changes"]
    assert (kept["run_id"], kept["operation"]) == (done["undo"], "day.tick")
    undone = ok(s.dispatch("day.undo", run_id=done["undo"]))
    assert undone["undone"] == "day.tick"
    assert (ticked(s), state(s, one)) == ([False, False], "open")
    refused(s.dispatch("day.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")
    assert ok(s.dispatch("day.undoable"))["changes"] == []


def test_a_line_about_no_task_is_ticked_alone(s, one):
    line = plan(s)[0]
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=""))
    assert done["task"] is None and ticked(s) == [True, False] and state(s, one) == "open"
    ok(s.dispatch("day.undo", run_id=done["undo"]))
    assert ticked(s) == [False, False]


def test_a_line_that_was_made_a_task_closes_it(s):
    planned(s, "Ask the DBA", "Call Anna")
    log = show(s, "log")["log"]
    made = ok(s.dispatch("docs.make_task", doc=log["id"], line=log["plan"][0]["line"]))
    line = plan(s)[0]
    assert (line["closes"], plan(s)[1]["closes"]) == (made["task"], None)
    ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=made["task"]))
    assert state(s, made["task"]) == "done" and ticked(s) == [True, False]


def test_a_terminal_gives_the_number_alone(s, one):
    line = show(s, "log")["log"]["plan"][1]["line"]
    assert ok(s.dispatch("day.tick", line=line))["task"] == one


def test_the_key_that_a_terminal_lists_keeps_a_number_from_another_line(s, one):
    """Lines were written above it since it was listed: its number is another line's now."""
    listed = show(s, "log")["log"]["plan"]
    line = listed[1]
    assert (
        len(line["key"]) == 6
        and f"toft day tick {listed[0]['line']} {listed[0]['key']}"
        in (show(s, "log")["log"]["hint"])
    )
    other = new(s, "Renew the passwords")
    planned(s, "New", "First [[Renew the passwords]]", "Call Anna", "First [[Load the ledger]]")
    assert plan(s)[1]["line"] == line["line"]
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"]))
    assert done["task"] == one and ticked(s) == [False, False, False, True]
    assert (done["text"], done["title"]) == ("First Load the ledger", "Load the ledger")
    # a number alone is the line that has it now, and the answer says which that was
    done = ok(s.dispatch("day.tick", line=line["line"]))
    assert (done["text"], done["title"]) == ("First Renew the passwords", "Renew the passwords")
    assert state(s, other) == "done"
    planned(s, "Something else")
    refused(s.dispatch("day.tick", line=line["line"], key=line["key"]), "LINE_CHANGED")


@pytest.mark.parametrize("key", ["", "ab"])
def test_a_key_that_may_be_any_line_s_is_none(s, one, key):
    refused(s.dispatch("day.tick", line=plan(s)[1]["line"], key=key), "INVALID_PARAMS")
    assert ticked(s) == [False, False]


def test_a_line_that_was_changed_since_ticks_nothing_and_closes_nothing(s, one):
    line = plan(s)[1]
    other = new(s, "Another")
    planned(s, "Call Anna", "First [[Another]]")
    asked = {"line": line["line"], "key": line["key"], "closes": one}
    refused(s.dispatch("day.tick", **asked), "LINE_CHANGED")
    assert (ticked(s), state(s, one), state(s, other)) == ([False, False], "open", "open")


def test_a_line_that_moved_is_ticked_where_it_stands_now(s, one):
    line = plan(s)[1]
    planned(s, "New at the top", "Call Anna", "First [[Load the ledger]]")
    ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    assert (ticked(s), state(s, one)) == ([False, False, True], "done")


def test_of_two_lines_that_say_the_same_neither_is_taken_for_the_one_that_was_listed(s, one):
    line = plan(s)[1]
    same = "First [[Load the ledger]]"
    planned(s, "New at the top", "Call Anna", same, same)
    refused(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one), "LINE_CHANGED")
    assert not any(ticked(s)) and state(s, one) == "open"


@pytest.mark.parametrize("of", ["the page", "a terminal"])
def test_lines_of_one_list_are_ticked_by_the_keys_it_was_listed_with(s, one, of):
    """Two presses, the second before the plan is read again: a line, and the one it is under."""
    save_log(s, "## Plan\n\n- [ ] [[Load the ledger]]\n  - [ ] Call Anna\n  - [ ] Ask Bo\n")
    listed = plan(s) if of == "the page" else show(s, "log")["log"]["plan"]
    for nth in (1, 0, 2):
        line = listed[nth]
        closes = {"closes": line["closes"] or ""} if of == "the page" else {}
        done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], **closes))
        assert (done["line"], done["task"]) == (line["line"], None if nth else one)
    assert ticked(s) == [True] * 3 and state(s, one) == "done"


def test_an_undo_that_can_t_say_which_line_it_was_takes_back_nothing(s, one):
    planned(s, *["[[Load the ledger]]"] * 2)
    line = plan(s)[0]
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    save_log(s, "# Today\n\n## Plan\n\n- [x] [[Load the ledger]]\n")
    error = refused(s.dispatch("day.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert "says the same came or went since" in error.message
    assert ticked(s) == [True] and state(s, one) == "done"


def test_a_line_about_two_tasks_closes_neither(s, one):
    other = new(s, "Another")
    planned(s, "[[Load the ledger]] and [[Another]]")
    line = plan(s)[0]
    assert line["closes"] is None and len(line["tasks"]) == 2
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=""))
    assert done["task"] is None and ticked(s) == [True]
    assert state(s, one) == state(s, other) == "open"


@pytest.mark.parametrize("pad", [283, 284, 285, 286])
def test_a_second_task_behind_the_cut_is_no_less_there(s, one, pad):
    """300 characters show: the cut falls right between the two with 285."""
    other = new(s, "Another")
    planned(s, "[[Load the ledger]]" + "x" * pad + "[[Another]]")
    (line,) = plan(s)
    assert {task["id"] for task in line["tasks"]} == {one, other} and line["closes"] is None
    refused(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one), "TASK_CHANGED")
    assert ok(s.dispatch("day.tick", line=line["line"]))["task"] is None
    assert state(s, one) == state(s, other) == "open"


def test_a_second_task_that_can_t_be_read_is_no_less_there(s, one, personal):
    """Personal's catalog is damaged: only one of the two is known, and a tick would close it."""
    new(personal, "Dentist")
    planned(s, "[[Load the ledger]] and [[personal:Dentist]]")
    damage("work", "personal")
    (line,) = s.dispatch("day.show", parts=["log"], wide=True).report["log"]["plan"]
    assert (line["links"], [task["id"] for task in line["tasks"]]) == (2, [one])
    assert line["closes"] is None
    refused(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one), "TASK_CHANGED")
    (line,) = ok(s.dispatch("docs.daily_lines"))["plan"]
    assert not line["ticked"] and state(s, one) == "open"


def test_a_line_that_says_more_than_shows_closes_nothing(s, one):
    planned(s, "[[Load the ledger]] " + "and so on " * 40)
    assert plan(s)[0]["closes"] is None


def test_of_two_lines_about_one_task_only_the_one_that_was_pressed_is_ticked(s, one):
    planned(s, "First [[Load the ledger]]", "Then [[Load the ledger]]")
    line = plan(s)[1]
    ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    assert ticked(s) == [False, True]
    assert [one["closes"] for one in plan(s)] == [None, None]


def test_a_task_that_was_done_meanwhile_leaves_the_line_to_tick(s, one):
    line = plan(s)[1]
    ok(s.dispatch("work.set_status", status="done", tasks=[one]))
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    assert done["task"] is None and ticked(s) == [False, True]
    ok(s.dispatch("day.undo", run_id=done["undo"]))
    assert (ticked(s), state(s, one)) == ([False, False], "done")  # that was another change


def test_a_line_that_was_ticked_meanwhile_leaves_the_task_to_close(s, one):
    line = plan(s)[1]
    ok(s.dispatch("docs.daily_tick", line=line["line"], key=line["key"]))
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    assert (done["task"], done["already"], state(s, one)) == (one, False, "done")
    ok(s.dispatch("day.undo", run_id=done["undo"]))
    assert (ticked(s), state(s, one)) == ([False, True], "open")
    ok(s.dispatch("work.set_status", status="done", tasks=[one]))
    again = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    assert again["already"] is True and "undo" not in again


def test_what_it_closes_has_to_be_what_was_said(s, one):
    """A task that came back from the trash, say: the page said that the tick closes none."""
    line = plan(s)[1]
    asked = {"line": line["line"], "key": line["key"]}
    refused(s.dispatch("day.tick", **asked, closes=""), "TASK_CHANGED")
    refused(s.dispatch("day.tick", **asked, closes=new(s, "Another")), "TASK_CHANGED")
    assert (ticked(s), state(s, one)) == ([False, False], "open")


def test_a_link_that_means_another_task_by_now_closes_none(s, one):
    """The line is what it was, and its title is another task's."""
    line = plan(s)[1]
    ok(s.dispatch("artifacts.set_status", id=one, status="archived"))
    other = new(s, "Load the ledger")
    assert plan(s)[1]["key"] == line["key"] and plan(s)[1]["closes"] == other
    asked = {"line": line["line"], "key": line["key"], "closes": one}
    refused(s.dispatch("day.tick", **asked), "TASK_CHANGED")
    assert (ticked(s), state(s, other)) == ([False, False], "open")


def test_neither_when_the_task_can_t_be_closed(s, one, breaks):
    line = plan(s)[1]
    asked = {"line": line["line"], "key": line["key"], "closes": one}
    breaks("toft_work.changes.SetStatus")
    assert "nothing was ticked" in refused(s.dispatch("day.tick", **asked), "BROKEN").message
    assert ticked(s) == [False, False]
    assert ok(s.dispatch("day.undoable"))["changes"] == []


def locked():
    con = sqlite3.connect(toft_home() / "tenants/t/catalogs/day.sqlite", isolation_level=None)
    con.execute("BEGIN IMMEDIATE")
    return con


@pytest.mark.parametrize("line_alone", [False, True])
@pytest.mark.parametrize("why", ["CATALOG_BUSY", "CATALOG_CORRUPT"])
def test_nothing_is_ticked_when_its_undo_can_t_be_kept(s, one, monkeypatch, why, line_alone):
    line = plan(s)[0 if line_alone else 1]
    ok(s.dispatch("day.tick", line=line["line"]))  # which makes the catalog
    ok(s.dispatch("day.undo", run_id=s.dispatch("day.undoable").report["changes"][0]["run_id"]))
    monkeypatch.setattr("toft.core.catalog.BUSY_TIMEOUT_MS", 50)
    con = locked() if why == "CATALOG_BUSY" else damage("day")
    asked = {"line": line["line"], "key": line["key"], "closes": line["closes"] or ""}
    try:
        said = refused(s.dispatch("day.tick", **asked), why)
    finally:
        if con is not None:
            con.close()
    assert said.message.startswith("nothing was ticked: ")
    assert (ticked(s), state(s, one)) == ([False, False], "open")
    if con is not None:
        done = ok(s.dispatch("day.tick", **asked))
        assert [one["run_id"] for one in ok(s.dispatch("day.undoable"))["changes"]] == [
            done["undo"]
        ]


@pytest.mark.parametrize("stuck", [False, True])
def test_what_did_not_get_its_undo_is_taken_back_at_once(s, one, monkeypatch, breaks, stuck):
    """The catalog is locked after the tick began."""
    line = plan(s)[1]

    def busy(self, *of, **runs):
        raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_BUSY", "it is locked", "Wait.")

    monkeypatch.setattr("toft_day.catalog.DayCatalog.tick_did", busy)
    if stuck:
        breaks("toft_docs.undoing.Undo", "CHANGED_SINCE", "the line was changed since")
    asked = {"line": line["line"], "key": line["key"], "closes": one}
    said = refused(s.dispatch("day.tick", **asked), "CATALOG_BUSY").message
    if stuck:
        assert said.startswith("it was ticked, and not all of it could be taken back: ")
    else:
        assert said.startswith("nothing was ticked: ")
    assert (ticked(s), state(s, one)) == ([False, stuck], "open")
    assert ok(s.dispatch("day.undoable"))["changes"] == []


def test_a_tick_that_was_cut_off_before_it_did_anything_is_none_to_undo(s, one):
    ok(s.dispatch("day.tick", line=plan(s)[1]["line"]))
    rows("day", "UPDATE ticks SET line_run = NULL, task_run = NULL")
    (run_id,) = rows("day", "SELECT run_id FROM ticks")[0]
    assert ok(s.dispatch("day.undoable"))["changes"] == []
    refused(s.dispatch("day.undo", run_id=run_id), "CHANGE_NOT_FOUND")


def test_a_tick_that_came_to_nothing_leaves_none_to_undo(s, one, breaks):
    line = plan(s)[1]
    ok(s.dispatch("docs.daily_tick", line=line["line"], key=line["key"]))
    ok(s.dispatch("work.set_status", status="done", tasks=[one]))
    assert ok(s.dispatch("day.tick", line=line["line"]))["already"] is True
    breaks("toft_docs.day_lines.DailyTick")
    refused(s.dispatch("day.tick", line=plan(s)[0]["line"]), "BROKEN")
    assert ok(s.dispatch("day.undoable"))["changes"] == []
    assert rows("day", "SELECT run_id FROM ticks") == []


def test_a_line_that_stays_ticked_without_its_task_is_told(s, one, breaks):
    line = plan(s)[1]
    breaks("toft_work.changes.SetStatus")
    breaks("toft_docs.undoing.Undo", "CHANGED_SINCE", "the line was changed since")
    asked = {"line": line["line"], "key": line["key"], "closes": one}
    said = refused(s.dispatch("day.tick", **asked), "BROKEN")
    assert said.message.startswith("the line is ticked, and its task is not done: ")
    assert ticked(s) == [False, True]


def test_neither_when_it_is_not_known_what_the_task_is_now(s, one, breaks):
    line = plan(s)[1]
    breaks("toft_work.listing.List")
    refused(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one), "BROKEN")
    assert rows("docs", "SELECT count(*) FROM versions") == [(2,)]


def test_a_task_of_personal_s_stays_and_the_page_said_so(s, personal):
    theirs = new(personal, "Dentist")
    planned(s, "[[personal:Dentist]]")
    line = plan(s)[0]
    assert line["tasks"][0]["read_only"] is True and line["closes"] is None
    ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=""))
    assert ticked(s) == [True] and state(personal, theirs) == "open"


def test_a_task_that_repeats_goes_to_its_next_day_and_comes_back_whole(s):
    id_ = new(s, "Water the plants", due="today", repeat="daily")
    planned(s, "[[Water the plants]]")
    line = plan(s)[0]
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=id_))
    assert done["next_due"] == "2026-12-22"
    ok(s.dispatch("day.undo", run_id=done["undo"]))
    assert [one["id"] for one in ok(s.dispatch("work.list"))["tasks"]] == [id_]


def _task_changed(s, one):
    ok(s.dispatch("work.set_status", status="dropped", tasks=[one]))


def _line_changed(s, one):
    planned(s, "Call Anna", "Later [[Load the ledger]]")


@pytest.mark.parametrize("since", [_task_changed, _line_changed])
def test_an_undo_takes_back_both_or_nothing(s, one, since):
    line = plan(s)[1]
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    since(s, one)
    before = ticked(s), state(s, one)
    error = refused(s.dispatch("day.undo", run_id=done["undo"]), "CHANGED_SINCE")
    assert "toft" in error.hint
    assert (ticked(s), state(s, one)) == before


@pytest.mark.parametrize("which", ["docs.daily_tick", "work.set_status"])
def test_one_half_that_was_taken_back_by_itself_leaves_the_other(s, one, which):
    line = plan(s)[1]
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    module = which.partition(".")[0]
    half = ok(s.dispatch(f"{module}.undoable"))["changes"][0]
    assert half["operation"] == which
    ok(s.dispatch(f"{module}.undo", run_id=half["run_id"]))
    ok(s.dispatch("day.undo", run_id=done["undo"]))
    assert (ticked(s), state(s, one)) == ([False, False], "open")


def test_an_undo_that_stopped_halfway_says_so_and_the_next_does_the_rest(s, one, monkeypatch):
    line = plan(s)[1]
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    with monkeypatch.context() as broken:

        def busy(self, request):
            raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_BUSY", "it is busy", "Wait.")

        broken.setattr("toft_work.undo.Undo.on_handle", busy)
        refused(s.dispatch("day.undo", run_id=done["undo"]), "UNDONE_IN_PART")
    assert (ticked(s), state(s, one)) == ([False, False], "done")
    ok(s.dispatch("day.undo", run_id=done["undo"]))
    assert state(s, one) == "open"


def test_the_newest_is_the_one_done_last_though_the_clock_was_put_back(s, one, clock):
    """A run's id has its time in front."""
    with DayCatalog(toft_home() / "tenants/t/catalogs/day.sqlite") as catalog:
        with catalog.transaction():
            for at, run_id in enumerate(("Z1", "A1", "A2")):
                catalog.keep_tick(run_id, clock(), "D", None)
                catalog.tick_did(run_id, line_run="L", task_run=None)
                catalog.finish_week(date(2026, 12, 7 * at + 7), "D", run_id, clock())
                catalog.see(run_id, (), clock())
        assert [tick.run_id for tick in catalog.ticks(clock())] == ["A2", "A1", "Z1"]
        assert [week.run_id for week in catalog.weeks_to_undo(clock())] == ["A2", "A1", "Z1"]
        assert [change.run_id for change in catalog.changes(clock())] == ["A2", "A1", "Z1"]


def test_what_was_done_before_a_restore_can_t_be_undone_after_it(s, one, clock):
    """The catalogs that it changed are those of the backup by then."""
    ok(s.dispatch("day.tick", line=plan(s)[1]["line"]))
    with DayCatalog(toft_home() / "tenants/t/catalogs/day.sqlite") as catalog:
        assert len(catalog.ticks(clock())) == 1
        with catalog.transaction():
            catalog.carry_over(None)
        assert catalog.ticks(clock()) == []


def test_it_is_undone_for_an_hour(s, one, clock):
    line = plan(s)[1]
    done = ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    clock.later(hours=1, minutes=1)
    refused(s.dispatch("day.undo", run_id=done["undo"]), "CHANGE_NOT_FOUND")


def test_history_has_one_run_of_the_owner_s_and_none_of_their_words(s, one):
    line = plan(s)[1]
    before = len(runs())
    ok(s.dispatch("day.tick", line=line["line"], key=line["key"], closes=one))
    assert [one for one in runs()[before:] if one[1] in (None, "day")] == [
        ("day.tick", None), ("docs.daily_tick", "day"), ("work.set_status", "day"),
    ]  # fmt: skip
    said = rows("runs", "SELECT * FROM runs WHERE operation LIKE 'day.%'")
    assert len(said) == 1
    assert "ledger" not in str(said) and "First" not in str(said)
    assert "ledger" not in str(rows("runs", "SELECT * FROM runs"))


def test_a_line_that_is_not_listed_is_no_line_of_the_plan(s, one):
    error = refused(s.dispatch("day.tick", line=99), "LINE_NOT_FOUND")
    assert "toft docs daily-tick" in error.hint
    assert s.dispatch("day.tick", line=1).status is Status.FAILED
