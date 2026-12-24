"""`work.create_for`: the first tasks of something new, made for the module that makes it, all of
them or none."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

import toft_work
from toft.contracts import ExecutionResult
from toft.session import Session
from toft.testing import inline_session

from .conftest import MAKER, listed, new, ok, refused, start, titles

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
    assert [one["title"] for one in made["tasks"]] == [one["title"] for one in TWO]
    first = made["tasks"][0]["id"]
    assert ok(s.dispatch("work.show", task=first))["description"] == "Ask Ana"
    assert links(s, first) == {("part_of", "->", "orders"), ("part_of", "->", "Billing")}
    assert ("part_of", "->", "Billing") in links(s, project)
    assert [one["status"] for one in listed(s)] == ["open"] * 2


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


def test_its_change_is_taken_back_by_the_run_it_names(s, project):
    mine = new(s, "Mine")
    ok(create(s, project))
    assert len(ok(s.dispatch("work.undo", run_id=RUN))["removed"]) == 2
    assert [one["id"] for one in listed(s)] == [mine] and links(s, project) == set()
    refused(s.dispatch("work.undo", run_id=RUN), "CHANGE_NOT_FOUND")


def test_not_when_one_was_changed_since(s, project):
    first = ok(create(s, project))["tasks"][0]["id"]
    ok(s.dispatch("work.set_status", status="done", tasks=[first]))
    refused(s.dispatch("work.undo", run_id=RUN), "CHANGED_SINCE")
    assert len(titles(s, status="all")) == 2


def test_only_a_module_calls_it(s, project):
    refused(s.dispatch("work.create_for", thing=project, tasks=[], change=RUN), "CHILD_ONLY")
