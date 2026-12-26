"""Screen 5, the weekly review, as its page asks for it (ticket 66): each part of a week by itself.
Looking is no run."""

from __future__ import annotations

import pytest

from toft.core.errors import ErrorCategory
from toft.session import Session

from .conftest import failed, result

ACME = "/api/levels/acme/"


@pytest.mark.parametrize("part", ["done", "open", "written", "failed"])
def test_each_part_is_read_by_itself_with_recording_off(start, part):
    up = start({"day.week": {"week": "2026-W51", part: {}}})
    said = up.browser.get(ACME + f"review/2026-W51/{part}").json()
    assert (said["week"], said[part]) == ("2026-W51", {})
    asked = [call for call in up.calls if call[1] == "day.week"]
    assert asked == [("read", "day.week", {"week": "2026-W51", "parts": [part], "wide": True})]


def test_a_part_that_can_t_be_read_is_no_empty_one(start):
    up = start({"day.week": failed("day.week", "CATALOG_BUSY", ErrorCategory.CONFLICT)})
    said = up.browser.get(ACME + "review/this/open")
    assert (said.status, said.json()["error"]["code"]) == (409, "CATALOG_BUSY")


def _one_part(said, **asked):
    (part,) = asked["parts"]
    return {"week": "2026-W52", part: said[part]} if part in said else {"not_here": [part]}


WEEK = {
    "done": {"tasks": [{"title": "Load the ledger"}], "total": 3, "dropped": 1},
    "open": {"to_decide": 2, "tasks": [{"title": "ledger"}]},
    "written": {"documents": [{"title": "ledger"}], "total": 4, "logs": 5},
    "failed": {"runs": [{"about": "ledger"}], "total": 6, "still": 1},
}


def test_global_is_told_how_many_and_no_word_of_a_level(start):
    up = start({"day.week": lambda session, **asked: _one_part(WEEK, **asked)})
    said = up.browser.get(ACME + "review/counts")
    assert said.json() == {
        "done": 3, "to_decide": 2, "written": 4, "failed": 6, "still": 1, "warnings": [],
    }  # fmt: skip
    assert "ledger" not in said.text


def test_global_says_what_it_does_not_know_and_counts_the_rest(start):
    def week(session: Session, **asked):
        if asked["parts"] == ["open"]:
            return failed("day.week", "CATALOG_BUSY", ErrorCategory.CONFLICT)
        return result("day.week", _one_part({"done": WEEK["done"]}, **asked))

    said = start({"day.week": week}).browser.get(ACME + "review/counts").json()
    assert (said["done"], said["to_decide"], said["written"]) == (3, None, None)
    assert [one["code"] for one in said["warnings"]] == ["CATALOG_BUSY"]


def history() -> int:
    with Session("acme", record=False) as session:
        return session.dispatch("runs.counts").report["counts"][0]["runs"]


def still_open(real) -> dict:
    return real.get(ACME + "review/this/open").json()["open"]


def test_a_week_with_real_modules_leaves_no_run(real):
    before = history()
    for part in ("done", "open", "written", "failed"):
        assert real.get(ACME + f"review/last/{part}").status == 200
    assert real.get(ACME + "review/counts").json()["to_decide"] == 0
    assert history() == before


def test_a_task_is_planned_and_one_is_dropped_with_its_steps_and_each_is_taken_back(real):
    for title in ("Load the ledger", "Ask Bo"):
        real.post(ACME + "tasks/create", {"title": title})
    parent = next(one for one in still_open(real)["tasks"] if one["title"] == "Ask Bo")
    real.post(ACME + "tasks/create", {"title": "a step", "parent": parent["id"]})
    tasks = {one["title"]: one for one in still_open(real)["tasks"]}
    assert set(tasks) == {"Load the ledger", "Ask Bo"}

    def seen(title: str) -> dict:
        one = tasks[title]
        edits = {one["id"]: one["edit"], **{step["id"]: step["edit"] for step in one["steps"]}}
        return {"tasks": list(edits), "seen": edits}

    planned = real.post(ACME + "tasks/due", {"due": "tomorrow", **seen("Load the ledger")}).json()
    dropped = real.post(ACME + "tasks/status", {"status": "dropped", **seen("Ask Bo")}).json()
    assert (planned["changed"], dropped["changed"]) == (1, 2)
    assert still_open(real)["to_decide"] == 0
    for done, left in ((dropped, ["Ask Bo"]), (planned, ["Load the ledger", "Ask Bo"])):
        (run,) = done["runs_made"]
        assert real.post(f"{ACME}changes/{run['run_id']}/undo", {}).status == 200
        assert {one["title"] for one in still_open(real)["tasks"]} == set(left)


def test_a_task_that_changed_since_it_was_shown_is_left_and_told(real):
    """The row showed it as it was then: a drop is of that, and of no other."""
    made = real.post(ACME + "tasks/create", {"title": "Load the ledger"}).json()
    (shown,) = still_open(real)["tasks"]
    real.post(ACME + f"tasks/{made['id']}/update", {"due": "18 Dec 2026"})
    body = {"status": "dropped", "tasks": [shown["id"]], "seen": {shown["id"]: shown["edit"]}}
    said = real.post(ACME + "tasks/status", body).json()
    assert (said["changed"], said["left"], "runs_made" in said) == (0, 1, False)
    assert [one["due"] for one in still_open(real)["tasks"]] == ["2026-12-18"]
