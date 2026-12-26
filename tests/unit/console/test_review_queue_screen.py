"""Screen 15, the Review queue, as its page asks for it (ticket 61): the three lists with how many
each has, a word that something is still right, and a question that is ticked. Looking is no run."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home

from .conftest import failed
from .test_designs_screen import ok, operations, refused

ACME = "/api/levels/acme/"
MINE = "/api/levels/personal/"
A = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
ASKS = "# Lake\n\n## Open questions\n\n- [ ] Who owns it?\n- [ ] Until when?\n- [x] Where?\n"


def review(real, level: str = "acme") -> dict[str, Any]:
    return ok(real.get(f"/api/levels/{level}/review-queue"))


def made(real, title: str, text: str | None = None, level: str = "acme") -> str:
    given = {"title": title, "kind": "note"} | ({} if text is None else {"text": text})
    return ok(real.post(f"/api/levels/{level}/documents/new", given))["id"]


def aged(id_: str, days: int, level: str = "acme") -> None:
    at = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="milliseconds")
    path = toft_home() / "tenants" / level / "catalogs" / "artifacts.sqlite"
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("UPDATE artifacts SET updated_at = ? WHERE id = ?", (at, id_))


def test_the_queue_is_read_with_recording_off(start):
    counts = [{"why": "unsorted", "things": 1}, {"why": "questions", "things": 0},
              {"why": "stale", "things": 0}]  # fmt: skip
    said = {"questions": [], "stale": [], "counts": counts, "stale_after_days": 90}
    dated = {"note": False, "daily log": True, "runbook": False}
    kinds = {"kinds": [{"name": name, "dated": is_} for name, is_ in dated.items()]}
    up = start({"docs.review": said, "inbox.list": {"captures": [{"id": A}]}, "docs.kinds": kinds})
    shown = up.browser.get(ACME + "review-queue").json()
    assert (shown["unsorted"], shown["kinds"], shown["days"]) == (
        [{"id": A}], ["note", "runbook"], 90,
    )  # fmt: skip
    assert up.session("acme").calls == [
        ("read", "docs.review", {"limit": 50}), ("read", "inbox.list", {"limit": 50}),
        ("read", "docs.kinds", {}),
    ]  # fmt: skip


def test_global_and_a_tenant_hear_how_many_and_never_which(start):
    counts = [{"why": "unsorted", "things": 3}, {"why": "questions", "things": 4},
              {"why": "stale", "things": 700}]  # fmt: skip
    up = start({"docs.review": {"counts": counts}})
    assert up.browser.get(MINE + "review-queue/counts").json()["waiting"] == 707
    assert up.session("personal").calls == [("read", "docs.review", {"limit": 1})]


@pytest.mark.parametrize(
    ("path", "body", "operation"),
    [
        ("still-right", {"thing": A}, "docs.still_right"),
        ("tick", {"doc": A, "key": "none"}, "docs.tick_question"),
    ],
)
def test_a_change_is_passed_on_as_it_is(start, path, body, operation):
    up = start()
    assert up.browser.post(f"{ACME}review-queue/{path}", body).status == 200
    assert up.session("acme").calls == [("dispatch", operation, body)]


def test_a_refused_change_says_why_with_its_hint(start):
    refusal = failed("docs.tick_question", "QUESTION_CHANGED", ErrorCategory.CONFLICT)
    up = start({"docs.tick_question": refusal})
    said = up.browser.post(ACME + "review-queue/tick", {"doc": A, "key": "x"}).json()["error"]
    assert (said["code"], said["hint"]) == ("QUESTION_CHANGED", "Do this.")


def test_a_document_shows_once_with_its_questions_and_a_tick_leaves_the_others(real):
    id_ = made(real, "Lake", ASKS)
    before = operations()
    (one,) = review(real)["questions"]
    assert (one["id"], one["title"], one["open"], one["ticked"]) == (id_, "Lake", 2, 1)
    assert [each["question"] for each in one["questions"]] == ["Who owns it?", "Until when?"]
    assert "question" not in one and operations() == before
    until = one["questions"][1]["key"]
    done = ok(real.post(ACME + "review-queue/tick", {"doc": id_, "key": until}))
    assert (done["left"], done["question"]) == (1, "Until when?")
    ((left,),) = [each["questions"] for each in review(real)["questions"]]
    assert left["question"] == "Who owns it?"
    # it is ticked, so the same press again hits nothing, and not the one that is left
    refused(real.post(ACME + "review-queue/tick", {"doc": id_, "key": until}), "QUESTION_CHANGED")
    ok(real.post(f"{ACME}changes/{done['undo']}/undo", {}))
    assert len(review(real)["questions"][0]["questions"]) == 2


def test_what_was_captured_is_sorted_here_as_in_the_inbox_and_archived_with_an_undo(real):
    ids = [ok(real.post(ACME + "inbox/capture", {"text": text}))["id"] for text in ("One", "Two")]
    shown = review(real)
    assert {one["id"] for one in shown["unsorted"]} == set(ids)
    assert shown["counts"] == {"unsorted": 2, "questions": 0, "stale": 0}
    ok(real.post(ACME + "inbox/sort", {"captures": [ids[0]], "as_": "concept"}))
    assert [one["id"] for one in review(real)["unsorted"]] == [ids[1]]
    put = ok(real.post(f"{ACME}artifacts/{ids[1]}/status", {"status": "archived"}))
    assert review(real)["counts"] == {"unsorted": 0, "questions": 0, "stale": 0}
    ok(real.post(f"{ACME}changes/{put['runs_made'][0]['run_id']}/undo", {}))
    assert [one["id"] for one in review(real)["unsorted"]] == [ids[1]]


def test_what_nobody_looked_at_goes_when_it_is_still_right_and_is_back_after_an_undo(real):
    old, older = made(real, "Rates"), made(real, "Lanes")
    aged(old, 99)
    aged(older, 200)
    assert [one["title"] for one in review(real)["stale"]] == ["Lanes", "Rates"]
    done = ok(real.post(ACME + "review-queue/still-right", {"thing": older}))
    assert [one["title"] for one in review(real)["stale"]] == ["Rates"]
    assert (done["title"], done["undo"]) == ("Lanes", done["runs_made"][-1]["run_id"])
    ok(real.post(f"{ACME}changes/{done['undo']}/undo", {}))
    assert [one["title"] for one in review(real)["stale"]] == ["Lanes", "Rates"]


def test_personals_are_in_its_own_queue_and_never_in_a_tenants(real):
    made(real, "Mine", ASKS, level="personal")
    assert review(real)["questions"] == []
    assert ok(real.get(MINE + "review-queue/counts"))["waiting"] == 1
    (one,) = review(real, "personal")["questions"]
    assert one["title"] == "Mine"
