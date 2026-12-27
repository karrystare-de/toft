"""One day, one priority or one status for many tasks at once: one change, one run, one undo."""

from __future__ import annotations

import json
import time
from collections import Counter

import pytest

import toft_work
from toft.contracts import Status
from toft.core.catalog import held_catalog
from toft.testing import act_before, inline_session
from toft_work.catalog import Journal, WorkCatalog

from .conftest import done, listed, many_more, new, ok, refused, rows, runs, show

FRI = "2026-12-25"
EACH = [("set_due", {"due": "fri"}), ("set_priority", {"priority": "high"}),
        ("set_status", {"status": "waiting"})]  # fmt: skip


def give(s, operation, *tasks, **given):
    return s.dispatch(f"work.{operation}", tasks=list(tasks), **given)


def dues(s, *tasks):
    return [show(s, id_)["due"] for id_ in tasks]


def edits(s):
    """What a list says of each task, for the call that changes some of them."""
    return {one["id"]: one["edit"] for one in listed(s, status="all", subtasks=True)}


def lines(report):
    return {one["title"]: one for one in report["tasks"]}


def test_many_tasks_get_one_day_in_one_change_with_one_undo(s):
    ids = [new(s, "a"), new(s, "b", due="today"), new(s, "c", due="2026-12-01")]
    before = len(runs())
    said = ok(give(s, "set_due", *ids, due="fri"))
    assert (said["due"], said["changed"], said["unchanged"], said["left"]) == (FRI, 3, 0, 0)
    assert dues(s, *ids) == [FRI] * 3
    assert [op for op, caller in runs()[before:] if caller is None] == ["work.set_due"]
    assert [(one["title"], one["was"], one["due"]) for one in said["tasks"]] == [
        ("a", None, FRI), ("b", "2026-12-21", FRI), ("c", "2026-12-01", FRI),
    ]  # fmt: skip
    ok(s.dispatch("work.undo", run_id=said["undo"]))
    assert dues(s, *ids) == [None, "2026-12-21", "2026-12-01"]


@pytest.mark.parametrize(("operation", "given"), EACH)
def test_two_changes_of_many_are_undone_one_after_the_other(s, operation, given):
    """Down to the ones that made them: an undo leaves each as the change before it left it."""
    made = [ok(s.dispatch("work.create", title=title)) for title in "ab"]
    ids = [one["id"] for one in made]
    before = [show(s, id_) for id_ in ids]
    runs_made = [
        ok(give(s, operation, *ids, **given))["undo"],
        ok(give(s, "set_due", ids[0], due="today"))["undo"],
        ok(give(s, "set_priority", *ids, priority="low"))["undo"],
    ]
    refused(s.dispatch("work.undo", run_id=made[0]["undo"]), "CHANGED_SINCE")
    for run in reversed(runs_made):
        ok(s.dispatch("work.undo", run_id=run))
    now = [show(s, id_) for id_ in ids]
    assert [{**one, "edit": 0} for one in now] == [{**one, "edit": 0} for one in before]
    for one in made:
        ok(s.dispatch("work.undo", run_id=one["undo"]))
    assert listed(s, status="all") == []


def test_many_tasks_get_one_priority(s):
    ids = [new(s, "a"), new(s, "b", priority="high"), new(s, "c", priority="low")]
    result = give(s, "set_priority", *ids, priority="high")
    said = ok(result)
    assert (said["priority"], said["changed"], said["unchanged"]) == ("high", 2, 1)
    assert [show(s, id_)["priority"] for id_ in ids] == ["high"] * 3
    assert [one["changes"] for one in said["tasks"]] == [True, False, True]
    assert result.artifacts == (ids[0], ids[2])
    ok(s.dispatch("work.undo", run_id=said["undo"]))
    assert [show(s, id_)["priority"] for id_ in ids] == ["normal", "high", "low"]


def test_a_day_is_taken_from_many(s):
    ids = [new(s, "a", due="today"), new(s, "b", due="fri", repeat="weekly"), new(s, "c")]
    said = ok(give(s, "set_due", *ids, due="none"))
    assert (said["due"], said["changed"], said["unchanged"]) == (None, 2, 1)
    assert dues(s, *ids) == [None] * 3


@pytest.mark.parametrize("operation", ["set_due", "set_priority"])
def test_a_dry_run_says_what_would_change_and_changes_nothing(s, operation):
    ids = [new(s, "a"), new(s, "b", due="fri", priority="high"), new(s, "c", due="today")]
    given = {"due": "fri"} if operation == "set_due" else {"priority": "high"}
    was = edits(s)
    said = ok(give(s, operation, *ids, **given, dry_run=True))
    assert said["dry_run"] is True and "undo" not in said
    assert (said["changed"], said["unchanged"]) == (2, 1)
    assert [one["changes"] for one in said["tasks"]] == [True, False, True]
    assert edits(s) == was
    after = ok(give(s, operation, *ids, **given))
    assert [one | {"changes": None} for one in after["tasks"]] == [
        one | {"changes": None} for one in said["tasks"]
    ]


@pytest.mark.parametrize(
    ("due", "repeat", "to", "goes_to", "left_of_rule"),
    [
        ("2026-12-18", "weekly", "today", "2026-12-25", None),  # each Friday: this week's
        ("2026-12-18", "weekly", "fri", "2026-12-25", None),
        ("2026-12-18", "weekly", "2026-12-26", "2027-01-01", None),
        ("2026-12-18", "daily", "today", "2026-12-21", None),
        ("2026-11-30", "monthly", "tomorrow", "2026-12-30", None),
        ("2026-12-30", "FREQ=WEEKLY;BYDAY=FR", "2026-12-28", "2027-01-01", None),  # by hand on Wed
        ("2027-01-04", "weekly", "2026-12-28", "2026-12-28", None),  # sooner
        ("2027-01-04", "weekly", "2026-12-29", "2027-01-04", None),  # the first from then on
        ("2026-12-30", "FREQ=WEEKLY;BYDAY=FR", "2026-12-30", "2026-12-30", None),  # it is there
        (None, "FREQ=WEEKLY;BYDAY=FR", "today", "2026-12-25", None),
        # it had no day, so it passes none over
        (None, "FREQ=WEEKLY;BYDAY=FR;COUNT=3", "today", "2026-12-25", None),
        # the days it passes over use its number up, as when it is done late
        ("2026-12-18", "FREQ=DAILY;COUNT=5", "today", "2026-12-21", "FREQ=DAILY;COUNT=2"),
        ("2026-12-18", "FREQ=WEEKLY;UNTIL=20261225", "today", "2026-12-25",
         "FREQ=WEEKLY;BYDAY=FR;UNTIL=20261225"),
    ],
)  # fmt: skip
def test_a_repeating_task_goes_to_its_rule_s_first_day_from_then_on(
    s, due, repeat, to, goes_to, left_of_rule
):
    given = {"due": due} if due else {}
    id_ = new(s, "Read the alerts", repeat=repeat, **given)
    if due is None:
        ok(s.dispatch("work.update", task=id_, due="none"))
    rule = show(s, id_)["repeat"]
    said = ok(give(s, "set_due", id_, new(s, "Another"), due=to))
    task = show(s, id_)
    assert (task["due"], task["repeat"]) == (goes_to, left_of_rule or rule)
    assert lines(said)["Read the alerts"]["due"] == goes_to
    assert lines(said)["Read the alerts"]["repeats"] == task["repeats"]


@pytest.mark.parametrize("rule", ["FREQ=WEEKLY;UNTIL=20261224", "FREQ=DAILY;COUNT=3"])
def test_one_whose_rule_has_no_day_left_is_told_and_the_rest_goes_through(s, rule):
    over, other = new(s, "Over", due="2026-12-18", repeat=rule), new(s, "Other")
    result = give(s, "set_due", over, other, due="today")
    said = ok(result)
    assert (said["changed"], said["left"]) == (1, 1)
    assert lines(said)["Over"]["why"] == "with a rule that ends before then"
    assert dues(s, over, other) == ["2026-12-18", "2026-12-21"]
    (warning,) = result.warnings
    assert warning.code == "TASKS_LEFT" and "1 task" in warning.message and warning.hint


def test_what_is_over_gets_no_day_and_what_waits_goes_on_waiting(s):
    over, dropped, waits = new(s, "Over"), new(s, "Dropped"), new(s, "Waits")
    done(s, over)
    ok(give(s, "set_status", dropped, status="dropped"))
    ok(give(s, "set_status", waits, status="waiting", waiting_for="the DBA"))
    for operation, given in (("set_due", {"due": "fri"}), ("set_priority", {"priority": "low"})):
        said = ok(give(s, operation, over, dropped, waits, **given))
        assert (said["changed"], said["left"]) == (1, 2)
        assert lines(said)["Over"]["why"] == "done"
        assert lines(said)["Waits"]["why"] is None
        assert lines(said)["Dropped"]["why"] == "dropped"
    task = show(s, waits)
    assert (task["status"], task["waiting_for"], task["due"]) == ("waiting", "the DBA", FRI)


@pytest.mark.parametrize(("operation", "given"), EACH)
def test_one_that_changed_since_it_was_seen_is_told_and_the_rest_goes_through(s, operation, given):
    names = ("Same", "Moved", "Done", "Away", "Gone")
    gone = s.dispatch("work.create", title="Gone")
    ids = [new(s, name) for name in names[:-1]] + [ok(gone)["id"]]
    seen = edits(s)
    ok(s.dispatch("work.update", task=ids[1], due="2027-01-04"))
    done(s, ids[2])
    ok(s.dispatch("artifacts.set_status", id=ids[3], status="archived"))
    ok(s.dispatch("work.undo", run_id=gone.run_id))
    for dry in (True, False):
        result = give(s, operation, *ids, **given, seen=seen, dry_run=dry)
        said = ok(result)
        assert (said["changed"], said["unchanged"], said["left"]) == (1, 0, 4)
        why = {one["id"]: one["why"] for one in said["tasks"]}
        assert [why[id_] for id_ in ids] == [
            None, "changed meanwhile", "changed meanwhile", "archived meanwhile",
            "gone",
        ]  # fmt: skip
        title = {one["id"]: one["title"] for one in said["tasks"]}
        assert [title[id_] for id_ in ids] == ["Same", "Moved", "Done", "Away", None]
        now = {one["id"]: one["was"] for one in said["tasks"]}
        if operation == "set_due":  # one that is left is said as it is now
            assert [now[id_] for id_ in ids[1:]] == ["2027-01-04", None, None, None]
        (warning,) = result.warnings
        assert "4 tasks" in warning.message and "meanwhile" in warning.message
        assert not any(name in warning.message for name in names)
    assert result.artifacts == (ids[0],)
    assert show(s, ids[1])["due"] == "2027-01-04" and show(s, ids[2])["status"] == "done"


@pytest.mark.parametrize(("operation", "given"), EACH)
def test_what_was_seen_is_said_by_the_id_of_a_task_that_is_named(s, operation, given):
    """Else a change that was meant to be told of goes through, and nobody hears of it."""
    id_, other = new(s, "Call Atreyu"), new(s, "Other")
    ok(s.dispatch("work.update", task=id_, due="2027-01-04"))
    was = edits(s)
    for seen in ({"Call Atreyu": 1}, {"@last": 1}, {other: 1}, {id_: 1, "Call Atreyu": 1}):
        error = refused(give(s, operation, "Call Atreyu", **given, seen=seen), "INVALID_PARAMS")
        assert "`seen`" in error.message and "work list" in error.hint
        assert "Atreyu" not in error.message + error.hint and other not in error.message
    assert edits(s) == was
    # named by its title, and seen by its id
    said = ok(give(s, operation, "Call Atreyu", **given, seen={id_: 1}))
    assert (said["changed"], said["left"]) == (0, 1)
    ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    title = give(s, operation, "Call Atreyu", **given, seen={"Call Atreyu": 1})
    refused(title, "TASK_ARCHIVED")  # only an id says which one it was
    kept = str(rows("SELECT * FROM runs WHERE operation LIKE 'work.set%'", module="runs"))
    assert "<1 not recorded>" in kept and "Atreyu" not in kept and id_ + '": 1' not in kept


@pytest.mark.parametrize("dry", [True, False])
def test_when_each_has_changed_nothing_does_and_it_is_said(s, dry):
    id_ = new(s, "a")
    seen = edits(s)
    ok(s.dispatch("work.update", task=id_, priority="low"))
    result = give(s, "set_due", id_, due="fri", seen=seen, dry_run=dry)
    assert result.status is Status.SUCCESS and "undo" not in result.report
    assert (result.report["changed"], result.report["left"]) == (0, 1)
    assert dues(s, id_) == [None] and [w.code for w in result.warnings] == ["TASKS_LEFT"]


def test_one_that_changes_as_the_change_is_written_is_told_too(s, monkeypatch):
    first, second = new(s, "a"), new(s, "b")
    seen = edits(s)

    def meanwhile():
        with inline_session(modules=(toft_work.MODULE,)) as window:
            ok(window.dispatch("work.update", task=first, due="2027-01-04"))

    act_before(monkeypatch, WorkCatalog, "transaction", meanwhile)
    said = ok(give(s, "set_due", first, second, due="fri", seen=seen))
    assert (said["changed"], said["left"]) == (1, 1)
    assert dues(s, first, second) == ["2027-01-04", FRI]


@pytest.mark.parametrize("picked", [True, False])
def test_one_that_is_undone_as_the_change_is_written_is_told_or_refuses_them_all(
    s, monkeypatch, picked
):
    made, other = s.dispatch("work.create", title="a"), new(s, "b")
    seen = edits(s) if picked else {}

    def meanwhile():
        with inline_session(modules=(toft_work.MODULE,)) as window:
            ok(window.dispatch("work.undo", run_id=made.run_id))

    act_before(monkeypatch, WorkCatalog, "transaction", meanwhile)
    result = give(s, "set_due", ok(made)["id"], other, due="fri", seen=seen)
    if picked:
        assert (ok(result)["changed"], lines(result.report)["a"]["why"]) == (1, "gone")
    else:
        refused(result, "TASK_NOT_FOUND")
    assert dues(s, other) == [FRI if picked else None]


def test_a_rule_that_nobody_can_read_keeps_no_task_from_its_day(s):
    """`work doctor --repair` takes it away."""
    id_ = new(s, "a", due="today", repeat="weekly")
    rows("UPDATE tasks SET repeat = 'FREQ=SOMETIMES' WHERE id = ?", id_)
    said = ok(give(s, "set_due", id_, due="fri"))
    assert (said["changed"], lines(said)["a"]["repeats"]) == (1, None)
    assert rows("SELECT due, repeat FROM tasks") == [(FRI, "FREQ=SOMETIMES")]


def test_when_each_has_it_already_they_are_still_the_ones_that_were_named(s):
    id_ = new(s, "a", due="fri")
    result = give(s, "set_due", id_, due="fri")
    assert (ok(result)["changed"], result.artifacts) == (0, (id_,))
    assert show(s, "@last")["id"] == id_


@pytest.mark.parametrize(("operation", "given"), EACH)
def test_what_changed_comes_first_in_a_list_by_the_last_change(s, operation, given):
    old = new(s, "a")
    for title in ("b", "c"):
        new(s, title)
    rows("UPDATE artifacts SET updated_at = '2026-12-01T08:00:00.000+00:00'", module="artifacts")
    ok(give(s, operation, old, **given))
    found = ok(s.dispatch("artifacts.find", type="task"))["artifacts"]
    assert found[0]["id"] == old


def test_several_reasons_are_each_said_with_how_many(s):
    ids = [new(s, "a"), new(s, "b"), new(s, "c"), new(s, "d")]
    done(s, *ids[:2])
    ok(give(s, "set_status", ids[2], status="dropped"))
    (warning,) = give(s, "set_due", *ids, due="fri").warnings
    assert warning.message == "3 tasks were left as they are: 2 done, 1 dropped"


def test_one_named_by_hand_that_takes_no_change_refuses_them_all(s):
    away, other = new(s, "Away"), new(s, "Other")
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))
    for operation, given in (("set_due", {"due": "fri"}), ("set_priority", {"priority": "high"})):
        error = refused(give(s, operation, other, away, **given), "TASK_ARCHIVED")
        assert "task 2 of 2" in error.message
        assert refused(give(s, operation, other, "Nothing", **given), "TASK_NOT_FOUND")
    assert dues(s, other) == [None]


def test_personal_s_are_refused_from_a_tenant_also_when_they_were_seen(s, personal):
    theirs = "personal:" + new(personal, "Buy a gift")
    for operation, given in (("set_due", {"due": "fri"}), ("set_priority", {"priority": "low"})):
        for seen in ({}, {theirs: 0}):
            refused(give(s, operation, theirs, **given, seen=seen), "PERSONAL_READ_ONLY")


@pytest.mark.parametrize("operation", ["set_due", "set_priority", "set_status"])
def test_one_call_takes_one_to_five_hundred(s, operation):
    given = {"set_due": {"due": "fri"}, "set_priority": {"priority": "low"},
             "set_status": {"status": "waiting"}}[operation]  # fmt: skip
    for many in ([], ["x"] * 501):
        assert "500" in refused(give(s, operation, *many, **given), "INVALID_PARAMS").message


def test_five_hundred_get_a_day_with_one_undo_in_a_moment(s):
    new(s, "x")
    ids = many_more(500)
    seen = edits(s)
    start = time.perf_counter()
    said = ok(give(s, "set_due", *ids, due="fri", seen=seen))
    took = time.perf_counter() - start
    assert (said["changed"], said["left"]) == (500, 0)
    assert took < 5, f"{took:.2f} s"  # a tenth of this on an idle machine
    ok(s.dispatch("work.undo", run_id=said["undo"]))
    assert {one["due"] for one in listed(s, status="all", limit=600)} == {None}


def test_a_day_that_is_none_is_refused_before_anything_changes(s):
    id_ = new(s, "a")
    assert "24 Dec" in refused(give(s, "set_due", id_, due="soon"), "INVALID_PARAMS").hint
    error = refused(give(s, "set_priority", id_, priority="hihg"), "INVALID_PARAMS")
    assert "high" in error.message + error.hint


def test_a_change_that_others_keep_overtaking_is_refused_whole(s, monkeypatch):
    ids = [new(s, "a"), new(s, "b")]
    transaction, days = WorkCatalog.transaction, iter(range(1, 20))
    under_way = []

    def written(self, *args, **kwargs):
        if not under_way:
            under_way.append(1)
            with inline_session(modules=(toft_work.MODULE,)) as window:
                ok(window.dispatch("work.update", task=ids[1], due=f"2027-01-{next(days):02}"))
            under_way.clear()
        return transaction(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(WorkCatalog, "transaction", written)
        error = refused(give(s, "set_due", *ids, due="fri"), "TASK_BUSY")
    assert "again" in error.hint and dues(s, *ids)[0] is None


def test_run_history_keeps_no_title_and_which_tasks_it_was(s):
    ids = [new(s, "Call Atreyu"), new(s, "Call Bastian")]
    result = give(s, "set_due", ids[0], "Call Bastian", due="fri")
    ok(result)
    done(s, ids[0])
    ok(give(s, "set_due", *ids, due="24 Dec"))
    ok(give(s, "set_priority", *ids, priority="low"))
    of = "SELECT result_json FROM runs WHERE operation LIKE 'work.set%' ORDER BY rowid"
    said = [json.loads(one)["report"] for (one,) in rows(of, module="runs")]
    assert [(one["changed"], one["left"]) for one in said] == [(2, 0), (1, 0), (1, 1), (1, 1)]
    kept = str(rows("SELECT * FROM runs", module="runs"))
    assert "work.set_due" in kept and "Atreyu" not in kept and "Bastian" not in kept
    assert result.artifacts == tuple(ids)


def test_a_person_gives_many_a_day_from_the_command_line(cli):
    for title in ("First", "Second", "Third"):
        cli("work", "create", title)
    code, out, err = cli("work", "set-due", "fri", "First", "Second", "--dry-run")
    assert code == 0 and "Second" in out, err
    code, out, err = cli("--json", "work", "set-due", "24 Dec", "First", "Second")
    assert code == 0 and json.loads(out)["report"]["changed"] == 2, err
    code, out, err = cli("work", "set-priority", "high", "First", "@last")
    assert code == 0 and "high" in out, err
    code, _, err = cli("work", "set-priority", "hgih", "First")
    assert code != 0 and "Did you mean `high`?" in err


@pytest.mark.parametrize("many", [2, 20])
def test_an_undo_reads_each_change_that_is_kept_once_and_before_it_locks_the_catalog(
    s, monkeypatch, many
):
    """Not once for each task: an undo of 400 locked it for half a minute with 100 changes kept,
    and any other change gives up after 5 seconds."""
    ids = [new(s, f"Task {n}") for n in range(many)]
    for priority in ("high", "low"):
        ok(give(s, "set_priority", *ids, priority=priority))
    last = ok(give(s, "set_due", *ids, due="fri"))["undo"]
    kept, read, make = rows("SELECT count(*) FROM changes")[0][0], Counter(), Journal.__init__

    def counted(self, **fields):
        read["locked" if held_catalog() else "before"] += bool(fields)
        make(self, **fields)

    monkeypatch.setattr(Journal, "__init__", counted)
    ok(s.dispatch("work.undo", run_id=last))
    # the one that it takes back is read by itself as well, and again once the catalog is locked
    assert kept == many + 3 and read == {"before": kept + 1, "locked": 1}


def test_a_change_that_another_process_undoes_just_before_the_lock_is_taken_is_seen(s, monkeypatch):
    """What an undo read of the kept changes by then is not what they are."""
    made = [ok(s.dispatch("work.create", title=title)) for title in "ab"]
    a, b = (one["id"] for one in made)
    both = ok(give(s, "set_priority", a, b, priority="high"))["undo"]
    of_b = ok(give(s, "set_due", b, due="fri"))["undo"]
    of_a = ok(give(s, "set_due", a, due="fri"))["undo"]
    real, waiting = WorkCatalog.read_changes, [of_b]

    def read_changes(self):
        read = real(self)
        if waiting:
            with inline_session(modules=(toft_work.MODULE,)) as other:
                ok(other.dispatch("work.undo", run_id=waiting.pop()))
        return read

    monkeypatch.setattr(WorkCatalog, "read_changes", read_changes)
    for run_id in (of_a, both, *(one["undo"] for one in made)):  # each is now as this one left it
        ok(s.dispatch("work.undo", run_id=run_id))
    assert not waiting and listed(s, status="all") == []


def test_an_undo_of_many_leaves_each_as_the_change_before_it_did(s):
    """Which is another one for some of them than for others."""
    made = [ok(s.dispatch("work.create", title=title)) for title in "abcd"]
    ids = a, b, c, d = [one["id"] for one in made]
    before = [show(s, id_) for id_ in ids]
    first, second, third = [
        ok(give(s, operation, *tasks, **given))["undo"]
        for operation, tasks, given in (
            ("set_priority", (a, b), {"priority": "high"}),
            ("set_due", (b, c), {"due": "fri"}),
            ("set_status", (a, b, c, d), {"status": "waiting"}),
        )
    ]
    ok(s.dispatch("work.undo", run_id=third))
    for one in made[:3]:  # each was changed since it was made, and by more than what is undone
        ((what,),) = rows("SELECT what FROM changes WHERE run_id = ?", one["undo"])
        assert json.loads(what)["edits"] == {one["id"]: [0, 1]}
        refused(s.dispatch("work.undo", run_id=one["undo"]), "CHANGED_SINCE")
    ok(s.dispatch("work.undo", run_id=second))
    ok(s.dispatch("work.undo", run_id=first))
    after = [show(s, id_) for id_ in ids]
    assert [{**one, "edit": 0} for one in after] == [{**one, "edit": 0} for one in before]
    for one in made:
        ok(s.dispatch("work.undo", run_id=one["undo"]))
    assert listed(s, status="all") == []
