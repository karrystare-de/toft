"""What is pinned in a level (`toft.artifacts.pins`): twelve at most, in their owner's order."""

from __future__ import annotations

from toft.testing import inline_session

from .conftest import MARKER, as_, err, ok
from .lists import FAILED, both, brought_back, document, menu, pinned, put_away, views, visit


def test_pins_are_in_their_owner_s_order_and_a_new_one_is_last(s):
    doc = document(s, "Plan")
    for given in ({"page": "runs"}, {"id": doc}, {"page": FAILED}, {"page": "runs"}):
        views(s, action="pin", **given)
    assert pinned(s) == ["runs", doc, FAILED]
    assert [one["place"] for one in menu(s)["pins"]] == [1, 2, 3]
    assert views(s, action="move", page=FAILED, place=1)["place"] == 1
    assert pinned(s) == [FAILED, "runs", doc]
    views(s, action="move", page=FAILED, place=2)
    assert pinned(s) == ["runs", FAILED, doc]
    assert views(s, action="move", id="Plan", place=99)["place"] == 3
    views(s, action="move", page="runs", place=99)
    assert pinned(s) == [FAILED, doc, "runs"]
    views(s, action="unpin", page=FAILED)
    views(s, action="pin", page=FAILED, place=2)
    assert pinned(s) == [doc, FAILED, "runs"]
    err(s.dispatch("artifacts.views", action="move", page="tasks", place=1), "VIEW_NOT_FOUND")
    err(s.dispatch("artifacts.views", action="move", page="runs"), "INVALID_PARAMS")
    err(s.dispatch("artifacts.views", action="move", page="runs", place=0), "INVALID_PARAMS")
    err(s.dispatch("artifacts.views", action="move", place=1), "INVALID_PARAMS")


def test_those_that_are_pinned_can_be_found_of_both_levels(home):
    with inline_session("personal") as personal:
        theirs, other = document(personal, "Theirs"), document(personal, "Other")
    with inline_session("acme") as s:
        mine, _ = document(s, "Mine"), document(s, "Not this")
        for id_ in (mine, f"personal:{theirs}"):
            views(s, action="pin", id=id_)
        views(s, action="pin", page="runs")

        def found(**given) -> set[str]:
            rows = ok(as_(s, "writer", "artifacts.find", pinned=True, level="all", **given))[
                "artifacts"
            ]
            return {one["id"] for one in rows}

        assert found() == {mine, f"personal:{theirs}"}
        assert found(ids=[mine]) == {mine} and found(text="Theirs") == {f"personal:{theirs}"}
        assert found(ids=[]) == set()
    with inline_session("personal") as personal:  # which has its own pins
        assert ok(as_(personal, "writer", "artifacts.find", pinned=True))["artifacts"] == []
        assert ok(as_(personal, "writer", "artifacts.find", ids=[other]))["artifacts"]


def test_a_thirteenth_is_refused_with_the_reason(s):
    made = [document(s, f"d{n}") for n in range(14)]
    for doc in made[:12]:
        views(s, action="pin", id=doc)
    for given in ({"id": made[12]}, {"page": "runs"}, {"page": "runs", "dry_run": True}):
        refused = err(s.dispatch("artifacts.views", action="pin", **given), "PINS_FULL")
        assert "at most 12" in refused.message and "unpin" in refused.hint
    assert pinned(s) == made[:12]
    views(s, action="pin", id=made[3])  # it is there: nothing changes, and nothing is refused
    views(s, action="unpin", id=made[0])
    views(s, action="pin", id=made[12])
    assert pinned(s) == made[1:13]


def test_only_what_is_in_sight_takes_one_of_the_twelve_places(s):
    made = [document(s, f"d{n}") for n in range(13)]
    for doc in made[:12]:
        views(s, action="pin", id=doc)
    put_away(s, made[0])
    views(s, action="pin", id=made[12])
    assert pinned(s) == made[1:]
    brought_back(s, made[0])
    assert pinned(s) == made  # it has its place again, and a fourteenth is refused
    err(s.dispatch("artifacts.views", action="pin", page="runs"), "PINS_FULL")


def test_only_the_pin_of_a_filtered_list_takes_a_name(s):
    doc = document(s, "Plan")
    said = "Runs and jobs: Status failed"
    views(s, action="pin", page=FAILED, title=said)
    (one,) = menu(s)["pins"]
    assert (one["name"], one["own_name"], one["type"]) == (said, None, "list")
    views(s, action="rename", page=FAILED, name="  What broke ")
    (one,) = menu(s)["pins"]
    assert (one["name"], one["own_name"], one["page"]) == ("What broke", "What broke", FAILED)
    visit(s, FAILED, "Runs and jobs: Status went wrong")  # as a later toft calls that filter
    assert menu(s)["pins"][0]["name"] == "What broke"
    views(s, action="rename", page=FAILED)  # left empty: its page and its filter again
    assert menu(s)["pins"][0]["name"] == "Runs and jobs: Status went wrong"
    for given in ({"page": "runs"}, {"id": doc}):
        views(s, action="pin", **given)
        refused = err(s.dispatch("artifacts.views", action="rename", name="x", **given),
                      "INVALID_PARAMS")  # fmt: skip
        assert "filter" in refused.message
        err(s.dispatch("artifacts.views", action="pin", name="x", **given), "INVALID_PARAMS")
    for name in ("x" * 61, "two\nlines"):
        err(s.dispatch("artifacts.views", action="rename", page=FAILED, name=name),
            "INVALID_PARAMS")  # fmt: skip
    err(s.dispatch("artifacts.views", action="rename", page=FAILED, name=f"password={MARKER}"),
        "SECRET_IN_TEXT")  # fmt: skip
    views(s, action="pin", page="tasks?due=late", name="Late")
    assert menu(s)["pins"][-1]["name"] == "Late"


def test_a_dry_run_says_what_then_happens_and_changes_nothing(s):
    doc = document(s, "Plan")
    visit(s, "tasks")
    views(s, action="pin", page="runs")
    for given in (
        {"action": "pin", "page": FAILED, "title": "Failed"},
        {"action": "pin", "id": doc, "place": 1},
        {"action": "move", "page": FAILED, "place": 1},
        {"action": "rename", "page": FAILED, "name": "Broken"},
        {"action": "unpin", "page": FAILED},
        {"action": "visit", "page": "lakes", "title": "Lakes"},
        {"action": "forget"},
    ):
        before = menu(s)
        said = views(s, **given, dry_run=True)
        assert said["dry_run"] is True and menu(s) == before, given
        assert views(s, **given) == {**said, "dry_run": False} and menu(s) != before, given


def test_two_that_pin_at_once_take_no_more_than_twelve_places(s):
    for n in range(11):
        views(s, action="pin", id=document(s, f"d{n}"))
    results = []
    both([
        lambda own, page=page: results.append(
            own.dispatch("artifacts.views", action="pin", page=page)
        )
        for page in ("runs", "tasks", "lakes")
    ])  # fmt: skip
    assert sorted(one.status.value for one in results) == ["failed", "failed", "success"]
    assert {one.errors[0].code for one in results if one.errors} == {"PINS_FULL"}
    assert len(pinned(s)) == 12
    assert [one["place"] for one in menu(s)["pins"]] == list(range(1, 13))
