"""When an initiative moved last and what moved it, and the lists that say so."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta

import pytest

from toft.core import ages
from toft.core.ages import stamp
from toft.core.ids import made_at, new_id

from .conftest import (
    OSLO,
    artifact,
    done,
    initiative,
    initiatives,
    link,
    new,
    ok,
    refused,
    rows,
    set_status,
    start,
    titles,
    unlink,
)


@pytest.fixture(autouse=True)
def oslo(monkeypatch):
    monkeypatch.setattr("toft_work.clock.here", lambda at: at.astimezone(OSLO))


@pytest.fixture
def billing(s) -> str:
    return start(s, "Billing")


def moved(s, ref: str) -> str:
    """What moved it last, as its page and the list say it: both the same."""
    one = initiative(s, ref)
    line = next(line for line in initiatives(s, archived=True) if line["id"] == one["id"])
    assert [line[k] for k in ("moved", "moved_at", "quiet", "quiet_days")] == [
        one[k] for k in ("moved", "moved_at", "quiet", "quiet_days")
    ]
    assert one["moves"][0]["what"] == one["moved"] and one["moves"][0]["at"] == one["moved_at"]
    return one["moved"]


def a_run(operation: str, *changed: str, status: str = "success", at: str | None = None,
          status_: str | None = None, **report) -> str:  # fmt: skip
    """A run of another module's, as run history keeps it."""
    id_, at = new_id(), at or stamp(ages.now())
    said = json.dumps({"report": {"changed": 1, "status": status_, **report}})
    rows(
        "INSERT INTO runs (id, operation, module, safety_tier, level, status, started_at, "
        "finished_at, params_json, result_json, artifacts_json) VALUES (?, ?, ?, 'S1', 'tenant', "
        "?, ?, ?, '{}', ?, ?)",
        id_, operation, operation.split(".")[0], status, at, at, said, json.dumps(changed),
        module="runs",
    )  # fmt: skip
    return id_


def test_each_kind_of_work_moves_it(s, clock, billing):
    assert moved(s, billing) == "Made"
    task = new(s, "Load erp", initiative=billing)
    assert moved(s, billing) == "“Load erp” was added"
    ok(s.dispatch("work.add", line="Pay the last one fri", initiative=billing))
    assert moved(s, billing) == "“Pay the last one” was added"
    ok(s.dispatch("work.update", task=task, due="fri"))
    assert moved(s, billing) == "“Load erp” changed"
    ok(s.dispatch("work.set_status", status="waiting", tasks=[task], waiting_for="the DBA"))
    assert moved(s, billing) == "“Load erp” waits"
    ok(s.dispatch("work.initiative_update", initiative=billing, end="fri"))
    assert moved(s, billing) == "Its goal or its dates changed"
    ok(set_status(s, billing, "paused"))
    assert moved(s, billing) == "Set to paused"
    run = a_run("dataset.write", scope := ok(s.dispatch("storage.create", scope="erp"))["id"])
    assert moved(s, billing) == "Set to paused"  # it is linked to nothing yet
    clock.move(seconds=1)
    link(s, billing, "erp")
    assert moved(s, billing) == "erp belongs to it now"
    assert [one["run_id"] for one in initiative(s, billing)["moves"]].count(run) == 1
    a_run("pipeline.run", scope, status="failed")
    assert moved(s, billing) == "erp failed (pipeline.run)"
    a_run("pipeline.run", scope)
    assert moved(s, billing) == "erp ran"


def test_what_was_linked_together_is_one_move(s, clock, billing):
    others = [new(s, title) for title in "abc"]
    clock.move(seconds=1)
    link(s, billing, *others)
    assert moved(s, billing) == "“a” and 2 more belong to it now"
    ok(s.dispatch("work.set_status", status="done", tasks=others))
    assert moved(s, billing) == "“a” and 2 more are done"
    run = rows("SELECT max(id) FROM runs", module="runs")[0][0]
    clock.move(seconds=1)
    link(s, billing, f"run:{run}")
    assert moved(s, billing) == "A run belongs to it now"


def test_a_task_that_repeats_is_done_once(s, billing):
    new(s, "Weekly", due="today", repeat="weekly", initiative=billing)
    done(s, "Weekly")
    assert moved(s, billing) == "“Weekly” is done"


def test_a_subtask_s_work_moves_the_initiative_of_its_task(s, billing):
    """As the mockup has it: "Run 11 to 20 November is done", a subtask of Backfill."""
    task = new(s, "Backfill", initiative=billing)
    sub = new(s, "Run 11 to 20 November", parent=task)
    assert moved(s, billing) == "“Run 11 to 20 November” was added"
    done(s, sub)
    assert moved(s, billing) == "“Run 11 to 20 November” is done"
    ok(s.dispatch("work.update", task=sub, due="fri"))
    assert moved(s, billing) == "“Run 11 to 20 November” changed"
    page = initiative(s, billing)
    assert [one["title"] for one in page["tasks"]] == ["Backfill"] and page["tasks_open"] == 1
    (line,) = initiatives(s)
    assert (line["tasks_open"], line["things"]) == (1, 1)  # it is no task of the initiative
    assert titles(s, initiative=billing) == ["Backfill"]
    was = page["moves"]
    ok(s.dispatch("work.update", task=sub, title="Run 21 to 30 November"))  # upkeep, as a task's
    after = initiative(s, billing)["moves"]
    assert [one["run_id"] for one in after] == [one["run_id"] for one in was]
    assert after[0]["what"] == "“Run 21 to 30 November” changed"  # by the title it has


def test_a_quiet_initiative_is_quiet_no_more_when_a_subtask_is_done(s, billing, clock):
    sub = new(s, "Part", parent=new(s, "Backfill", initiative=billing))
    clock.move(days=7)
    assert initiatives(s)[0]["quiet"]
    a_run("work.set_status", sub, at=stamp(clock.at), status_="done")
    (line,) = initiatives(s)
    assert (line["moved"], line["quiet"], line["quiet_days"]) == ("“Part” is done", False, 0)


def test_a_subtask_that_belongs_itself_moves_it_once(s, billing):
    task = new(s, "Backfill", initiative=billing)
    sub, other = new(s, "One", parent=task), new(s, "Two", parent=task)
    link(s, billing, sub)
    ok(s.dispatch("work.set_status", status="done", tasks=[sub, task]))
    assert moved(s, billing) == "“Backfill” and 1 more are done"
    done(s, other, sub)
    moves = [one["what"] for one in initiative(s, billing)["moves"]]
    assert moves[:2] == ["“Two” is done", "“Backfill” and 1 more are done"]


def test_a_subtask_counts_where_it_is_now(s, billing):
    other = start(s, "Payroll")
    here, there = new(s, "Backfill", initiative=billing), new(s, "Pay", initiative=other)
    sub = new(s, "Part", parent=here)
    done(s, sub)
    assert (moved(s, billing), moved(s, other)) == ("“Part” is done", "“Pay” was added")
    ok(s.dispatch("work.update", task=sub, parent=there))
    assert (moved(s, billing), moved(s, other)) == ("“Backfill” was added", "“Part” changed")
    ok(s.dispatch("work.set_status", status="open", tasks=[sub]))
    assert moved(s, billing) == "“Backfill” was added"
    ok(s.dispatch("work.update", task=sub, parent="none"))
    assert moved(s, other) == "“Pay” was added"


def test_a_subtask_of_personal_s_moves_a_tenant_s_initiative(s, personal, billing):
    task = new(personal, "Read the book")
    link(s, billing, f"personal:{task}")
    sub = new(personal, "Chapter 9", parent=task)
    done(personal, sub)
    assert moved(s, billing) == "“Chapter 9” is done"


def test_upkeep_moves_nothing(s, clock, billing):
    task = new(s, "Load erp", initiative=billing)
    ok(s.dispatch("storage.create", scope="erp"))
    clock.move(seconds=1)
    link(s, billing, "erp")
    was = initiative(s, billing)["moved_at"]
    ok(s.dispatch("work.update", task=task, title="Load erp again"))
    ok(s.dispatch("work.initiative_update", initiative=billing, name="Billing, again"))
    ok(s.dispatch("work.set_status", status="open", tasks=[task]))  # it is open
    artifact(s, "tag", id=task, tags=["x"])
    for status in ("archived", "active"):
        artifact(s, "set_status", id=task, status=status)
    ok(s.dispatch("work.doctor", repair=True))
    ok(s.dispatch("storage.trash", scope="erp"))
    trashed = rows("SELECT id FROM trash", module="storage")[0][0]
    ok(s.dispatch("storage.restore", trash_id=trashed))
    link(s, billing, new(s, "Another"), dry_run=True)
    assert initiative(s, billing)["moved_at"] == was
    assert moved(s, billing) == "erp belongs to it now"


@pytest.mark.parametrize(
    "operation",
    ["storage.doctor", "storage.sync_artifact", "storage.restore", "docs.rename", "dataset.gc",
     "artifacts.describe", "backup.restore", "runtimes.env_add"],
)  # fmt: skip
def test_upkeep_of_another_module_moves_nothing(s, clock, billing, operation):
    scope = ok(s.dispatch("storage.create", scope="erp"))["id"]
    clock.move(seconds=1)
    link(s, billing, scope)
    a_run(operation, scope)
    assert moved(s, billing) == "erp belongs to it now"
    a_run("dataset.write", scope)  # what is work on it does
    assert moved(s, billing) == "erp was written"


def test_a_change_that_was_undone_moved_nothing(s, billing):
    new(s, "Load erp", initiative=billing)
    run = ok(s.dispatch("work.set_status", status="done", tasks=["Load erp"]))["undo"]
    assert moved(s, billing) == "“Load erp” is done"
    ok(s.dispatch("work.undo", run_id=run))
    assert moved(s, billing) == "“Load erp” was added"


def test_what_is_taken_out_takes_its_moves_along(s, clock, billing):
    task = new(s, "Load erp", initiative=billing)
    unlink(s, billing, task)
    assert moved(s, billing) == "Made"
    clock.move(seconds=1)
    payroll = start(s, "Payroll")
    clock.move(seconds=1)
    link(s, payroll, task)  # what happened to it before comes along
    assert [one["what"] for one in initiative(s, "Payroll")["moves"]] == [
        "“Load erp” belongs to it now", "Made", "“Load erp” was added",
    ]  # fmt: skip


def test_history_that_was_lost_leaves_the_day_it_was_made_and_its_links(s, billing):
    rows("DELETE FROM runs", module="runs")
    assert moved(s, billing) == "Made"
    link(s, billing, new(s, "Load erp"))
    rows("DELETE FROM runs", module="runs")
    assert moved(s, billing) == "“Load erp” belongs to it now"


@pytest.mark.parametrize(
    ("at", "days"),
    [
        ("2026-12-21T07:59", 0),
        ("2026-12-15T00:00", 6),
        ("2026-12-14T23:59", 7),
        ("2026-12-14T00:00", 7),
        ("2026-11-21T09:00", 30),
        ("2026-12-22T09:00", 0),  # a clock that was set back
    ],
)
def test_seven_days_are_the_owner_s_own(s, billing, at, days):
    rows("DELETE FROM runs", module="runs")
    a_run("work.initiative_update", billing, at=stamp(datetime.fromisoformat(f"{at}+01:00")))
    (line,) = initiatives(s)
    assert (line["quiet_days"], line["quiet"]) == (days, days >= 7)
    for status in ("paused", "done", "dropped"):  # nothing is expected of these
        closed = None if status == "paused" else "2026-12-20"
        rows("UPDATE initiatives SET status = ?, closed_at = ?", status, closed)
        assert initiatives(s)[0]["quiet"] is False and initiative(s, billing)["quiet"] is False
    rows("UPDATE initiatives SET status = 'active', closed_at = NULL")
    artifact(s, "set_status", id=billing, status="archived")
    rows("DELETE FROM runs WHERE module = 'artifacts'", module="runs")
    assert initiative(s, billing)["quiet"] is False


def test_the_page_gives_the_last_seven(s, billing):
    for title in "abcdefghi":
        new(s, title, initiative=billing)
    assert [one["what"][1] for one in initiative(s, billing)["moves"]] == list("ihgfedc")


def test_the_list_is_by_status_and_the_last_to_move_first(s):
    ids = {name: start(s, name) for name in ("a", "b", "c", "d", "e")}
    ok(set_status(s, ids["b"], "done"))
    ok(set_status(s, ids["d"], "paused"))
    ok(set_status(s, ids["e"], "dropped"))
    new(s, "x", initiative=ids["a"])
    assert [one["name"] for one in initiatives(s)] == ["a", "c", "d", "b", "e"]
    said = ok(s.dispatch("work.initiatives", status="active", limit=1))
    assert [one["name"] for one in said["initiatives"]] == ["a"] and said["total"] == 2
    assert said["counts"] == {"active": 2, "paused": 1, "done": 1, "dropped": 1, "archived": 0}
    assert [one["name"] for one in initiatives(s, name="C")] == ["c"]
    refused(s.dispatch("work.initiatives", limit=0), "INVALID_PARAMS")
    artifact(s, "set_status", id=ids["a"], status="archived")
    counts = ok(s.dispatch("work.initiative_counts"))
    assert counts == {"active": 1, "paused": 1, "done": 1, "dropped": 1, "archived": 1}


def test_what_comes_next_is_the_soonest_and_what_waits_is_last(s, billing):
    (line,) = initiatives(s)
    assert (line["next"], line["tasks_open"], line["things"]) == (None, 0, 0)
    new(s, "waits", initiative=billing, due="18 dec 2026")
    ok(s.dispatch("work.set_status", status="waiting", tasks=["waits"], waiting_for="the DBA"))
    (line,) = initiatives(s)
    assert (line["next"], line["next_status"], line["waiting_for"]) == (
        "waits",
        "waiting",
        "the DBA",
    )
    assert (line["next_late"], line["next_to_chase"], line["tasks_late"]) == (False, True, 0)
    new(s, "late", initiative=billing, due="18 dec 2026")
    (line,) = initiatives(s)
    assert (line["next_late"], line["next_to_chase"], line["tasks_late"]) == (True, False, 1)
    done(s, "late")
    new(s, "no day", initiative=billing, priority="high")
    new(s, "low", initiative=billing, due="fri", priority="low")
    new(s, "high", initiative=billing, due="fri", priority="high")
    ok(s.dispatch("work.set_status", status="dropped", tasks=[new(s, "gone", initiative=billing)]))
    (line,) = initiatives(s)
    assert (line["next"], line["next_due"], line["next_late"]) == ("high", "2026-12-25", False)
    assert (line["tasks_open"], line["tasks_waiting"], line["tasks_late"]) == (4, 1, 0)
    assert line["things"] == 6
    one = initiative(s, billing)
    left = [task["title"] for task in one["tasks"] if task["closed_at"] is None]
    assert left == ["high", "low", "no day", "waits"] and len(one["tasks"]) == 6
    assert (one["tasks_open"], one["tasks_waiting"], one["tasks_late"]) == (4, 1, 0)
    assert [task["title"] for task in one["tasks"] if task["to_chase"]] == ["waits"]
    assert not any(task["late"] for task in one["tasks"])


def test_the_names_complete_those_that_go_on_first(s, personal):
    for name in ("Zeta", "alpha", "beta"):
        start(s, name)
    start(personal, "Learn Rust")
    ok(set_status(s, "alpha", "done"))
    artifact(s, "set_status", id=initiative(s, "beta")["id"], status="archived")
    said = ok(s.read("work.initiative_names"))["initiatives"]
    assert [(one["name"], one["level"]) for one in said] == [
        ("Zeta", "tenant"), ("alpha", "tenant"), ("personal:Learn Rust", "personal"),
    ]  # fmt: skip
    said = ok(s.read("work.initiative_names", typed="personal:le"))["initiatives"]
    assert [one["name"] for one in said] == ["personal:Learn Rust"]


def filled(s, initiatives_: int, things: int) -> list[str]:
    """That many initiatives with as many tasks each, ten subtasks in every tenth of those, and
    three runs for every task and subtask."""
    owned = [start(s, f"Initiative {n}") for n in range(initiatives_)]
    tasks, made = [], stamp(datetime.now(OSLO) - timedelta(days=30))
    now = stamp(datetime.now(OSLO) + timedelta(seconds=1))  # after they were made
    for ref in owned:
        tasks += [(new_id(), ref, n) for n in range(things)]
    parts = [(new_id(), id_) for id_, _, n in tasks if n % 10 == 0 for _ in range(10)]
    every = [id_ for id_, *_ in (*tasks, *parts)]
    many("artifacts",
         "INSERT INTO artifacts (id, type, module, name, name_key, created_at, updated_at) "
         "VALUES (?, 'task', 'work', ?, ?, ?, ?)",
         [(id_, f"Task {id_}", f"task {id_}", made, made) for id_ in every])  # fmt: skip
    many("artifacts",
         "INSERT INTO links (id, source_id, type, target, created_at, written_by) "
         "VALUES (?, ?, 'part_of', ?, ?, 'owner')",
         [(new_id(), id_, ref, made) for id_, ref, _ in tasks])  # fmt: skip
    many("work", "INSERT INTO tasks (id, due) VALUES (?, '2026-12-24')", [(t[0],) for t in tasks])
    many("work", "INSERT INTO tasks (id, parent_id) VALUES (?, ?)", parts)
    many("runs",
         "INSERT INTO runs (id, operation, module, safety_tier, level, status, started_at, "
         "finished_at, params_json, result_json, artifacts_json) VALUES (?, 'work.update', 'work', "
         "'S1', 'tenant', 'success', ?, ?, '{}', '{\"report\": {\"changed\": true}}', ?)",
         [(new_id(), made, now, json.dumps([id_])) for id_ in every * 3])  # fmt: skip
    return owned


def many(module: str, sql: str, values: list[tuple]) -> None:
    import sqlite3
    from contextlib import closing

    from .conftest import catalog_file

    with closing(sqlite3.connect(catalog_file("t", module))) as con, con:
        con.executemany(sql, values)


def test_a_list_of_fifty_with_a_hundred_things_each_is_read_at_once(s):
    """0.5 s on the machine this was written on; a read for each initiative or thing takes far
    longer than what is let here."""
    owned = filled(s, 50, 100)
    began = time.perf_counter()
    lines = initiatives(s)
    took = time.perf_counter() - began
    print(f"{took:.2f} s")
    assert len(lines) == 50 and {line["tasks_open"] for line in lines} == {100}
    assert {line["moved"][-7:] for line in lines} == {"changed"}
    assert took < 10
    began = time.perf_counter()
    assert len(initiative(s, owned[0])["tasks"]) == 100
    print(f"{time.perf_counter() - began:.2f} s")


def test_no_read_records_a_run(s, billing):
    before = rows("SELECT count(*) FROM runs", module="runs")
    initiatives(s)
    initiative(s, billing)
    for operation, params in (
        ("initiative_counts", {}),
        ("initiative_names", {}),
        ("initiatives_of", {"things": [billing]}),
        ("initiative_things", {"initiative": billing}),
    ):
        ok(s.dispatch(f"work.{operation}", **params))
    assert rows("SELECT count(*) FROM runs", module="runs") == before


def test_one_that_history_and_links_say_nothing_of_moved_when_it_was_made(s):
    billing = start(s, "Billing")
    rows("DELETE FROM runs", module="runs")
    rows("DELETE FROM touched", module="runs")
    page = initiative(s, billing)
    (line,) = page["moves"]
    assert (line["what"], line["run_id"]) == ("Made", None)
    assert line["at"] == stamp(made_at(billing))  # which is on the computer's clock
