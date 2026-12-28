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
    week = {"week": "2026-W52", "finished": None}
    return week | ({part: said[part]} if part in said else {"not_here": [part]})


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
        "finished": False,
        "done": 3, "to_decide": 2, "written": 4, "failed": 6, "still": 1, "warnings": [],
    }  # fmt: skip
    assert "ledger" not in said.text


@pytest.mark.parametrize(
    ("said", "is_finished"),
    [({"finished": None}, False), ({"finished": {"document": "ledger"}}, True), ({}, None)],
)
def test_global_is_told_whether_the_week_is_finished_and_not_when_it_is_not_known(
    start, said, is_finished
):
    up = start({"day.week": lambda session, **asked: said | {"done": WEEK["done"]}})
    counts = up.browser.get(ACME + "review/counts")
    assert counts.json()["finished"] is is_finished and "ledger" not in counts.text


def test_a_finish_names_its_week_and_reads_the_notes_as_they_are(start):
    up = start({"day.week_finish": {"week": "2026-W52", "id": "D1"}})
    assert up.browser.post(ACME + "review/this/finish", {}).status == 400
    assert up.browser.post(ACME + "review/2026-W52/finish", {"notes": "none"}).status == 200
    asked = [call for call in up.calls if call[1] == "day.week_finish"]
    assert asked == [("dispatch", "day.week_finish", {"week": "2026-W52", "notes": "none"})]


def test_global_says_what_it_does_not_know_and_counts_the_rest(start):
    def week(session: Session, **asked):
        if asked["parts"] == ["open"]:
            return failed("day.week", "CATALOG_BUSY", ErrorCategory.CONFLICT)
        return result("day.week", _one_part({"done": WEEK["done"]}, **asked))

    said = start({"day.week": week}).browser.get(ACME + "review/counts").json()
    assert (said["done"], said["to_decide"], said["written"]) == (3, None, None)
    assert [one["code"] for one in said["warnings"]] == ["CATALOG_BUSY"]


def test_global_counts_no_part_that_is_not_whole_and_still_says_whether_it_is_finished(start):
    def week(session: Session, **asked):
        return _one_part(WEEK, **asked) | {"finished": None, "not_whole": asked["parts"]}

    said = start({"day.week": week}).browser.get(ACME + "review/counts").json()
    assert said["finished"] is False
    counted = ("done", "to_decide", "written", "failed", "still")
    assert [said[name] for name in counted] == [None] * 5


def test_global_counts_no_failures_of_a_week_whose_runs_were_deleted(start):
    week = WEEK | {"failed": WEEK["failed"] | {"deleted": "The runs from before then."}}
    up = start({"day.week": lambda session, **asked: _one_part(week, **asked)})
    said = up.browser.get(ACME + "review/counts").json()
    assert (said["failed"], said["still"], said["written"]) == (None, None, 4)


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


# -- its finish ------------------------------------------------------------------------------------


def shown(real) -> dict:
    return real.get(ACME + "review/this/done").json()


def typed(real, week: str) -> dict:
    return real.get(ACME + f"drafts/day.week_finish:{week}/typed").json()["typed"]


def test_a_week_is_finished_with_what_is_typed_and_that_is_no_draft_any_more(real):
    week = shown(real)["week"]
    text = {"texts": {"notes": "Keep the <b>slot</b>."}, "was": {"notes": ""}}
    writing = {"base": 0, "writer": "a page", "number": 1}
    kept = real.post(ACME + f"drafts/day.week_finish:{week}/draft", {**text, **writing}).json()
    assert kept["kept"]
    draft = {"of": week, **text, **writing, "base": kept["edit"], "number": 2}
    body = {"notes": "Keep the <b>slot</b>.", "draft": draft}
    done = real.post(ACME + f"review/{week}/finish", body).json()
    now = shown(real)["finished"]
    assert (now["id"], now["state"]) == (done["id"], "there")
    document = real.get(ACME + f"documents/{done['id']}").json()
    assert "Keep the <b>slot</b>." in document["text"]
    assert typed(real, week)["texts"] is None
    (run,) = done["runs_made"]
    assert real.post(f"{ACME}changes/{run['run_id']}/undo", {}).status == 200
    assert shown(real)["finished"] is None
    assert typed(real, week)["texts"] == {"notes": "Keep the <b>slot</b>."}


def test_notes_that_were_kept_a_moment_ago_are_no_other_notes(real):
    """The page finishes with all that is typed, of which the draft has what was typed by then."""
    week = shown(real)["week"]
    typing = {"texts": {"notes": "Keep"}, "was": {}, "base": 0, "writer": "a page", "number": 1}
    real.post(ACME + f"drafts/day.week_finish:{week}/draft", typing)
    draft = {**typing, "of": week, "texts": {"notes": "Keep the slot."}, "number": 2}
    done = real.post(ACME + f"review/{week}/finish", {"notes": "Keep the slot.", "draft": draft})
    assert done.status == 200 and not done.json().get("warnings")


def test_what_another_window_typed_as_notes_is_taken_when_the_page_has_none(real):
    week = shown(real)["week"]
    typing = {"texts": {"notes": "From there"}, "was": {}, "base": 0, "writer": "b", "number": 1}
    real.post(ACME + f"drafts/day.week_finish:{week}/draft", typing)
    done = real.post(ACME + f"review/{week}/finish", {}).json()
    assert "From there" in real.get(ACME + f"documents/{done['id']}").json()["text"]
    assert typed(real, week)["texts"] is None


def test_a_week_with_something_left_is_not_finished_whatever_the_page_showed(real):
    week = shown(real)["week"]
    real.post(ACME + "tasks/create", {"title": "Load the ledger"})
    said = real.post(ACME + f"review/{week}/finish", {"notes": "Done"})
    error = said.json()["error"]
    assert (said.status, error["code"]) == (409, "WEEK_NOT_DECIDED")
    assert "1 open entry" in error["message"] and "work set-due" in error["hint"]
    assert shown(real)["finished"] is None
