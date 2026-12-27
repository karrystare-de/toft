"""`work.create_for`: the first tasks of something new, made for the module that makes it, all of
them or none."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest

import toft_work
from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.undo_store import CHANGES_KEPT
from toft.dispatch import HandlerContext
from toft.session import Session
from toft.testing import inline_session
from toft_work.catalog import WorkCatalog
from toft_work.params import AT_ONCE

from .conftest import (
    MAKER,
    catalog_file,
    link,
    listed,
    new,
    ok,
    refused,
    start,
    titles,
    unlink,
)

RUN = "01K0000000000000000000RVN1"
TWO = [{"title": "Who owns the entry?", "description": "Ask Ana"}, {"title": "Which reader?"}]


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_work.MODULE, MAKER)) as session:
        yield session


@pytest.fixture
def project(s) -> str:
    """The id of a thing that another module made."""
    made = s.dispatch(
        "maker.call", op="artifacts.register", args={"type": "made", "name": "orders"}
    )
    return ok(made)["id"]


def create(s: Session, thing: str, tasks: Any = TWO, **params: Any) -> ExecutionResult:
    args = {"thing": thing, "tasks": tasks, "change": RUN, **params}
    return s.dispatch("maker.call", op="work.create_for", args=args)


def links(s: Session, id_: str) -> set[tuple[str, str, str]]:
    found = ok(s.dispatch("artifacts.linked", ids=[id_]))["links"]
    return {(one["type"], one["direction"], one["name"]) for one in found}


def test_each_is_part_of_the_thing_and_belongs_to_the_initiatives_with_it(s, project):
    billing = start(s, "Billing")
    made = ok(create(s, project, initiatives=[billing]))
    each = [ok(s.dispatch("work.show", task=one["id"]))["title"] for one in made["tasks"]]
    assert each == [one["title"] for one in TWO]  # the ids are in their order
    first = made["tasks"][0]["id"]
    assert ok(s.dispatch("work.show", task=first))["description"] == "Ask Ana"
    assert links(s, first) == {("part_of", "->", "orders"), ("part_of", "->", "Billing")}
    assert ("part_of", "->", "Billing") in links(s, project)
    assert [one["status"] for one in listed(s)] == ["open"] * 2


def test_a_task_may_have_a_day_a_priority_and_tags(s, project):
    given = {"title": "Ask", "due": "2026-12-18", "priority": "high", "tags": "oracle,urgent"}
    (made,) = ok(create(s, project, [given]))["tasks"]
    said = ok(s.dispatch("work.show", task=made["id"]))
    assert (said["due"], said["priority"], said["tags"]) == (
        "2026-12-18", "high", ["oracle", "urgent"],
    )  # fmt: skip


def test_with_no_task_the_thing_alone_belongs(s, project):
    assert ok(create(s, project, [], initiatives=[start(s, "Billing")]))["tasks"] == []
    assert links(s, project) == {("part_of", "->", "Billing")} and titles(s) == []
    assert ok(create(s, project, []))["made"] == 0


@pytest.mark.parametrize(
    ("bad", "code"),
    [
        ({"title": "personal:Mine"}, "PERSONAL_READ_ONLY"),
        ({"title": ""}, "INVALID_PARAMS"),
        ({"title": "Ask", "description": "password=Hunter2-Zx91-marker"}, "SECRET_IN_TEXT"),
        ({"title": "Ask", "due": "today"}, "INVALID_PARAMS"),
        ({"title": "Ask", "priority": "urgent"}, "INVALID_PARAMS"),
        ({"title": "Ask", "tags": "oracle//scn"}, "INVALID_PARAMS"),
        ({"title": "Ask", "repeat": "weekly"}, "INVALID_PARAMS"),
        ({"description": "Ask"}, "INVALID_PARAMS"),
    ],
)
@pytest.mark.parametrize("dry_run", [True, False])
def test_one_that_is_no_task_refuses_all_and_says_which(s, project, bad, code, dry_run):
    e = refused(create(s, project, [*TWO, bad], dry_run=dry_run), code)
    assert e.message.startswith("task 3 of 3: ") and "Hunter2" not in e.message + e.hint
    assert titles(s) == [] and links(s, project) == set()


def test_a_dry_run_makes_none(s, project):
    said = ok(create(s, project, dry_run=True))
    assert (said["made"], said["tasks"], said["dry_run"]) == (2, [], True)
    assert titles(s) == []


def test_an_initiative_that_takes_no_change_refuses_all(s, project):
    billing = start(s, "Billing")
    ok(s.dispatch("artifacts.set_status", id=billing, status="archived"))
    refused(create(s, project, initiatives=[billing]), "INITIATIVE_ARCHIVED")
    assert titles(s) == []


def undo(s: Session, **params: Any) -> ExecutionResult:
    return s.dispatch("maker.call", op="work.undo_for", args={"change": RUN, **params})


def begun() -> list[Any]:
    """The changes that stopped halfway, as work's catalog has them."""
    with WorkCatalog(catalog_file()) as catalog:
        return catalog.begun()


def test_its_change_is_taken_back_by_the_run_it_names(s, project):
    mine = new(s, "Mine")
    made = [one["id"] for one in ok(create(s, project))["tasks"]]
    asked = ok(undo(s, dry_run=True))
    assert (asked["removed"], asked["stay"]) == (made, []) and len(titles(s)) == 3
    assert ok(undo(s))["removed"] == made
    assert [one["id"] for one in listed(s)] == [mine] and links(s, project) == set()
    assert ok(undo(s))["removed"] == []  # there is nothing of it any more


@pytest.mark.parametrize("tasks", [TWO, []], ids=["with tasks", "with none"])
def test_the_thing_leaves_the_initiatives_it_was_put_into(s, project, tasks):
    """What the thing itself comes back from, a trash say, is not its initiative's work then."""
    billing, mine = start(s, "Billing"), start(s, "Mine")
    link(s, mine, project)  # the owner's own
    ok(create(s, project, tasks, initiatives=[billing, mine]))
    assert ok(undo(s, dry_run=True)) and len(links(s, project)) == 2 + len(tasks)
    done = undo(s)
    assert links(s, project) == {("part_of", "->", "Mine")}
    assert ok(done)["removed"] is not None and done.warnings == () and begun() == []


def test_a_link_that_its_module_made_since_is_no_change_of_it(s, project):
    (one, _) = ok(create(s, project))["tasks"]
    args = {"add": [{"source": project, "type": "mentions", "target": one["id"]}]}
    (added,) = ok(s.dispatch("maker.call", op="artifacts.relink", args=args))["added"]
    refused(undo(s), "CHANGED_SINCE")
    assert len(titles(s)) == 2
    assert len(ok(undo(s, but=[added["id"]]))["removed"]) == 2


def test_a_link_that_its_owner_took_away_first_is_no_fault(s, project):
    billing = start(s, "Billing")
    ok(create(s, project, initiatives=[billing]))
    unlink(s, billing, project)
    done = undo(s)
    assert len(ok(done)["removed"]) == 2 and done.warnings == () and begun() == []


def test_not_when_one_was_changed_since(s, project):
    first, second = (one["id"] for one in ok(create(s, project))["tasks"])
    ok(s.dispatch("work.set_status", status="done", tasks=[first]))
    for asked in ({"dry_run": True}, {}):
        refused(undo(s, **asked), "CHANGED_SINCE")
    assert len(titles(s, status="all")) == 2
    left = ok(undo(s, leave_changed=True))
    assert (left["removed"], left["stay"]) == ([second], [first])
    assert [one["id"] for one in listed(s, status="all")] == [first]


def test_one_whose_later_change_was_undone_is_as_it_was_made(s, project):
    first, second = (one["id"] for one in ok(create(s, project))["tasks"])
    changes = [
        ok(s.dispatch("work.set_due", tasks=[first, second], due="fri"))["undo"],
        ok(s.dispatch("work.update", task=first, title="Who has it?"))["undo"],
    ]
    refused(undo(s), "CHANGED_SINCE")
    for run in reversed(changes):
        ok(s.dispatch("work.undo", run_id=run))
    assert ok(undo(s))["removed"] == [first, second]


def test_a_task_with_a_subtask_of_the_owners_stays(s, project):
    first, second = (one["id"] for one in ok(create(s, project))["tasks"])
    new(s, "Mine", parent=first)
    refused(undo(s), "CHANGED_SINCE")
    assert ok(undo(s, leave_changed=True))["removed"] == [second]


def test_one_that_is_gone_is_no_change_of_the_others(s, project):
    first, second = (one["id"] for one in ok(create(s, project))["tasks"])
    with WorkCatalog(catalog_file()) as catalog, catalog.transaction():
        catalog.delete([first])
    assert ok(undo(s))["removed"] == [second]


def test_asked_again_it_says_what_it_made_and_makes_none(s, project, clock):
    """A caller that was killed before it could keep the ids asks again, by the same run."""
    billing = start(s, "Billing")
    made = ok(create(s, project, initiatives=[billing]))
    ids = [one["id"] for one in made["tasks"]]
    ok(s.dispatch("work.update", task=ids[0], title="Renamed since"))
    ok(s.dispatch("artifacts.set_status", id=billing, status="archived"))
    clock.at += timedelta(days=9)
    for n in range(CHANGES_KEPT + 1):  # neither the hour nor the owner's changes since erase it
        ok(s.dispatch("work.update", task=ids[1], priority=("low", "high")[n % 2]))
    again = ok(create(s, project, initiatives=[billing]))
    assert (again["made"], [one["id"] for one in again["tasks"]]) == (0, ids)
    assert len(titles(s)) == 2


def test_what_is_kept_to_take_it_back_holds_no_words(s, project):
    ok(create(s, project))
    with WorkCatalog(catalog_file()) as catalog:
        kept = catalog.query("SELECT * FROM changes")
        assert [one["run_id"] for one in kept] == [RUN]
        assert "Ana" not in str(kept) and "owns" not in str(kept)


def test_one_that_was_killed_as_it_took_them_back_is_ended_by_the_next(s, project, monkeypatch):
    ok(create(s, project))
    real, seen = HandlerContext.dispatch, []

    def dying(context: HandlerContext, op: str, *args: Any, **params: Any) -> Any:
        if op == "artifacts.remove":
            seen.append(op)
            if len(seen) == 2:
                raise KeyboardInterrupt
        return real(context, op, *args, **params)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(HandlerContext, "dispatch", dying)
        undo(s)
    ok(undo(s))
    assert titles(s) == [] and links(s, project) == set()
    assert begun() == []  # nothing is left for the doctor, whenever that runs


def test_it_is_no_change_of_the_owners_to_go_back_through(s, project):
    ok(create(s, project))
    mine = ok(s.dispatch("work.create", title="Mine"))["undo"]
    kept = ok(s.dispatch("work.undoable"))["changes"]
    assert [one["run_id"] for one in kept] == [mine]


def test_the_owner_takes_it_back_with_the_whole_only(s, project):
    """`toft work undo RUN` of the run that made more than the tasks."""
    ok(create(s, project))
    refused(s.dispatch("work.undo", run_id=RUN), "CHANGE_NOT_FOUND")
    assert len(titles(s)) == 2


def test_a_restored_level_still_knows_what_it_made(s, project):
    made = ok(create(s, project))["tasks"]
    with WorkCatalog(catalog_file()) as catalog, catalog.transaction():
        catalog.carry_over(None)
    assert ok(create(s, project))["tasks"] == made


def test_one_that_fails_midway_makes_none(s, project, monkeypatch):
    real, seen = HandlerContext.dispatch, []

    def failing(context: HandlerContext, op: str, *args: Any, **params: Any) -> Any:
        if op == "artifacts.register":
            seen.append(op)
            if len(seen) == 2:
                raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is locked")
        return real(context, op, *args, **params)

    with monkeypatch.context() as patch:
        patch.setattr(HandlerContext, "dispatch", failing)
        refused(create(s, project), "CATALOG_BUSY")
    assert titles(s) == [] and links(s, project) == set()
    assert ok(s.dispatch("work.doctor"))["findings"] == [] and begun() == []
    found = ok(s.dispatch("artifacts.find", type="task", status="all", wide=True))
    assert found["artifacts"] == []  # it left none for the doctor to find in a minute
    assert len(ok(create(s, project))["tasks"]) == 2


def test_more_than_can_be_made_at_once_are_refused(s, project):
    many = [{"title": "One"}] * (AT_ONCE + 1)
    for dry_run in (True, False):
        e = refused(create(s, project, many, dry_run=dry_run), "INVALID_PARAMS")
        assert str(AT_ONCE) in e.message
    assert titles(s) == []


def made_for(s: Session, task: str) -> str | None:
    return ok(s.dispatch("maker.call", op="work.made_for", args={"task": task}))["change"]


def test_a_module_hears_for_which_run_a_task_was_made_while_it_is_as_it_was(s, project):
    first, second = (one["id"] for one in ok(create(s, project))["tasks"])
    assert [made_for(s, first), made_for(s, second)] == [RUN, RUN]
    done = ok(s.dispatch("work.set_status", status="done", tasks=[first]))["undo"]
    assert [made_for(s, first), made_for(s, second)] == [None, RUN]  # its owner's by now
    ok(s.dispatch("work.undo", run_id=done))
    assert made_for(s, first) == RUN
    ok(undo(s))
    assert made_for(s, first) is None


def test_one_that_its_owner_put_another_of_the_run_under_is_the_owners(s, project):
    first, second = (one["id"] for one in ok(create(s, project))["tasks"])
    ok(s.dispatch("work.update", task=second, parent=first))
    assert [made_for(s, first), made_for(s, second)] == [None, None]


def test_a_task_that_its_owner_made_is_of_no_run(s):
    assert made_for(s, "01K0000000000000000000GONE") is None  # no catalog yet
    assert made_for(s, new(s, "Ask Ana")) is None


def test_only_a_module_calls_it(s, project):
    refused(s.dispatch("work.create_for", thing=project, tasks=[], change=RUN), "CHILD_ONLY")
    refused(s.dispatch("work.made_for", task=project), "CHILD_ONLY")
