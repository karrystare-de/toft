"""schedule.undo: one change is taken back whole, and nothing else."""

from __future__ import annotations

import random
import sqlite3
from collections import Counter
from contextlib import closing

import pytest

from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.testing import inline_session

from .conftest import (
    MODULES,
    everything,
    listed,
    new,
    ok,
    refused,
    remove,
    rows,
    seen,
    show,
    undo,
    update,
)

RULES = ("daily", "FREQ=WEEKLY;BYDAY=MO,TH", "FREQ=MONTHLY;BYMONTHDAY=-1", "FREQ=DAILY;COUNT=40",
         "FREQ=WEEKLY;BYDAY=TU;UNTIL=20270601", "none")  # fmt: skip


class Plan(Handler):
    """Another module's operation, which makes an entry."""

    name = "other.plan"
    module = "other"
    params_cls = Params
    safety_tier = "S1"

    def on_handle(self, request: Request[Params]) -> Outcome:
        made = self.context.dispatch("schedule.create", title="Talk", day="fri", at="9")
        return Outcome(report=dict(made.report))


OTHER = ModuleSpec("other", ModuleConfig, (Plan,))


@pytest.fixture
def daily(s) -> str:
    return new(s, "Stand-up", "21 Dec", at="9:30", length="15 min", repeat="daily")


def test_each_change_is_taken_back_whole_one_after_the_other(s, clock):
    """Any changes in any order, undone from the last to the first: the catalogs are each time as
    they were, to the last column, and so is when each artifact was last changed."""
    chance = random.Random(65)
    entry = new(s, "It", "21 Dec", repeat="daily")
    before, made = [], []
    for step in range(44):
        clock.later(seconds=2)
        line = [one for one in listed(s, "2026-12-14..2027-02-28") if one["id"] == entry]
        which = {"every": True}
        if line and chance.random() < 0.5:
            which = {"on": chance.choice(line)["on"], "every": chance.random() < 0.3}
        change = chance.choice(
            [{"title": f"Title {step}"}, {"at": f"{chance.randrange(24)}:15"}, {"day": "26 Dec"},
             {"length": f"{chance.randrange(1, 9)} h"}, {"kind": "time_block"}, {"all_day": True},
             {"description": f"Text {step}"}, {"repeat": chance.choice(RULES)},
             {"free": chance.random() < 0.5}, "remove"]
        )  # fmt: skip
        held = everything()
        if change == "remove":
            result = s.dispatch("schedule.remove", entry=entry, **(which if line else {}))
        else:
            result = s.dispatch("schedule.update", entry=entry, **which, **change)
        if result.report.get("undo"):
            before.append(held)
            made.append(result.report)
            if change != "remove":  # the answer names one that is there
                of_day = listed(s, result.report["day"])
                assert result.report["start"] in [one["start"] for one in of_day]
        if show(s, entry)["removed"]:
            undo(s, made.pop())
            assert everything() == before.pop()
    assert len(made) > 20
    while made:
        undo(s, made.pop())
        assert everything() == before.pop()


@pytest.mark.parametrize("seed", range(6))
def test_every_one_takes_the_named_day_along_and_moves_no_other_by_itself(s, clock, seed):
    """Whatever became of a series and its days before: the day that every one is changed from is
    where it was put, and each other day with a time of its own is where it was."""
    chance = random.Random(seed)
    entry = new(s, "It", "21 Dec", repeat=chance.choice(RULES[:-1]))
    own_times = "SELECT start, zone, length FROM days WHERE start IS NOT NULL"
    done = 0
    for _ in range(30):
        clock.later(seconds=2)
        line = [one for one in listed(s, "2026-12-14..2027-02-28") if one["id"] == entry]
        if not line:
            break
        one = chance.choice(line)
        day, at = f"2026-12-{chance.randrange(20, 31)}", f"{chance.randrange(10, 20)}:15"
        if chance.random() < 0.5:
            change = chance.choice([{"day": day}, {"at": at}, {"day": day, "at": at},
                                    {"kind": "deadline"}, {"all_day": True}])  # fmt: skip
            s.dispatch("schedule.update", entry=entry, on=one["on"], **change)
            continue
        change = chance.choice([{"day": day}, {"at": at}, {"day": day, "at": at}])
        was = one["start"] if one["changed"] else None
        before = Counter(start for start, *_ in rows(own_times))
        result = s.dispatch("schedule.update", entry=entry, on=one["on"], every=True, **change)
        if not result.ok:  # no rule has the days they would be on
            continue
        done += 1
        assert (result.report["day"], result.report["at"]) == (
            change.get("day", one["day"]), change.get("at", one["at"]),
        )  # fmt: skip
        assert result.report["start"] in [each["start"] for each in listed(s, result.report["day"])]
        kept = before - Counter([was[:16]] if was else [])
        assert kept <= Counter(start for start, *_ in rows(own_times))
    assert done > 3


def test_a_change_of_something_else_stays(s):
    id_ = new(s)
    moved = update(s, id_, at="16:00")
    update(s, id_, title="Grants", description="Room 4")
    undo(s, moved)
    shown = show(s, id_)
    assert (shown["title"], shown["at"], shown["description"]) == ("Grants", "14:30", "Room 4")


def test_what_takes_no_time_takes_it_again(s, daily):
    before = everything()
    free = update(s, daily, every=True, free=True)
    again = update(s, daily, every=True, free=False)
    error = refused(s.dispatch("schedule.undo", run_id=free["undo"]), "CHANGED_SINCE")
    assert "whether it takes time was changed again" in error.message
    undo(s, again)
    undo(s, free)
    assert everything() == before


def test_a_later_change_of_the_same_thing_is_not_taken_back(s, daily):
    first = update(s, daily, every=True, at="10:00")
    second = update(s, daily, every=True, at="11:00")
    refused(s.dispatch("schedule.undo", run_id=first["undo"]), "CHANGED_SINCE")
    undo(s, second)
    undo(s, first)
    assert show(s, daily)["at"] == "09:30"
    refused(s.dispatch("schedule.undo", run_id=first["undo"]), "CHANGE_NOT_FOUND")


def test_a_day_that_was_changed_later_is_not_moved_by_an_undo(s, daily):
    """The series was moved, and then a day of it: undoing the first would put the day that was
    changed under another date, and another day would be the changed one."""
    moved = update(s, daily, on="21 Dec", every=True, day="22 Dec")
    update(s, daily, on="24 Dec", at="12:00")
    before = seen(s)
    refused(s.dispatch("schedule.undo", run_id=moved["undo"]), "CHANGED_SINCE")
    assert seen(s) == before


def test_two_days_are_undone_each_by_itself(s, daily):
    one = update(s, daily, on="22 Dec", at="12:00")
    remove(s, daily, on="23 Dec")
    undo(s, one)
    assert [line[8:16] for line in seen(s)][:3] == ["21 09:30", "22 09:30", "24 09:30"]


def test_a_removed_series_comes_back_with_its_changed_days(s, daily):
    update(s, daily, on="22 Dec", at="12:00")
    before = everything()
    gone = remove(s, daily, every=True)
    assert seen(s) == []
    undo(s, gone)
    assert everything() == before


def test_an_entry_that_was_worked_on_is_not_taken_away_by_an_undo_of_its_making(s):
    made = ok(s.dispatch("schedule.create", title="Talk", day="fri", at="9"))
    for change in (
        lambda: s.dispatch("artifacts.tag", id=made["id"], tags=["ops"]),
        lambda: s.dispatch("schedule.update", entry=made["id"], at="10"),
    ):
        ok(change())
        error = refused(s.dispatch("schedule.undo", run_id=made["undo"]), "CHANGED_SINCE")
        assert f"toft schedule remove {made['id']}" in error.hint
    assert len(listed(s)) == 1


def test_an_undo_of_a_title_or_of_a_removal_that_someone_changed_since(s):
    id_ = new(s, "One")
    named = update(s, id_, title="Two")
    last = update(s, id_, title="Three")
    refused(s.dispatch("schedule.undo", run_id=named["undo"]), "CHANGED_SINCE")
    gone = remove(s, id_)
    refused(s.dispatch("schedule.undo", run_id=last["undo"]), "ENTRY_REMOVED")
    ok(s.dispatch("artifacts.set_status", id=id_, status="active"))
    refused(s.dispatch("schedule.undo", run_id=gone["undo"]), "CHANGED_SINCE")


def test_links_that_are_gone_since_are_told(s):
    new(s, "The plan")
    other = new(s, "The notes")
    id_ = new(s, "Talk", about=["The plan"])
    changed = update(s, id_, about=["The notes"], at="16:00")
    link = next(one for one in show(s, id_)["links"] if one["id"] == other)
    ok(s.dispatch("artifacts.unlink", link_id=link["link_id"]))
    result = s.dispatch("schedule.undo", run_id=changed["undo"])
    assert [w.code for w in result.warnings] == ["LINKS_CHANGED"]
    assert show(s, id_)["at"] == "14:30"
    assert [one["name"] for one in show(s, id_)["links"]] == ["The plan"]
    assert rows("SELECT * FROM begun") == []


def on_the_disk() -> bytes:
    """All that the schedule's catalog has in its files, the write-ahead log too."""
    folder = toft_home() / "tenants" / "t" / "catalogs"
    return b"".join(file.read_bytes() for file in sorted(folder.glob("schedule.sqlite*"))
                    if not file.name.endswith("-shm"))  # fmt: skip


def test_a_change_can_be_undone_for_an_hour(s, clock):
    id_ = new(s, description="Distinctive secret by mistake")
    changed = update(s, id_, description="Nothing")
    assert len(ok(s.dispatch("schedule.undoable"))["changes"]) == 2
    clock.later(minutes=61)
    refused(s.dispatch("schedule.undo", run_id=changed["undo"]), "CHANGE_NOT_FOUND")
    assert ok(s.dispatch("schedule.undoable"))["changes"] == []
    file = toft_home() / "tenants" / "t" / "catalogs" / "schedule.sqlite"
    with closing(sqlite3.connect(file)) as other:  # as a console has: so SQLite keeps its log
        other.execute("SELECT * FROM entries").fetchall()
        assert b"Distinctive" in on_the_disk()
        update(s, id_, at="16:00")
        assert b"Distinctive" not in on_the_disk()  # nor in what SQLite writes beside the file
    assert "Distinctive" not in str(rows("SELECT * FROM changes"))


def test_what_another_module_asked_for_is_that_module_s_to_undo(s):
    with inline_session(modules=(*MODULES, OTHER)) as other:
        made = ok(other.dispatch("other.plan"))
    assert "undo" not in made and len(listed(s)) == 1
    assert ok(s.dispatch("schedule.undoable"))["changes"] == []


def test_what_can_be_undone_names_its_entry(s, daily):
    gone = remove(s, daily, on="22 Dec")
    kept = ok(s.dispatch("schedule.undoable"))["changes"]
    assert [(one["run_id"], one["operation"], one["artifact"]) for one in kept][0] == (
        gone["undo"], "schedule.remove", daily,
    )  # fmt: skip
