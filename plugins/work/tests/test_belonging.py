"""What belongs to an initiative, and what changes that: one rule, by whichever door a link is
made."""

from __future__ import annotations

import sys

import pytest

import toft_work
from toft.artifacts.linked import Relink
from toft.testing import act_before, inline_session
from toft_work.catalog import WorkCatalog

from .conftest import (
    artifact,
    done,
    initiative,
    initiatives,
    link,
    listed,
    new,
    ok,
    refused,
    rows,
    set_status,
    show,
    start,
    titles,
    unlink,
)


@pytest.fixture
def billing(s) -> str:
    return start(s, "Billing")


def scope(s, name: str) -> str:
    return ok(s.dispatch("storage.create", scope=name))["id"]


def a_run(s) -> str:
    sql = "SELECT max(id) FROM runs WHERE operation = 'storage.create' AND parent_run_id IS NULL"
    return rows(sql, module="runs")[0][0]


def inside(s, ref: str) -> dict[str, list[str]]:
    one = initiative(s, ref)
    return {
        "tasks": sorted(line["title"] for line in one["tasks"]),
        "things": sorted(line["name"] for line in one["things"]),
        "runs": sorted(line["run_id"] for line in one["runs"]),
    }


def of(s, *things: str) -> list[list[str]]:
    said = ok(s.read("work.initiatives_of", things=list(things)))["things"]
    return [[one["name"] for one in each["initiatives"]] for each in said]


def test_what_is_linked_shows_on_its_page_by_what_it_is(s, billing):
    task, erp = new(s, "Load erp"), scope(s, "erp")
    run = a_run(s)
    said = link(s, billing, task, "erp", f"run:{run[:22]}")
    assert (said["changed"], said["unchanged"], said["dry_run"]) == (3, 0, False)
    assert [(one["type"], one["name"]) for one in said["things"]] == [
        ("task", "Load erp"), ("scope", "erp"), ("run", "storage.create"),
    ]  # fmt: skip
    one = initiative(s, billing)
    assert [(line["id"], line["title"]) for line in one["tasks"]] == [(task, "Load erp")]
    (thing,) = one["things"]
    assert (thing["id"], thing["type"], thing["status"]) == (erp, "scope", "active")
    (line,) = one["runs"]
    assert (line["run_id"], line["operation"], line["status"], line["about"]) == (
        run, "storage.create", "success", "erp",
    )  # fmt: skip
    assert of(s, task, erp, f"run:{run}") == [["Billing"]] * 3
    things = ok(s.read("work.initiative_things", initiative=billing, type="scope"))["things"]
    assert things == [{"id": erp, "type": "scope"}]


def test_a_link_made_by_hand_counts_the_same(s, billing):
    task, erp = new(s, "Load erp"), scope(s, "erp")
    artifact(s, "link", source=task, type="part_of", target=billing)
    artifact(s, "link", source=erp, type="part_of", target=billing)
    run = a_run(s)
    artifact(s, "link", source=billing, type="related_to", target=f"run:{run}")
    assert {key: len(each) for key, each in inside(s, billing).items()} == {
        "tasks": 1, "things": 1, "runs": 1,
    }  # fmt: skip


def test_a_subtask_that_is_put_away_is_none_of_its_task(s, billing):
    task = new(s, "Load erp")
    new(s, "Ask for it", parent=task)
    artifact(s, "set_status", id=new(s, "Look at it", parent=task), status="archived")
    link(s, billing, task)
    assert initiative(s, billing)["tasks"][0]["subtasks"] == 1


def test_what_is_only_near_does_not_belong(s, billing):
    """A subtask of its task, what is linked by another type, and another initiative."""
    task, erp, other = new(s, "Load erp"), scope(s, "erp"), start(s, "Payroll")
    new(s, "Ask for it", parent=task)
    link(s, billing, task)
    artifact(s, "link", source=erp, type="references", target=billing)
    artifact(s, "link", source=billing, type="related_to", target=erp)
    artifact(s, "link", source=other, type="part_of", target=billing)
    artifact(s, "link", source=erp, type="part_of", target=task)
    assert inside(s, billing) == {"tasks": ["Load erp"], "things": [], "runs": []}
    assert initiative(s, billing)["linked_otherwise"] == 3
    assert initiative(s, billing)["tasks"][0]["subtasks"] == 1
    refused(
        s.dispatch("work.initiative_link", initiative=billing, things=[other]),
        "NOT_FOR_AN_INITIATIVE",
    )


def test_a_thing_may_belong_to_several_and_counts_in_each(s, billing):
    other, task = start(s, "Payroll"), new(s, "Load erp")
    link(s, billing, task)
    link(s, other, task)
    assert [one["tasks_open"] for one in initiatives(s)] == [1, 1]
    assert [one["name"] for one in show(s, task)["initiatives"]] == ["Billing", "Payroll"]
    assert listed(s)[0]["initiatives"] == ["Billing", "Payroll"]
    assert titles(s, initiative="Payroll") == ["Load erp"]


def test_instead_takes_it_out_of_the_others_and_undo_puts_it_back(s, billing):
    other, old, task = start(s, "Payroll"), start(s, "Old"), new(s, "Load erp")
    for one in (billing, old):
        link(s, one, task)
    artifact(s, "set_status", id=old, status="archived")
    said = link(s, other, task, instead=True)
    assert said["things"][0]["note"] == "taken out of Billing"
    assert of(s, task) == [["Payroll"]]
    assert inside(s, old)["tasks"] == ["Load erp"]  # one that was put away keeps what it had
    ok(s.dispatch("work.undo", run_id=said["undo"]))
    assert of(s, task) == [["Billing"]]


def test_linking_what_waits_in_the_inbox_sorts_it_and_undo_puts_it_back(s, billing):
    task, erp = new(s, "Load erp"), scope(s, "erp")
    rows("UPDATE artifacts SET unsorted = 1 WHERE id IN (?, ?)", task, erp, module="artifacts")

    def waiting() -> set[str]:
        found = artifact(s, "find", unsorted=True, status="all")["artifacts"]
        return {one["id"] for one in found}

    assert waiting() == {task, erp}
    said = link(s, billing, task, erp)
    assert "sorted" in said["things"][0]["note"] and waiting() == set()
    ok(s.dispatch("work.undo", run_id=said["undo"]))
    assert waiting() == {task, erp} and of(s, task, erp) == [[], []]
    # one that belongs to it already leaves the inbox too
    artifact(s, "link", source=task, type="part_of", target=billing)
    assert link(s, billing, task)["changed"] == 1 and waiting() == {erp}


def test_a_dry_run_says_what_would_change_and_changes_nothing(s, billing):
    task, erp = new(s, "Load erp"), scope(s, "erp")
    link(s, billing, task)
    said = link(s, billing, task, erp, dry_run=True)
    assert (said["changed"], said["unchanged"], said["dry_run"]) == (1, 1, True)
    assert [one["note"] for one in said["things"]] == ["it belongs to it already", None]
    assert "undo" not in said and inside(s, billing)["things"] == []
    assert unlink(s, billing, task, erp, dry_run=True)["changed"] == 1
    assert inside(s, billing)["tasks"] == ["Load erp"]


def test_a_name_that_several_have_is_refused_without_saying_it(s, billing):
    new(s, "Twice")
    new(s, "Twice")
    error = refused(
        s.dispatch("work.initiative_link", initiative=billing, things=["Twice"]),
        "ARTIFACT_ID_AMBIGUOUS",
    )
    assert "Twice" not in error.message and error.hint


def test_all_are_linked_or_none(s, billing):
    task = new(s, "Load erp")
    error = refused(
        s.dispatch("work.initiative_link", initiative=billing, things=[task, "nothing", "x"]),
        "ARTIFACT_NOT_FOUND",
    )
    assert error.message.startswith("thing 2 of 3") and "nothing" not in error.message
    refused(
        s.dispatch("work.initiative_link", initiative=billing, things=[task, "run:01GONE"]),
        "RUN_NOT_FOUND",
    )
    refused(s.dispatch("work.initiative_link", initiative=billing, things=[]), "INVALID_PARAMS")
    assert inside(s, billing)["tasks"] == []


def test_the_same_thing_twice_is_linked_once(s, billing):
    task = new(s, "Load erp")
    assert link(s, billing, task, "load ERP", task)["changed"] == 1
    again = link(s, billing, task)
    assert (again["changed"], again["unchanged"]) == (0, 1) and "undo" not in again
    gone = unlink(s, billing, task, scope(s, "erp"))
    assert (gone["changed"], gone["unchanged"]) == (1, 1)
    assert gone["things"][1]["note"] == "it does not belong to it"
    assert inside(s, billing)["tasks"] == [] and show(s, task)["status"] == "open"


def test_the_next_one_of_a_repeating_task_belongs_to_it_too(s, billing):
    new(s, "Weekly", due="today", repeat="weekly", initiative=billing)
    done(s, "Weekly")
    assert [(one["status"], one["due"]) for one in initiative(s, billing)["tasks"]] == [
        ("open", "2026-12-28"), ("done", "2026-12-21"),
    ]  # fmt: skip


def test_what_is_put_away_in_the_trash_or_gone(s, billing):
    task, erp, raw = new(s, "Load erp"), scope(s, "erp"), scope(s, "raw")
    link(s, billing, task, erp, raw)
    artifact(s, "set_status", id=task, status="archived")
    ok(s.dispatch("storage.trash", scope="erp"))
    artifact(s, "set_status", id=raw, status="archived")
    assert inside(s, billing) == {"tasks": [], "things": ["raw"], "runs": []}
    assert initiatives(s)[0]["tasks_open"] == 0
    trashed = rows("SELECT id FROM trash", module="storage")[0][0]
    ok(s.dispatch("storage.restore", trash_id=trashed))
    assert inside(s, billing)["things"] == ["erp", "raw"]


def test_personal_s_things_belong_to_a_tenant_s_by_the_tenant_s_own_link(s, personal, billing):
    book, mine = new(personal, "Read the book"), start(personal, "Learn Rust")
    link(personal, mine, book)
    link(s, billing, f"personal:{book}")
    (line,) = initiative(s, billing)["tasks"]
    assert (line["id"], line["title"]) == (f"personal:{book}", "personal:Read the book")
    listed_ = {one["id"]: one for one in initiatives(s)}
    assert listed_[billing]["next_id"] == f"personal:{book}"
    assert listed_[f"personal:{mine}"]["tasks_open"] == 1
    assert ok(set_status(s, billing, "done"))["tasks_open"] == 1
    assert [sorted(each) for each in of(s, f"personal:{book}")] == [
        ["Billing", "personal:Learn Rust"]
    ]
    assert of(personal, book) == [["Learn Rust"]]
    # what a tenant links to one of personal's is not personal's
    own = new(s, "Own")
    values = "('01ARZ3NDEKTSV4RRFFQ69G5FAV', ?, 'part_of', ?, '2026', 'owner')"
    into = "links (id, source_id, type, target, created_at, written_by)"
    rows(f"INSERT INTO {into} VALUES {values}", own, f"personal:{mine}", module="artifacts")
    assert [t["id"] for t in initiative(s, f"personal:{mine}")["tasks"]] == [f"personal:{book}"]
    run = rows("SELECT max(id) FROM runs", level="personal", module="runs")[0][0]
    link(personal, mine, f"run:{run}")
    (line,) = initiative(s, f"personal:{mine}")["runs"]
    assert (line["run_id"], line["status"]) == (f"personal:{run}", "success")
    refused(
        s.dispatch("work.initiative_link", initiative=billing, things=[f"personal:run:{run}"]),
        "INVALID_PARAMS",
    )


def test_a_new_task_in_an_initiative_is_undone_with_its_link(s, billing):
    made = ok(s.dispatch("work.create", title="Load erp", initiative="Billing"))
    assert made["initiative"] == "Billing" and of(s, made["id"]) == [["Billing"]]
    ok(s.dispatch("work.undo", run_id=made["undo"]))
    assert inside(s, billing)["tasks"] == [] and initiative(s, billing)["linked_otherwise"] == 0


def test_the_list_of_tasks_keeps_those_of_one_initiative(s, personal, billing):
    first = new(s, "First", initiative=billing, due="today")
    sub = new(s, "Sub", parent=new(s, "Second"))
    link(s, billing, sub)
    mine = start(personal, "Learn Rust")
    new(personal, "Read the book", initiative=mine)
    assert titles(s, initiative=billing) == ["First", "Sub"]
    assert titles(s, initiative="billing", title="fir") == ["First"]
    assert titles(s, initiative="personal:Learn Rust") == ["personal:Read the book"]
    assert titles(s, initiative="personal:Learn Rust", level="tenant") == []
    lines = {line["title"]: line["initiative_ids"] for line in listed(s)}
    assert lines["First"] == [billing] and lines["Second"] == []
    assert lines["personal:Read the book"] == [f"personal:{mine}"]
    refused(s.dispatch("work.list", initiative="nothing"), "INITIATIVE_NOT_FOUND")
    assert first


def test_the_page_the_filter_the_count_and_the_command_agree_on_personal_s_task(
    s, personal, billing
):
    """The list warns that tasks are open and names the command that lists them."""
    for title in ("Read the book", "Read it again"):
        link(s, billing, f"personal:{new(personal, title)}")
    new(s, "Load erp", initiative=billing)
    done(personal, "Read it again")
    page = [task["title"] for task in initiative(s, billing)["tasks"] if not task["closed_at"]]
    assert sorted(page) == ["Load erp", "personal:Read the book"]
    assert sorted(titles(s, initiative=billing)) == sorted(page)  # the filter of the board too
    assert titles(s, initiative=billing, level="personal") == ["personal:Read the book"]
    assert titles(s, initiative=billing, level="tenant") == ["Load erp"]
    assert ok(s.read("work.list", initiative=billing, limit=1))["total"] == 2
    (line,) = [line for line in initiatives(s) if line["id"] == billing]
    assert (line["tasks_open"], initiative(s, billing)["tasks_open"]) == (2, 2)
    ended = set_status(s, billing, "done")
    (warning,) = ended.warnings
    assert warning.message.startswith("2 tasks") and f"--initiative {billing}" in warning.hint
    things = ok(s.read("work.initiative_things", initiative=billing, type="task"))["things"]
    assert len(things) == 3  # done ones too, as `--status all`
    assert len(titles(s, initiative=billing, status="all")) == 3


def test_an_initiative_with_none_of_personal_s_asks_personal_nothing(s, personal, billing):
    new(s, "Load erp", initiative=billing)
    new(personal, "Read the book")
    rows("PRAGMA user_version = 1", level="personal")
    said = s.read("work.list", initiative=billing)
    assert [task["title"] for task in ok(said)["tasks"]] == ["Load erp"] and not said.warnings


def test_a_list_says_when_personal_s_part_of_an_initiative_can_t_be_read(s, personal, billing):
    link(s, billing, f"personal:{new(personal, 'Read the book')}")
    rows("PRAGMA user_version = 1", level="personal", module="artifacts")
    said = s.read("work.list", initiative=billing)
    assert ok(said)["tasks"] == []
    assert [one.code for one in said.warnings] == ["CATALOG_OUTDATED"]
    assert "personal's artifacts are left out" in said.warnings[0].message


def test_a_call_killed_as_it_links_a_new_task_is_taken_back(s, billing, clock, monkeypatch):
    """The link goes with the task's artifact, which repair takes away."""
    from datetime import UTC, datetime, timedelta

    from .conftest import killed_adding

    killed_adding("work.create", title="Half", initiative=billing)
    clock.at = datetime.now(UTC).astimezone() + timedelta(minutes=2)
    ok(s.dispatch("work.doctor", repair=True))
    assert ok(s.dispatch("work.doctor"))["findings"] == []
    assert rows("SELECT * FROM links", module="artifacts") == []


def test_ended_ones_keep_what_belongs_to_them(s, billing):
    task = new(s, "Load erp", initiative=billing)
    ok(set_status(s, billing, "done"))
    assert of(s, task) == [["Billing"]] and inside(s, billing)["tasks"] == ["Load erp"]
    with inline_session(modules=(toft_work.MODULE,)) as window:
        assert inside(window, billing)["tasks"] == ["Load erp"]


def test_in_place_of_the_others_leaves_personal_s_alone(s, personal, billing):
    """A tenant changes none of personal's links, and the note names only what it was taken from."""
    book, other = new(personal, "Read the book"), start(s, "Other")
    link(personal, start(personal, "Learn Rust"), book)
    link(s, billing, f"personal:{book}")
    before = rows("SELECT * FROM links", level="personal", module="artifacts")
    (line,) = link(s, other, f"personal:{book}", instead=True)["things"]
    assert line["note"] == "taken out of Billing"
    assert sorted(of(s, f"personal:{book}")[0]) == ["Other", "personal:Learn Rust"]
    assert rows("SELECT * FROM links", level="personal", module="artifacts") == before


def test_what_belongs_to_it_by_another_s_link_is_left_as_it_is(s, billing):
    first, second = new(s, "First"), new(s, "Second")
    link(s, billing, first)
    rows("UPDATE links SET written_by = 'docs'", module="artifacts")
    before = rows("SELECT * FROM links", module="artifacts")
    said = link(s, billing, first, second)
    assert [line["changes"] for line in said["things"]] == [False, True]
    assert before[0] in rows("SELECT * FROM links", module="artifacts")


def test_the_last_run_is_linked_by_its_word(s, billing):
    erp = scope(s, "erp")
    said = link(s, billing, "run:@last-run")
    assert [line["name"] for line in said["things"]] == ["storage.create"]
    assert inside(s, billing)["runs"] == [a_run(s)] and erp
    # the last one there is now is the link itself: a call never names its own run
    assert [one["name"] for one in link(s, billing, "run:@last-run")["things"]] == [
        "work.initiative_link"
    ]


def test_what_someone_else_took_out_meanwhile_is_not_called_an_undo(s, monkeypatch, billing):
    task = new(s, "Load erp")
    link(s, billing, task)

    def meanwhile():
        with inline_session(modules=(toft_work.MODULE,)) as window:
            unlink(window, billing, task)

    act_before(monkeypatch, Relink, "run", meanwhile)
    error = refused(
        s.dispatch("work.initiative_unlink", initiative=billing, things=[task]), "LINK_GONE"
    )
    assert "undone" not in error.message and "nothing was changed" in error.hint
    assert of(s, task) == [[]]


@pytest.mark.parametrize("step", ["a link", "a goal"])
def test_a_failure_nobody_foresaw_says_no_word_of_the_owner_s(s, monkeypatch, step):
    """The names of what a thing is taken out of, and a goal, before anything is done with them:
    a run's log keeps what is written while it runs, by whatever fails in it."""
    marker = "hunter2-marker"
    former, task = start(s, f"{marker} former"), new(s, "a")
    link(s, former, task)
    other = start(s, "Other")
    if step == "a link":
        cls, method, said = Relink, "run", f"no link to {marker} former"
    else:
        cls, method, said = WorkCatalog, "add", f"no row for {marker} goal"

    def fails(*args, **kwargs):
        print(said, file=sys.stderr)
        raise RuntimeError(said)

    with monkeypatch.context() as patch:
        patch.setattr(cls, method, fails)
        if step == "a link":
            failed = s.dispatch("work.initiative_link", initiative=other, things=[task],
                                instead=True)  # fmt: skip
        else:
            failed = s.dispatch("work.initiative_create", name="New", goal=f"{marker} goal")
    assert not failed.ok and marker not in str(failed.errors)
    kept = rows("SELECT params_json || coalesce(result_json, '') FROM runs", module="runs")
    logs = rows("SELECT text FROM logs", module="runs")
    assert any("<redacted>" in text for (text,) in logs)
    kept += logs
    assert not any(marker in one for (one,) in kept)
