"""work.update and work.undo."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass

import pytest

import toft_work
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome
from toft.testing import inline_session

from .conftest import catalog_file, listed, new, ok, refused, rows, show, titles


def update(s, task, **given):
    return s.dispatch("work.update", task=task, **given)


def test_each_thing_a_task_says_can_be_changed_and_taken_away(s):
    id_ = new(s, "x")
    ok(update(s, id_, title="Call the bank", due="fri", priority="low", description="*Ask*"))
    task = show(s, id_)
    assert (task["title"], task["due"], task["priority"]) == ("Call the bank", "2026-12-25", "low")
    assert task["description"] == "*Ask*"
    ok(update(s, id_, due="none", description=""))
    assert (show(s, id_)["due"], show(s, id_)["description"]) == (None, "")


def test_it_says_what_was_there_before(s):
    """So a page can say that somebody changed it under what was typed over it."""
    id_ = new(s, "x", due="fri")
    assert ok(update(s, id_, title="y"))["was"] == {"title": "x"}
    assert ok(update(s, id_, due="none"))["was"] == {"due": "2026-12-25"}
    ok(s.dispatch("work.set_status", tasks=[id_], status="waiting", waiting_for="Ann"))
    assert ok(update(s, id_, waiting_for="Bo", due="fri"))["was"] == {
        "due": None, "waiting_for": "Ann",
    }  # fmt: skip
    assert "was" not in ok(update(s, id_, priority="low"))


def test_a_description_that_somebody_changed_meanwhile_is_not_written_over(s):
    id_ = new(s, "x", description="one")
    ok(update(s, id_, description="two", was="one"))
    why = refused(update(s, id_, description="three", was="one", title="y"), "DESCRIPTION_CHANGED")
    assert "two" not in str(why) and "three" not in str(why)
    assert (show(s, id_)["description"], show(s, id_)["title"]) == ("two", "x")
    ok(update(s, id_, description="", was="two"))
    ok(update(s, id_, description="four", was=""))
    ok(update(s, id_, due="fri", was="one"))  # it is of the description alone


def test_nothing_new_is_refused_and_the_same_again_changes_nothing(s):
    id_ = new(s, "x", due="today")
    assert "--due" in refused(update(s, id_), "INVALID_PARAMS").hint
    report = ok(update(s, id_, due="2026-12-21"))
    assert report["changed"] is False and "undo" not in report


def test_a_rule_is_set_changed_and_taken_away(s):
    id_ = new(s, "x", due="24 Dec")
    assert ok(update(s, id_, repeat="weekly"))["repeats"] == "every Thu"
    ok(update(s, id_, due="fri"))  # this one alone: those after it stay on their day
    assert show(s, id_)["repeat"] == "FREQ=WEEKLY;BYDAY=TH"
    assert show(s, id_)["coming"][0] == "2026-12-31"
    refused(update(s, id_, repeat="now and then"), "INVALID_PARAMS")
    assert ok(update(s, id_, repeat="none"))["repeats"] is None
    assert show(s, id_)["repeat"] is None


def test_what_it_waits_for_goes_with_a_waiting_task_alone(s):
    id_ = new(s, "x")
    error = refused(update(s, id_, waiting_for="the DBA"), "TASK_NOT_WAITING")
    assert f"toft work set-status waiting {id_} --waiting-for" in error.hint
    ok(s.dispatch("work.set_status", status="waiting", tasks=[id_]))
    ok(update(s, id_, waiting_for="the DBA"))
    assert show(s, id_)["waiting_for"] == "the DBA"
    ok(update(s, id_, waiting_for=""))
    assert show(s, id_)["waiting_for"] is None


def test_a_task_moves_under_another_and_out_again(s):
    a, b, sub = new(s, "a"), new(s, "b"), new(s, "sub")
    ok(update(s, sub, parent="a"))
    ok(update(s, sub, parent="b"))
    assert show(s, sub)["part_of"]["id"] == b and show(s, a)["subtasks"] == []
    ok(update(s, sub, parent="none"))
    assert show(s, sub)["part_of"] is None and len(listed(s)) == 3


@pytest.mark.parametrize("to", ["sub", "a", "itself"])
def test_a_move_that_makes_two_levels_is_refused(s, to):
    a, b = new(s, "a"), new(s, "b")
    sub = new(s, "sub", parent=a)
    child, parent = {"sub": (b, sub), "a": (a, b), "itself": (b, b)}[to]
    refused(update(s, child, parent=parent), "SUBTASK_DEPTH")
    assert show(s, child)["part_of"] is None


def test_a_title_that_can_t_be_had_changes_nothing_else(s):
    id_ = new(s, "x")
    refused(update(s, id_, title="two\nlines", due="today"), "INVALID_PARAMS")
    refused(update(s, id_, title="better", due="someday"), "INVALID_PARAMS")
    assert (show(s, id_)["title"], show(s, id_)["due"]) == ("x", None)


def test_the_history_of_an_update_names_the_task_and_no_word_of_it(s):
    id_ = new(s, "x")
    ok(update(s, id_, title="Zebra", due="today"))
    ok(update(s, id_, title="Quagga"))
    for params, summary in rows(
        "SELECT params_json, result_json FROM runs WHERE operation = 'work.update'", module="runs"
    ):
        assert id_ in f"{params}{summary}"
        assert "Zebra" not in f"{params}{summary}" and "Quagga" not in f"{params}{summary}"


def test_undo_puts_back_what_one_change_replaced(s):
    id_ = new(s, "Call the bank", due="today", priority="high")
    run = ok(update(s, id_, title="Call them", due="fri", priority="low"))["undo"]
    report = ok(s.dispatch("work.undo", run_id=run))
    assert (report["undone"], report["tasks"]) == ("work.update", [id_])
    task = show(s, id_)
    assert (task["title"], task["due"], task["priority"]) == ("Call the bank", "2026-12-21", "high")
    refused(s.dispatch("work.undo", run_id=run), "CHANGE_NOT_FOUND")  # once


def test_undo_leaves_what_another_change_set_and_is_refused_for_the_same_thing(s):
    id_ = new(s, "x")
    first = ok(update(s, id_, due="fri"))["undo"]
    ok(update(s, id_, priority="high"))
    ok(s.dispatch("work.undo", run_id=first))
    assert (show(s, id_)["due"], show(s, id_)["priority"]) == (None, "high")
    second = ok(update(s, id_, due="fri"))["undo"]
    ok(update(s, id_, due="today"))
    refused(s.dispatch("work.undo", run_id=second), "CHANGED_SINCE")
    third = ok(update(s, id_, title="y"))["undo"]
    ok(update(s, id_, title="z"))
    refused(s.dispatch("work.undo", run_id=third), "CHANGED_SINCE")
    assert (show(s, id_)["due"], show(s, id_)["title"]) == ("2026-12-21", "z")


def test_undo_never_makes_two_levels(s):
    a, b, sub = new(s, "a"), new(s, "b"), new(s, "sub", parent="a")
    run = ok(update(s, sub, parent="none"))["undo"]
    ok(update(s, b, parent=sub))
    refused(s.dispatch("work.undo", run_id=run), "CHANGED_SINCE")
    ok(update(s, b, parent="none"))
    ok(update(s, a, parent=b))
    refused(s.dispatch("work.undo", run_id=run), "CHANGED_SINCE")
    ok(update(s, a, parent="none"))
    ok(s.dispatch("work.undo", run_id=run))
    assert show(s, sub)["part_of"]["id"] == a


def test_undo_takes_a_new_task_away_and_only_while_it_is_new(s):
    made = ok(s.dispatch("work.create", title="x"))
    ok(s.dispatch("work.undo", run_id=made["undo"]))
    assert titles(s, status="all") == [] == ok(s.dispatch("artifacts.find"))["artifacts"]
    made = ok(s.dispatch("work.create", title="y"))
    new(s, "sub", parent=made["id"])
    refused(s.dispatch("work.undo", run_id=made["undo"]), "CHANGED_SINCE")


def test_a_bulk_change_is_undone_as_one(s):
    ids = [new(s, str(n)) for n in range(3)]
    ok(s.dispatch("work.set_status", status="in_progress", tasks=ids[:1]))
    run = ok(s.dispatch("work.set_status", status="done", tasks=ids))["undo"]
    ok(s.dispatch("work.undo", run_id=run))
    assert [show(s, id_)["status"] for id_ in ids] == ["in_progress", "open", "open"]


def test_a_change_can_be_undone_for_an_hour(s, clock):
    id_ = new(s, "x")
    run = ok(update(s, id_, description="a secret typed by mistake"))["undo"]
    clock.set(2026, 12, 21, 10, 1)
    refused(s.dispatch("work.undo", run_id=run), "CHANGE_NOT_FOUND")


def test_what_can_be_undone_is_told_the_newest_first(s, clock):
    def undoable() -> list[tuple[str, str, str | None]]:
        said = ok(s.dispatch("work.undoable"))["changes"]
        assert "a secret typed by mistake" not in str(said)
        return [(one["run_id"], one["operation"], one["artifact"]) for one in said]

    assert undoable() == []
    id_ = new(s, "x")
    made = undoable()[0]
    assert made[1:] == ("work.create", id_)
    clock.set(2026, 12, 21, 9, 30)
    run = ok(update(s, id_, description="a secret typed by mistake"))["undo"]
    assert undoable() == [(run, "work.update", id_), made]
    clock.set(2026, 12, 21, 10, 1)
    assert undoable() == [(run, "work.update", id_)]
    ok(s.dispatch("work.undo", run_id=run))
    assert undoable() == []


def test_the_next_change_after_the_hour_erases_what_one_replaced(s, clock):
    """Every byte of it: what was replaced may be a secret that was typed by mistake."""
    id_ = new(s, "x", description="mellon4711")
    ok(update(s, id_, description="What there is to say."))

    def kept() -> bool:
        files = catalog_file().parent.glob("work.sqlite*")
        return any(b"mellon4711" in file.read_bytes() for file in files)

    assert kept()
    clock.set(2026, 12, 21, 10, 1)
    with closing(sqlite3.connect(catalog_file())) as window:  # which keeps the log from going
        window.execute("SELECT id FROM tasks").fetchall()
        ok(update(s, id_, priority="high"))
        assert not kept()
    assert len(rows("SELECT * FROM changes")) == 1


@pytest.mark.parametrize("read", ["work.list", "work.show", "work.counts", "work.doctor"])
def test_a_read_after_the_hour_changes_nothing_and_waits_for_nobody(s, clock, read):
    """Another window may be writing: a read has nothing to wait for."""
    id_ = new(s, "x", description="before")
    ok(update(s, id_, description="after"))
    clock.set(2026, 12, 21, 10, 1)
    with closing(sqlite3.connect(catalog_file(), autocommit=True)) as writing:
        writing.execute("BEGIN IMMEDIATE")
        ok(s.dispatch(read, **({"task": id_} if read == "work.show" else {})))
    assert len(rows("SELECT * FROM changes")) == 2


def test_only_the_last_changes_are_kept(s):
    a, b = new(s, "a"), new(s, "b")
    runs = [ok(update(s, a, due="fri"))["undo"]]
    for n in range(99):
        ok(update(s, b, priority="high" if n % 2 else "low"))
    runs.append(ok(update(s, b, title="c"))["undo"])
    refused(s.dispatch("work.undo", run_id=runs[0]), "CHANGE_NOT_FOUND")
    assert show(s, a)["due"] == "2026-12-25"
    ok(s.dispatch("work.undo", run_id=runs[1]))
    assert len(rows("SELECT * FROM changes")) == 99


@dataclass(frozen=True, kw_only=True)
class AskParams(Params):
    pass


class Ask(Handler):
    """Another module's operation, which makes a task."""

    name = "asker.ask"
    params_cls = AskParams
    safety_tier = "S1"
    module = "asker"

    def on_handle(self, request):
        made = self.context.dispatch("work.create", title="Asked for")
        return Outcome(report=dict(made.report))


def test_a_change_another_module_asked_for_is_not_the_owner_s_to_undo(s):
    asker = ModuleSpec("asker", ModuleConfig, (Ask,))
    with inline_session(modules=(toft_work.MODULE, asker)) as asking:
        report = ok(asking.dispatch("asker.ask"))
    assert "undo" not in report and titles(s) == ["Asked for"]
    assert rows("SELECT * FROM changes") == []


def test_a_due_date_after_the_rule_s_last_day_is_refused(s):
    id_ = new(s, "x", due="24 Dec", repeat="FREQ=DAILY;UNTIL=20261231")
    error = refused(update(s, id_, due="1 Jan"), "INVALID_PARAMS")
    assert "`due`" in error.message and "Thu 31 Dec 2026" in error.hint and "--repeat" in error.hint
    assert show(s, id_)["due"] == "2026-12-24"
    ok(update(s, id_, due="31 Dec"))
    ok(update(s, id_, due="1 Jan", repeat="daily"))
    ok(update(s, id_, due="none"))


def test_a_task_whose_rule_can_t_be_read_is_changed_all_the_same(s):
    id_ = new(s, "x", due="24 Dec", repeat="weekly")
    rows("UPDATE tasks SET repeat = 'FREQ=NEVER'")
    said = ok(update(s, id_, due="25 Dec"))
    assert (said["due"], said["repeats"], said["changed"]) == ("2026-12-25", None, True)
